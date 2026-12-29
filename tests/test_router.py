import itertools
import json
import shutil
import subprocess
from uuid import uuid4

import pytest

from boardphase import router
from boardphase.physical import Physical


def example(tmp_path, count=2, wall=True):
    """A signal blocked by unrelated locked copper on one or both outer layers."""
    board = tmp_path / "original" / "demo.kicad_pcb"
    board.parent.mkdir()
    inner = "".join(f'({i} "In{i}.Cu" signal)' for i in range(1, count - 1))
    data = f"""(kicad_pcb (version 20240108)(generator "boardphase")(general (thickness 1.6))
      (layers (0 "F.Cu" signal){inner}(31 "B.Cu" signal)(44 "Edge.Cuts" user))
      (gr_rect (start 10 10)(end 50 30)(stroke (width 0.05)(type default))(fill none)(layer "Edge.Cuts"))
      (net 1 "CLK")(net 2 "BLOCK")(net 3 "OTHER")"""
    for x in (15, 45):
        data += f'''(footprint "BP:Probe" (layer "F.Cu")(uuid "{uuid4()}")(at {x} 20)
          (property "Reference" "TP{x}" (at 0 -2 0)(layer "F.SilkS")(effects (font (size 0.8 0.8)(thickness 0.13))))
          (property "Value" "CLK" (at 0 2 0)(layer "F.SilkS")(effects (font (size 0.8 0.8)(thickness 0.13))))
          (attr smd)(pad "1" smd rect (uuid "{uuid4()}")(at 0 0)(size 1.4 1.4)
          (layers "F.Cu" "F.Mask" "F.Paste")(net 1 "CLK")))'''
    if wall:
        layers = ["F.Cu"] if count == 2 else ["F.Cu", "B.Cu"]
        for net, layer in enumerate(layers, 2):
            data += f'''(segment (start 30 10.7)(end 30 {23 if count == 2 else 29.3})(width 0.3)
                     (layer "{layer}")(locked yes)(net {net})(uuid "{uuid4()}"))'''
    board.write_text(data + ")")
    return board


def native():
    if not shutil.which("kicad-cli") or not subprocess.check_output(
        ["kicad-cli", "version"], text=True
    ).strip().startswith("10."):
        pytest.skip("Optional KiCad 10 native integration")


@pytest.mark.parametrize("count", [2, 6, 8, 12])
def test_search_avoids_locked_tracks(tmp_path, count):
    geo = router.Geometry(Physical("kicad", example(tmp_path, count)))
    layers = ["F.Cu", "B.Cu"] + (["In2.Cu"] if count > 2 else [])
    pair = sorted(geo.pads.values(), key=lambda p: p[1])
    path = router.pathfind(geo, pair, layers, 0.2, 0.2, 0.2, True)
    assert path and path[0][0] == 15 and path[-1][0] == 45
    for (x, y, z), (a, b, w) in itertools.pairwise(path):
        assert x == a or y == b or abs(x - a) == pytest.approx(abs(y - b))
        if z != w:
            assert (x, y) == (a, b)
    if count == 2:
        assert max(n[1] for n in path) > 23
    else:
        assert any(n[2] == "In2.Cu" for n in path)
        assert not router.pathfind(geo, pair, layers, 0.2, 0.2, 0.2, False)


def test_keepout_no_path_and_budget(tmp_path):
    p = example(tmp_path, wall=False)
    data = (
        p.read_text()[:-1]
        + """(zone (net 0)(layer "F.Cu")
        (keepout (tracks not_allowed)(vias not_allowed))
        (polygon (pts (xy 29 10)(xy 31 10)(xy 31 30)(xy 29 30)))))"""
    )
    p.write_text(data)
    geo = router.Geometry(Physical("kicad", p))
    assert not router.pathfind(
        geo, list(geo.pads.values()), ["F.Cu"], 0.2, 0.2, 0.2, True
    )
    with pytest.raises(ValueError):
        router.route(p, tmp_path / "out", budget=0)
    with pytest.raises(ValueError):
        router.route(p, p.parent / "out")
    assert p.read_text() == data


