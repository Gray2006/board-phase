// 在嘉立创EDA 编辑器命令空间里跑，取原理图侧 DRC（**逐页**）。
//
// 与 PCB 侧的区别
// ---------------
// `pcb_Drc` 查的是「板子做得对不对」（间距、丝印、未布线），
// `sch_Drc` 查的是「原理图画得对不对」（悬空引脚、位号重复、引脚方向冲突）。
// 两者是两套规则、两套返回结构，不能混用一个解析器。
//
// ⚠️ 必须逐页检查
// ----------------
// `sch_Drc.check` **只查当前激活的那一页**。多页工程只查第一页就交差，会漏掉
// 其余页上的全部问题——`passed:true` 看起来像「原理图没问题」，其实只是
// 「第一页没问题」。这是本脚本最初犯的错，实测官方样例有 3 页才发现。
//
// 用法：
//   lceda-pro invoke --session <id> --code-file scripts/collect_sch_drc.js
//
// 实测要点（依据 `doc api --class-name SCH_Drc --method-name check`）
// -------------------------------------------------------------------
// 1. `includeVerboseError=true` 才返回违规**数组**；`false` 直接返回布尔门禁值。
//    布尔模式下 `strict=true` 时 **warning 也算不通过**，所以「只有 warning 却返回
//    false」是预期行为，不是缺陷。要区分级别必须用详细模式。
// 2. 刚用 Source API 写过之后要 `waitForAllDocsConsistent` 等画布落稳。
// 3. `rule` 是规则 key（`CHECKFLOATPIN` / `IRRREFDES` / `IN-IN`），不是人类可读
//    名称——在 Python 侧映射，不能就地"翻译"后丢掉原值。

const out = {
  ok: true,
  sheets: [],
  violations: [],
  errors: [],
  allPassed: null,
  sheetCount: 0,
};

const pages = await eda.dmt_Schematic.getAllSchematicPagesInfo();
if (!pages || pages.length === 0) {
  return { ok: false, reason: "NO_SCH", detail: "工程里没有原理图页", value: null };
}

out.sheetCount = pages.length;
const wantUuid = __CLI__.args && __CLI__.args.sheetUuid;
const targets = wantUuid ? pages.filter((p) => p.uuid === wantUuid) : pages;
if (targets.length === 0) {
  return {
    ok: false,
    reason: "SHEET_NOT_FOUND",
    detail: "指定的原理图页不存在：" + wantUuid,
    value: null,
  };
}

let allPassed = true;

for (const page of targets) {
  const entry = { uuid: page.uuid, name: page.name || "", violations: 0, passed: null };

  try {
    const tabId = await eda.dmt_EditorControl.openDocument(page.uuid);
    if (!tabId) {
      entry.error = "打不开这一页";
      out.errors.push(entry.uuid + "：打不开这一页");
      out.sheets.push(entry);
      continue;
    }
    await eda.dmt_EditorControl.activateDocument(tabId);
    await eda.dmt_EditorControl.waitForDocumentReady(tabId).catch(() => false);

    try {
      await eda.sch_Document.waitForAllDocsConsistent();
    } catch (err) {
      // 不存在或超时都不致命，记一笔继续
      out.errors.push(
        entry.uuid + "：waitForAllDocsConsistent 不可用 " + String((err && err.message) || err)
      );
    }

    // 详细模式：strict=true（warning 也判不通过）、不弹 UI、要详细条目
    const raw = await eda.sch_Drc.check(true, false, true);

    if (Array.isArray(raw)) {
      for (const item of raw) {
        if (typeof item === "string") {
          out.violations.push({
            sheetUuid: page.uuid,
            sheetName: entry.name,
            type: "error",
            rule: "UNKNOWN",
            primitives: [],
            note: item,
          });
        } else {
          out.violations.push({
            sheetUuid: page.uuid,
            sheetName: entry.name,
            type: item.type,
            rule: item.rule,
            primitives: item.primitives || [],
            net: item.net,
          });
        }
      }
      entry.violations = raw.length;
    } else if (raw === true || raw === false) {
      // 详细模式返回布尔：与文档不符，如实记，不猜
      out.errors.push(entry.uuid + "：详细模式返回布尔而不是数组 " + String(raw));
      entry.passed = raw;
    } else {
      out.errors.push(entry.uuid + "：详细模式返回认不出的类型 " + typeof raw);
    }

    // 布尔门禁：交叉校验，也用来确认这一页真的被检查了
    try {
      const passed = await eda.sch_Drc.check(true, false, false);
      entry.passed = passed;
      if (!passed) allPassed = false;
      if (passed && entry.violations > 0) {
        out.errors.push(
          entry.uuid + "：门禁通过但详细模式报了 " + entry.violations + " 条"
        );
      }
    } catch (err) {
      out.errors.push(entry.uuid + "：布尔门禁调用失败 " + String((err && err.message) || err));
    }
  } catch (err) {
    entry.error = String((err && err.message) || err);
    out.errors.push(entry.uuid + "：" + entry.error);
  }

  out.sheets.push(entry);
}

out.allPassed = allPassed;

// 自检：一页都没查成，就是没拿到数据，别返回一个空的 ok
if (out.sheets.length > 0 && out.sheets.every((s) => s.error)) {
  return {
    ok: false,
    reason: "ALL_SHEETS_FAILED",
    detail: out.errors.join(" / "),
    value: null,
  };
}

return out;
