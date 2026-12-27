// TEST ONLY. Construct a competing trace in the known public LED badge copy.
// The actual repair algorithm is not given the challenge geometry or outcome.
const boards=await eda.dmt_Pcb.getAllPcbsInfo();
if(!Array.isArray(boards)||boards.length!==1)return {ok:false,reason:"NOT_SINGLE_PUBLIC_SAMPLE"};
const tab=await eda.dmt_EditorControl.openDocument(boards[0].uuid);
await eda.dmt_EditorControl.activateDocument(tab);
await eda.dmt_EditorControl.waitForDocumentReady(tab);
const id="00098704fda1815c";
const line=await eda.pcb_PrimitiveLine.get(id);
if(!line||await line.getState_Net()!=="RROW4"||await line.getState_LineWidth()!==0.1)
    return {ok:false,reason:"EXPECTED_INJECTED_WIDTH_MISSING"};
const x1=await line.getState_StartX(),y1=await line.getState_StartY();
const x2=await line.getState_EndX(),y2=await line.getState_EndY();
const length=Math.hypot(x2-x1,y2-y1),dx=(x2-x1)/length,dy=(y2-y1)/length;
const mx=(x1+x2)/2,my=(y1+y2)/2;
function bag(rows){
    const map=new Map();
    for(const r of rows){const {globalIndex,...rest}=r;const k=JSON.stringify(rest);map.set(k,(map.get(k)||0)+1);}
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
const initial=bag((await drc()).violations);
for(const offset of [7,-7,6.8,-6.8,7.2,-7.2]){
    const xx=mx-dy*offset, yy=my+dx*offset;
    const created=await eda.pcb_PrimitiveLine.create("RROW3",1,xx-4*dx,yy-4*dy,xx+4*dx,yy+4*dy,5,false);
    if(!created)continue;
    const other=await created.getState_PrimitiveId();
    if(!other)throw Error("NO_CREATED_ID");
    const before=await drc(), base=bag(before.violations);
    let changed;
    try{
        await eda.pcb_PrimitiveLine.modify(id,{lineWidth:5});
        changed=await drc();
    }finally{
        await eda.pcb_PrimitiveLine.modify(id,{lineWidth:0.1});
    }
    const restored=await drc();
    if(!same(base,bag(restored.violations)))throw Error("CHALLENGE_SETUP_ROLLBACK_FAILED");
    const after=bag(changed.violations);
    const newCount=[...after].reduce((n,[k,v])=>n+Math.max(0,v-(base.get(k)||0)),0);
    const eligible=before.violations.filter(r=>r.errorType==="Track Error");
    if(newCount>0&&eligible.length===1&&eligible[0].obj1===id){
        if(!(await eda.pcb_Document.save()))throw Error("CHALLENGE_SAVE_FAILED");
        return {ok:true,constructed:true,uuid:id,other,offsetMil:offset,before:before.totalCount,
                tentative:changed.totalCount,newObservations:newCount};
    }
    await eda.pcb_PrimitiveLine.delete(other);
    if(!same(initial,bag((await drc()).violations)))throw Error("CLEANUP_CHALLENGE_FAILED");
}
// Do not pretend the scenario was constructed if fixture geometry changed.
return {ok:true,constructed:false,reason:"NO_CONTROLLED_CONFLICT_IN_TRIED_OFFSETS"};
