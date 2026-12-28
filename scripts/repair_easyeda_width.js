// Only on an isolated project copy. No writes to rules or connectivity.
// Tested API: EasyEDA Pro 4.1.140, PCB_Drc + PCB_PrimitiveLine.
const maxAttempts = Math.max(1, Math.min(8, Number(__CLI__.args && __CLI__.args.maxAttempts) || 4));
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
function targetFor(v,map,rules) {
  // Deliberately limited to an actual top-layer Track Error with a single line.
  // Do not guess the DRC minDistance field's units or the rule from a model.
  if(v.errorType!=="Track Error"||!v.obj1||v.obj2||!Array.isArray(v.layerIds)||
     v.layerIds.length!==1||v.layerIds[0]!==1) return null;
  const l=map.get(v.obj1);
  if(!l||l.layer!==1||l.locked!==false||!l.net||l.width<=0) return null;
  // Differential-pair and equal-length group constraints are outside this
  // repair policy. Recursively check group entries for the target net.
  if(rules.pairs.some(p=>stable(p).includes(JSON.stringify(l.net))) ||
     rules.net.some(n=>n.type==="equalLengthGroup"&&stable(n).includes(JSON.stringify(l.net)))) return null;
  const rule=rules.rule.config?.Physics?.Track?.[v.ruleName];
  if(!rule||rule.unit!=="mm"||rule.form?.status!==1||!rule.form.data) return null;
  const t=rule.form.data["1"];
  if(!t||typeof t.minValue!=="number"||typeof t.maxValue!=="number"||
     !Number.isFinite(t.minValue)||!Number.isFinite(t.maxValue))return null;
  // Native line width uses mil; the configuration explicitly declares mm.
  const exact=t.minValue/0.0254;
  const rounded=Math.ceil((exact-1e-9)*1000)/1000;
  if(!(rounded>l.width&&rounded<=1/0.0254&&rounded*0.0254<=t.maxValue+1e-9))return null;
  return {uuid:l.id,rule:v.ruleName,beforeMil:l.width,afterMil:rounded,minMm:t.minValue};
}
let baseline=await fresh(), state=await lines(), rules=await config();
const init=baseline;
const tried=new Set(), attempts=[];
for(let i=0;i<maxAttempts;i++){
  const options=baseline.violations.map(v=>targetFor(v,state,rules)).filter(Boolean);
  if (__CLI__.args && __CLI__.args.minimal === true)
    options.sort((a,b)=>(a.afterMil-a.beforeMil)-(b.afterMil-b.beforeMil));
  if (__CLI__.args && __CLI__.args.reverse === true) options.reverse();
  const plan=options.find(p=>p&&!tried.has(p.uuid));
  if(!plan)break;
  tried.add(plan.uuid);
  const entry={...plan,status:"rolled_back"};
  attempts.push(entry);
  const beforeObs=bag(baseline.violations);
  const expected=new Map(state);
  expected.set(plan.uuid,{...state.get(plan.uuid),width:plan.afterMil});
  let candidate=null, next=null, nextRules=null;
  try {
    await eda.pcb_PrimitiveLine.modify(plan.uuid,{lineWidth:plan.afterMil});
    candidate=await fresh();
    next=await lines();
    nextRules=await config();
    if(!equalLines(expected,next))throw Error("LINE_INVARIANT_CHANGED");
    if(stable(nextRules)!==stable(rules))throw Error("RULE_CONFIGURATION_CHANGED");
    if(!subset(bag(candidate.violations),beforeObs))throw Error("NEW_OR_CHANGED_DRC_OBSERVATION");
    if(candidate.violations.some(r=>r.obj1===plan.uuid&&r.errorType==="Track Error"&&r.ruleName===plan.rule))
      throw Error("TARGET_DRC_NOT_CLEARED");
    entry.status="accepted_candidate";
    baseline=candidate;
    state=next;
    rules=nextRules;
  }catch(e){
    entry.reason=String(e);
    await eda.pcb_PrimitiveLine.modify(plan.uuid,{lineWidth:plan.beforeMil});
    const back=await fresh(), backLines=await lines(), backRules=await config();
    if(!equalLines(state,backLines)||stable(backRules)!==stable(rules)||
       !subset(bag(back.violations),beforeObs)||!subset(beforeObs,bag(back.violations)))
      return {ok:false,reason:"ROLLBACK_NOT_VERIFIED",attempts};
    baseline=back;
  }
}
if(attempts.some(a=>a.status==="accepted_candidate")&&!(await eda.pcb_Document.save()))
  return {ok:false,reason:"SAVE_FAILED",attempts};
return {ok:true,attempts,beforeCount:init.totalCount,afterCount:baseline.totalCount,
        lineCount:state.size,ruleConfigUnchanged:true,allAcceptedLineChangesBounded:true};
