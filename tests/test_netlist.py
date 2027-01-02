"""网表解析测试。

夹具用真实的采集输出结构：`components[].props` + `components[].pinInfoMap`，
字段名照抄官方 `collect_netlist.js` 的实测返回。用真字段名是因为这一层最怕
「猜了个字段名，读不到就当没有」——那是静默失败。
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from boardphase.netlist import (
    Netlist,
    NetlistError,
    load_netlist,
    parse_collected,
    parse_jlc_eda,
    parse_protel2,
)


def _component(designator: str, device: str, footprint: str, pins: dict) -> dict:
    return {
        "props": {
            "Designator": designator,
            "DeviceName": device,
            "FootprintName": footprint,
            # 真实数据里 Device / Footprint 是库 uuid，必须不被当成名字
            "Device": "d40a1c0aef689150",
            "Footprint": "5b9c0c9f42a20be8",
        },
        "pinInfoMap": {
            number: {"name": number, "number": number, "net": net}
            for number, net in pins.items()
        },
    }


JLC_EDA = {
    "version": "2.0.0",
    "projectId": "abc",
    "components": {
        "gge1": _component("R1", "CR0201-FW-4701GLF", "R0201", {"1": "GND", "2": "VCC"}),
        "gge2": _component("C1", "UMK105CG181JV-F", "C0402", {"1": "GND", "2": "VCC"}),
    },
}

PROTEL2 = """PROTEL NETLIST 2.0\r
[\r
DESIGNATOR\r
R1\r
FOOTPRINT\r
R0201\r
]\r
(\r
VCC\r
R1-2 CR0201-FW-4701GLF-2 Passive\r
C1-2 UMK105CG181JV-F-2 Passive\r
)\r
(\r
GND\r
R1-1 CR0201-FW-4701GLF-1 Passive\r
C1-1 UMK105CG181JV-F-1 Passive\r
)\r
"""


# ---------- JLCEDA JSON ----------

def test_jlc_eda_reads_pin_info_map():
    """引脚在 `pinInfoMap`，不在 `pins`。猜错字段名会静默得到零连接。"""
    netlist = parse_jlc_eda(JLC_EDA)
    assert len(netlist.components) == 2
    assert len(netlist.pins) == 4
    assert netlist.nets["VCC"] == ["C1.2", "R1.2"]
    assert netlist.nets["GND"] == ["C1.1", "R1.1"]


def test_jlc_eda_prefers_readable_names_over_uuid():
    """Device / Footprint 是库 uuid，可读名在 DeviceName / FootprintName。"""
    netlist = parse_jlc_eda(JLC_EDA)
    r1 = next(c for c in netlist.components if c.designator == "R1")
    assert r1.device == "CR0201-FW-4701GLF"
    assert r1.footprint == "R0201"
    assert "d40a1c0aef689150" not in r1.device


def test_jlc_eda_skips_unassigned_designator():
    payload = json.loads(json.dumps(JLC_EDA))
    payload["components"]["gge3"] = _component("U?", "X", "Y", {"1": "VCC"})
    netlist = parse_jlc_eda(payload)
    assert all(c.designator != "U?" for c in netlist.components)
    assert any("U?" in c or "gge3" in c for c in netlist.caveats)


def test_jlc_eda_rejects_missing_components():
    with pytest.raises(NetlistError):
        parse_jlc_eda({"version": "2.0.0"})


# ---------- Protel2 文本 ----------

def test_protel2_parses_net_blocks():
    netlist = parse_protel2(PROTEL2)
    assert set(netlist.nets) == {"VCC", "GND"}
    assert netlist.nets["VCC"] == ["C1.2", "R1.2"]


def test_protel2_ignores_trailing_columns():
    """真实行是 `R1-2 器件名-2 Passive`，后面两列是描述不是额外连接。
    当成额外条目会重复计数，把 2 个连接点读成 3 个。"""
    netlist = parse_protel2(PROTEL2)
    assert len(netlist.nets["VCC"]) == 2
    assert not any("CR0201" in member for member in netlist.nets["VCC"])


def test_protel2_rejects_empty():
    with pytest.raises(NetlistError):
        parse_protel2("   ")


def test_protel2_rejects_no_nets():
    with pytest.raises(NetlistError):
        parse_protel2("PROTEL NETLIST 2.0\n[\nDESIGNATOR\nR1\n]\n")


# ---------- 合流 ----------

def test_parse_collected_uses_jlc_eda_as_primary():
    netlist = parse_collected({"ok": True, "netlist": {"jlcEda": JLC_EDA}})
    assert netlist.source == "JLCEDA"
    assert len(netlist.components) == 2


def test_parse_collected_cross_checks_both():
    """两份网表一致时不该报差异。"""
    netlist = parse_collected(
        {"ok": True, "netlist": {"jlcEda": JLC_EDA, "protel2": PROTEL2}}
    )
    assert not any("不一致" in c for c in netlist.caveats)


def test_parse_collected_reports_net_mismatch():
    """两份网表对同一网络连接点数不同，必须报出来，不能悄悄采信一份。"""
    broken = PROTEL2.replace("C1-2 UMK105CG181JV-F-2 Passive\r\n", "")
    netlist = parse_collected(
        {"ok": True, "netlist": {"jlcEda": JLC_EDA, "protel2": broken}}
    )
    assert any("不一致" in c for c in netlist.caveats)


def test_parse_collected_falls_back_to_protel2():
    netlist = parse_collected({"ok": True, "netlist": {"protel2": PROTEL2}})
    assert netlist.source == "Protel2"


def test_parse_collected_raises_when_empty():
    with pytest.raises(NetlistError):
        parse_collected({"ok": True, "netlist": {}, "detail": "NO_NETLIST"})


# ---------- 文件加载 ----------

def test_load_netlist_unwraps_two_envelopes(tmp_path: Path):
    """实测结构：CLI 信封套脚本返回，内层没有 value 字段。"""
    payload = {
        "ok": True,
        "value": {
            "ok": True,
            "netlist": {"jlcEda": JLC_EDA},
            "errors": [],
            "sheet": {"uuid": "x"},
        },
    }
    path = tmp_path / "n.json"
    path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    netlist = load_netlist(path)
    assert netlist.source == "JLCEDA"
    assert len(netlist.pins) == 4


def test_load_netlist_rejects_failed_envelope(tmp_path: Path):
    payload = {"ok": True, "value": {"ok": False, "reason": "NO_SCH", "value": None}}
    path = tmp_path / "n.json"
    path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    with pytest.raises(NetlistError):
        load_netlist(path)


def test_load_netlist_missing_file(tmp_path: Path):
    with pytest.raises(NetlistError):
        load_netlist(tmp_path / "不存在.json")


def test_netlist_devices_on():
    netlist = parse_jlc_eda(JLC_EDA)
    assert netlist.devices_on("VCC") == ["C1", "R1"]


def test_protel2_preserves_alphanumeric_usb_c_pad_numbers():
    raw = """(
GND
J1-A1B12 TYPE-C 16PIN 2MD(073)-GND Passive
J1-B1A12 TYPE-C 16PIN 2MD(073)-GND Passive
)
(
USB_DP
J1-A6 TYPE-C 16PIN 2MD(073)-Dp1 Passive
J1-B6 TYPE-C 16PIN 2MD(073)-Dp2 Passive
)
"""
    notes = []
    n = parse_protel2(raw, notes)
    assert n.nets["GND"] == ["J1.A1B12", "J1.B1A12"]
    assert n.nets["USB_DP"] == ["J1.A6", "J1.B6"]
    assert not notes


def test_protel2_rejects_truncated_pins_and_cross_check_detects_equal_count_swap():
    notes = []
    n = parse_protel2("(\nN\nJ1-A1.2 invalid\nJ1-A2 Passive\n)\n", notes)
    assert n.nets == {"N": ["J1.A2"]}
    assert len(notes) == 1
    swapped = PROTEL2.replace("R1-2 CR0201", "R1-1 CR0201").replace("R1-1 CR0201-FW-4701GLF-1", "R1-2 CR0201-FW-4701GLF-1")
    result = parse_collected({"ok": True, "netlist": {"jlcEda": JLC_EDA, "protel2": swapped}})
    assert any("成员不一致" in note for note in result.caveats)


def test_native_connectivity_and_fallback(monkeypatch):
    from unittest.mock import Mock
    native = pytest.importorskip("bp_geometry")
    payload = {"netlist": {"jlcEda": JLC_EDA, "protel2": PROTEL2}}
    expected = parse_collected(payload)
    canonical = Mock(wraps=native.canonical_pins)
    monkeypatch.setattr(native, "canonical_pins", canonical)
    assert parse_collected(payload, rust_preview=True) == expected
    assert canonical.call_count == 2
    canonical.side_effect = ValueError()
    assert parse_collected(payload, rust_preview=True) == expected
