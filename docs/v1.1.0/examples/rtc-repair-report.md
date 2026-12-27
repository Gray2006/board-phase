# BoardPhase 修复与优化报告

## 1. 先看结论

**已保留 1 次修复，仍需复核剩余检查提示。**

- 检查引擎：KiCad。
- 检查提示：修复前 **10** 条 → 修复后 **9** 条（减少 1 条）。
- 试修 1 次：保留 1 次、回滚 0 次、未执行 0 次。
- 候选状态：候选副本文件完整，与已核验记录一致。
- 原工程未被试修覆盖；修改只保留在待复核副本中。
- **不代表全板正确。** 检查提示包含错误、警告、库与环境提示等，并不是实际故障数量；不要直接投产。
- 剩余警告：7 条。
- 剩余已排除：2 条。
- 其中 7 条为库或环境相关提示，不能仅凭这些提示判断电路损坏。

## 2. 本次改了哪里

### 第 1 次 · 线宽调整 · 已保留修复

- 发现的问题：走线宽度低于规则要求
- 位置：网络 /32KHZ（顶层铜）走线 / (152.3, 109.15) mm。
- 修改前：**0.0001 mm**；试修值：**0.1500 mm**；本次最终保留：**0.1500 mm**。
- 引擎报告的最低线宽要求：0.1500 mm。
- 为什么这样处理：试修通过原生引擎的前后对比，允许保留在候选副本。
- 验证：本次试修的前后引擎证据一致。
- 本次试修复检：消失 1 条提示，新增 0 条提示。

## 3. 剩余问题及优化方案

先复核错误，再看其他提示。以下按引擎级别和类型汇总；完整位置见附录，不替代工程风险评估。

### 封装与当前器件库不一致 · 5 条
- 来源：PCB / 警告。
- 怎么处理：核对对应库版本及项目库表，再重跑相同规则；不能仅凭库告警判定电气故障。
- 位置示例：器件 U1 的封装 / (148.35, 103.4246) mm；其余 4 条位置见技术附录。

### 原理图符号与当前库不一致 · 2 条
- 来源：原理图 / 警告。
- 怎么处理：核对对应库版本及项目库表，再重跑相同规则；不能仅凭库告警判定电气故障。
- 位置示例：原理图页：/；器件 BT1 的原理图符号 / (184.15, 106.68) mm；其余 1 条位置见技术附录。

### 丝印靠板边或被裁切 · 2 条
- 来源：PCB / 已排除。
- 怎么处理：查看引擎标注的丝印对象和层，核对装配可读性；确认重叠后再调整丝印并重跑 DRC。
- 位置示例：板框边线 / (139.6111, 96.1136) mm；(144.45, 95.97) mm；其余 1 条位置见技术附录。

## 4. 下一步

- 在原生 EDA 编辑器打开候选副本（若文件存在且已核验），按上述位置查看修复及剩余提示。
- 对照实际器件库、原理图、设计规则与制造约束，确认设计意图后处理剩余提示，再运行同样的检查。
- 通过检查仍需独立验证实际电气功能及制造条件。

## 5. 技术附录（供复核与 AI 使用）

以下为完整原始记录和证据标识，不需要逐行阅读才能理解结论。机器可直接读取 `repair-report.json`。

<details>
<summary>展开逐次修复的原始规则、参数、证据与排序记录</summary>

### 第 1 次：accepted\_candidate
- 规则：track\_width；操作：minimum\_width；目标 ID：2ff86aa9-27c7-4889-95ea-a9e4ce14563d。
- 原始参数：{"basis": "引擎报告值及计划限定值", "before\_mm": "0.0001", "retained": "trial", "trial\_mm": "0.1500"}
- 原始原因：真实引擎复检通过本次候选门禁
- 证据状态：trial\_consistent；{"before\_sha256": "2094ced72197747b98c6617feb3d9ba2ee1cdaedbf9a268ab47c63fb5f1642a8", "diff\_file": "attempt-00-diff.json", "trial\_file": "attempt-00-check.json", "trial\_sha256": "80e0126fc806de8497d132573af4739f1918f6413e02dc9e4de597aee48225eb"}
- drc / track\_width；级别：error；Track width (rule 'EC 6C track width' min width 0.1500 mm; actual 0.0001 mm)；位置与对象：网络 /32KHZ（顶层铜）走线 / 引擎原始对象描述：Track \[/32KHZ\] on F.Cu, length 0.6006 mm / (152.3, 109.15) mm / 对象 ID：2ff86aa9-27c7-4889-95ea-a9e4ce14563d；原始分类：violations；排除状态：false；优化建议：定位该走线，对照原始规则阈值与制造约束；确认后调整并重跑相同检查。
- 试修中消失的提示：
- drc / track\_width；级别：error；Track width (rule 'EC 6C track width' min width 0.1500 mm; actual 0.0001 mm)；位置与对象：网络 /32KHZ（顶层铜）走线 / 引擎原始对象描述：Track \[/32KHZ\] on F.Cu, length 0.6006 mm / (152.3, 109.15) mm / 对象 ID：2ff86aa9-27c7-4889-95ea-a9e4ce14563d；原始分类：violations；排除状态：false；优化建议：定位该走线，对照原始规则阈值与制造约束；确认后调整并重跑相同检查。

