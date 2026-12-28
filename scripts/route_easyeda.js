const pcbs = await eda.dmt_Pcb.getAllPcbsInfo();
if (!Array.isArray(pcbs) || pcbs.length !== 1) return {ok:false,reason:"NEED_SINGLE_PCB"};
const tab = await eda.dmt_EditorControl.openDocument(pcbs[0].uuid);
if (!tab || !(await eda.dmt_EditorControl.waitForDocumentReady(tab))) return {ok:false,reason:"PCB_NOT_READY"};
await eda.dmt_EditorControl.activateDocument(tab);

function canon(x) {
  if (Array.isArray(x)) return x.map(canon);
  if (x && typeof x==="object") {
    const o={}; for (const k of Object.keys(x).sort()) o[k]=canon(x[k]); return o;
  }
  return x;
}
const stable=x=>JSON.stringify(canon(x));
function observation(row) {
  // Native globalIndex is generated anew every check, even for identical rows.
  const {globalIndex,...rest}=row;
  return stable(rest);
}
function bag(rows) {
  const m=new Map();
  for (const r of rows) {const k=observation(r);m.set(k,(m.get(k)||0)+1);}
  return m;
}
function subset(a,b) {for (const [k,n] of a) if((b.get(k)||0)<n)return false;return true;}
async function fresh() {
  const r=await eda.pcb_Drc.checkDetailed({includeGroups:true});
  if (!r || !["passed","failed"].includes(r.state) || r.failedItems!==0 ||
      !Array.isArray(r.violations) || r.totalCount!==r.violations.length ||
      r.violations.some(x=>!x||typeof x.ruleName!=="string"||typeof x.errorType!=="string"))
    throw Error("INCOMPLETE_NATIVE_DRC");
  return r;
}
async function lineState(l) {
  return {id:await l.getState_PrimitiveId(),net:await l.getState_Net(),layer:await l.getState_Layer(),
          width:await l.getState_LineWidth(),locked:await l.getState_PrimitiveLock(),
          x1:await l.getState_StartX(),y1:await l.getState_StartY(),x2:await l.getState_EndX(),y2:await l.getState_EndY()};
}
async function lines() {
  const all=await eda.pcb_PrimitiveLine.getAll();
  if(!Array.isArray(all))throw Error("MISSING_LINE_SNAPSHOT");
  const map=new Map();
  for(const l of all){
    const s=await lineState(l);
    if(!s.id||map.has(s.id)||![s.width,s.x1,s.y1,s.x2,s.y2].every(Number.isFinite))throw Error("INVALID_LINE_SNAPSHOT");
    map.set(s.id,s);
  }
  return map;
}
function equalLines(a,b) {
  if(a.size!==b.size)return false;
  for(const [id,v] of a)if(!b.has(id)||stable(v)!==stable(b.get(id)))return false;
  return true;
}
async function config() {
  const rule=await eda.pcb_Drc.getCurrentRuleConfiguration();
  const net=await eda.pcb_Drc.getNetRules();
  const rawPairs=await eda.pcb_Drc.getAllDifferentialPairs();
  if(!rule||!rule.config||!Array.isArray(net)||!rawPairs||typeof rawPairs!=="object")throw Error("MISSING_RULE_CONFIG");
  const pairs=Array.isArray(rawPairs)?rawPairs:Object.values(rawPairs);
  return {rule,net,pairs};
}
// Only invoked on the isolated working copy.
const p=__CLI__.args;
if(!p || typeof p.net!=="string" || !p.net || !Number.isInteger(p.layer) ||
   !Number.isFinite(p.width) || p.width<1.9684 || p.width>78.7402 ||
   !Array.isArray(p.points) || p.points.length<2 || p.points.length>65 ||
   !p.points.every(a=>Array.isArray(a)&&a.length===2&&a.every(Number.isFinite)) ||
   !Array.isArray(p.pads) || p.pads.length!==2) throw Error("INVALID_ROUTE");
const stack=p.stack || p.points.map(()=>p.layer);
if(stack.length!==p.points.length||!stack.every(l=>Number.isInteger(l)&&l>0&&l<=46&&(l<=2||l>=15)))throw Error("BAD_LAYER");
const viaIDs=new Set();
const keys=new Set(p.pads);
for(const pad of p.pads){
  const [,component,,local]=pad.split(":");
  keys.add(component+local);
}
const target=r=>r.errorType==="No Connection"&&(keys.has(r.obj1)||keys.has(r.obj2));
const rules=await config(), base=await lines(), before=(await fresh()).violations;
if(!before.some(target) || rules.pairs.some(x=>stable(x).includes(JSON.stringify(p.net))) ||
   rules.net.some(x=>x.type==="equalLengthGroup"&&stable(x).includes(JSON.stringify(p.net))) ||
   [...base.values()].some(x=>x.net===p.net)) return {ok:false,reason:"UNSUPPORTED_NET"};
const ids=[];
try {
  for(let i=1;i<p.points.length;i++){
    const via=stack[i]!==stack[i-1];
    if(via&&(stable(p.points[i])!==stable(p.points[i-1])||p.drill!==12||p.diameter!==23.622))throw Error("BAD_VIA");
    const line=via ? await eda.pcb_PrimitiveVia.create(p.net,...p.points[i],p.drill,p.diameter)
      : await eda.pcb_PrimitiveLine.create(p.net,stack[i],...p.points[i-1],...p.points[i],p.width,false);
    const id=await line.getState_PrimitiveId();
    if(!id||base.has(id)||ids.includes(id))throw Error("INVALID_NEW_ID");
    ids.push(id); if(via)viaIDs.add(id);
  }
  if(viaIDs.size) await eda.pcb_PrimitivePour.rebuildAllCopperRegions();
  const after=(await fresh()).violations, current=await lines();
  for(const id of ids) if(!viaIDs.has(id)&&!current.delete(id))throw Error("MISSING_LINE");
  if(!equalLines(current,base)||stable(await config())!==stable(rules)||
     after.some(target)||!subset(bag(after),bag(before)))throw Error("DRC_OR_STATE_CHANGED "+JSON.stringify(after.filter(r=>target(r)||!bag(before).has(observation(r))).slice(0,2)));
  if(!(await eda.pcb_Document.save()))throw Error("SAVE_FAILED");
  return {ok:true,ids};
} catch(err) {
  for(const id of ids.reverse())await (viaIDs.has(id)?eda.pcb_PrimitiveVia:eda.pcb_PrimitiveLine).delete(id);
  if(viaIDs.size) await eda.pcb_PrimitivePour.rebuildAllCopperRegions();
  const restored=bag((await fresh()).violations);
  return {ok:false,reason:String(err),restored:equalLines(base,await lines())&&
    subset(restored,bag(before))&&subset(bag(before),restored)&&stable(rules)===stable(await config())};
}
