import copy
import json
import sqlite3
from pathlib import Path

import pytest

from boardphase.agent import Agent, AgentError, describe
from boardphase.board_context import ContextError
from boardphase.board_topology import BoardTopology, compare
from boardphase.learning import LearningJournal, JournalError
from test_agent_workflow import req, put
from test_kicad import evidence, seal, row, V
from test_repair import TEXT, with_width
from test_review import PROJECT, payload_for


def fixture(tmp, name="board.json", *, swap=False, separate=False):
    ev=evidence()
    # Exact common endpoints distinguish an interface from unrelated name matches.
    da="R1" if separate else "J1"
    da_pin="1" if swap else "2"
    clock_pin="2" if swap else "1"
    ev["raw"]["netlist_xml"]=f"""<export><components>
       <comp ref="U1"><value>DS3231</value></comp>
       <comp ref="J1"><value>connector</value></comp>
       </components><nets>
       <net name="/SCL"><node ref="U1" pin="16" pinfunction="SCL_16" pintype="input"/><node ref="J1" pin="{clock_pin}"/></net>
       <net name="/SDA"><node ref="U1" pin="15" pinfunction="SDA_15" pintype="bidirectional"/><node ref="{da}" pin="{da_pin}"/></net>
       <net name="GND"><node ref="U1" pin="1" pinfunction="GND_1" pintype="power_in"/><node ref="J1" pin="3"/></net>
       </nets></export>"""
    return put(tmp,seal(ev),name)


def test_exact_component_and_net_queries(tmp_path):
    t=BoardTopology(fixture(tmp_path))
    first=t.query("component","U1",limit=2)
    second=t.query("component","U1",offset=2,limit=2)
    assert first["total"]==3 and first["next_offset"]==2
    assert len(second["items"])==1 and second["next_offset"] is None
    assert all(x["ref"]=="U1" for x in first["items"]+second["items"])
    assert t.query("net","/SDA")["total"]==2
    with pytest.raises(ContextError):
        t.query("component","U")
    with pytest.raises(ContextError):
        t.query("net","SDA")
    with pytest.raises(ContextError):
        t.query("interfaces",target="ignored")


def test_interface_hints_and_pin_types(tmp_path):
    t=BoardTopology(fixture(tmp_path))
    assert {r["basis"] for r in t.interfaces()}=={"matching_net_names_and_shared_components","recorded_pin_function_labels"}
    assert all(r["protocol_hint"]=="i2c" and r["status"]=="hypothesis_not_confirmed" for r in t.interfaces())
    assert t.power_labels()[0]["recorded_power_in"]==1
    assert t.power_labels()[0]["recorded_power_out"]==0
    assert t.power_labels()[0]["status"]=="recorded_symbol_attributes"


def test_labels_alone_do_not_prove_common_interface(tmp_path):
    t=BoardTopology(fixture(tmp_path,separate=True))
    assert not any(r["basis"]=="matching_net_names_and_shared_components" for r in t.interfaces())
    # U1 pin function is a separate, explicitly labeled hypothesis.
    assert len(t.interfaces())==1


def test_same_counts_swapped_exact_pins_detected(tmp_path):
    a,b=BoardTopology(fixture(tmp_path,"a.json")),BoardTopology(fixture(tmp_path,"b.json",swap=True))
    assert a.snapshot()["structural_counts"]==b.snapshot()["structural_counts"]
    result=compare(a,b,limit=2)
    assert result["counts"]=={"added":2,"removed":2,"unchanged":4}
    assert not result["topology_records_equal"] and result["next_offset"]==2
    assert {x["change"] for x in result["items"]}=={"removed_record"}
    assert compare(a,b,offset=2,limit=2)["items"][0]["change"]=="added_record"


def test_same_graph_different_findings_dedup_snapshot(tmp_path):
    a=fixture(tmp_path)
    data=json.loads(a.read_text())
    data["raw"]["drc"]["violations"]=[row()]
    data["exit_codes"]["drc"]=5
    b=put(tmp_path,seal(data),"later.json")
    sa=BoardTopology(a).snapshot();sb=BoardTopology(b).snapshot()
    assert sa["artifact_sha256"]!=sb["artifact_sha256"]
    assert sa["snapshot_id"]==sb["snapshot_id"]
    assert sa["counts"]["findings"]!=sb["counts"]["findings"]


def test_metadata_changes_without_topology_changes(tmp_path):
    a=fixture(tmp_path)
    data=json.loads(a.read_text())
    data["raw"]["netlist_xml"]=data["raw"]["netlist_xml"].replace("DS3231","Other").replace('pintype="input"','pintype="passive"')
    b=put(tmp_path,seal(data),"b.json")
    before,after=BoardTopology(a),BoardTopology(b)
    result=compare(before,after,"metadata")
    assert result["topology_records_equal"] and not result["bounded_metadata_equal"]
    assert result["total"]==2
    assert compare(before,after,"pin_attributes")["total"]==2