</details>

<details>
<summary>展开修复前全部原始检查记录（10 条）</summary>

- drc / track\_width；级别：error；Track width (rule 'EC 6C track width' min width 0.1500 mm; actual 0.0001 mm)；位置与对象：网络 /32KHZ（顶层铜）走线 / 引擎原始对象描述：Track \[/32KHZ\] on F.Cu, length 0.6006 mm / (152.3, 109.15) mm / 对象 ID：2ff86aa9-27c7-4889-95ea-a9e4ce14563d；原始分类：violations；排除状态：false；优化建议：定位该走线，对照原始规则阈值与制造约束；确认后调整并重跑相同检查。
- drc / lib\_footprint\_mismatch；级别：warning；Footprint 'SOIC-16W\_7.5x10.3mm\_P1.27mm' does not match copy in library 'Package\_SO'；位置与对象：器件 U1 的封装 / 引擎原始对象描述：Footprint U1 / (148.35, 103.4246) mm / 对象 ID：45aa54c1-36a4-4a95-a13c-a4ba5cee5742；原始分类：violations；排除状态：false；优化建议：核对对应库版本及项目库表，再重跑相同规则；不能仅凭库告警判定电气故障。
- drc / lib\_footprint\_mismatch；级别：warning；Footprint 'C\_0805\_2012Metric' does not match copy in library 'Capacitor\_SMD'；位置与对象：器件 C1 的封装 / 引擎原始对象描述：Footprint C1 / (155.3591, 107.2896) mm / 对象 ID：5d891be6-ae50-4abb-94f3-1621e4068a34；原始分类：violations；排除状态：false；优化建议：核对对应库版本及项目库表，再重跑相同规则；不能仅凭库告警判定电气故障。
- drc / lib\_footprint\_mismatch；级别：warning；Footprint 'R\_0805\_2012Metric' does not match copy in library 'Resistor\_SMD'；位置与对象：器件 R1 的封装 / 引擎原始对象描述：Footprint R1 / (140.1191, 107.7976) mm / 对象 ID：60f05c4e-5abf-4081-87e4-0564ec543646；原始分类：violations；排除状态：false；优化建议：核对对应库版本及项目库表，再重跑相同规则；不能仅凭库告警判定电气故障。
- drc / lib\_footprint\_mismatch；级别：warning；Footprint 'R\_0805\_2012Metric' does not match copy in library 'Resistor\_SMD'；位置与对象：器件 R2 的封装 / 引擎原始对象描述：Footprint R2 / (140.1191, 105.7656) mm / 对象 ID：c2ffa4a4-edbb-46ec-9868-073553899c79；原始分类：violations；排除状态：false；优化建议：核对对应库版本及项目库表，再重跑相同规则；不能仅凭库告警判定电气故障。
- drc / lib\_footprint\_mismatch；级别：warning；Footprint 'PinHeader\_1x08\_P2.54mm\_Vertical' does not match copy in library 'Connector\_PinHeader\_2.54mm'；位置与对象：器件 J1 的封装 / 引擎原始对象描述：Footprint J1 / (139.58, 111.42) mm / 对象 ID：0834b052-9096-4037-ab0b-14e36e71a4ff；原始分类：violations；排除状态：false；优化建议：核对对应库版本及项目库表，再重跑相同规则；不能仅凭库告警判定电气故障。
- drc / silk\_edge\_clearance；级别：warning；Silkscreen clipped by board edge；位置与对象：板框边线 / 引擎原始对象描述：Segment on Edge.Cuts / (139.6111, 96.1136) mm / 对象 ID：f6d04772-891b-43b3-966e-0bfa9b828743；引擎原始对象描述：Segment of BT1 on B.Silkscreen / (144.45, 95.97) mm / 对象 ID：bcff5850-4198-4b86-b746-6bde1d7c8b78；原始分类：violations；排除状态：true；优化建议：查看引擎标注的丝印对象和层，核对装配可读性；确认重叠后再调整丝印并重跑 DRC。
- drc / silk\_edge\_clearance；级别：warning；Silkscreen clipped by board edge；位置与对象：板框边线 / 引擎原始对象描述：Segment on Edge.Cuts / (139.6111, 96.1136) mm / 对象 ID：f6d04772-891b-43b3-966e-0bfa9b828743；引擎原始对象描述：Segment of BT1 on B.Silkscreen / (152.75, 96.77) mm / 对象 ID：19d2e9ca-b4fd-4c7c-95f3-8b22e08c78fd；原始分类：violations；排除状态：true；优化建议：查看引擎标注的丝印对象和层，核对装配可读性；确认重叠后再调整丝印并重跑 DRC。
- erc / lib\_symbol\_mismatch；级别：warning；Symbol 'Battery\_Cell' doesn't match copy in library 'Device'；位置与对象：原理图页：/；页标识：/3054a26c-491b-4a2c-bd9e-2e89ff40ccf1；器件 BT1 的原理图符号 / 引擎原始对象描述：Symbol BT1 \[Battery\_Cell\] / (184.15, 106.68) mm / 对象 ID：3891fda3-71d9-49ad-b321-0bd52f19afaf；原始分类：violations；排除状态：false；优化建议：核对对应库版本及项目库表，再重跑相同规则；不能仅凭库告警判定电气故障。
- erc / lib\_symbol\_mismatch；级别：warning；Symbol 'C\_Small' doesn't match copy in library 'Device'；位置与对象：原理图页：/；页标识：/3054a26c-491b-4a2c-bd9e-2e89ff40ccf1；器件 C1 的原理图符号 / 引擎原始对象描述：Symbol C1 \[C\_Small\] / (198.12, 105.41) mm / 对象 ID：6f81a9ff-f2ed-42ac-9c29-4fd154e98790；原始分类：violations；排除状态：false；优化建议：核对对应库版本及项目库表，再重跑相同规则；不能仅凭库告警判定电气故障。

