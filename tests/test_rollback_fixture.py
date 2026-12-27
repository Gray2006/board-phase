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
    let width=.1, count=0;
    const line={getState_Net:()=>"RROW4",getState_LineWidth:()=>width,
        getState_StartX:()=>0,getState_StartY:()=>0,getState_EndX:()=>10,getState_EndY:()=>0};
    const eda={dmt_Pcb:{getAllPcbsInfo:()=>[{uuid:"board"}]},
        dmt_EditorControl:{openDocument:()=>1,activateDocument:()=>true,waitForDocumentReady:()=>true},
        pcb_PrimitiveLine:{get:()=>line,create:()=>({getState_PrimitiveId:()=>"other"}),
            modify:(key,{lineWidth})=>{if(mode!=="width"||lineWidth!==.1)width=lineWidth}},
        pcb_Document:{save:()=>true},pcb_Drc:{checkDetailed:()=>{
            const n=++count;
            const a={obj1:id,errorType:"Track Error",globalIndex:n,meta:{x:1,y:2}};
            const b={meta:{y:2,x:1},errorType:"Track Error",obj1:id,globalIndex:n};
            const rows=n<3?[a]:n===3||n===4||mode==="changed"?[{obj1:"different"}]:
                mode==="duplicate"?[b,b]:[b];
            return {failedItems:0,totalCount:rows.length,violations:rows};
        }}};
    return await (new (async()=>{}).constructor("eda",source))(eda);
}
(async()=>{
    assert.equal((await exercise("delayed")).constructed,true);
    for(const mode of ["changed","duplicate","width"])
        await assert.rejects(exercise(mode),/CHALLENGE_SETUP_ROLLBACK_FAILED/);
})().catch(e=>{console.error(e);process.exitCode=1});
"""
    import json
    subprocess.run(["node"], input="const source="+json.dumps(script)+";\n"+harness,
                   text=True, check=True, timeout=20)