def test_reject_cross_schema_comparison_and_tamper(tmp_path):
    a=fixture(tmp_path)
    b=put(tmp_path,payload_for(),"eda.json")
    with pytest.raises(ContextError):compare(BoardTopology(a),BoardTopology(b))
    data=json.loads(a.read_text());data["raw"]["netlist_xml"]=data["raw"]["netlist_xml"].replace("SCL","fake")
    a.write_text(json.dumps(data))
    with pytest.raises(ValueError):BoardTopology(a)


def test_journal_migration_persistent_dedup_and_drift(tmp_path):
    a=fixture(tmp_path)
    b=fixture(tmp_path,"b.json",swap=True)
    path=tmp_path/"journal.sqlite"
    j=LearningJournal(path)
    # Recreate the schema of an old 1.1 journal without the new additive tables.
    with sqlite3.connect(path) as db:
        db.execute("DROP TABLE bp_board_snapshots")
        db.execute("DROP TABLE bp_board_observations")
    j=LearningJournal(path)
    first=j.remember_board(a,"rtc")
    assert first["new_snapshot"] and first["new_evidence_artifact"]
    repeat=LearningJournal(path).remember_board(a,"rtc")
    assert not repeat["new_snapshot"] and not repeat["new_evidence_artifact"]
    next_=j.remember_board(b,"rtc")
    assert next_["new_snapshot"] and next_["last_new_snapshot_id"]==first["snapshot"]["snapshot_id"]
    history=LearningJournal(path).board_history("rtc",limit=1)
    assert history["total"]==2 and history["next_offset"]==1
    assert history["items"][0]["snapshot_id"]==next_["snapshot"]["snapshot_id"]
    assert "netlist" not in history["items"][0] and "components" not in history["items"][0]
    assert j.board_history("other")["total"]==0
    assert j.strategy()["priorities"]==[]
    with pytest.raises(JournalError):j.remember_board(a,"")


def test_agent_topology_and_read_only_governed_contract(tmp_path):
    p=fixture(tmp_path)
    a=Agent(tmp_path,journal="journal.sqlite")
    assert a.execute(req("topology",evidence=p.name,section="net",target="/SDA"))["result"]["total"]==2
    assert a.execute(req("remember_board",evidence=p.name,board_key="case"))["result"]["new_snapshot"]
    assert a.execute(req("board_history",board_key="case"))["result"]["total"]==1
    assert a.execute(req("compare_boards",before=p.name,after=p.name))["result"]["topology_records_equal"]
    assert {"review_cycle","topology","remember_board","board_history","compare_boards"} <= {r["name"] for r in describe()["tools"]}
    with pytest.raises(AgentError):a.execute(req("topology",evidence=p.name,write=True))


def make_project(tmp):
    p=tmp/"project";p.mkdir()
    board=p/"demo.kicad_pcb";board.write_text(TEXT,encoding="utf-8")
    board.with_suffix(".kicad_sch").write_text("{}",encoding="utf-8")
    board.with_suffix(".kicad_pro").write_text("{}",encoding="utf-8")
    return board


def fake_collect(path, engine):
    from boardphase import kicad
    ev=evidence([row("short",V)] if "(width 0.1500)" in path.read_text() else [with_width()])
    ev["project_files"]=kicad._manifest(path)
    return seal(ev)


def test_review_cycle_checked_by_default(tmp_path, monkeypatch):
    from boardphase import kicad
    board=make_project(tmp_path)
    monkeypatch.setattr(kicad,"collect",fake_collect)
    a=Agent(tmp_path,journal="journal.sqlite")
    r=a.execute(req("review_cycle",engine="kicad",project="project/demo.kicad_pcb",
                    out="cycle",board_key="rtc"))["result"]
    assert r["status"]=="checked" and r["repair"] is None
    assert r["snapshot"]["new_snapshot"] and r["whole_board_verified"] is False
    assert board.read_text()==TEXT and not (tmp_path/"cycle/repair").exists()
    assert (tmp_path/r["workflow_report"]).is_file()


def test_review_cycle_explicit_repair_rollback(tmp_path, monkeypatch):
    from boardphase import kicad,repair
    board=make_project(tmp_path)
    monkeypatch.setattr(kicad,"collect",fake_collect)
    monkeypatch.setattr(repair,"collect",fake_collect)
    a=Agent(tmp_path,journal="journal.sqlite")
    r=a.execute(req("review_cycle",engine="kicad",project="project/demo.kicad_pcb",
                    out="cycle",board_key="rtc",repair=True,max_attempts=1))["result"]
    assert r["status"]=="repair_reviewed" and r["repair"]["counts"]["rolled_back"]==1
    assert r["post_repair_record_comparison"]["topology_records_equal"]
    assert (tmp_path/r["repair"]["report_markdown"]).is_file()
    assert board.read_text()==TEXT
    assert a.journal.board_history("rtc")["total"]==1
    assert a.journal.strategy()["priorities"][0]["priority_weight"]==1