</details>

<details>
<summary>展开修复后全部剩余记录与精确位置（9 条）</summary>

- drc / lib\_footprint\_mismatch；级别：warning；Footprint 'SOIC-16W\_7.5x10.3mm\_P1.27mm' does not match copy in library 'Package\_SO'；位置与对象：器件 U1 的封装 / 引擎原始对象描述：Footprint U1 / (148.35, 103.4246) mm / 对象 ID：45aa54c1-36a4-4a95-a13c-a4ba5cee5742；原始分类：violations；排除状态：false；优化建议：核对对应库版本及项目库表，再重跑相同规则；不能仅凭库告警判定电气故障。
- drc / lib\_footprint\_mismatch；级别：warning；Footprint 'C\_0805\_2012Metric' does not match copy in library 'Capacitor\_SMD'；位置与对象：器件 C1 的封装 / 引擎原始对象描述：Footprint C1 / (155.3591, 107.2896) mm / 对象 ID：5d891be6-ae50-4abb-94f3-1621e4068a34；原始分类：violations；排除状态：false；优化建议：核对对应库版本及项目库表，再重跑相同规则；不能仅凭库告警判定电气故障。
- drc / lib\_footprint\_mismatch；级别：warning；Footprint 'R\_0805\_2012Metric' does not match copy in library 'Resistor\_SMD'；位置与对象：器件 R1 的封装 / 引擎原始对象描述：Footprint R1 / (140.1191, 107.7976) mm / 对象 ID：60f05c4e-5abf-4081-87e4-0564ec543646；原始分类：violations；排除状态：false；优化建议：核对对应库版本及项目库表，再重跑相同规则；不能仅凭库告警判定电气故障。
- drc / lib\_footprint\_mismatch；级别：warning；Footprint 'R\_0805\_2012Metric' does not match copy in library 'Resistor\_SMD'；位置与对象：器件 R2 的封装 / 引擎原始对象描述：Footprint R2 / (140.1191, 105.7656) mm / 对象 ID：c2ffa4a4-edbb-46ec-9868-073553899c79；原始分类：violations；排除状态：false；优化建议：核对对应库版本及项目库表，再重跑相同规则；不能仅凭库告警判定电气故障。
- drc / lib\_footprint\_mismatch；级别：warning；Footprint 'PinHeader\_1x08\_P2.54mm\_Vertical' does not match copy in library 'Connector\_PinHeader\_2.54mm'；位置与对象：器件 J1 的封装 / 引擎原始对象描述：Footprint J1 / (139.58, 111.42) mm / 对象 ID：0834b052-9096-4037-ab0b-14e36e71a4ff；原始分类：violations；排除状态：false；优化建议：核对对应库版本及项目库表，再重跑相同规则；不能仅凭库告警判定电气故障。
- drc / silk\_edge\_clearance；级别：warning；Silkscreen clipped by board edge；位置与对象：板框边线 / 引擎原始对象描述：Segment on Edge.Cuts / (139.6111, 96.1136) mm / 对象 ID：f6d04772-891b-43b3-966e-0bfa9b828743；引擎原始对象描述：Segment of BT1 on B.Silkscreen / (144.45, 95.97) mm / 对象 ID：bcff5850-4198-4b86-b746-6bde1d7c8b78；原始分类：violations；排除状态：true；优化建议：查看引擎标注的丝印对象和层，核对装配可读性；确认重叠后再调整丝印并重跑 DRC。
- drc / silk\_edge\_clearance；级别：warning；Silkscreen clipped by board edge；位置与对象：板框边线 / 引擎原始对象描述：Segment on Edge.Cuts / (139.6111, 96.1136) mm / 对象 ID：f6d04772-891b-43b3-966e-0bfa9b828743；引擎原始对象描述：Segment of BT1 on B.Silkscreen / (152.75, 96.77) mm / 对象 ID：19d2e9ca-b4fd-4c7c-95f3-8b22e08c78fd；原始分类：violations；排除状态：true；优化建议：查看引擎标注的丝印对象和层，核对装配可读性；确认重叠后再调整丝印并重跑 DRC。
- erc / lib\_symbol\_mismatch；级别：warning；Symbol 'Battery\_Cell' doesn't match copy in library 'Device'；位置与对象：原理图页：/；页标识：/3054a26c-491b-4a2c-bd9e-2e89ff40ccf1；器件 BT1 的原理图符号 / 引擎原始对象描述：Symbol BT1 \[Battery\_Cell\] / (184.15, 106.68) mm / 对象 ID：3891fda3-71d9-49ad-b321-0bd52f19afaf；原始分类：violations；排除状态：false；优化建议：核对对应库版本及项目库表，再重跑相同规则；不能仅凭库告警判定电气故障。
- erc / lib\_symbol\_mismatch；级别：warning；Symbol 'C\_Small' doesn't match copy in library 'Device'；位置与对象：原理图页：/；页标识：/3054a26c-491b-4a2c-bd9e-2e89ff40ccf1；器件 C1 的原理图符号 / 引擎原始对象描述：Symbol C1 \[C\_Small\] / (198.12, 105.41) mm / 对象 ID：6f81a9ff-f2ed-42ac-9c29-4fd154e98790；原始分类：violations；排除状态：false；优化建议：核对对应库版本及项目库表，再重跑相同规则；不能仅凭库告警判定电气故障。

