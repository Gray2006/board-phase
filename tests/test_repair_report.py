import json
from pathlib import Path

import pytest

from boardphase import kicad, repair
from boardphase.repair_report import RepairReportError, build_report, render_markdown, write_report
from test_kicad import evidence, row, seal, U, V
from test_repair import TEXT, with_width


@pytest.fixture
def transaction(tmp_path, monkeypatch):
    def create(rollback=False):
        project = tmp_path / "project"
        project.mkdir()
        board = project / "demo.kicad_pcb"
        board.write_text(TEXT, encoding="utf-8")
        board.with_suffix(".kicad_pro").write_text("{}", encoding="utf-8")
        board.with_suffix(".kicad_sch").write_text("{}", encoding="utf-8")

        def fake_collect(path, engine):
            rows = [row("clearance", V)]
            if "(width 0.1500)" in path.read_text():
                if rollback:
                    rows.append(row("short", U))
            else:
                rows.append(with_width())
            ev = evidence(rows)
            ev["project_files"] = kicad._manifest(path)
            return seal(ev)

        monkeypatch.setattr(repair, "collect", fake_collect)
        out = tmp_path / "out"
        repair.repair(board, out)
        return out

    return create


def test_accept_report(transaction):
    out = transaction()
    report = write_report(out)
    assert report["counts"] == {"before": 2, "after": 1, "attempted": 1,
                                "accepted": 1, "rolled_back": 0}
    assert report["candidate_verification"] == "candidate_files_verified"
    assert report["whole_board_verified"] is False
    attempt = report["attempts"][0]
    assert attempt["status"] == "accepted_candidate"
    assert attempt["parameters"]["trial_mm"] == "0.1500"
    assert attempt["target_observations"][0]["objects"][0]["position"]["unit"] == "mm"
    assert report["remaining_observations"][0]["rule"] == "clearance"
    markdown = (out / "repair-report.md").read_text()
    assert "优化方案" in markdown and "不代表全板正确" in markdown
    assert json.loads((out / "repair-report.json").read_text()) == report
    with pytest.raises(RepairReportError, match="拒绝覆盖"):
        write_report(out)


def test_report_rollback(transaction):
    out = transaction(rollback=True)
    report = build_report(out)
    a = report["attempts"][0]
    assert a["verification"] == "rollback_consistent"
    assert a["parameters"]["retained"] == "before"
    assert a["trial_new_observations"][0]["rule"] == "short"
    assert a["evidence"]["rollback_file"] == "attempt-00-rollback.json"
    assert report["counts"]["after"] == report["counts"]["before"]


@pytest.mark.parametrize("file", ["final.json", "attempt-00-diff.json"])
def test_missing_evidence_refused(transaction, file):
    out = transaction()
    (out / file).unlink()
    with pytest.raises(RepairReportError):
        build_report(out)


def test_tampering_and_path_traversal(transaction):
    out = transaction()
    path = out / "repair.json"
    data = json.loads(path.read_text())
    data["accepted_count"] = 0
    path.write_text(json.dumps(data))
    with pytest.raises(RepairReportError):
        build_report(out)
    data["accepted_count"] = 1
    data["candidate"] = "candidate/../repair.json"
    path.write_text(json.dumps(data))
    with pytest.raises(RepairReportError):
        build_report(out)


def test_candidate_tampering_and_evidence_only(transaction):
    import shutil
    out = transaction()
    board = out / "candidate" / "demo.kicad_pcb"
    board.write_text("changed")
    with pytest.raises(RepairReportError):
        build_report(out)
    shutil.rmtree(out / "candidate")
    assert build_report(out)["candidate_verification"] == "candidate_files_missing"


def test_escaped_markdown_and_no_raw_netlist(transaction):
    out = transaction()
    report = build_report(out)
    report["remaining_observations"][0]["message"] = "<script>x()</script> [malicious]"
    result = render_markdown(report)
    assert "<script>" not in result
    assert "&lt;script&gt;" in result
    assert "<export>" not in result and "routing_assignments" not in json.dumps(report)


def test_symlink_refused(transaction, tmp_path):
    out = transaction()
    path = out / "final.json"
    moved = tmp_path / "final-copy.json"
    path.rename(moved)
    try:
        path.symlink_to(moved)
    except OSError:
        pytest.skip("symlink not supported")
    with pytest.raises(RepairReportError):
        build_report(out)


def test_native_aggregate_evidence_status_and_manifest(tmp_path, monkeypatch):
    from boardphase import eda_repair
    from boardphase.drc import DrcReport

    r = {"ruleName": "copperThickness1oz", "errorType": "Track Error",
         "obj1": "LINE-1", "position": {"x": 1, "y": 2}, "layerIds": [1]}
    attempt = {"rule": r["ruleName"], "uuid": "LINE-1", "beforeMil": .1,
               "afterMil": 5, "minMm": .127, "status": "accepted_candidate"}
    sch = DrcReport()
    for side in ["before", "after"]:
        directory = tmp_path / side
        directory.mkdir()
        for filename in ["pcb-drc.json", "sch-drc.json", "stackup.json", "netlist.json"]:
            (directory / filename).write_text("{\"value\":{\"violations\":[]}}")
    monkeypatch.setattr(eda_repair, "_load", lambda d: dict(
        pcb=[r] if d.name == "before" else [], sch=sch, net="same", stack="same"))
    candidate = tmp_path / "candidate"
    candidate.mkdir()
    (candidate / "demo.eprj3").write_text("candidate")
    summary = {"schema": eda_repair.SCHEMA, "candidate": "candidate/demo.eprj3",
               "attempts": [attempt], "source_unchanged": True, "reopened_verified": True,
               "accepted_count": 1, "rolled_back_count": 0,
               "pcb_observations_before": 1, "pcb_observations_after": 0,
               "candidate_files_sha256": eda_repair._files(candidate)}
    (tmp_path / "repair.json").write_text(json.dumps(summary))
    native = {"ok": True, "value": {"ok": True, "attempts": [attempt], "beforeCount": 1,
              "afterCount": 0, "ruleConfigUnchanged": True, "allAcceptedLineChangesBounded": True}}
    (tmp_path / "native-attempts.json").write_text(json.dumps(native))
    report = build_report(tmp_path)
    assert report["attempts"][0]["verification"] == "aggregate_recheck_only"
    assert report["candidate_verification"] == "candidate_files_verified"
    assert report["original_observations"][0]["objects"][0]["position"]["unit"] == "mil"
    (candidate / "extra.epcb2").write_text("tampered")
    with pytest.raises(RepairReportError):
        build_report(tmp_path)
