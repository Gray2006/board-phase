# BoardPhase 修复与优化报告

## 1. 先看结论

**当前仅能核对保存的报告，候选文件尚未验证。**

- 检查引擎：EasyEDA。
- 检查提示：修复前 **4** 条 → 修复后 **3** 条（减少 1 条）。
- 试修 1 次：保留 1 次、回滚 0 次、未执行 0 次。
- 候选状态：仅有报告证据，候选副本文件缺失，无法核验当前文件。
- 原工程未被试修覆盖；修改只保留在待复核副本中。
- **不代表全板正确。** 检查提示包含错误、警告、库与环境提示等，并不是实际故障数量；不要直接投产。
- 尚未分级的提示：3 条。

## 2. 本次改了哪里

### 第 1 次 · 线宽调整 · 已保留修复

- 发现的问题：走线宽度低于规则要求
- 位置：图层编号：1；(3326.17575, -608.54175) mil。
- 修改前：**0.1 mil（0.00254 mm）**；试修值：**5 mil（0.127 mm）**；本次最终保留：**5 mil（0.127 mm）**。
- 引擎规则最低要求：0.127 mm。
- 为什么这样处理：原生记录采纳并重新打开复检。
- 验证：最终副本整体重开复检通过；没有独立的逐次复检快照。

## 3. 剩余问题及优化方案

先复核错误，再看其他提示。以下按引擎级别和类型汇总；完整位置见附录，不替代工程风险评估。

### 原理图/PCB 网表一致性 · 1 条
- 来源：PCB / 引擎未明确分级。
- 怎么处理：打开编辑器的 Import Changes 对比，核对原理图和 PCB 的实际差异；确认设计意图后同步，再重跑两侧 DRC。
- 位置：引擎未提供可定位信息。

### 器件库属性复核 · 1 条
- 来源：原理图 / 引擎未明确分级。
- 怎么处理：根据原理图位号及器件属性核对供应商编号和实际料号；确认不一致的字段再调整，重跑原理图 DRC。
- 位置：原理图页：P1；对象 ID：80ba8ad09409e0a9。

### 连接复核 · 1 条
- 来源：原理图 / 引擎未明确分级。
- 怎么处理：对照原理图、意图网表和引擎当前位置；排除有意未连接后处理，并重跑对应 DRC。
- 位置：原理图页：P1；对象 ID：797028f808678ef1-e18；对象 ID：80ba8ad09409e0a9-e9；另有 22 个对象，见技术附录。

## 4. 下一步

- 在原生 EDA 编辑器打开候选副本（若文件存在且已核验），按上述位置查看修复及剩余提示。
- 对照实际器件库、原理图、设计规则与制造约束，确认设计意图后处理剩余提示，再运行同样的检查。
- 通过检查仍需独立验证实际电气功能及制造条件。

## 5. 技术附录（供复核与 AI 使用）

以下为完整原始记录和证据标识，不需要逐行阅读才能理解结论。机器可直接读取 `repair-report.json`。

<details>
<summary>展开逐次修复的原始规则、参数、证据与排序记录</summary>

### 第 1 次：accepted\_candidate
- 规则：copperThickness1oz；操作：minimum\_width；目标 ID：00098704fda1815c。
- 原始参数：{"basis": "原生试修记录值", "before\_mil": 0.1, "minimum\_mm": 0.127, "retained": "trial", "trial\_mil": 5}
- 原始原因：原生记录采纳并重新打开复检
- 证据状态：aggregate\_recheck\_only；{"attempt\_file": "native-attempts.json"}
- drc / copperThickness1oz；级别：未单独提供；copperThickness1oz；位置与对象：图层编号：1；(3326.17575, -608.54175) mil / 对象 ID：00098704fda1815c；原始分类：Track Error；排除状态：null；优化建议：在引擎中定位走线，确认具体线宽规则、制造能力和空间约束，复查后才决定调整。

</details>

<details>
<summary>展开修复前全部原始检查记录（4 条）</summary>

