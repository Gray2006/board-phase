import copy
import json
from pathlib import Path

import pytest

from boardphase import kicad
from boardphase.cli import main
from boardphase.recheck import compare_imported

U = "2ff86aa9-27c7-4889-95ea-a9e4ce14563d"
V = "380d1007-52d7-4cb6-95ab-75e14f8f9e8b"


def row(rule="clearance", uuid=U, excluded=False):
    return dict(type=rule, severity="error", excluded=excluded, description="rule text",
                items=[dict(description="Track on F.Cu", uuid=uuid, pos=dict(x=1.2, y=-3.4))])


def seal(ev):
    ev.pop("sha256", None)
    ev["result"] = kicad._derive(ev)
    ev["sha256"] = kicad._digest(ev)
    return ev


def evidence(rows=()):
    def raw(kind, source):
        return {"$schema": f"https://schemas.kicad.org/{kind}.v1.json", "coordinate_units": "mm",
                "kicad_version": "10.0.8", "source": source, "ignored_checks": [],
                "included_severities": ["error", "warning", "exclusion"]}
    drc = dict(raw("drc", "demo.kicad_pcb"), violations=list(rows),
               unconnected_items=[], schematic_parity=[])
    erc = dict(raw("erc", "demo.kicad_sch"),
               sheets=[dict(path="/", uuid_path="/root", violations=[])])
    return seal(dict(schema=kicad.SCHEMA, board="demo.kicad_pcb", engine_version="10.0.8",
                     project_files={"demo.kicad_pro": "a"}, global_library_tables={},
                     routing_assignments={U: {"type": "segment", "net": "N"}},
                     raw={"drc": drc, "erc": erc,
                          "netlist_xml": '<export><nets><net name="N"><node ref="R1" pin="1"/></net></nets></export>'},
                     exit_codes={"drc": 5 if rows else 0, "erc": 0}))


def test_exact_diff_multiset_and_order():
    before, after = evidence([row(), row(), row(uuid=V)]), evidence([row(uuid=V), row()])
    diff = kicad.recheck(before, after)
    assert len(diff["cleared_observations"]) == 1
    assert not diff["new_observations"] and len(diff["persisted_observations"]) == 2
    assert diff["cleared_observations"][0]["objects"][0]["uuid"] == U
    assert diff["netlist_unchanged"]


def test_exclusion_status_not_equivalent():
    diff = kicad.recheck(evidence([row()]), evidence([row(excluded=True)]))
    assert len(diff["cleared_observations"]) == len(diff["new_observations"]) == 1
    assert diff["new_observations"][0]["excluded"] is True


def test_missing_uuid_untracked_not_cleared():
    diff = kicad.recheck(evidence([row(uuid="")]), evidence([]))
    assert not diff["cleared_observations"] and len(diff["untracked"]["before"]) == 1


def test_route_record_change_is_separate_from_engine_defect():
    before, after = evidence(), evidence()
    after["routing_assignments"][U]["net"] = "other"
    seal(after)
    result = kicad.recheck(before, after)
    assert not result["new_observations"]
    assert result["route_record_changes"]["changed_assignments"][0]["uuid"] == U
    assert result["route_record_changes"]["changed_assignments"][0]["after"]["net"] == "other"


@pytest.mark.parametrize("key,value", [
    ("board", "other.kicad_pcb"), ("engine_version", "10.1.0"),
    ("project_files", {"demo.kicad_pro": "b"}), ("global_library_tables", {"fp-lib-table": "b"}),
])
def test_refuse_incomparable_context(key, value):
    a, b = evidence(), evidence()
    b[key] = value
    if key == "board":
        b["raw"]["drc"]["source"] = value
        b["raw"]["erc"]["source"] = "other.kicad_sch"
    if key == "engine_version":
        for kind in ("drc", "erc"):
            b["raw"][kind]["kicad_version"] = value
    seal(b)
    with pytest.raises(kicad.KiCadError):
        kicad.recheck(a, b)


def test_missing_coverage_policy_refused():
    a = evidence()
    a["raw"]["drc"].pop("schematic_parity")
    with pytest.raises(kicad.KiCadError):
        seal(a)


def test_ignored_rules_change_refused():
    a, b = evidence(), evidence()
    b["raw"]["drc"]["ignored_checks"] = [{"key": "clearance"}]
    with pytest.raises(kicad.KiCadError):
        kicad.recheck(a, seal(b))


def test_invalid_coordinate_refused():
    a = evidence([row()])
    a["raw"]["drc"]["violations"][0]["items"][0]["pos"]["x"] = True
    with pytest.raises(kicad.KiCadError):
        seal(a)


def test_tamper_refused():
    a = evidence([row()])
    a["result"]["issues"].clear()
    with pytest.raises(kicad.KiCadError):
        kicad.verify(a)


