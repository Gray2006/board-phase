// TEST ONLY. Construct a competing trace in the known public LED badge copy.
// The actual repair algorithm is not given the challenge geometry or outcome.
let stage="document", offsetMil=null;
try {
const boards=await eda.dmt_Pcb.getAllPcbsInfo();
if(!Array.isArray(boards)||boards.length!==1)return {ok:false,reason:"NOT_SINGLE_PUBLIC_SAMPLE"};
const tab=await eda.dmt_EditorControl.openDocument(boards[0].uuid);
await eda.dmt_EditorControl.activateDocument(tab);
await eda.dmt_EditorControl.waitForDocumentReady(tab);
stage="target";
const id="00098704fda1815c";
const line=await eda.pcb_PrimitiveLine.get(id);
if(!line||await line.getState_Net()!=="RROW4"||await line.getState_LineWidth()!==0.1)
    return {ok:false,reason:"EXPECTED_INJECTED_WIDTH_MISSING"};
const x1=await line.getState_StartX(),y1=await line.getState_StartY();
const x2=await line.getState_EndX(),y2=await line.getState_EndY();
const length=Math.hypot(x2-x1,y2-y1),dx=(x2-x1)/length,dy=(y2-y1)/length;
const mx=(x1+x2)/2,my=(y1+y2)/2;
// Match the production comparison: ignore only the regenerated globalIndex,
// normalize object-key order, and keep arrays, duplicate counts and all values.
function canon(value){
    if(Array.isArray(value))return value.map(canon);
    if(value && typeof value==="object")
        return Object.fromEntries(Object.keys(value).sort().map(k=>[k,canon(value[k])]));
    return value;
}
function bag(rows){
    const map=new Map();
    for(const r of rows){const {globalIndex,...rest}=r;const k=JSON.stringify(canon(rest));map.set(k,(map.get(k)||0)+1);}
    return map;
}
function same(a,b){
    if(a.size!==b.size)return false;
    for(const [k,n] of a)if(b.get(k)!==n)return false;
    return true;
}
async function drc(){
    const r=await eda.pcb_Drc.checkDetailed({includeGroups:true});
    if(!r||r.failedItems!==0||!Array.isArray(r.violations)||r.totalCount!==r.violations.length)
        throw Error("INCOMPLETE_TEST_CHECK");
    return r;
}
async function verifyRestored(expected, label){
    // A modifying call may resolve before the editor has refreshed all groups.
    // Re-read without further writes. Require an exact match and original width.
    let actual;
    for(let i=0;i<3;i++){
        const target=await eda.pcb_PrimitiveLine.get(id);
        if(!target||await target.getState_LineWidth()!==0.1){
            if(i===2)throw Error(label+"_WIDTH");
            continue;
        }
        actual=bag((await drc()).violations);
        if(same(expected,actual))return;
    }
    const diff=(a,b)=>[...a].filter(([key,n])=>n!==b.get(key)).slice(0,2);
    throw Error(label+JSON.stringify({before:diff(expected,actual),restored:diff(actual,expected)}));
}
stage="initial-drc";
const initial=bag((await drc()).violations);
for(const offset of [7,-7,6.8,-6.8,7.2,-7.2]){
    offsetMil=offset;
    stage="create";
    const xx=mx-dy*offset, yy=my+dx*offset;
    const created=await eda.pcb_PrimitiveLine.create("RROW3",1,xx-4*dx,yy-4*dy,xx+4*dx,yy+4*dy,5,false);
    if(!created)continue;
    const other=await created.getState_PrimitiveId();
    if(!other)throw Error("NO_CREATED_ID");
    stage="baseline-drc";
    const before=await drc(), base=bag(before.violations);
    let changed, trialStage;
    try{
        stage="widen";
        await eda.pcb_PrimitiveLine.modify(id,{lineWidth:5});
        const widened=await eda.pcb_PrimitiveLine.get(id);
        if(!widened||await widened.getState_LineWidth()!==5)
            throw Error("WIDTH_NOT_APPLIED");
        stage="trial-drc";
        changed=await drc();
    }finally{
        trialStage=stage;
        stage="restore-width";
        await eda.pcb_PrimitiveLine.modify(id,{lineWidth:0.1});
        stage="restore-drc";
        await verifyRestored(base,"CHALLENGE_SETUP_ROLLBACK_FAILED");
        stage=trialStage;
    }
    const after=bag(changed.violations);
    const newCount=[...after].reduce((n,[k,v])=>n+Math.max(0,v-(base.get(k)||0)),0);
    const eligible=before.violations.filter(r=>r.errorType==="Track Error");
    if(newCount>0&&eligible.length===1&&eligible[0].obj1===id){
        stage="save";
        if(!(await eda.pcb_Document.save()))throw Error("CHALLENGE_SAVE_FAILED");
        return {ok:true,constructed:true,uuid:id,other,offsetMil:offset,before:before.totalCount,
                tentative:changed.totalCount,newObservations:newCount};
    }
    stage="cleanup";
    if(await eda.pcb_PrimitiveLine.delete(other)===false)throw Error("DELETE_FAILED");
    stage="cleanup-drc";
    await verifyRestored(initial,"CLEANUP_CHALLENGE_FAILED");
}
// Do not pretend the scenario was constructed if fixture geometry changed.
return {ok:true,constructed:false,reason:"NO_CONTROLLED_CONFLICT_IN_TRIED_OFFSETS"};
} catch(error) {
    // Surface only controlled labels. Never emit raw editor errors in CI annotations.
    const reason=String(error.message||error).split("{")[0];
    const known=/^(INCOMPLETE_TEST_CHECK|WIDTH_NOT_APPLIED|NO_CREATED_ID|DELETE_FAILED|CHALLENGE_SAVE_FAILED|(CHALLENGE_SETUP_ROLLBACK_FAILED|CLEANUP_CHALLENGE_FAILED)(_WIDTH)?)$/;
    return {ok:false,stage,offsetMil,reason:known.test(reason)?reason:"EDITOR_EXCEPTION"};
}