- drc / copperThickness1oz；级别：未单独提供；copperThickness1oz；位置与对象：图层编号：1；(3326.17575, -608.54175) mil / 对象 ID：00098704fda1815c；原始分类：Track Error；排除状态：null；优化建议：在引擎中定位走线，确认具体线宽规则、制造能力和空间约束，复查后才决定调整。
- drc / Import Changes；级别：未单独提供；PCB and schematic netlist does not match. You can click on the rule name "Import Changes" to view the difference.；位置与对象：引擎未提供可定位信息；原始分类：Netlist Error；排除状态：null；优化建议：打开编辑器的 Import Changes 对比，核对原理图和 PCB 的实际差异；确认设计意图后同步，再重跑两侧 DRC。
- erc / ATTRMATCHCODE；级别：warn；引擎未提供额外说明；位置与对象：原理图页：P1；页标识：4eb6b3069cd84399；对象 ID：80ba8ad09409e0a9；原始分类：；排除状态：null；优化建议：根据原理图位号及器件属性核对供应商编号和实际料号；确认不一致的字段再调整，重跑原理图 DRC。
- erc / CHECKFLOATPIN；级别：warn；引擎未提供额外说明；位置与对象：原理图页：P1；页标识：4eb6b3069cd84399；对象 ID：797028f808678ef1-e18；对象 ID：80ba8ad09409e0a9-e9；对象 ID：80ba8ad09409e0a9-e13；对象 ID：80ba8ad09409e0a9-e17；对象 ID：80ba8ad09409e0a9-e45；对象 ID：80ba8ad09409e0a9-e49；对象 ID：80ba8ad09409e0a9-e53；对象 ID：80ba8ad09409e0a9-e57；对象 ID：80ba8ad09409e0a9-e61；对象 ID：80ba8ad09409e0a9-e65；对象 ID：80ba8ad09409e0a9-e69；对象 ID：80ba8ad09409e0a9-e77；对象 ID：80ba8ad09409e0a9-e121；对象 ID：80ba8ad09409e0a9-e125；对象 ID：80ba8ad09409e0a9-e157；对象 ID：80ba8ad09409e0a9-e161；对象 ID：80ba8ad09409e0a9-e177；对象 ID：80ba8ad09409e0a9-e181；对象 ID：80ba8ad09409e0a9-e185；对象 ID：80ba8ad09409e0a9-e189；对象 ID：f2c992dc5b7ea8dc-e41；对象 ID：f2c992dc5b7ea8dc-e45；对象 ID：68a6bd355bdd35c8-e12；对象 ID：68a6bd355bdd35c8-e36；原始分类：；排除状态：null；优化建议：对照原理图、意图网表和引擎当前位置；排除有意未连接后处理，并重跑对应 DRC。

</details>

<details>
<summary>展开修复后全部剩余记录与精确位置（3 条）</summary>

- drc / Import Changes；级别：未单独提供；PCB and schematic netlist does not match. You can click on the rule name "Import Changes" to view the difference.；位置与对象：引擎未提供可定位信息；原始分类：Netlist Error；排除状态：null；优化建议：打开编辑器的 Import Changes 对比，核对原理图和 PCB 的实际差异；确认设计意图后同步，再重跑两侧 DRC。
- erc / ATTRMATCHCODE；级别：warn；引擎未提供额外说明；位置与对象：原理图页：P1；页标识：4eb6b3069cd84399；对象 ID：80ba8ad09409e0a9；原始分类：；排除状态：null；优化建议：根据原理图位号及器件属性核对供应商编号和实际料号；确认不一致的字段再调整，重跑原理图 DRC。
- erc / CHECKFLOATPIN；级别：warn；引擎未提供额外说明；位置与对象：原理图页：P1；页标识：4eb6b3069cd84399；对象 ID：797028f808678ef1-e18；对象 ID：80ba8ad09409e0a9-e9；对象 ID：80ba8ad09409e0a9-e13；对象 ID：80ba8ad09409e0a9-e17；对象 ID：80ba8ad09409e0a9-e45；对象 ID：80ba8ad09409e0a9-e49；对象 ID：80ba8ad09409e0a9-e53；对象 ID：80ba8ad09409e0a9-e57；对象 ID：80ba8ad09409e0a9-e61；对象 ID：80ba8ad09409e0a9-e65；对象 ID：80ba8ad09409e0a9-e69；对象 ID：80ba8ad09409e0a9-e77；对象 ID：80ba8ad09409e0a9-e121；对象 ID：80ba8ad09409e0a9-e125；对象 ID：80ba8ad09409e0a9-e157；对象 ID：80ba8ad09409e0a9-e161；对象 ID：80ba8ad09409e0a9-e177；对象 ID：80ba8ad09409e0a9-e181；对象 ID：80ba8ad09409e0a9-e185；对象 ID：80ba8ad09409e0a9-e189；对象 ID：f2c992dc5b7ea8dc-e41；对象 ID：f2c992dc5b7ea8dc-e45；对象 ID：68a6bd355bdd35c8-e12；对象 ID：68a6bd355bdd35c8-e36；原始分类：；排除状态：null；优化建议：对照原理图、意图网表和引擎当前位置；排除有意未连接后处理，并重跑对应 DRC。

</details>

<details>
<summary>展开证据来源与范围限制</summary>

- 原始证据：{"after": \["after/pcb-drc.json", "after/sch-drc.json"\], "before": \["before/pcb-drc.json", "before/sch-drc.json"\], "netlist\_unchanged": true, "stackup\_unchanged": true}
- 原生 EasyEDA 仅提供逐次日志，独立重检覆盖整体最终副本，不具备逐次试修、回滚的独立 DRC 快照。
- 原生输出未签名，不能离线证明记录确由引擎产生或未被整体重写。
- 候选工程文件或清单缺失；仅核对保存的报告证据，未验证当前候选文件。
- 只验证保存的证据间一致性，未重新执行引擎，哈希并非数字签名。
- 判词减少不等于电路正确；原理图设计意图、实际电气性能、阻抗、热、EMC、制造与实物均须独立验证。
- 含排除项或忽略规则的检查不能当成全板无误。候选须工程师确认，不覆盖原工程。
- DRC：PCB 设计规则检查；ERC：原理图电气规则检查；对象 ID 是编辑器中定位对象的标识。
- mil 是英制长度单位；1 mil = 0.0254 mm。坐标保留原引擎单位及原点。

</details>