def test_routing_parser(tmp_path):
    board = tmp_path / "board.kicad_pcb"
    board.write_text(f'(kicad_pcb (footprint "A (demo)" (pad "1" (net "Not track"))) '
                     f'(segment (uuid "{U}") (net "A (B)")) '
                     f'(via (uuid "{V}") (net "C")))', encoding="utf-8")
    assert kicad._routing_assignments(board) == {U: {"type": "segment", "net": "A (B)"},
                                               V: {"type": "via", "net": "C"}}
    board.write_text('(kicad_pcb (segment (net "A")))', encoding="utf-8")
    with pytest.raises(kicad.KiCadError):
        kicad._routing_assignments(board)


def test_no_overwrite_and_cli(tmp_path):
    a, b, out = [tmp_path / n for n in ("a.json", "b.json", "out.json")]
    kicad.write_json_new(a, evidence([row()]))
    kicad.write_json_new(b, evidence())
    args = ["kicad-recheck", "--before", str(a), "--after", str(b), "--out", str(out)]
    assert main(args) == 0
    assert main(["verify", str(a)]) == 0
    assert main(["review", str(a)]) == 0
    assert len(json.loads(out.read_text(encoding="utf-8"))["cleared_observations"]) == 1
    assert main(args) != 0


def test_missing_engine_output_never_success(tmp_path):
    board = tmp_path / "demo.kicad_pcb"
    board.touch()
    board.with_suffix(".kicad_sch").touch()
    board.with_suffix(".kicad_pro").touch()
    assert main(["kicad-check", "--board", str(board), "--engine", "not-a-real-kicad-executable",
                 "--out", str(tmp_path / "check.json")]) != 0
    assert not (tmp_path / "check.json").exists()


def test_easyeda_historical_recheck():
    from test_review import ROOT, payload_for
    from boardphase.drc import load_any_result
    reports = sorted((ROOT / "corpus/official-format-example").glob("drc-*.json"))
    ev = payload_for(*(load_any_result(r) for r in reports))
    result = compare_imported(ev, copy.deepcopy(ev))
    assert result["identical_report_hashes"]
    assert not result["newly_reported"] and not result["no_longer_reported"]
    assert result["status"] == "imported_observations_only"
    assert len(result["still_reported"]) + len(result["untracked"]["after"]) == 15
    with pytest.raises(ValueError):
        compare_imported(ev, payload_for(load_any_result(reports[0])))


def test_easyeda_imported_disappearance_not_certified():
    from test_review import payload_for
    from boardphase.drc import parse_result, parse_sch_result

    viol = dict(ruleName="Clearance", obj1="abcd", obj2="efgh", position={"x": 1, "y": 2})
    before = parse_result(dict(state="failed", totalCount=1, failedItems=0, violations=[viol]))
    after = parse_result(dict(state="passed", totalCount=0, failedItems=0, violations=[]))
    sch = parse_sch_result(dict(sheets=[{"uuid": "page", "name": "Power", "violations": 0}],
                                sheetCount=1, allPassed=True, violations=[]))
    result = compare_imported(payload_for(before, sch), payload_for(after, sch))
    assert len(result["no_longer_reported"]) == 1 and not result["newly_reported"]
    assert result["status"] == "imported_observations_only"


def test_collect_is_read_only_and_accepts_violations(monkeypatch, tmp_path):
    board = tmp_path / "demo.kicad_pcb"
    board.write_text(f'(kicad_pcb (segment (uuid "{U}") (net "N")))', encoding="utf-8")
    board.with_suffix(".kicad_sch").write_text("(kicad_sch)", encoding="utf-8")
    board.with_suffix(".kicad_pro").write_text("{}", encoding="utf-8")
    raw = evidence([row()])["raw"]
    original = board.read_bytes()

    def fake(engine, switches, cwd, timeout, accepted=(0,)):
        import subprocess
        assert cwd != board.parent
        assert (cwd / board.name).read_bytes() == original
        (cwd / "demo.kicad_prl").write_text("runtime")
        if switches == ["version"]:
            return subprocess.CompletedProcess([], 0, stdout="10.0.8\n")
        assert "--save-board" not in switches and "--refill-zones" not in switches
        dest = Path(switches[switches.index("-o") + 1])
        if switches[:2] == ["pcb", "drc"]:
            assert "--schematic-parity" in switches and 5 in accepted
            dest.write_text(json.dumps(raw["drc"]), encoding="utf-8")
            return subprocess.CompletedProcess([], 5)
        if switches[:2] == ["sch", "erc"]:
            dest.write_text(json.dumps(raw["erc"]), encoding="utf-8")
        else:
            dest.write_text(raw["netlist_xml"], encoding="utf-8")
        return subprocess.CompletedProcess([], 0)

    monkeypatch.setattr(kicad, "_run", fake)
    payload = kicad.collect(board, timeout=10)
    assert not board.with_suffix(".kicad_prl").exists()
    assert kicad.verify(payload) == payload
    assert payload["exit_codes"]["drc"] == 5
    assert board.read_bytes() == original
    assert payload["routing_assignments"][U]["net"] == "N"
