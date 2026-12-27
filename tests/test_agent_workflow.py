import json
import shutil
from pathlib import Path

import pytest

from boardphase.agent import Agent, AgentError, describe, REQUEST
from boardphase.board_context import inspect, _roles, ContextError
from boardphase.learning import LearningJournal, JournalError
from boardphase.repair import order_plans
from boardphase.cli import main
from test_review import PROJECT, payload_for
from test_kicad import evidence, row, seal, U, V
from test_repair import TEXT, with_width


def req(action, **args):
    return {"schema": REQUEST, "id":"one", "action":action, "args":args}


def put(tmp_path, data, name="x.json"):
    p=tmp_path/name
    p.write_text(json.dumps(data,ensure_ascii=False),encoding="utf-8")
    return p


def test_machine_contract_and_strict_fields(tmp_path):
    a=Agent(tmp_path)
    spec=describe()
    assert "repair_copy" in [r["name"] for r in spec["tools"]]
    assert all(x["inputSchema"]["additionalProperties"] is False for x in spec["tools"])
    assert a.execute(req("describe"))["status"]=="ok"
    with pytest.raises(AgentError):
        a.execute(req("repair_copy",engine="kicad",project="x",out="y",max_attempts=True))
    with pytest.raises(AgentError):
        a.execute(req("repair_copy",engine="kicad",project="x",out="y",exec="arbitrary"))


@pytest.mark.parametrize("bad",["../outside","/etc/passwd","C:\\temp\\secret","..\\outside","."])
def test_agent_paths_stay_within_workspace(tmp_path,bad):
    a=Agent(tmp_path)
    with pytest.raises(AgentError):a.path(bad,allow_missing=True)


def test_agent_rejects_project_symlink(tmp_path):
    p=tmp_path/"project";p.mkdir()
    try:(p/"link").symlink_to(tmp_path/"any")
    except OSError:pytest.skip("symlink unavailable")
    with pytest.raises(AgentError):Agent(tmp_path).project("project")


def test_inspect_pagination_rejects_tamper(tmp_path):
    e=payload_for()
    p=put(tmp_path,e)
    a=Agent(tmp_path)
    result=a.execute(req("inspect",evidence=p.name,section="components",limit=2))["result"]
    assert len(result["items"])==2 and result["next_offset"]==2
    second=inspect(p,"components",2,2)
    assert {r["id"] for r in result["items"]}.isdisjoint(r["id"] for r in second["items"])
    assert result["overview"]["engineering_intent"]=="not_validated"
    e["material"]+="\n- invented"
    p.write_text(json.dumps(e),encoding="utf-8")
    with pytest.raises((ContextError,ValueError)):
        inspect(p)


def test_native_kicad_context(tmp_path):
    ev=evidence([row()])
    p=put(tmp_path,ev)
    r=inspect(p,"connections")
    assert r["overview"]["engine"]=="10.0.8"
    assert r["overview"]["artifact_authenticity"]=="not_attested"
    assert r["overview"]["model_calls"]==0


def test_function_hypotheses_require_explicit_parts_and_connections():
    from collections import defaultdict
    meta={"U1":"HT16K33A-28SOP","U2":"unrelated mentions CH32V203","LED1":"D LED","LED2":"D LED","LED3":"D LED","LED4":"D LED"}
    refs=defaultdict(set,{"U1":{"ROW1","ROW2"}})
    members=defaultdict(set,{"ROW1":{("LED1","1"),("LED2","1"),("U1","1")},
                             "ROW2":{("LED3","1"),("LED4","1"),("U1","2")}})
    roles=_roles(meta,refs,members)
    assert any(r["role"]=="led_driver" for r in roles)
    assert any(r["role"]=="led_display_or_matrix" for r in roles)
    assert not any(r["role"]=="microcontroller" for r in roles)
    assert all(r["status"]=="hypothesis_not_confirmed" for r in roles)


def test_operator_opt_in_required_for_cgk(tmp_path):
    a=Agent(tmp_path)
    with pytest.raises(AgentError,match="尚未启用"):
        a.execute(req("cgk_learn_presence",project="x",netlist="y",ref="R1"))


def test_report_learning_and_dedup(tmp_path,monkeypatch):
    from boardphase import kicad, repair
    p=tmp_path/"p";p.mkdir()
    board=p/"demo.kicad_pcb";board.write_text(TEXT,encoding="utf-8")
    board.with_suffix(".kicad_sch").write_text("{}",encoding="utf-8")
    board.with_suffix(".kicad_pro").write_text("{}",encoding="utf-8")
    def fake_collect(path,engine):
        rows=[row("short",V)] if "(width 0.1500)" in path.read_text() else [with_width()]
        ev=evidence(rows);ev["project_files"]=kicad._manifest(path)
        return seal(ev)
    monkeypatch.setattr(repair,"collect",fake_collect)
    a=Agent(tmp_path,journal="memory.sqlite")
    result=a.execute(req("repair_copy",engine="kicad",project="p/demo.kicad_pcb",out="fixed"))["result"]
    assert result["counts"]["rolled_back"]==1
    assert result["feedback"]["added_verified_trials"]==1
    assert (tmp_path/result["report_markdown"]).is_file()
    repeated=a.execute(req("learn_feedback",repair_dir="fixed"))["result"]
    assert repeated["added_verified_trials"]==0 and repeated["ignored_or_duplicate_trials"]==1
    strategy=a.execute(req("strategy"))["result"]
    assert strategy["priorities"][0]["priority_weight"]==1
    # A detached report with no candidate is not eligible for new learning.
    shutil.rmtree(tmp_path/"fixed/candidate")
    with pytest.raises(JournalError):
        a.execute(req("learn_feedback",repair_dir="fixed"))


def test_history_ordering_cannot_create_or_modify_plan():
    a={"kind":"minimum_width","rule":"track_width","uuid":U}
    b={"kind":"move_silk_text","rule":"silk_edge_clearance","uuid":V}
    assert order_plans([a,b],"10.0.8",{("10.0.8","track_width","minimum_width"):1})==[b,a]
    assert order_plans([a,b],"10.0.9",{("10.0.8","track_width","minimum_width"):1})==[a,b]
    assert a["uuid"]==U


def test_agent_cli_strict_json(tmp_path,capsys,monkeypatch):
    import io
    put(tmp_path,payload_for(),"evidence.json")
    monkeypatch.setattr("sys.stdin",io.StringIO(json.dumps(req("inspect",evidence="evidence.json"))))
    assert main(["agent","--workspace",str(tmp_path)])==0
    assert json.loads(capsys.readouterr().out)["status"]=="ok"
    monkeypatch.setattr("sys.stdin",io.StringIO('{"schema":"boardphase.agent-request/1","id":"a","id":"b","action":"describe","args":{}}'))
    assert main(["agent","--workspace",str(tmp_path)])!=0
    assert json.loads(capsys.readouterr().out)["status"]=="error"


def test_offline_diagnosis_agent(tmp_path):
    shutil.copytree(PROJECT,tmp_path/"project")
    a=Agent(tmp_path)
    result=a.execute(req("diagnose_easyeda",project="project",out="diagnosis"))["result"]
    assert (tmp_path/result["evidence"]).is_file()
    assert result["board"]["coverage"]["drc"]=="missing"
