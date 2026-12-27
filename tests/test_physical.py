import json
import shutil
from pathlib import Path

import pytest

from boardphase import kicad
from boardphase.agent import Agent,AgentError,describe
from boardphase.board_context import hash_json
from boardphase.physical import Physical,PhysicalError,compare,render_markdown,_number
from boardphase.eda_repair import _files
from test_agent_workflow import req
from test_kicad import evidence,seal,U,V,row
from test_repair import with_width

SIX='''(kicad_pcb (general (thickness 1.6))
(layers (0 "F.Cu" signal)(1 "In1.Cu" power "GND1")(2 "In2.Cu" signal)
(3 "In3.Cu" signal)(4 "In4.Cu" power)(31 "B.Cu" signal))
(setup (stackup (layer "F.Cu"(type "copper")(thickness 0.035))
(layer "dielectric 1"(type "core")(thickness 0.1)(material "FR4"))
(layer "In1.Cu"(type "copper")(thickness 0.035))
(layer "In2.Cu"(type "copper")(thickness 0.035))
(layer "In3.Cu"(type "copper")(thickness 0.035))
(layer "In4.Cu"(type "copper")(thickness 0.035))
(layer "B.Cu"(type "copper")(thickness 0.035))))
(net 1 "DATA")
(segment (start 10.123456 20)(end 11 20)(width 0.0001)(layer "In2.Cu")(net 1)(uuid "2ff86aa9-27c7-4889-95ea-a9e4ce14563d"))
(segment (start 11 20)(end 12 21)(width 0.15)(layer "F.Cu")(net 1)(uuid "380d1007-52d7-4cb6-95ab-75e14f8f9e8b"))
(via (at 11 20)(size 0.6)(drill 0.3)(layers "F.Cu" "B.Cu")(net 1)(uuid "via-through"))
(via blind (at 12 20)(size 0.3)(drill 0.15)(layers "In1.Cu" "In3.Cu")(net 1)(uuid "via-blind"))
(via micro (at 12 21)(size 0.2)(drill 0.1)(layers "F.Cu" "In1.Cu")(net 1)(uuid "via-micro"))
(footprint "demo" (layer "F.Cu")(at 10 20 90)(uuid "fp1")(property "Reference" "U1")
(pad "1" smd rect (at 1 2)(size 1 1)(layers "F.Cu" "F.Mask")(net 1 "DATA")(uuid "pad1")))
(gr_line (start 1 2)(end 3 4)(layer "Edge.Cuts")(uuid "edge1"))
(zone (net 1)(layer "In1.Cu")(uuid "zone1")(polygon (pts (xy 1 2)(xy 3 4)(xy 5 6))))
)'''

def kc_project(tmp):
    d=tmp/"kc";d.mkdir()
    p=d/"demo.kicad_pcb";p.write_text(SIX,encoding="utf-8")
    p.with_suffix(".kicad_pro").write_text("{}")
    p.with_suffix(".kicad_sch").write_text("{}")
    return p

def kc_ev(p,tmp):
    e=evidence([with_width(),row("clearance","unknown")])
    e["project_files"]=kicad._manifest(p)
    e=seal(e);f=tmp/"evidence.json";f.write_text(json.dumps(e));return f

def test_six_layer_precision_and_span(tmp_path):
    p=kc_project(tmp_path);physical=Physical("kicad",p)
    o=physical.overview()
    assert o["copper_order"]==["F.Cu","In1.Cu","In2.Cu","In3.Cu","In4.Cu","B.Cu"]
    assert o["layers"][1]["alias"]=="GND1" and o["layers"][2]["min_recorded_width_mm"]=="0.0001"
    assert o["via_span_resolved"]==3 and o["via_span_unresolved"]==0
    assert physical.query("vias","via-blind")["items"][0]["span_layers"]==["In1.Cu","In2.Cu","In3.Cu"]
    assert physical.query("vias","via-micro")["items"][0]["span_layers"]==["F.Cu","In1.Cu"]
    assert physical.query("vias","via-through")["items"][0]["declared_ring_mm"]=="0.15"
    trace=physical.query("traces","In2.Cu")["items"][0]
    assert trace["net"]=="DATA" and trace["start_mm"]==["10.123456","20"]
    pad=physical.query("pads","U1")["items"][0]
    assert pad["relative_center_mm"]==["1","2"] and pad["footprint_anchor_mm"]==["10","20"]
    assert physical.query("components","U1")["items"][0]["placement_layer"]=="F.Cu"
    assert physical.query("zones","In1.Cu")["total"]==1
    assert "not_supplied"==o["finding_scope"]


