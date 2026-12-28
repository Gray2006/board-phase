import hashlib
from pathlib import Path
from types import SimpleNamespace
from io import BytesIO

import pytest

from boardphase import design, repair, workbench
from boardphase.project_memory import notes
from boardphase.circuit import circuit


def test_project_notes_isolation_and_forget(tmp_path):
    root = tmp_path / "data"
    a, b = [tmp_path / name / "board.eprj3" for name in ("one", "two")]
    assert notes(root, a, "预算 50 元") == notes(root, a) == "预算 50 元"
    assert not notes(root, b)
    assert workbench.offline(dict(question="预算", project_notes=notes(root, a))) == "预算 50 元"
    with pytest.raises(ValueError):
        notes(root, a, "x"*4001)
    assert not notes(root, a, "") and not notes(root, a)
    with pytest.raises(ValueError):
        notes(a.parent, a, "禁止写入")


def test_cache_rechecks_content(tmp_path, monkeypatch):
    blob = b"%PDF-check"
    digest = hashlib.sha256(blob).hexdigest()
    monkeypatch.setitem(design.CATALOG, "TEST", ("https://example.invalid/demo.pdf", digest))
    monkeypatch.setattr(design.urllib.request, "build_opener",
                        lambda *_: SimpleNamespace(open=lambda *a, **kw: BytesIO(blob)))
    monkeypatch.setattr(design.subprocess, "run", lambda *a, **kw: SimpleNamespace(stdout=b"TEST"))
    assert design.document("TEST", None, True, tmp_path)["pinned"]
    assert design.document("TEST", None, False, tmp_path)["sha256"] == digest
    (tmp_path / (digest + ".pdf")).write_bytes(blob+b"!")
    with pytest.raises(ValueError, match="版本"):
        design.document("TEST", None, False, tmp_path)


def test_vendor_and_model_boundary(monkeypatch, tmp_path):
    assert design.manufacturer("ADS1115") == "https://www.ti.com/lit/ds/symlink/ads1115.pdf"
    assert not design.manufacturer("ADS1115/../xyz")
    (tmp_path / "ADS1115.pdf").write_bytes(b"%PDF-test")
    monkeypatch.setattr(design.subprocess, "run", lambda *a, **kw: SimpleNamespace(stdout=b"ADS11150"))
    with pytest.raises(ValueError, match="型号"):
        design.document("ADS1115", tmp_path, False)


def test_power_and_control():
    graph = circuit({"U1":"CH32V203", "U2":"ME6211"},
                    {"U1":{"1":{"NRST"}, "2":{"3V3"}}, "U2":{"1":{"3V3"}}}, "")
    assert graph["links"] == ["复位候选 · NRST · U1.1", "U2 ↔ 3V3 ↔ U1"]


def test_minimal_order():
    width = dict(kind="minimum_width", min_width_mm="0.20", reported_actual_mm="0.15")
    silk = dict(kind="move_silk_text", dx_mm=0, dy_mm=-1)
    assert min([silk, width], key=repair.change_size) == width


def test_ambiguous_net_pair():
    assert not circuit({}, {"U1": {"1":{"SCL"}, "2":{"scl"}, "3":{"SDA"}}}, "")["buses"]


@pytest.mark.parametrize("count", [4, 6, 8, 10, 12, 16])
def test_stack_isolates_reference_nets_and_via_spans(count):
    from boardphase.copper import analyze
    order = [f"L{i+1}" for i in range(count)]
    board = SimpleNamespace(engine="kicad", order=order, filled=[
        (order[-2], "AGND", [(0,0),(2,0),(2,4),(0,4)]),
        (order[-2], "DGND", [(2,0),(4,0),(4,4),(2,4)]),
        (order[-3], "GND", [(0,0),(4,0),(4,4),(0,4)])], records=[
        dict(kind="via", net="GND", span_layers=order[1:-1], center_mm=[1,1]),
        dict(kind="trace", subtype="line", net="CLK", id="t", copper_layers=[order[-1]],
             start_mm=[1,1], end_mm=[3,1])])
    rows = analyze(board)["stack"]
    assert [r["layer"] for r in rows] == order
    assert [r["spans"] for r in rows] == [0] + [1]*(count-2) + [0]
    assert rows[-1]["projection_review"] == 1
    board.filled[1] = (order[-2], "AGND", board.filled[1][2])
    assert analyze(board)["stack"][-1]["covered"] == 1


def test_placeholder_is_not_a_shared_component():
    board = SimpleNamespace(records=[
        {"kind":"component", "component_ref":"REF**", "value":"STM32F103"},
        {"kind":"component", "component_ref":"REF**", "value":"BME680"},
        {"kind":"pad", "component_ref":"REF**", "pin":"1", "net":"VCC"}])
    result = design.review(board, "")["circuit"]
    assert not result["modules"] and not result["power"]


def test_ground_via_must_cover_signal_span():
    from boardphase.copper import analyze
    order = ["F.Cu", "In1.Cu", "In2.Cu", "In3.Cu", "In4.Cu", "B.Cu"]
    board = SimpleNamespace(engine="kicad", order=order, records=[
        dict(kind="via", net="GND", span_layers=order[:2], center_mm=[1,1]),
        dict(kind="via", net="GND", span_layers=order, center_mm=[1,5]),
        dict(kind="via", net="CLK", id="signal", span_layers=order[1:4], center_mm=[1,1])])
    assert "4.00 mm" in analyze(board)["gaps"][0][2]


@pytest.mark.parametrize("reason,content", [
    ("length", '{"category":"I2C"}'),
    ("stop", '{"category":"FAKE"}'),
    ("stop", '{"category":"I2C","names":["NOT_REAL"]}'),
])
def test_reject_unverified_model_routing(reason, content):
    model = SimpleNamespace(create_chat_completion=lambda **kw: {
        "choices":[{"finish_reason":reason, "message":{"content":content}}]})
    with pytest.raises(ValueError):
        workbench.network_answer(model, "列出 I2C 网名", {"I2C":["SDA","SCL"]})


def test_network_names_from_board_only(tmp_path, monkeypatch):
    from boardphase import models
    snap = workbench.inspect_board(Path("boardphase/demo.kicad_pcb"), tmp_path)
    model = SimpleNamespace(create_chat_completion=lambda **kw: {
        "choices":[{"finish_reason":"stop", "message":{"content":'{"category":"I2C"}'}}]})
    monkeypatch.setattr(models, "load_local", lambda path: (model, path))
    data = workbench.evidence_for(snap, "列出 I2C 网络名")
    assert workbench.ask(data, "gguf", "demo") == "I2C 候选网络 · SCL、SDA"
