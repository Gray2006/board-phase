// 在嘉立创EDA 编辑器命令空间里跑，取一份完整 DRC 结果。
//
// 用法：
//   lceda-pro invoke --session <id> --code-file scripts/collect_drc.js
//
// ⚠️ 两个实测踩过的坑，写在这里免得重犯
// ------------------------------------
// 1. `--code` / `--code-file` 的内容是**函数体**，不是完整脚本。
//    写 `function run() {...}` 不会被执行，返回值是 null。要直接写语句 + `return`，
//    顶层可以用 await。
// 2. `pcb_Drc.checkDetailed` 只能在 **PCB 画布处于激活状态**时调用，否则报
//    「指定的主题消息在对应的画布内没有相关订阅」。所以必须先 openDocument 打开
//    PCB、再 activateDocument 切过去，等画布就绪后才查。
//
// DRC 结果的语义（依据 `lceda-pro doc api --class-name PCB_Drc`）
// -------------------------------------------------------------
// `checkDetailed` 是 beta，且「存在检查失败的规则时会抛 INCOMPLETE_RESULT」。
// 抛错不等于板子有问题，也不等于板子没问题——是「这次没查完」。
// 所以 catch 之后仍要返回结果，只是把 state 标成 incomplete，绝不伪装成通过。

const drc = eda.pcb_Drc;

// ---- 1. 确保 PCB 画布激活 ----
const pcbs = await eda.dmt_Pcb.getAllPcbsInfo();
if (!pcbs || pcbs.length === 0) {
  return {
    ok: false,
    partial: false,
    reason: "NO_PCB",
    detail: "工程里没有 PCB 文档，无法做板级 DRC",
    value: { state: "notChecked", totalCount: 0, failedItems: 0, violations: [] },
  };
}

// 打开第一块 PCB 并激活。多板工程里这是其中一块——具体用哪块，让调用方传
// __CLI__.args.pcbUuid 指定；没指定就用第一块，并在返回里写清用了哪块。
const wantUuid = __CLI__.args && __CLI__.args.pcbUuid;
const target = wantUuid
  ? pcbs.find((p) => p.uuid === wantUuid) || pcbs[0]
  : pcbs[0];

const tabId = await eda.dmt_EditorControl.openDocument(target.uuid);
if (tabId) {
  await eda.dmt_EditorControl.activateDocument(tabId);
}

// ---- 2. 读缓存或重查 ----
// Default to an actual fresh engine check; explicit fresh:false is cache-only preference.
const wantFresh = !(__CLI__.args && __CLI__.args.fresh === false);

let result = null;
let source = "";

if (!wantFresh) {
  try {
    const cached = await drc.getDrcResult();
    if (cached && cached.state && cached.state !== "notChecked") {
      result = cached;
      source = "getDrcResult";
    }
  } catch (err) {
    // 缓存读不到不算错，接着走重查。
  }
}

if (!result) {
  try {
    result = await drc.checkDetailed({ includeGroups: true });
    source = "checkDetailed";
  } catch (err) {
    const message = String((err && err.message) || err || "");
    let partial = null;
    try {
      partial = await drc.getDrcResult();
    } catch (inner) {
      partial = null;
    }
    return {
      ok: false,
      partial: Boolean(partial),
      reason: "INCOMPLETE_RESULT",
      detail: message,
      pcb: { uuid: target.uuid, title: target.title },
      value: partial
        ? Object.assign({}, partial, { state: "incomplete" })
        : { state: "incomplete", totalCount: 0, failedItems: 0, violations: [] },
    };
  }
}

// ---- 3. 业务层自检 ----
// ok:true 只说明代码跑了，不代表检查成功。把「没查完」明确标出来。
const state = String((result && result.state) || "");
const failedItems = Number((result && result.failedItems) || 0);
const complete = failedItems === 0 && state !== "incomplete" && state !== "checking";

return {
  ok: true,
  source: source,
  complete: complete,
  pcb: { uuid: target.uuid, title: target.title },
  value: result,
};
