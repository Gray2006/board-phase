"""Exercise the native fixture with a delayed editor and a real mismatch."""
import shutil
import subprocess
from pathlib import Path

import pytest


@pytest.mark.skipif(not shutil.which("node"), reason="requires Node.js")
def test_challenge_retains_all_observations():
    script = (Path(__file__).parents[1]/"scripts/inject_native_rollback_challenge.js").read_text()
    harness = """
const assert=require("node:assert/strict");
const id="00098704fda1815c";
async function exercise(mode){
    let width=.1, count=0, saves=0;
    const line={getState_Net:()=>"RROW4",getState_LineWidth:()=>width,
        getState_StartX:()=>0,getState_StartY:()=>0,getState_EndX:()=>10,getState_EndY:()=>0};
    const eda={dmt_Pcb:{getAllPcbsInfo:()=>[{uuid:"board"}]},
        dmt_EditorControl:{openDocument:()=>1,activateDocument:()=>true,waitForDocumentReady:()=>true},
        pcb_PrimitiveLine:{get:()=>line,create:()=>({getState_PrimitiveId:()=>"other"}),
            modify:(key,{lineWidth})=>{if(mode!=="noop"&&(mode!=="width"||lineWidth!==.1))width=lineWidth}},
        pcb_Document:{save:()=>{saves++;return true}},pcb_Drc:{checkDetailed:()=>{
            const n=++count;
            if(mode==="incomplete"&&n===3)return {failedItems:1};
            const a={obj1:id,errorType:"Track Error",globalIndex:n,meta:{x:1,y:2}};
            const b={meta:{y:2,x:1},errorType:"Track Error",obj1:id,globalIndex:n};
            const rows=n<3?[a]:n===3||n===4||mode==="changed"?[{obj1:"different"}]:
                mode==="duplicate"?[b,b]:[b];
            return {failedItems:0,totalCount:rows.length,violations:rows};
        }}};
    const result=await (new (async()=>{}).constructor("eda",source))(eda);
    assert.equal(saves,mode==="delayed"?1:0);
    if(mode!=="width")assert.equal(width,.1);
    return result;
}
(async()=>{
    assert.equal((await exercise("delayed")).constructed,true);
    for(const mode of ["changed","duplicate","width"])
        assert.match((await exercise(mode)).reason,/^CHALLENGE_SETUP_ROLLBACK_FAILED/);
    assert.equal((await exercise("noop")).reason,"WIDTH_NOT_APPLIED");
    const failed=await exercise("incomplete");
    assert.equal(failed.reason,"INCOMPLETE_TEST_CHECK");
    assert.equal(failed.stage,"trial-drc");
})().catch(e=>{console.error(e);process.exitCode=1});
"""
    import json
    subprocess.run(["node"], input="const source="+json.dumps(script)+";\n"+harness,
                   text=True, check=True, timeout=20)


@pytest.mark.parametrize("rc,payload,expected", [
    (124, "", "timeout"),
    (1, "", "CLI exit 1"),
    (0, "broken", "invalid JSON"),
    (0, '{"ok":false}', "invoke failed"),
    (0, '{"ok":true,"value":{"ok":false,"stage":"trial-drc","reason":"INCOMPLETE_TEST_CHECK"}}',
     "trial-drc / INCOMPLETE_TEST_CHECK"),
    (0, '{"ok":true,"value":{"ok":false,"reason":"::error::unsafe"}}', "unknown error"),
    (0, '{"ok":true,"value":{"ok":true,"constructed":"false"}}', "missing construction evidence"),
    (0, '{"ok":true,"value":{"ok":true,"constructed":true}}', "yes"),
])
def test_challenge_diagnostic(tmp_path, rc, payload, expected):
    import sys
    script = (Path(__file__).parents[1]/"scripts/verify_eda_live.sh").read_text()
    parser = script.split('"$challenge_rc" <<\'PY2\'\n')[1].split("\nPY2")[0]
    response, stage = tmp_path/"response.json", tmp_path/"stage.txt"
    response.write_text(payload)
    result = subprocess.run([sys.executable, "-c", parser, response, stage, str(rc)],
                            capture_output=True, text=True, timeout=10)
    if expected == "yes":
        assert result.returncode == 0 and result.stdout.strip() == expected
    else:
        assert result.returncode == 1
        assert stage.read_text().strip() == "rollback injection / " + expected
