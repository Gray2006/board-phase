import json
import sys
from types import SimpleNamespace
import pytest
from boardphase import engineering as eng
from boardphase import workbench, design
from test_physical import kc_project, kc_ev


def reviewed(tmp_path, monkeypatch):
    src = kc_project(tmp_path)
    data = json.loads(kc_ev(src, tmp_path).read_text())
    monkeypatch.setattr(workbench.kicad, "collect", lambda *a: data)
    return workbench.inspect_board(src, tmp_path / "out", native=True)


def test_read_only_default(tmp_path, monkeypatch):
    snap = reviewed(tmp_path, monkeypatch)
    monkeypatch.setattr(eng, "try_copy", lambda *a: pytest.fail("unexpected write"))
    monkeypatch.setattr(eng, "route_copy", lambda *a: pytest.fail("unexpected routing"))
    eng.desktop_review(snap, tmp_path / "out")
    result = json.loads(
        (snap.report.parent / "engineering.json").read_text(encoding="utf-8")
    )
    assert not result["candidates"] and not result["whole_board_verified"]
    assert result["steps"][-1] == "handoff" and result["steps"][0] == "connectivity"
    assert result["targets"] and "compare_repairs" not in result["steps"]
    assert "compare_repairs" in eng.plan(snap, repair=True)["steps"]
    assert eng.plan(snap, route_net="missing")["blocked"]
    with pytest.raises(ValueError):
        eng.plan(snap, learn=True)
    snap.source.write_text("changed")
    with pytest.raises(ValueError):
        eng.plan(snap)


def test_standalone_planning(monkeypatch):
    monkeypatch.setitem(sys.modules, "agh_cgk.composition", None)
    assert eng.schedule({"b"}, {"a": set(), "b": {"a"}}) == ("boardphase", ("a", "b"))
    with pytest.raises(ValueError):
        eng.schedule({"b"}, {"b": {"a"}})


def test_cgk_plan_cannot_add_side_effect(monkeypatch):
    cgk = pytest.importorskip("agh_cgk.composition")
    monkeypatch.setattr(cgk, "plans", lambda *a: iter([("route_copy", "handoff")]))
    with pytest.raises(ValueError):
        eng.schedule({"handoff"}, {"handoff": set()})


def test_duplicate_graphics_do_not_hide_duplicate_ic():
    board = SimpleNamespace(
        records=[
            dict(kind="component", component_ref="STITCH1", value="StitchingVia-0.3mm")
        ]
        * 2
    )
    assert design.review(board, "")["ignored_graphics_and_stitching"] == {"STITCH1": 2}
    board.records += [dict(kind="component", component_ref="U1", value="MCU")] * 2
    with pytest.raises(ValueError, match="重复"):
        design.review(board, "")


def test_repair_baseline_mismatch_stops_handoff(tmp_path, monkeypatch):
    snap = reviewed(tmp_path, monkeypatch)

    def stop(*args):
        raise ValueError("副本基线无法验证")

    monkeypatch.setattr(eng, "try_copy", stop)
    result = eng.execute(snap, tmp_path / "out", repair=True)
    assert result["blocked"] and result["skipped"] == ["handoff"]
    assert result["stopped_at"] == "compare_repairs" and not result["candidates"]
    assert "handoff" not in result["completed"]
