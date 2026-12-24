// 在嘉立创EDA 编辑器命令空间里跑，取结构化网表。
//
// 为什么需要它
// ------------
// 板相原本从 `PAD_NET` 反推连接关系。那能work，但有两个短板：
//   1. 原理图侧的网络只能看到「存在」，看不到它连了哪些器件
//   2. `PAD_NET` 只覆盖 PCB 已布局的器件，原理图里有、PCB 里还没摆的会丢
// 引擎自己的网表是权威来源，用它补上这两块。
//
// 用法：
//   lceda-pro invoke --session <id> --code-file scripts/collect_netlist.js
//
// ⚠️ 实测踩过的两个坑
// ------------------
// 1. `--code` / `--code-file` 的内容是**函数体**，不是完整脚本。直接写语句 + return。
// 2. **必须先把原理图页激活**，否则 `sch_Netlist.getNetlist` 返回空字符串。
//    在 PCB 画布上取网表拿到的是空串，不是报错——静默失败，很容易误判成
//    「这个工程没有网表」。所以这里先 openDocument + activateDocument 切到原理图。
//
// 格式选择（依据 `lceda-pro doc api --class-name SCH_Netlist --method-name getNetlist`）
// ------------------------------------------------------------------------------------
// - 默认 `JLCEDA` 返回 JSON，连接关系在 `components[].pins`，**没有顶层 nets**
// - 要「按网络分组」就显式传 `Protel2`
// - `type` 必须是枚举**值**（'Protel2'）而不是成员名（'PROTEL2'），否则抛
//   SYS_ApiError INVALID_PARAM
//
// 两种都取：JLCEDA 拿器件清单与引脚，Protel2 拿按网络分组的文本。两份互相校验。

const out = { ok: true, netlist: {}, errors: [] };

// ---- 1. 确保原理图页激活 ----
const pages = await eda.dmt_Schematic.getAllSchematicPagesInfo();
if (!pages || pages.length === 0) {
  return {
    ok: false,
    reason: "NO_SCH",
    detail: "工程里没有原理图页，取不到网表",
    value: null,
  };
}

const wantUuid = __CLI__.args && __CLI__.args.sheetUuid;
const target = wantUuid ? pages.find((p) => p.uuid === wantUuid) || pages[0] : pages[0];

const tabId = await eda.dmt_EditorControl.openDocument(target.uuid);
if (tabId) {
  await eda.dmt_EditorControl.activateDocument(tabId);
}

// ---- 2. JLCEDA 格式：JSON，含 components[].pins ----
try {
  const text = await eda.sch_Netlist.getNetlist("JLCEDA");
  if (typeof text === "string" && text.trim()) {
    try {
      out.netlist.jlcEda = JSON.parse(text);
    } catch (parseErr) {
      out.errors.push("JLCEDA 网表不是合法 JSON：" + String(parseErr));
    }
  } else {
    out.errors.push("JLCEDA 网表为空");
  }
} catch (err) {
  out.errors.push("取 JLCEDA 网表失败：" + String((err && err.message) || err));
}

// ---- 3. Protel2 格式：按网络分组的文本网表 ----
try {
  const text = await eda.sch_Netlist.getNetlist("Protel2");
  if (typeof text === "string" && text.trim()) {
    out.netlist.protel2 = text;
  } else {
    out.errors.push("Protel2 网表为空");
  }
} catch (err) {
  out.errors.push("取 Protel2 网表失败：" + String((err && err.message) || err));
}

// ---- 4. 业务层自检：两份都空就是没拿到 ----
const hasAny = Boolean(out.netlist.jlcEda) || Boolean(out.netlist.protel2);
if (!hasAny) {
  return {
    ok: false,
    reason: "NO_NETLIST",
    detail: out.errors.join(" / "),
    sheet: { uuid: target.uuid },
    value: null,
  };
}

out.sheet = { uuid: target.uuid };
return out;