def test_reject_new_violation_and_restore(tmp_path, monkeypatch):
    p = example(tmp_path, wall=False)
    raw = p.read_bytes()
    geo = router.Geometry(Physical("kicad", p))
    target = {"severity": "error", "items": [{"uuid": u} for u in geo.pads]}
    checks = []

    def drc(board, output, engine):
        changed = board.read_bytes() != raw
        checks.append(changed)
        return {
            "source": board.name,
            "kicad_version": "10.0.9",
            "coordinate_units": "mm",
            "included_severities": ["error"],
            "ignored_checks": [],
            "schematic_parity": [],
            "violations": [{"type": "clearance"}] if changed else [],
            "unconnected_items": [] if changed else [target],
        }

    monkeypatch.setattr(router, "_check", drc)
    result = router.route(p, tmp_path / "out")
    assert checks == [False, True, False, False]
    assert result["rolled_back"] == 1 and not result["candidate"]
    assert not (tmp_path / "out" / "candidate").exists()
    assert p.read_bytes() == raw


@pytest.mark.parametrize("count", [2, 6, 8])
def test_native_reopen(tmp_path, count):
    native()
    board = example(tmp_path, count)
    raw = board.read_bytes()
    layers = ["F.Cu", "B.Cu"] + (["In2.Cu"] if count > 2 else [])
    out = tmp_path / "result"
    result = router.route(board, out, layers=layers, widths={"CLK": 0.25})
    assert result["before"] == 1 and result["remaining"] == 0
    assert result["attempts"][0]["vias"] == (2 if count > 2 else 0)
    assert board.read_bytes() == raw
    assert (out / result["candidate"]).read_bytes().startswith(raw[:-1])
    assert json.loads((out / "final.json").read_text())["unconnected_items"] == []


def test_native_rollback_minimum_width(tmp_path):
    native()
    board = example(tmp_path, wall=False)
    board.with_suffix(".kicad_pro").write_text("{}")
    board.with_suffix(".kicad_dru").write_text(
        '(version 1)\n(rule "controlled" (constraint track_width (min 0.35mm)))\n'
    )
    result = router.route(board, tmp_path / "out", width=0.2)
    assert result["rolled_back"] == 1 and result["candidate"] is None
    assert result["board_sha256"] == result["original_sha256"]


def test_cgk_transfer_with_native_control(tmp_path):
    native()
    pytest.importorskip("agh_cgk.loop")
    from boardphase.workbench import inspect_board, route_copy
    from boardphase.route_learning import _recall

    histories = tmp_path / "reviews"

    def build(name, end):
        folder = tmp_path / name
        folder.mkdir()
        board = example(folder, wall=False)
        board.write_text(board.read_text().replace("(at 45 20)", f"(at {end})"))
        board.with_suffix(".kicad_pro").write_text("{}")
        board.with_suffix(".kicad_dru").write_text(
            '(version 1)\n(rule "controlled" (constraint track_width (min 0.35mm)))\n'
        )
        return board

    def run(board, root):
        snap = inspect_board(board, root)
        result, folder, candidate = route_copy(
            snap, root, None, selected=["CLK"], width=0.2, fallback_width=0.4
        )
        assert candidate and result["remaining"] == 0 and candidate.candidate.exists()
        snap.check()
        return result["decision"], folder

    first, folder = run(build("train", "45 20"), histories)
    other = build("other", "40 24")
    control, _ = run(other, tmp_path / "control")
    learned, _ = run(other, histories)
    assert [r["width"] for r in control["runs"]] == [0.2, 0.4]
    assert control["runs"][0]["rollback"] == 1
    assert learned["origin"] == first["learned"]
    assert [r["width"] for r in learned["runs"]] == [0.4]
    profile = first["profile"]
    assert not _recall(histories, {**profile, "net": "other"})
    assert not _recall(histories, {**profile, "rules": {}})
    (folder / "run-1" / "rollback-1.json").write_text("{}")
    assert not _recall(histories, profile)


