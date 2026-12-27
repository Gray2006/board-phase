// 在嘉立创EDA 编辑器命令空间里跑，取一份 PCB 物理叠层。
//
// 用法：
//   lceda-pro invoke --session <id> --code-file scripts/collect_stackup.js
//
// 为什么值得单独取这一份
// --------------------
// 叠层是板相之前完全没有的一层事实：板厚、铜厚、介质材料、介电常数、损耗角。
// 它决定了「这块板是什么类型的板」——两层的普通板与四层带阻抗控制的板，
// 同一个「走线太长」的判断含义完全不同。没有这一层，五个视角读的是连接关系，
// 读不出「这块板在物理上做不做得出来」。
//
// ⚠️ 实测踩过的坑
// --------------
// 1. `pcb_Layer.getStackup` 必须在 **PCB 画布激活** 时调用。否则报
//    「扩展 API 不可用（extensionApi.PCB_Layer.getStackup）：指定的主题消息在
//    对应的画布内没有相关订阅」——这个错误看着像接口不存在，其实只是画布没切。
// 2. `getAllLayers` 在 PCB 未加载时返回 null，直接 .map 会抛
//    「Cannot read properties of null」。
// 3. 叠层里的 `kind` 有 copper / dielectric / other 三类。丝印、阻焊、锡膏是
//    "other"，厚度对信号完整性无意义（丝印 0 厚），统计铜层与介质层时要把它们分开。
// 4. 🔴 单位**不固定**，必须读 `stackup.unit` 再换算。实测双面板返回
//    `unit:"mil"`：铜厚 1.379、介质 59.449、合计 62.994 —— 那是 1.6mm 标准板。
//    我第一版按微米除以 1000 算，得到「板厚 0.063」，差 25 倍。
//    这种错最危险：数字看着像真的，谁会怀疑 0.063 不像板厚。

const out = { ok: true };

// ---- 1. 确保 PCB 画布激活 ----
const pcbs = await eda.dmt_Pcb.getAllPcbsInfo();
if (!pcbs || pcbs.length === 0) {
  return {
    ok: false,
    partial: false,
    reason: "NO_PCB",
    detail: "工程里没有 PCB 文档，读不到叠层",
    value: { ok: false, reason: "NO_PCB", stackup: null, layers: [] },
  };
}

const wantUuid = __CLI__.args && __CLI__.args.pcbUuid;
const target = wantUuid ? pcbs.find((p) => p.uuid === wantUuid) || pcbs[0] : pcbs[0];

const tabId = await eda.dmt_EditorControl.openDocument(target.uuid);
if (tabId) {
  await eda.dmt_EditorControl.activateDocument(tabId);
}

// ---- 2. 读叠层 ----
let stackup = null;
let stackupError = "";
try {
  stackup = await eda.pcb_Layer.getStackup();
} catch (err) {
  stackupError = String((err && err.message) || err);
}

// ---- 3. 读图层清单（叠层失败时的退路） ----
let layers = [];
let layersError = "";
try {
  const raw = await eda.pcb_Layer.getAllLayers();
  if (Array.isArray(raw)) layers = raw;
} catch (err) {
  layersError = String((err && err.message) || err);
}

if (!stackup && layers.length === 0) {
  return {
    ok: false,
    partial: false,
    reason: "NO_STACKUP",
    detail: stackupError || layersError || "叠层与图层都读不到",
    value: { ok: false, reason: "NO_STACKUP", stackup: null, layers: [] },
  };
}

// ---- 4. 归类与换算 ----
// 🔴 单位从 `stackup.unit` 读，不假设。
// 千分尺（mil）与毫米（mm）与微米（um）都见过，按实际单位换。
const UNIT_TO_MM = {
  mm: 1,
  millimeter: 1,
  millimeters: 1,
  毫米: 1,
  mil: 0.0254,
  mils: 0.0254,
  um: 0.001,
  micrometer: 0.001,
  micrometers: 0.001,
  微米: 0.001,
  inch: 25.4,
  in: 25.4,
};

const rawUnit = stackup && stackup.unit ? String(stackup.unit).trim().toLowerCase() : "";
const unitFactor = UNIT_TO_MM[rawUnit];
// 认不出单位就报错，绝不猜。猜错会让板厚差几个数量级，而数字看着很像真的。
const unitKnown = typeof unitFactor === "number";

