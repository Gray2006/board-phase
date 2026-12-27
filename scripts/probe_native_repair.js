// Isolated public sample probe only; restore the exact original line width.
const pcbs = await eda.dmt_Pcb.getAllPcbsInfo();
if (!Array.isArray(pcbs) || pcbs.length !== 1) return {ok:false,reason:"NEED_SINGLE_PCB"};
const tab = await eda.dmt_EditorControl.openDocument(pcbs[0].uuid);
await eda.dmt_EditorControl.activateDocument(tab);
await eda.dmt_EditorControl.waitForDocumentReady(tab);
const lines = await eda.pcb_PrimitiveLine.getAll();
const states = [];
for (const l of lines) {
  const s={id:await l.getState_PrimitiveId(),net:await l.getState_Net(),layer:await l.getState_Layer(),
           width:await l.getState_LineWidth(),locked:await l.getState_PrimitiveLock(),
           x1:await l.getState_StartX(),y1:await l.getState_StartY(),x2:await l.getState_EndX(),y2:await l.getState_EndY()};
  if (s.id && s.net && s.locked===false && s.width>=5 && s.width<30 && s.layer===1 &&
      Math.hypot(s.x2-s.x1,s.y2-s.y1)>25) states.push(s);
}
states.sort((a,b)=>a.id.localeCompare(b.id));
if (!states.length) return {ok:false,reason:"NO_ELIGIBLE_LINE",lineCount:lines.length};
const target=states[0];
const before=await eda.pcb_Drc.checkDetailed({includeGroups:true});
const rules=await eda.pcb_Drc.getCurrentRuleConfiguration();
let changed=null, restored=null, current=null, err=null;
try {
  await eda.pcb_PrimitiveLine.modify(target.id,{lineWidth:0.1});
  const read=await eda.pcb_PrimitiveLine.get(target.id);
  current=await read.getState_LineWidth();
  changed=await eda.pcb_Drc.checkDetailed({includeGroups:true});
} catch(e) { err=String(e); }
finally {
  await eda.pcb_PrimitiveLine.modify(target.id,{lineWidth:target.width});
  const read=await eda.pcb_PrimitiveLine.get(target.id);
  const width=await read.getState_LineWidth();
  restored=await eda.pcb_Drc.checkDetailed({includeGroups:true});
  if (width!==target.width) return {ok:false,reason:"RESTORE_WIDTH_FAILED",width,target};
}
function simple(r) { return r ? {state:r.state,totalCount:r.totalCount,failedItems:r.failedItems,violations:r.violations} : null; }
return {ok:!err,target,current,before:simple(before),changed:simple(changed),restored:simple(restored),rules,err,lineCount:lines.length};