def test_cycle_rejects_in_project_and_ambiguous_parameters(tmp_path):
    board=make_project(tmp_path)
    args=dict(engine="kicad",project="project/demo.kicad_pcb",board_key="rtc")
    a=Agent(tmp_path,journal="journal.sqlite")
    with pytest.raises(AgentError):a.execute(req("review_cycle",**args,out="project/new"))
    with pytest.raises(AgentError):a.execute(req("review_cycle",**args,out="new",max_attempts=1))
    with pytest.raises(AgentError):a.execute(req("review_cycle",**args,out="new",repair=True,max_attempts=9))
    with pytest.raises(AgentError):Agent(tmp_path).execute(req("review_cycle",**args,out="new"))
    with pytest.raises(AgentError):a.execute(req("diagnose_easyeda",project="project",out="project/new"))
    assert board.read_text()==TEXT and not (tmp_path/"new").exists()


def test_cycle_detects_source_changed_and_stops(tmp_path,monkeypatch):
    from boardphase import kicad
    board=make_project(tmp_path)
    def changed(path,engine):
        ev=fake_collect(path,engine)
        path.write_text(TEXT+"\n")
        return ev
    monkeypatch.setattr(kicad,"collect",changed)
    a=Agent(tmp_path,journal="journal.sqlite")
    with pytest.raises(AgentError,match="变化"):
        a.execute(req("review_cycle",engine="kicad",project="project/demo.kicad_pcb",
                      out="cycle",board_key="rtc",repair=True))
    assert not (tmp_path/"cycle/repair").exists()
    assert a.journal.board_history("rtc")["total"]==0


def test_cgk_connection_gate_requires_both_literal_records(monkeypatch):
    from types import SimpleNamespace
    from boardphase import cgk_bridge
    from boardphase.eprj3 import Record
    from boardphase.material import NetRef
    from boardphase.netlist import NetPin
    proof={"source_hashes":["a"*64,"b"*64],"ref":"U1","sheet_uuid":"sheet"}
    src=SimpleNamespace(nets=[NetRef("U1","21","SCL2")])
    primary=SimpleNamespace(pins=[NetPin("U1","21","SCL2")])
    records=[Record("COMPONENT","x",{},1),
             Record("ATTR","y",{"key":"Designator","parentId":"x","value":"U1"},2),
             Record("PAD_NET","PAD_NET:x:21:z",{"padNet":"SCL2"},3)]
    project=SimpleNamespace(pcbs=[SimpleNamespace(name="pcb",live=lambda:records)])
    jlc={"components":{"c":{"props":{"Designator":"U1"},"pins":{"21":"SCL2"}}}}
    monkeypatch.setattr(cgk_bridge,"_source_pair",lambda *args:(dict(proof),src,primary,project,jlc))
    r=cgk_bridge.connection_observation(Path("p"),Path("n"),"U1","21","SCL2")
    assert r["source_record"]["net"]==r["engine_record"]["net"]=="SCL2"
    assert r["scope"].endswith("not_electrical_truth")
    with pytest.raises(cgk_bridge.CGKBridgeError):
        cgk_bridge.connection_observation(Path("p"),Path("n"),"U1","21","SDA2")
    # Additional ambiguous raw pad record is not silently normalized away.
    records.append(Record("PAD_NET","PAD_NET:x:21:q",{"padNet":"SDA2"},4))
    with pytest.raises(cgk_bridge.CGKBridgeError):
        cgk_bridge.connection_observation(Path("p"),Path("n"),"U1","21","SCL2")
    records.pop()
    jlc["components"]["c"]["pins"]["21"]="SCL2 "
    with pytest.raises(cgk_bridge.CGKBridgeError):
        cgk_bridge.connection_observation(Path("p"),Path("n"),"U1","21","SCL2")


def test_cgk_connection_requires_operator_opt_in(tmp_path):
    with pytest.raises(AgentError,match="尚未启用"):
        Agent(tmp_path).execute(req("cgk_learn_connection",project="p",netlist="n",ref="U1",pin="1",net="GND"))


def test_cycle_cgk_budget_requires_opt_in_and_compatible_engine(tmp_path):
    make_project(tmp_path)
    a=Agent(tmp_path,journal="journal.sqlite",allow_cgk_learning=True)
    args=dict(engine="kicad",project="project/demo.kicad_pcb",out="cycle",board_key="rtc")
    with pytest.raises(AgentError,match="最多"):
        a.execute(req("review_cycle",**args,cgk_learning_budget=4))
    with pytest.raises(AgentError,match="EasyEDA"):
        a.execute(req("review_cycle",**args,cgk_learning_budget=1))
    assert not (tmp_path/"cycle").exists()


def test_rust_topology_preserves_verified_pins_and_fallback(tmp_path, monkeypatch):
    from unittest.mock import Mock
    native = pytest.importorskip("bp_geometry")
    path = fixture(tmp_path)
    expected = BoardTopology(path).snapshot()
    ordered = Mock(wraps=native.canonical_pins)
    monkeypatch.setattr(native, "canonical_pins", ordered)
    assert BoardTopology(path, rust_preview=True).snapshot() == expected
    ordered.assert_called_once()
    ordered.side_effect = lambda keys: keys[:-1]
    assert BoardTopology(path, rust_preview=True).snapshot() == expected