function toMm(value) {
  if (value === null || value === undefined || value === "") return null;
  const num = Number(value);
  if (!Number.isFinite(num)) return null;
  if (!unitKnown) return null;
  return Math.round(num * unitFactor * 1000000) / 1000000;
}

const rawLayers = (stackup && Array.isArray(stackup.layers)) ? stackup.layers : [];

const normalized = rawLayers.map((layer) => ({
  name: String(layer.layerName || ""),
  type: String(layer.layerType || ""),
  kind: String(layer.kind || ""),
  material: layer.material === null || layer.material === undefined ? "" : String(layer.material),
  thickness: toMm(layer.thickness),
  // Preserve the actual raw numeric value and its unit; thicknessUm is a
  // historical misnamed alias (it has always held the source unit).
  rawThickness: layer.thickness === null || layer.thickness === undefined || layer.thickness === "" || !Number.isFinite(Number(layer.thickness)) ? null : Number(layer.thickness),
  thicknessUm: Number(layer.thickness) || 0,
  permittivity: Number(layer.permittivity) || 0,
  lossTangent: Number(layer.lossTangent) || 0,
  zIndex: Number(layer.zIndex) || 0,
}));

// zIndex 排序：接口约定按从顶层到底层
normalized.sort((a, b) => a.zIndex - b.zIndex);

const copper = normalized.filter((l) => l.kind === "copper");
const dielectric = normalized.filter((l) => l.kind === "dielectric");

// 只有真正带电气属性的层才算进厚度合计。丝印/阻焊/锡膏不算——
// 它们厚度为 0 或对信号无意义，混进来会让「板厚」虚高。
const physical = normalized.filter((l) => l.kind === "copper" || l.kind === "dielectric");
const computedThickness = unitKnown && physical.every((l) => l.rawThickness !== null)
  ? physical.reduce((sum, l) => sum + l.rawThickness * unitFactor, 0)
  : null;

const stackupReport = {
  // 原始合计（编辑器自己算的）
  totalThickness: stackup ? toMm(stackup.totalThickness) : null,
  rawTotalThickness: stackup && stackup.totalThickness !== null && stackup.totalThickness !== undefined && stackup.totalThickness !== "" && Number.isFinite(Number(stackup.totalThickness)) ? Number(stackup.totalThickness) : null,
  // Sum raw physical values before rounding; retain the source unit above.
  computedThickness: computedThickness === null ? null : Math.round(computedThickness * 1000000) / 1000000,
  unit: stackup ? String(stackup.unit || "") : "",
  unitKnown: unitKnown,
  copperLayerCount: copper.length,
  dielectricLayerCount: dielectric.length,
  // 板类型：两层 / 四层 / 更多。这个数字决定了很多判据的含义
  boardClass:
    copper.length <= 2 ? "two-layer" : copper.length <= 4 ? "four-layer" : "multi-layer",
  hasImpedanceData: dielectric.some((l) => (l.permittivity || 0) > 0),
  materials: [...new Set(dielectric.map((l) => l.material).filter(Boolean))],
  layers: normalized,
};

return {
  ok: true,
  partial: Boolean(stackupError),
  detail: stackupError,
  value: {
    ok: true,
    pcbUuid: target.uuid,
    pcbName: String(target.name || ""),
    stackup: stackupReport,
    // 🔴 不再把 `getAllLayers` 的 260 条原样带出。
    //
    // 那些是**编辑器界面状态**：颜色、半透明值、锁定、显示模式。实测一块
    // 双层板就 82KB，而真正的叠层只有 9 层——9 条有用数据混在 260 条
    // 无关数据里，体积差 96%。
    //
    // 而且它不属于「板的事实」。板的事实是铜多厚、介质什么材料、几层，
    // 这些 `stackup` 里都有。界面配色不是。
    //
    // 只留一份极简清单：有哪些层、各是什么类型。够判断「这块板有哪些层」，
    // 不带任何 UI 属性。
    layerNames: (layers.length ? layers : normalized).map((layer) => ({
      name: String(layer.name || layer.layerName || ""),
      type: String(layer.type || layer.layerType || ""),
    })),
  },
};
