// TEST ONLY: exact UUID of a line in the pinned public four-layer LED badge.
// Invoked exclusively on the disposable CI copy created in verify_eda_live.sh.
const boards=await eda.dmt_Pcb.getAllPcbsInfo();
if(!Array.isArray(boards)||boards.length!==1) return {ok:false,reason:"NEED_PUBLIC_SAMPLE"};
const tab=await eda.dmt_EditorControl.openDocument(boards[0].uuid);
await eda.dmt_EditorControl.activateDocument(tab);
await eda.dmt_EditorControl.waitForDocumentReady(tab);
const id="00098704fda1815c";
const line=await eda.pcb_PrimitiveLine.get(id);
if(!line||await line.getState_Net()!=="RROW4"||await line.getState_LineWidth()!==8||
   await line.getState_Layer()!==1||await line.getState_PrimitiveLock()!==false)
    return {ok:false,reason:"NOT_EXPECTED_PINNED_SAMPLE"};
await eda.pcb_PrimitiveLine.modify(id,{lineWidth:0.1});
const updated=await eda.pcb_PrimitiveLine.get(id);
const raw=await eda.pcb_Drc.checkDetailed({includeGroups:true});
if(await updated.getState_LineWidth()!==0.1 || !raw.violations.some(r=>r.obj1===id&&r.errorType==="Track Error"))
    return {ok:false,reason:"NATIVE_TEST_FAULT_NOT_DETECTED"};
if(!(await eda.pcb_Document.save()))return {ok:false,reason:"SAVE_FAILED"};
return {ok:true,uuid:id,originalMil:8,injectedMil:0.1,observations:raw.totalCount};