def test_kicad_drc_join_requires_exact_source_hash(tmp_path):
    p=kc_project(tmp_path);ev=kc_ev(p,tmp_path)
    q=Physical("kicad",p,evidence=ev)
    assert q.overview()["native_findings"]==2
    # One exact known trace; an unknown UUID must stay unresolved.
    first=q.query("findings","track_width")["items"][0]
    assert first["resolved_objects"][0]["id"]==U
    assert first["source_object_layers"]==["In2.Cu"]
    assert first["width_measurement"]["source_width_mm"]=="0.0001"
    assert q.overview()["exact_localized_findings"]==1
    p.write_text(SIX.replace("0.0001","0.15"))
    with pytest.raises(PhysicalError,match="不匹配"):Physical("kicad",p,evidence=ev)


def test_exact_layer_and_width_change_detected_without_net_count_change(tmp_path):
    p=kc_project(tmp_path);a=Physical("kicad",p)
    p.write_text(SIX.replace('(width 0.0001)(layer "In2.Cu")','(width 0.15)(layer "In3.Cu")'))
    b=Physical("kicad",p)
    r=compare(a,b)
    assert r["total"]==1 and r["counts"]=={"changed":1}
    assert r["items"][0]["changed_fields"]==["copper_layers","width_mm"]
    assert not r["copper_order_changed"] and not r["stack_records_changed"]


def test_invalid_via_span_and_unknown_layer_not_guessed(tmp_path):
    p=kc_project(tmp_path)
    p.write_text(SIX.replace('(layers "In1.Cu" "In3.Cu")','(layers "In1.Cu" "X.Cu")').replace('(layer "In2.Cu")(net 1)','(layer "X.Cu")(net 1)'))
    a=Physical("kicad",p)
    assert a.overview()["via_span_unresolved"]==1
    assert {r["kind"] for r in a.anomalies}=={"unresolved_via_span","undeclared_copper_layer_record"}


def eda_project(tmp_path):
    d=tmp_path/"eda";d.mkdir();(d/"pcb").mkdir()
    manifest=d/"test.eprj3";manifest.write_text("{}")
    rows=[("DOCHEAD","",{"docType":"FOOTPRINT","uuid":"embedded"}),("LINE","same",{"layerId":1,"netName":"bad","width":99}),
          ("DOCHEAD","",{"docType":"PCB","uuid":"pcb1"})]
    for id,kind,name,use in [(1,"TOP","Top Layer",True),(2,"BOTTOM","Bottom Layer",True),(15,"SIGNAL","Inner1",True),(16,"SIGNAL","Inner2",True),(17,"SIGNAL","Inner3",False)]:
        rows.append(("LAYER","LAYER:"+str(id),{"layerId":id,"layerType":kind,"layerName":name,"use":use}))
    rows.extend([("LAYER_PHYS","LAYER_PHYS:1",{"thickness":1.379,"zIndex":1000}),
                 ("LAYER_PHYS","LAYER_PHYS:2",{"thickness":1.379,"zIndex":9000}),
                 ("LINE","same",{"layerId":15,"netName":"DATA","width":0.1,"startX":10.123456,"startY":-20,"endX":12,"endY":-20}),
                 ("VIA","through",{"netName":"DATA","viaType":"NORMAL","ruleName":"","centerX":0,"centerY":0,"viaDiameter":20,"holeDiameter":10}),
                 ("VIA","blind",{"netName":"DATA","viaType":"BLIND","ruleName":"rule1","centerX":0,"centerY":1,"viaDiameter":10,"holeDiameter":5}),
                 ("POUR","zone",{"layerId":16,"netName":"GND","path":[[1,2,3]]})])
    (d/"pcb/PCB1.epcb2").write_text("\n".join(json.dumps({"type":typ,"id":id})+"||"+json.dumps(v)+"|" for typ,id,v in rows)+"\n")
    return manifest

def test_eda_doc_scope_exact_mil_and_unknown_blind(tmp_path):
    p=eda_project(tmp_path);a=Physical("easyeda",p)
    o=a.overview()
    assert o["copper_order"]==["Top Layer","Inner1","Inner2","Bottom Layer"]
    assert o["record_counts"]["trace"]==1 and o["persisted_copper_stack_records"]==2
    r=a.query("traces","same")["items"][0]
    assert r["net"]=="DATA" and r["width_mm"]=="0.00254" and r["copper_layers"]==["Inner1"]
    assert r["start_mm"]==["0.2571357824","-0.508"]
    assert a.query("vias","blind")["items"][0]["span_layers"] is None
    assert a.query("vias","through")["items"][0]["span_layers"]==o["copper_order"]
    assert a.query("zones","Inner2")["total"]==1


def test_native_capture_receipt_mismatch_rejected(tmp_path):
    p=eda_project(tmp_path)
    receipt=tmp_path/"receipt.json";receipt.write_text(json.dumps({"schema":"boardphase.native-capture/1","source_files_digest":"wrong"}))
    native=tmp_path/"native";native.mkdir()
    with pytest.raises(PhysicalError,match="不一致"):Physical("easyeda",p,native=native,receipt=receipt)
    with pytest.raises(PhysicalError,match="同时"):Physical("easyeda",p,native=native)


