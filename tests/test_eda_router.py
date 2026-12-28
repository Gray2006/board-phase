import json
import shutil
import subprocess
from pathlib import Path
from types import SimpleNamespace as NS

import pytest

from boardphase import eda_router as er
from boardphase.router import route

TASK = {
    "net": "BOOT1",
    "pads": ["PAD_NET:a:1:e1", "PAD_NET:b:1:e2"],
    "layer": 1,
    "width": 7,
    "points": [[10, 20], [30, 20]],
}
LINE = {
    "netName": "BOOT1",
    "layerId": 1,
    "startX": 10,
    "startY": 20,
    "endX": 30,
    "endY": 20,
    "width": 7,
}
KEY = ("p", "uuid", "PCB", "LINE")


@pytest.mark.parametrize(
    "fault", ["ok", "existing", "net", "width", "position", "layer", "extra"]
)
def test_saved_geometry(fault):
    before = {(*KEY, "old"): {"width": 6}}
    after = {**before, (*KEY, "id"): LINE.copy()}
    if fault == "ok":
        er._check_records(before, after, TASK, ["id"])
        return
    if fault == "existing":
        after[(*KEY, "old")] = {}
    elif fault == "extra":
        after[(*KEY, "other")] = LINE
    else:
        after[(*KEY, "id")][
            {
                "net": "netName",
                "width": "width",
                "position": "startY",
                "layer": "layerId",
            }[fault]
        ] = 99
    with pytest.raises(ValueError):
        er._check_records(before, after, TASK, ["id"])


@pytest.mark.parametrize(
    "mode", ["preview", "native_failure", "new_error", "open", "ok"]
)
def test_isolation(tmp_path, monkeypatch, mode):
    src = tmp_path / "src" / "main.eprj3"
    src.parent.mkdir()
    src.write_text("{}")
    out = tmp_path / "out"
    monkeypatch.setattr(er, "check_layout", lambda _: NS(ok=True))
    monkeypatch.setattr(er, "Physical", lambda *a: None)
    monkeypatch.setattr(er, "plan", lambda *a: TASK)
    opened = []

    class Fake:
        exe = "fake"

        def open_project(self, path, mode):
            assert path == out / "working" / src.name
            opened.append(path)
            return "offline"

        def wait_project_ready(self, *a):
            pass

        def run(self, action, *a, **kw):
            if action == "invoke":
                opened[-1].write_text("edited")
                return {
                    "ok": True,
                    "value": {"ok": mode != "native_failure", "ids": ["id"]},
                }
            return {"ok": True, "value": {"mode": "OFFLINE"}}

    monkeypatch.setattr(er.Engine, "connect", lambda _: Fake())

    def records(path):
        data = {(*KEY, "old"): {}}
        if path.read_text() == "edited":
            data[(*KEY, "id")] = LINE
        return data

    monkeypatch.setattr(er, "_snapshot", records)

    def collect(*a):
        rows = [{"errorType": "No Connection", "obj1": "ae1"}]
        if len(opened) == 2 and mode != "open":
            rows = [{"errorType": "Short"}] if mode == "new_error" else []
        return {
            "pcb": rows,
            "sch": NS(findings=[], locations=[], total_count=0),
            "net": {},
            "stack": {},
        }

    monkeypatch.setattr(er, "_fresh_collect", collect)

    def run():
        return route(src, out, selected=["BOOT1"], plan_only=mode == "preview")

    if mode == "preview":
        assert not run()["verified"] and not opened
    elif mode == "ok":
        assert run()["verified"] and len(opened) == 2
    else:
        with pytest.raises(ValueError):
            run()
        assert (out / "rejected.json").exists()
    assert (out / "candidate").exists() == (mode == "ok")
    assert not (out / "working").exists() and src.read_text() == "{}"


@pytest.mark.skipif(not shutil.which("node"), reason="requires Node")
def test_editor_api():
    source = Path("scripts/route_easyeda.js").read_text()
    subprocess.run(
        [
            "node",
            "-e",
            """
const run=new (async()=>{}).constructor("eda","__CLI__",process.argv[1]);
const args=JSON.parse(process.argv[2]);
const assert=require("assert");
(async()=>{
 for(const fault of [false,true]){
  let drawn=false,saved=false;
  const line={};
  for(const [key,val] of Object.entries({PrimitiveId:"id",Net:"BOOT1",Layer:1,LineWidth:7,PrimitiveLock:false,
     StartX:10,StartY:20,EndX:30,EndY:20}))line["getState_"+key]=()=>val;
  const result=await run({
   dmt_Pcb:{getAllPcbsInfo:()=>[{uuid:"p"}]},
   dmt_EditorControl:{openDocument:()=>1,waitForDocumentReady:()=>true,activateDocument:()=>{}},
   pcb_PrimitiveLine:{getAll:()=>drawn?[line]:[],create:(...a)=>{
    assert.deepStrictEqual(a,["BOOT1",1,10,20,30,20,7,false]);drawn=true;return line;
   },delete:()=>{drawn=false}},
   pcb_Document:{save:()=>saved=true},
   pcb_Drc:{getCurrentRuleConfiguration:()=>({config:{}}),getNetRules:()=>[],getAllDifferentialPairs:()=>[],
    checkDetailed:()=>{
     const violations=drawn&&!fault?[]:[{ruleName:"Common",obj1:"ae1",errorType:drawn?"Short":"No Connection"}];
     return {violations,failedItems:0,state:violations.length?"failed":"passed",totalCount:violations.length};
    }}
  },{args});
  assert.strictEqual(saved,!fault);assert.strictEqual(drawn,!fault);assert.strictEqual(result.ok,!fault);
  if(fault)assert(result.restored);
 }
})().catch(e=>{console.error(e);process.exit(1)});
""",
            source,
            json.dumps(TASK),
        ],
        check=True,
    )