def test_native_six_layer_clearance_transfer(tmp_path):
    native()
    pytest.importorskip("agh_cgk.loop")
    from boardphase.workbench import inspect_board, route_copy
    from boardphase.route_learning import _recall

    histories = tmp_path / "reviews"

    def build(name, end):
        folder = tmp_path / name
        folder.mkdir()
        board = example(folder, 6)
        board.write_text(board.read_text().replace("(at 45 20)", f"(at {end})"))
        board.with_suffix(".kicad_pro").write_text("{}")
        board.with_suffix(".kicad_dru").write_text(
            '(version 1)\n(rule "gap" (constraint clearance (min 0.65mm)))\n'
        )
        return board

    def run(board, root):
        snap = inspect_board(board, root)
        result, folder, candidate = route_copy(
            snap,
            root,
            None,
            selected=["CLK"],
            width=0.2,
            gap=0.1,
            layers=["F.Cu", "In2.Cu", "B.Cu"],
            fallback_gap=0.7,
        )
        snap.check()
        assert candidate and result["remaining"] == 0 and candidate.candidate.exists()
        assert all(
            r["width"] == 0.2 and r["vias"] == 2 for r in result["decision"]["runs"]
        )
        return result["decision"], folder

    first, folder = run(build("train", "45 20"), histories)
    other = build("other", "42 22")
    control, _ = run(other, tmp_path / "control")
    learned, _ = run(other, histories)
    assert [r["gap"] for r in control["runs"]] == [0.1, 0.7]
    assert control["runs"][0]["new_violations"] == ["clearance"]
    assert learned["origin"] == first["learned"]
    assert [r["gap"] for r in learned["runs"]] == [0.7]
    assert not _recall(histories, {**first["profile"], "parameter": "width"})
    (folder / "run-2" / "final.json").write_text("{}")
    assert not _recall(histories, first["profile"])


def test_blocked_net_order_replan(tmp_path):
    native()
    board = example(tmp_path, wall=False)
    data = (
        board.read_text()
        .replace("(at 15 20)", "(at 20 20)")
        .replace("(at 45 20)", "(at 40 20)")
    )
    for y in (11.4, 28.6):
        data = (
            data[:-1]
            + f'''(footprint "BP:Probe" (layer "F.Cu")(uuid "{uuid4()}")(at 30 {y})
        (property "Reference" "TP{int(y)}" (at 3 0 0)(layer "F.SilkS")(effects (font (size 0.8 0.8)(thickness 0.13))))
        (attr smd)(pad "1" smd rect (uuid "{uuid4()}")(at 0 0)(size 1.4 1.4)
        (layers "F.Cu" "F.Mask" "F.Paste")(net 2 "BLOCK"))))'''
        )
    board.write_text(data)
    original = board.read_bytes()
    out = tmp_path / "order"
    result = router.route(board, out, layers=["F.Cu"], vias=False, compare_orders=True)
    order = result["ordering"]
    assert order["priority"] == ["CLK"]
    assert order["metrics"]["shortest"]["remaining"] == 1
    assert order["chosen"] == "blocked_first"
    assert result["remaining"] == 0 and result["accepted"] == 2
    assert (out / result["candidate"]).is_file()
    assert board.read_bytes() == original


def test_outline_small_export_rounding():
    def outline(gap):
        edges = [(0, 0, 10, 0), (10, 0, 10, 10), (10, 10, 0, 10), (0, 10, 0, gap)]
        return router._outline(router._atoms("(kicad_pcb " + "".join(
            f'(gr_line (start {x} {y})(end {a} {b})(layer "Edge.Cuts"))'
            for x, y, a, b in edges
        ) + ")"))

    assert outline(0.000033).area == pytest.approx(100)
    with pytest.raises(ValueError, match="未闭合"):
        outline(0.00006)
