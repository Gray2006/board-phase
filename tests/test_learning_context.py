from pathlib import Path
import json
import sqlite3

import pytest

from boardphase.agent import Agent
from boardphase.learning import LearningJournal
from boardphase.repair import order_plans, priority_context
from boardphase.repair_report import build_report, RepairReportError
from test_agent_workflow import req
from test_board_topology import make_project, fake_collect


def width(target):
    return {"kind":"minimum_width","rule":"track_width","uuid":"trace","min_width_mm":target}


def silk():
    return {"kind":"move_silk_text","rule":"silk_edge_clearance","uuid":"text","dx_mm":1,"dy_mm":0}


def test_exact_context_weights_do_not_broadly_penalize_safe_width():
    a,b,c=width("0.1500"),width("1.0000"),silk()
    version="10.0.8"
    assert priority_context(a)=="width_target_mm=0.15"
    assert priority_context(width("0.15"))==priority_context(a)
    assert priority_context(b)=="width_target_mm=1"
    weights={(version,"track_width","minimum_width",priority_context(a)):-1,
             (version,"track_width","minimum_width",priority_context(b)):1}
    assert order_plans([c,b,a],version,weights)==[a,c,b]
    assert order_plans([b,c,a],"10.1.0",weights)==[b,c,a]
    d=width("0.2")
    assert order_plans([c,d],version,weights)==[c,d]
    assert a["min_width_mm"]=="0.1500" and b["min_width_mm"]=="1.0000"


def test_context_migration_revalidates_old_evidence(tmp_path,monkeypatch):
    from boardphase import kicad,repair
    make_project(tmp_path)
    monkeypatch.setattr(kicad,"collect",fake_collect)
    monkeypatch.setattr(repair,"collect",fake_collect)
    a=Agent(tmp_path,journal="journal.sqlite")
    r=a.execute(req("repair_copy",engine="kicad",project="project/demo.kicad_pcb",out="fixed",max_attempts=1))
    assert r["result"]["feedback"]["added_verified_contexts"]==1
    j=LearningJournal(tmp_path/"journal.sqlite")
    current=j.strategy()
    assert current["contextual_priorities"][0]["priority_weight"]==1
    with sqlite3.connect(j.path) as db:
        db.execute("DROP TABLE bp_trial_context")
    j=LearningJournal(j.path)
    assert j.strategy()["legacy_trials_without_context"]==1
    assert j.strategy()["contextual_priorities"]==[]
    restored=j.ingest(tmp_path/"fixed")
    assert restored["added_verified_trials"]==0
    assert restored["added_verified_contexts"]==1
    assert j.strategy()["legacy_trials_without_context"]==0
    assert j.ingest(tmp_path/"fixed")["added_verified_contexts"]==0


def test_order_trace_is_checked_not_acceptance_evidence(tmp_path,monkeypatch):
    from boardphase import kicad,repair
    make_project(tmp_path)
    monkeypatch.setattr(kicad,"collect",fake_collect)
    monkeypatch.setattr(repair,"collect",fake_collect)
    a=Agent(tmp_path,journal="journal.sqlite")
    a.execute(req("repair_copy",engine="kicad",project="project/demo.kicad_pcb",out="fixed",max_attempts=1))
    r=build_report(tmp_path/"fixed")
    assert r["attempts"][0]["ordering"]=={
        "context":"width_target_mm=0.15","history_weight":0,"baseline_index":0,"eligible_count":1,
        "scope":"recorded_order_only_not_acceptance_evidence"}
    p=tmp_path/"fixed/repair.json"
    data=json.loads(p.read_text());data["attempts"][0]["ordering"]["baseline_index"]=4
    p.write_text(json.dumps(data))
    with pytest.raises(RepairReportError,match="原始顺序位置"):
        build_report(tmp_path/"fixed")