def test_agent_physical_query_and_cli(tmp_path,capsys):
    from boardphase.cli import main
    p=kc_project(tmp_path)
    a=Agent(tmp_path)
    r=a.execute(req("physical_inspect",engine="kicad",project="kc/demo.kicad_pcb",section="traces",target="In2.Cu",limit=1))["result"]
    assert r["total"]==1 and r["items"][0]["width_mm"]=="0.0001"
    assert main(["physical","--engine","kicad","--project",str(p),"--json"])==0
    assert json.loads(capsys.readouterr().out)["overview"]["copper_layer_count"]==6
    assert "6 层铜" in render_markdown(Physical("kicad",p).report())
    with pytest.raises(AgentError):a.execute(req("physical_inspect",engine="kicad",project="../bad"))
    assert "physical_compare" in {r["name"] for r in describe()["tools"]}


def test_decimal_conversion_rejects_invalid_values():
    assert _number("0.1","mil")=="0.00254"
    assert _number("1.234567","mm")=="1.234567"
    for n in ("NaN","Infinity","1e999",True):
        with pytest.raises(PhysicalError):_number(n)


def test_eda_bound_native_stack_and_precise_finding(tmp_path):
    import hashlib
    p=eda_project(tmp_path)
    native=tmp_path/"native";native.mkdir()
    drc={"ok":True,"value":{"ok":True,"source":"checkDetailed","complete":True,"pcb":{"uuid":"pcb1"},
          "value":{"state":"failed","totalCount":1,"failedItems":0,
                   "violations":[{"errorType":"Track Error","ruleName":"width","obj1":"same","obj2":"",
                                  "position":{"x":10.123456,"y":-20},"layerIds":[15],"explanation":"native finding"}]}}}
    stack={"ok":True,"value":{"ok":True,"value":{"pcbUuid":"pcb1","stackup":{"unit":"mil","unitKnown":True,
           "totalThickness":1.6,"layers":[{"name":n,"kind":"copper","thickness":0.035,"thicknessUm":1.37795}
              for n in ["Top Layer","Inner1","Inner2","Bottom Layer"]]}}}}
    files={"pcb-drc.json":drc,"stackup.json":stack,"sch-drc.json":{},"netlist.json":{}}
    for n,value in files.items():(native/n).write_text(json.dumps(value))
    receipt=tmp_path/"capture.json"
    receipt.write_text(json.dumps({"schema":"boardphase.native-capture/1","source_files_digest":hash_json(_files(p.parent)),
             "offline":True,"source_unchanged":True,"engine_report_sha256":{n:hashlib.sha256((native/n).read_bytes()).hexdigest() for n in files}}))
    a=Physical("easyeda",p,native=native,receipt=receipt)
    o=a.overview()
    assert o["stack_status"]=="native_and_source_copper_order_match"
    disk=Physical("easyeda",p)
    mixed=compare(a,disk)
    assert not mixed["stack_records_changed"]
    assert mixed["native_stack_changed"] is None and mixed["board_thickness_record_changed"] is None
    assert compare(a,a)["native_stack_changed"] is False
    disk.persisted_stack[0]["thickness_mm"]="0.999"
    assert compare(a,disk)["stack_records_changed"] is True
    assert o["persisted_stack_status"]=="persisted_copper_records_incomplete"
    assert o["stackup"][0]["thickness_mm"]=="0.03499993"
    assert o["native_findings"]==o["exact_localized_findings"]==1
    r=a.findings[0]
    assert r["reported_layers"]==r["source_object_layers"]==["Inner1"]
    assert r["resolved_objects"][0]["width_mm"]=="0.00254"
    (native/"pcb-drc.json").write_text("{}")
    with pytest.raises(PhysicalError,match="不一致"):
        Physical("easyeda",p,native=native,receipt=receipt)


def test_review_cycle_physical_additive_and_bound(tmp_path,monkeypatch):
    p=kc_project(tmp_path)
    def fake_collect(path,engine):
        ev=evidence([with_width()])
        ev["project_files"]=kicad._manifest(path)
        return seal(ev)
    monkeypatch.setattr(kicad,"collect",fake_collect)
    a=Agent(tmp_path,journal="journal.sqlite")
    r=a.execute(req("review_cycle",engine="kicad",project="kc/demo.kicad_pcb",out="cycle",board_key="test",physical_review=True))["result"]
    assert r["physical_review"]["overview"]["copper_layer_count"]==6
    assert (tmp_path/r["physical_review"]["report_markdown"]).exists()
    assert r["repair"] is None
