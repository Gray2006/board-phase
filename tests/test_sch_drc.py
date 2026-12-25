"""原理图侧 DRC 解析测试。

夹具用真实的采集结构：`sheets[]` + `violations[]` + `allPassed`，字段名照抄
`collect_sch_drc.js` 的实测返回。最关键的三条：

1. 逐页检查会把同一条违规报 N 次（引擎每页返回**整张**原理图的违规）
2. `passed:false` 不代表「这一页有问题」——任何一页有违规，所有页都是 false
3. `primitives` 里的 key 是 `primitiveId` / `name` / `sheet`，不是 `designator`
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from boardphase.drc import (
    STATE_FAILED,
    STATE_NOT_CHECKED,
    STATE_PASSED,
    DrcError,
    load_any_result,
    parse_sch_result,
)

SHEET_A = "ea6d0c40a1576515"
SHEET_B = "85209a7882b26d01"

# 真实的悬空引脚违规（造一条 CHECKFLOATPIN 才看得到的形状）
FLOATING_PIN = {
    "type": "warn",
    "rule": "CHECKFLOATPIN",
    "primitives": [
        {"primitiveId": "026609ef8516fca0-gge7", "sheet": SHEET_A, "name": "CN?.1"}
    ],
}


def _payload(sheets: list[dict], violations: list[dict], all_passed=None, count=None) -> dict:
    return {
        "ok": True,
        "sheets": sheets,
        "violations": violations,
        "errors": [],
        "allPassed": all_passed,
        "sheetCount": count if count is not None else len(sheets),
    }


# ---------- 基本解析 ----------

def test_clean_project_passes():
    payload = _payload(
        [
            {"uuid": SHEET_A, "name": "P1", "violations": 0, "passed": True},
            {"uuid": SHEET_B, "name": "P2", "violations": 0, "passed": True},
        ],
        [],
        all_passed=True,
    )
    report = parse_sch_result(payload)
    assert report.state == STATE_PASSED
    assert report.total_count == 0
    assert report.complete


def test_floating_pin_parsed():
    payload = _payload(
        [{"uuid": SHEET_A, "name": "P1", "violations": 1, "passed": False}],
        [FLOATING_PIN],
        all_passed=False,
    )
    report = parse_sch_result(payload, {"026609ef8516fca0": "CN1"})
    assert report.state == STATE_FAILED
    assert report.total_count == 1
    finding = report.findings[0]
    assert finding.rule == "SCH_CHECKFLOATPIN"
    assert finding.severity == "WARNING"
    assert "悬空引脚" in finding.message


def test_rule_key_stays_in_item_name():
    """项名要能对上引擎输出，不能翻译成中文就没收原 key。"""
    payload = _payload(
        [{"uuid": SHEET_A, "name": "P1", "passed": False}],
        [FLOATING_PIN],
        all_passed=False,
    )
    finding = parse_sch_result(payload).findings[0]
    assert "CHECKFLOATPIN" in finding.rule


def test_sch_prefix_separates_from_pcb():
    """同名规则在 PCB 与原理图两侧是不同的东西，前缀必须区分。"""
    payload = _payload(
        [{"uuid": SHEET_A, "name": "P1", "passed": False}],
        [FLOATING_PIN],
        all_passed=False,
    )
    assert parse_sch_result(payload).findings[0].rule.startswith("SCH_")


# ---------- 重复计数：逐页检查的陷阱 ----------

def test_dedupes_violations_reported_on_every_sheet():
    """实测：1 条悬空引脚在 3 页的返回里都出现一次。不去重会报 3 条。

    这是真踩到的坑——引擎每页返回的是**整张原理图**的违规，不是当页的。
    """
    payload = _payload(
        [
            {"uuid": SHEET_A, "name": "P1", "violations": 1, "passed": False},
            {"uuid": SHEET_B, "name": "P2", "violations": 1, "passed": False},
            {"uuid": "bd47e4ec49a79945", "name": "P3", "violations": 1, "passed": False},
        ],
        [FLOATING_PIN, FLOATING_PIN, FLOATING_PIN],
        all_passed=False,
    )
    report = parse_sch_result(payload)
    assert report.total_count == 1, "同一条违规不能按页数重复计数"
    assert len(report.findings) == 1
    assert any("重复计数" in c for c in report.caveats)


def test_failed_sheets_not_counted_as_broken():
    """三页 passed:false 只在统计「检查失败」时才计数，不能算成 3 页有问题。"""
    payload = _payload(
        [
            {"uuid": SHEET_A, "name": "P1", "violations": 1, "passed": False},
            {"uuid": SHEET_B, "name": "P2", "violations": 1, "passed": False},
        ],
        [FLOATING_PIN, FLOATING_PIN],
        all_passed=False,
    )
    report = parse_sch_result(payload)
    assert report.failed_items == 0, "passed:false 不等于「这一页检查失败」"


def test_sheet_error_counted_as_broken():
    payload = _payload(
        [
            {"uuid": SHEET_A, "name": "P1", "error": "打不开这一页"},
            {"uuid": SHEET_B, "name": "P2", "passed": True},
        ],
        [],
        all_passed=True,
    )
    report = parse_sch_result(payload)
    assert report.failed_items == 1
    assert any("检查失败" in c for c in report.caveats)


def test_partial_coverage_is_flagged():
    """只查了一部分页却报「通过」，是最危险的一种假阳性。"""
    payload = _payload(
        [{"uuid": SHEET_A, "name": "P1", "passed": True}],
        [],
        all_passed=True,
        count=3,
    )
    report = parse_sch_result(payload)
    assert any("只检查了 1 / 3" in c for c in report.caveats)


# ---------- target 折叠 ----------

def test_target_folds_primitive_id_to_designator():
    payload = _payload(
        [{"uuid": SHEET_A, "name": "P1", "passed": False}],
        [FLOATING_PIN],
        all_passed=False,
    )
    finding = parse_sch_result(payload, {"026609ef8516fca0": "CN1"}).findings[0]
    assert finding.target == "CN1"


def test_target_keeps_local_id_when_unknown():
    """查不到位号时保留 `gge7` 这种局部 id——比裸 hex 有辨识度。"""
    payload = _payload(
        [{"uuid": SHEET_A, "name": "P1", "passed": False}],
        [FLOATING_PIN],
        all_passed=False,
    )
    finding = parse_sch_result(payload, {}).findings[0]
    assert "gge7" in finding.target


def test_target_accepts_plain_designator():
    raw = dict(FLOATING_PIN, primitives=[{"designator": "R7"}])
    payload = _payload(
        [{"uuid": SHEET_A, "name": "P1", "passed": False}], [raw], all_passed=False
    )
    assert parse_sch_result(payload).findings[0].target == "R7"


# ---------- 矛盾与缺失 ----------

def test_gate_pass_but_violations_reported():
    """门禁说通过、详细模式却有违规：信详细模式，但必须记下矛盾。"""
    payload = _payload(
        [{"uuid": SHEET_A, "name": "P1", "passed": True}],
        [FLOATING_PIN],
        all_passed=True,
    )
    report = parse_sch_result(payload)
    assert report.state == STATE_FAILED
    assert any("以详细模式为准" in c for c in report.caveats)


def test_warning_only_fails_gate():
    """strict 模式下 warning 也算不通过，所以「零 error 但门禁 false」是预期的。"""
    payload = _payload(
        [{"uuid": SHEET_A, "name": "P1", "passed": False}], [], all_passed=False
    )
    report = parse_sch_result(payload)
    assert any("仅有 warning" in c for c in report.caveats)


def test_missing_sheets_not_reported_as_checked():
    """没有 sheets 就不知道查了哪些页，不能声称「检查过了」。"""
    report = parse_sch_result({"ok": True, "violations": []})
    assert report.state == STATE_NOT_CHECKED
    assert report.complete is False


def test_non_dict_payload_raises():
    with pytest.raises(DrcError):
        parse_sch_result("不是字典")  # type: ignore[arg-type]


# ---------- 自动分流 ----------

def test_load_any_result_routes_schematic(tmp_path: Path):
    payload = _payload(
        [{"uuid": SHEET_A, "name": "P1", "passed": True}], [], all_passed=True
    )
    path = tmp_path / "sch.json"
    path.write_text(json.dumps({"ok": True, "value": payload}), encoding="utf-8")
    report = load_any_result(path)
    assert report.state == STATE_PASSED


def test_load_any_result_routes_pcb(tmp_path: Path):
    """PCB 侧与原理图侧结构完全不同，必须靠字段分流，不能猜。"""
    payload = {"ok": True, "value": {"state": "failed", "totalCount": 1,
                                     "failedItems": 0, "violations": []}}
    path = tmp_path / "pcb.json"
    path.write_text(json.dumps(payload), encoding="utf-8")
    report = load_any_result(path)
    assert report.state == STATE_FAILED


def test_load_any_result_rejects_unknown_shape(tmp_path: Path):
    """认不出来就报错。猜错会把整层判词读成空，而空看起来像「没问题」。"""
    path = tmp_path / "odd.json"
    path.write_text(json.dumps({"ok": True, "value": {"whatever": 1}}), encoding="utf-8")
    with pytest.raises(DrcError):
        load_any_result(path)