</details>

<details>
<summary>展开证据来源与范围限制</summary>

- 原始证据：{"after": "final.json", "after\_sha256": "80e0126fc806de8497d132573af4739f1918f6413e02dc9e4de597aee48225eb", "before": "initial.json", "before\_sha256": "2094ced72197747b98c6617feb3d9ba2ee1cdaedbf9a268ab47c63fb5f1642a8", "engine": "10.0.8", "policy": {"drc": {"ignored\_rules": \["footprint\_filters\_mismatch", "footprint\_type\_mismatch", "missing\_courtyard", "npth\_inside\_courtyard", "pth\_inside\_courtyard", "track\_not\_centered\_on\_via", "tuning\_profile\_track\_geometries"\], "included\_severities": \["error", "exclusion", "warning"\]}, "erc": {"ignored\_rules": \["footprint\_filter", "four\_way\_junction", "simulation\_model\_issue", "single\_global\_label"\], "included\_severities": \["error", "exclusion", "warning"\]}}, "source": "source-check.json", "source\_sha256": "922880c2f04dbcbf789bf1e20c5f1e410fe192a618300a79b52b96adfa38a5da"}
- 只验证保存的证据间一致性，未重新执行引擎，哈希并非数字签名。
- 判词减少不等于电路正确；原理图设计意图、实际电气性能、阻抗、热、EMC、制造与实物均须独立验证。
- 含排除项或忽略规则的检查不能当成全板无误。候选须工程师确认，不覆盖原工程。
- DRC：PCB 设计规则检查；ERC：原理图电气规则检查；对象 ID 是编辑器中定位对象的标识。
- mil 是英制长度单位；1 mil = 0.0254 mm。坐标保留原引擎单位及原点。

</details>
