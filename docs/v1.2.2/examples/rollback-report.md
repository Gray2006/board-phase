# BoardPhase 修复与优化报告

## 1. 先看结论

**没有采纳新的修复；请查看剩余问题和试修原因。**

- 检查引擎：KiCad。
- 检查提示：修复前 **25** 条 → 修复后 **25** 条（数量不变）。
- 试修 1 次：保留 0 次、回滚 1 次、未执行 0 次。
- 候选状态：候选副本文件完整，与已核验记录一致。
- 原工程未被试修覆盖；修改只保留在待复核副本中。
- **不代表全板正确。** 检查提示包含错误、警告、库与环境提示等，并不是实际故障数量；不要直接投产。
- 剩余错误：1 条。
- 剩余警告：24 条。
- 其中 23 条为库或环境相关提示，不能仅凭这些提示判断电路损坏。

## 2. 本次改了哪里

### 第 1 次 · 独立丝印文字位置调整 · 已回滚（未保留修改）

- 发现的问题：丝印靠板边或被裁切
- 位置：板框边线 / (158.6611, 96.1136) mm；文字“BP”（顶层丝印） / (150.0, 96.2) mm。
- 试修移动：X 1 mm，Y 0 mm；本次最终：保持修改前位置。文字内容未改。
- 为什么这样处理：试修改变了原有规则提示的明细，无法安全确认，因此恢复原状态。
- 验证：回滚后的工程重新核验通过。
- 本次试修复检：消失 0 条提示，新增 0 条提示。
- 该次试修的变化已恢复，不计作修复成功。

## 3. 剩余问题及优化方案

先复核错误，再看其他提示。以下按引擎级别和类型汇总；完整位置见附录，不替代工程风险评估。

### 走线宽度低于规则要求 · 1 条
- 来源：PCB / 错误。
- 怎么处理：定位该走线，对照原始规则阈值与制造约束；确认后调整并重跑相同检查。
- 位置：网络 /SDO/ADR（顶层铜）走线 / (147.9325, 106.0955) mm。

### 丝印靠板边或被裁切 · 1 条
- 来源：PCB / 警告。
- 怎么处理：查看引擎标注的丝印对象和层，核对装配可读性；确认重叠后再调整丝印并重跑 DRC。
- 位置：板框边线 / (158.6611, 96.1136) mm；文字“BP”（顶层丝印） / (150.0, 96.2) mm。

### 封装与当前器件库不一致 · 16 条
- 来源：PCB / 警告。
- 怎么处理：核对对应库版本及项目库表，再重跑相同规则；不能仅凭库告警判定电气故障。
- 位置示例：器件 R4 的封装 / (149.16, 107.41) mm；其余 15 条位置见技术附录。

### 原理图库符号问题 · 2 条
- 来源：原理图 / 警告。
- 怎么处理：核对对应库版本及项目库表，再重跑相同规则；不能仅凭库告警判定电气故障。
- 位置示例：原理图页：/；器件 Q2 的原理图符号 / (179.07, 83.82) mm；其余 1 条位置见技术附录。

### 原理图符号与当前库不一致 · 5 条
- 来源：原理图 / 警告。
- 怎么处理：核对对应库版本及项目库表，再重跑相同规则；不能仅凭库告警判定电气故障。
- 位置示例：原理图页：/；器件 C2 的原理图符号 / (40.64, 69.85) mm；其余 4 条位置见技术附录。

## 4. 下一步

- 在原生 EDA 编辑器打开候选副本（若文件存在且已核验），按上述位置查看修复及剩余提示。
- 对照实际器件库、原理图、设计规则与制造约束，确认设计意图后处理剩余提示，再运行同样的检查。
- 通过检查仍需独立验证实际电气功能及制造条件。

## 5. 技术附录（供复核与 AI 使用）

以下为完整原始记录和证据标识，不需要逐行阅读才能理解结论。机器可直接读取 `repair-report.json`。

<details>
<summary>展开逐次修复的原始规则、参数、证据与排序记录</summary>

### 第 1 次：rolled\_back
- 规则：silk\_edge\_clearance；操作：move\_silk\_text；目标 ID：be5bafe0-3ba7-41f6-a532-4d571a35fe00。
- 原始参数：{"basis": "计划偏移量；引擎位置不等于对象中心", "delta\_x\_mm": 1, "delta\_y\_mm": 0, "retained": "before"}
- 原始原因：原有观察的明细发生变化，拒绝自动确认
- 证据状态：rollback\_consistent；{"before\_sha256": "ce3b25b495350d9b898bf5bec3358141f023466dc3b843cab387bb2baeb61e26", "diff\_file": "attempt-00-diff.json", "rollback\_diff\_file": "attempt-00-rollback-diff.json", "rollback\_file": "attempt-00-rollback.json", "rollback\_sha256": "afb8fe09c26165001a96a28e8744e4c3fd4823117c3f380117887d5b7804390a", "trial\_file": "attempt-00-check.json", "trial\_sha256": "777ece2e031aab0fa68d2a3a060082c7c87fa2d9eb4ce2934e2b08b1c7e1833f"}
- 排序记录（不是验收依据）：{"baseline\_index": 1, "context": "silk\_offset\_mm=1,0", "eligible\_count": 9, "history\_weight": 0, "scope": "recorded\_order\_only\_not\_acceptance\_evidence"}
- drc / silk\_edge\_clearance；级别：warning；Silkscreen clipped by board edge；位置与对象：板框边线 / 引擎原始对象描述：Segment on Edge.Cuts / (158.6611, 96.1136) mm / 对象 ID：6720cad3-c9db-47cc-a633-216df6724d99；文字“BP”（顶层丝印） / 引擎原始对象描述：PCB text 'BP' on F.Silkscreen / (150.0, 96.2) mm / 对象 ID：be5bafe0-3ba7-41f6-a532-4d571a35fe00；原始分类：violations；排除状态：false；优化建议：查看引擎标注的丝印对象和层，核对装配可读性；确认重叠后再调整丝印并重跑 DRC。

</details>

<details>
<summary>展开修复前全部原始检查记录（25 条）</summary>

- drc / track\_width；级别：error；Track width (rule 'EC 6C track width' min width 0.1500 mm; actual 0.0001 mm)；位置与对象：网络 /SDO/ADR（顶层铜）走线 / 引擎原始对象描述：Track \[/SDO/ADR\] on F.Cu, length 0.2955 mm / (147.9325, 106.0955) mm / 对象 ID：18223476-7007-4663-b74f-b3fa175852c6；原始分类：violations；排除状态：false；优化建议：定位该走线，对照原始规则阈值与制造约束；确认后调整并重跑相同检查。
- drc / silk\_edge\_clearance；级别：warning；Silkscreen clipped by board edge；位置与对象：板框边线 / 引擎原始对象描述：Segment on Edge.Cuts / (158.6611, 96.1136) mm / 对象 ID：6720cad3-c9db-47cc-a633-216df6724d99；文字“BP”（顶层丝印） / 引擎原始对象描述：PCB text 'BP' on F.Silkscreen / (150.0, 96.2) mm / 对象 ID：be5bafe0-3ba7-41f6-a532-4d571a35fe00；原始分类：violations；排除状态：false；优化建议：查看引擎标注的丝印对象和层，核对装配可读性；确认重叠后再调整丝印并重跑 DRC。
- drc / lib\_footprint\_mismatch；级别：warning；Footprint 'R\_0603\_1608Metric' does not match copy in library 'Resistor\_SMD'；位置与对象：器件 R4 的封装 / 引擎原始对象描述：Footprint R4 / (149.16, 107.41) mm / 对象 ID：017ae4cb-d9dd-4797-8502-c2bfbdfa39f6；原始分类：violations；排除状态：false；优化建议：核对对应库版本及项目库表，再重跑相同规则；不能仅凭库告警判定电气故障。
- drc / lib\_footprint\_mismatch；级别：warning；Footprint 'C\_0603\_1608Metric' does not match copy in library 'Capacitor\_SMD'；位置与对象：器件 C1 的封装 / 引擎原始对象描述：Footprint C1 / (146.5325, 104.175) mm / 对象 ID：4a873927-c66b-45d3-a48a-a6b4680afea8；原始分类：violations；排除状态：false；优化建议：核对对应库版本及项目库表，再重跑相同规则；不能仅凭库告警判定电气故障。
- drc / lib\_footprint\_mismatch；级别：warning；Footprint 'R\_0603\_1608Metric' does not match copy in library 'Resistor\_SMD'；位置与对象：器件 R7 的封装 / 引擎原始对象描述：Footprint R7 / (153.945, 99.8) mm / 对象 ID：507e7de9-a00c-4ac4-aea4-801b4bf39bca；原始分类：violations；排除状态：false；优化建议：核对对应库版本及项目库表，再重跑相同规则；不能仅凭库告警判定电气故障。
- drc / lib\_footprint\_mismatch；级别：warning；Footprint 'C\_0805\_2012Metric' does not match copy in library 'Capacitor\_SMD'；位置与对象：器件 C2 的封装 / 引擎原始对象描述：Footprint C2 / (143.43, 107.66) mm / 对象 ID：536f8e66-7f81-4d76-a523-cf1f42914119；原始分类：violations；排除状态：false；优化建议：核对对应库版本及项目库表，再重跑相同规则；不能仅凭库告警判定电气故障。
- drc / lib\_footprint\_mismatch；级别：warning；Footprint 'R\_0603\_1608Metric' does not match copy in library 'Resistor\_SMD'；位置与对象：器件 R1 的封装 / 引擎原始对象描述：Footprint R1 / (143.63, 98.5) mm / 对象 ID：60a72f7a-98f2-47e0-98df-c87d8ecd605c；原始分类：violations；排除状态：false；优化建议：核对对应库版本及项目库表，再重跑相同规则；不能仅凭库告警判定电气故障。
- drc / lib\_footprint\_mismatch；级别：warning；Footprint 'R\_0603\_1608Metric' does not match copy in library 'Resistor\_SMD'；位置与对象：器件 R6 的封装 / 引擎原始对象描述：Footprint R6 / (153.945, 98.05) mm / 对象 ID：645e21ca-0864-417b-8bd7-0b4d05b1dcb9；原始分类：violations；排除状态：false；优化建议：核对对应库版本及项目库表，再重跑相同规则；不能仅凭库告警判定电气故障。
- drc / lib\_footprint\_mismatch；级别：warning；Footprint 'SOT-363\_SC-70-6' does not match copy in library 'Package\_TO\_SOT\_SMD'；位置与对象：器件 Q2 的封装 / 引擎原始对象描述：Footprint Q2 / (152.8, 106.11) mm / 对象 ID：6e09baf1-1f8b-4644-bf47-6de3e9ffd0aa；原始分类：violations；排除状态：false；优化建议：核对对应库版本及项目库表，再重跑相同规则；不能仅凭库告警判定电气故障。
- drc / lib\_footprint\_mismatch；级别：warning；Footprint 'R\_0603\_1608Metric' does not match copy in library 'Resistor\_SMD'；位置与对象：器件 R2 的封装 / 引擎原始对象描述：Footprint R2 / (150.43, 99.8) mm / 对象 ID：8a57cf6d-0150-4b87-bd05-188942515aab；原始分类：violations；排除状态：false；优化建议：核对对应库版本及项目库表，再重跑相同规则；不能仅凭库告警判定电气故障。
- drc / lib\_footprint\_mismatch；级别：warning；Footprint 'SOT-23-5' does not match copy in library 'Package\_TO\_SOT\_SMD'；位置与对象：器件 U2 的封装 / 引擎原始对象描述：Footprint U2 / (143.4675, 104.48) mm / 对象 ID：a002bf65-b558-47c3-8b19-c9a7fb5b7cb0；原始分类：violations；排除状态：false；优化建议：核对对应库版本及项目库表，再重跑相同规则；不能仅凭库告警判定电气故障。
- drc / lib\_footprint\_mismatch；级别：warning；Footprint 'R\_0603\_1608Metric' does not match copy in library 'Resistor\_SMD'；位置与对象：器件 R3 的封装 / 引擎原始对象描述：Footprint R3 / (150.43, 98.05) mm / 对象 ID：da46bf93-6d7e-4db4-87ad-53b5067917ca；原始分类：violations；排除状态：false；优化建议：核对对应库版本及项目库表，再重跑相同规则；不能仅凭库告警判定电气故障。
- drc / lib\_footprint\_mismatch；级别：warning；Footprint 'Bosch\_LGA-8\_3x3mm\_P0.8mm\_ClockwisePinNumbering' does not match copy in library 'Package\_LGA'；位置与对象：器件 U1 的封装 / 引擎原始对象描述：Footprint U1 / (149.12, 104.6) mm / 对象 ID：e083056c-bc9c-4557-9d9c-db8dc5106375；原始分类：violations；排除状态：false；优化建议：核对对应库版本及项目库表，再重跑相同规则；不能仅凭库告警判定电气故障。
- drc / lib\_footprint\_mismatch；级别：warning；Footprint 'R\_0603\_1608Metric' does not match copy in library 'Resistor\_SMD'；位置与对象：器件 R5 的封装 / 引擎原始对象描述：Footprint R5 / (150.43, 101.62) mm / 对象 ID：e719e4d8-3a6c-4aa7-b7c8-12150f5c3ab6；原始分类：violations；排除状态：false；优化建议：核对对应库版本及项目库表，再重跑相同规则；不能仅凭库告警判定电气故障。
- drc / lib\_footprint\_mismatch；级别：warning；Footprint 'C\_0805\_2012Metric' does not match copy in library 'Capacitor\_SMD'；位置与对象：器件 C3 的封装 / 引擎原始对象描述：Footprint C3 / (143.39, 101.16) mm / 对象 ID：e98e6abf-5497-4d62-b69c-9c2aa100b7d9；原始分类：violations；排除状态：false；优化建议：核对对应库版本及项目库表，再重跑相同规则；不能仅凭库告警判定电气故障。
- drc / lib\_footprint\_mismatch；级别：warning；Footprint 'LED\_0603\_1608Metric' does not match copy in library 'LED\_SMD'；位置与对象：器件 D1 的封装 / 引擎原始对象描述：Footprint D1 / (146.8525, 98.48) mm / 对象 ID：fcdeb957-701e-4fb2-9595-d80090a24960；原始分类：violations；排除状态：false；优化建议：核对对应库版本及项目库表，再重跑相同规则；不能仅凭库告警判定电气故障。
- drc / lib\_footprint\_mismatch；级别：warning；Footprint 'SolderJumper-2\_P1.3mm\_Open\_TrianglePad1.0x1.5mm' does not match copy in library 'Jumper'；位置与对象：器件 JP1 的封装 / 引擎原始对象描述：Footprint JP1 / (148.875, 108.0) mm / 对象 ID：5dc81914-6065-4e1c-8baf-b07be88af9b7；原始分类：violations；排除状态：false；优化建议：核对对应库版本及项目库表，再重跑相同规则；不能仅凭库告警判定电气故障。
- drc / lib\_footprint\_mismatch；级别：warning；Footprint 'PinHeader\_1x07\_P2.54mm\_Vertical' does not match copy in library 'Connector\_PinHeader\_2.54mm'；位置与对象：器件 J1 的封装 / 引擎原始对象描述：Footprint J1 / (156.375, 111.23) mm / 对象 ID：b4cb3257-2a1e-4aa5-aced-c9af80d337c9；原始分类：violations；排除状态：false；优化建议：核对对应库版本及项目库表，再重跑相同规则；不能仅凭库告警判定电气故障。
- erc / lib\_symbol\_mismatch；级别：warning；Symbol 'C\_Small' doesn't match copy in library 'Device'；位置与对象：原理图页：/；页标识：/ba694707-55c1-41d4-b2e7-4006a8fc6a7f；器件 C2 的原理图符号 / 引擎原始对象描述：Symbol C2 \[C\_Small\] / (40.64, 69.85) mm / 对象 ID：17fb0378-cd2f-4fd9-89d9-d4302e95ca73；原始分类：violations；排除状态：false；优化建议：核对对应库版本及项目库表，再重跑相同规则；不能仅凭库告警判定电气故障。
- erc / lib\_symbol\_mismatch；级别：warning；Symbol 'C\_Small' doesn't match copy in library 'Device'；位置与对象：原理图页：/；页标识：/ba694707-55c1-41d4-b2e7-4006a8fc6a7f；器件 C3 的原理图符号 / 引擎原始对象描述：Symbol C3 \[C\_Small\] / (81.28, 68.58) mm / 对象 ID：bff2b4d7-3398-4916-b4ea-f953d4851033；原始分类：violations；排除状态：false；优化建议：核对对应库版本及项目库表，再重跑相同规则；不能仅凭库告警判定电气故障。
- erc / lib\_symbol\_mismatch；级别：warning；Symbol 'C\_Small' doesn't match copy in library 'Device'；位置与对象：原理图页：/；页标识：/ba694707-55c1-41d4-b2e7-4006a8fc6a7f；器件 C1 的原理图符号 / 引擎原始对象描述：Symbol C1 \[C\_Small\] / (91.44, 68.58) mm / 对象 ID：e45677fd-c09c-4d17-a7a4-c8ae315340ca；原始分类：violations；排除状态：false；优化建议：核对对应库版本及项目库表，再重跑相同规则；不能仅凭库告警判定电气故障。
- erc / lib\_symbol\_mismatch；级别：warning；Symbol 'LED\_Small' doesn't match copy in library 'Device'；位置与对象：原理图页：/；页标识：/ba694707-55c1-41d4-b2e7-4006a8fc6a7f；器件 D1 的原理图符号 / 引擎原始对象描述：Symbol D1 \[LED\_Small\] / (118.11, 76.2) mm / 对象 ID：cff5d8cc-c02b-4522-a71d-218652239bfb；原始分类：violations；排除状态：false；优化建议：核对对应库版本及项目库表，再重跑相同规则；不能仅凭库告警判定电气故障。
- erc / lib\_symbol\_issues；级别：warning；Symbol 'Q\_Dual\_NMOS\_G1S2G2D2S1D1' not found in symbol library 'Device'；位置与对象：原理图页：/；页标识：/ba694707-55c1-41d4-b2e7-4006a8fc6a7f；器件 Q2 的原理图符号 / 引擎原始对象描述：Symbol Q2 \[Q\_Dual\_NMOS\_G1S2G2D2S1D1\] / (179.07, 83.82) mm / 对象 ID：4dea13bb-9313-49b8-bf86-721fea738b60；原始分类：violations；排除状态：false；优化建议：核对对应库版本及项目库表，再重跑相同规则；不能仅凭库告警判定电气故障。
- erc / lib\_symbol\_issues；级别：warning；Symbol 'Q\_Dual\_NMOS\_G1S2G2D2S1D1' not found in symbol library 'Device'；位置与对象：原理图页：/；页标识：/ba694707-55c1-41d4-b2e7-4006a8fc6a7f；器件 Q2 的原理图符号 / 引擎原始对象描述：Symbol Q2 \[Q\_Dual\_NMOS\_G1S2G2D2S1D1\] / (186.69, 73.66) mm / 对象 ID：2920a843-7cbc-4eb8-a0d0-213e7873eb87；原始分类：violations；排除状态：false；优化建议：核对对应库版本及项目库表，再重跑相同规则；不能仅凭库告警判定电气故障。
- erc / lib\_symbol\_mismatch；级别：warning；Symbol 'SolderJumper\_2\_Open' doesn't match copy in library 'Jumper'；位置与对象：原理图页：/；页标识：/ba694707-55c1-41d4-b2e7-4006a8fc6a7f；器件 JP1 的原理图符号 / 引擎原始对象描述：Symbol JP1 \[SolderJumper\_2\_Open\] / (199.39, 138.43) mm / 对象 ID：a9937430-f59c-4ff3-962f-4a9b14cbeafe；原始分类：violations；排除状态：false；优化建议：核对对应库版本及项目库表，再重跑相同规则；不能仅凭库告警判定电气故障。

</details>

<details>
<summary>展开修复后全部剩余记录与精确位置（25 条）</summary>

- drc / track\_width；级别：error；Track width (rule 'EC 6C track width' min width 0.1500 mm; actual 0.0001 mm)；位置与对象：网络 /SDO/ADR（顶层铜）走线 / 引擎原始对象描述：Track \[/SDO/ADR\] on F.Cu, length 0.2955 mm / (147.9325, 106.0955) mm / 对象 ID：18223476-7007-4663-b74f-b3fa175852c6；原始分类：violations；排除状态：false；优化建议：定位该走线，对照原始规则阈值与制造约束；确认后调整并重跑相同检查。
- drc / silk\_edge\_clearance；级别：warning；Silkscreen clipped by board edge；位置与对象：板框边线 / 引擎原始对象描述：Segment on Edge.Cuts / (158.6611, 96.1136) mm / 对象 ID：6720cad3-c9db-47cc-a633-216df6724d99；文字“BP”（顶层丝印） / 引擎原始对象描述：PCB text 'BP' on F.Silkscreen / (150.0, 96.2) mm / 对象 ID：be5bafe0-3ba7-41f6-a532-4d571a35fe00；原始分类：violations；排除状态：false；优化建议：查看引擎标注的丝印对象和层，核对装配可读性；确认重叠后再调整丝印并重跑 DRC。
- drc / lib\_footprint\_mismatch；级别：warning；Footprint 'R\_0603\_1608Metric' does not match copy in library 'Resistor\_SMD'；位置与对象：器件 R4 的封装 / 引擎原始对象描述：Footprint R4 / (149.16, 107.41) mm / 对象 ID：017ae4cb-d9dd-4797-8502-c2bfbdfa39f6；原始分类：violations；排除状态：false；优化建议：核对对应库版本及项目库表，再重跑相同规则；不能仅凭库告警判定电气故障。
- drc / lib\_footprint\_mismatch；级别：warning；Footprint 'C\_0603\_1608Metric' does not match copy in library 'Capacitor\_SMD'；位置与对象：器件 C1 的封装 / 引擎原始对象描述：Footprint C1 / (146.5325, 104.175) mm / 对象 ID：4a873927-c66b-45d3-a48a-a6b4680afea8；原始分类：violations；排除状态：false；优化建议：核对对应库版本及项目库表，再重跑相同规则；不能仅凭库告警判定电气故障。
- drc / lib\_footprint\_mismatch；级别：warning；Footprint 'R\_0603\_1608Metric' does not match copy in library 'Resistor\_SMD'；位置与对象：器件 R7 的封装 / 引擎原始对象描述：Footprint R7 / (153.945, 99.8) mm / 对象 ID：507e7de9-a00c-4ac4-aea4-801b4bf39bca；原始分类：violations；排除状态：false；优化建议：核对对应库版本及项目库表，再重跑相同规则；不能仅凭库告警判定电气故障。
- drc / lib\_footprint\_mismatch；级别：warning；Footprint 'C\_0805\_2012Metric' does not match copy in library 'Capacitor\_SMD'；位置与对象：器件 C2 的封装 / 引擎原始对象描述：Footprint C2 / (143.43, 107.66) mm / 对象 ID：536f8e66-7f81-4d76-a523-cf1f42914119；原始分类：violations；排除状态：false；优化建议：核对对应库版本及项目库表，再重跑相同规则；不能仅凭库告警判定电气故障。
- drc / lib\_footprint\_mismatch；级别：warning；Footprint 'R\_0603\_1608Metric' does not match copy in library 'Resistor\_SMD'；位置与对象：器件 R1 的封装 / 引擎原始对象描述：Footprint R1 / (143.63, 98.5) mm / 对象 ID：60a72f7a-98f2-47e0-98df-c87d8ecd605c；原始分类：violations；排除状态：false；优化建议：核对对应库版本及项目库表，再重跑相同规则；不能仅凭库告警判定电气故障。
- drc / lib\_footprint\_mismatch；级别：warning；Footprint 'R\_0603\_1608Metric' does not match copy in library 'Resistor\_SMD'；位置与对象：器件 R6 的封装 / 引擎原始对象描述：Footprint R6 / (153.945, 98.05) mm / 对象 ID：645e21ca-0864-417b-8bd7-0b4d05b1dcb9；原始分类：violations；排除状态：false；优化建议：核对对应库版本及项目库表，再重跑相同规则；不能仅凭库告警判定电气故障。
- drc / lib\_footprint\_mismatch；级别：warning；Footprint 'SOT-363\_SC-70-6' does not match copy in library 'Package\_TO\_SOT\_SMD'；位置与对象：器件 Q2 的封装 / 引擎原始对象描述：Footprint Q2 / (152.8, 106.11) mm / 对象 ID：6e09baf1-1f8b-4644-bf47-6de3e9ffd0aa；原始分类：violations；排除状态：false；优化建议：核对对应库版本及项目库表，再重跑相同规则；不能仅凭库告警判定电气故障。
- drc / lib\_footprint\_mismatch；级别：warning；Footprint 'R\_0603\_1608Metric' does not match copy in library 'Resistor\_SMD'；位置与对象：器件 R2 的封装 / 引擎原始对象描述：Footprint R2 / (150.43, 99.8) mm / 对象 ID：8a57cf6d-0150-4b87-bd05-188942515aab；原始分类：violations；排除状态：false；优化建议：核对对应库版本及项目库表，再重跑相同规则；不能仅凭库告警判定电气故障。
- drc / lib\_footprint\_mismatch；级别：warning；Footprint 'SOT-23-5' does not match copy in library 'Package\_TO\_SOT\_SMD'；位置与对象：器件 U2 的封装 / 引擎原始对象描述：Footprint U2 / (143.4675, 104.48) mm / 对象 ID：a002bf65-b558-47c3-8b19-c9a7fb5b7cb0；原始分类：violations；排除状态：false；优化建议：核对对应库版本及项目库表，再重跑相同规则；不能仅凭库告警判定电气故障。
- drc / lib\_footprint\_mismatch；级别：warning；Footprint 'R\_0603\_1608Metric' does not match copy in library 'Resistor\_SMD'；位置与对象：器件 R3 的封装 / 引擎原始对象描述：Footprint R3 / (150.43, 98.05) mm / 对象 ID：da46bf93-6d7e-4db4-87ad-53b5067917ca；原始分类：violations；排除状态：false；优化建议：核对对应库版本及项目库表，再重跑相同规则；不能仅凭库告警判定电气故障。
- drc / lib\_footprint\_mismatch；级别：warning；Footprint 'Bosch\_LGA-8\_3x3mm\_P0.8mm\_ClockwisePinNumbering' does not match copy in library 'Package\_LGA'；位置与对象：器件 U1 的封装 / 引擎原始对象描述：Footprint U1 / (149.12, 104.6) mm / 对象 ID：e083056c-bc9c-4557-9d9c-db8dc5106375；原始分类：violations；排除状态：false；优化建议：核对对应库版本及项目库表，再重跑相同规则；不能仅凭库告警判定电气故障。
- drc / lib\_footprint\_mismatch；级别：warning；Footprint 'R\_0603\_1608Metric' does not match copy in library 'Resistor\_SMD'；位置与对象：器件 R5 的封装 / 引擎原始对象描述：Footprint R5 / (150.43, 101.62) mm / 对象 ID：e719e4d8-3a6c-4aa7-b7c8-12150f5c3ab6；原始分类：violations；排除状态：false；优化建议：核对对应库版本及项目库表，再重跑相同规则；不能仅凭库告警判定电气故障。
- drc / lib\_footprint\_mismatch；级别：warning；Footprint 'C\_0805\_2012Metric' does not match copy in library 'Capacitor\_SMD'；位置与对象：器件 C3 的封装 / 引擎原始对象描述：Footprint C3 / (143.39, 101.16) mm / 对象 ID：e98e6abf-5497-4d62-b69c-9c2aa100b7d9；原始分类：violations；排除状态：false；优化建议：核对对应库版本及项目库表，再重跑相同规则；不能仅凭库告警判定电气故障。
- drc / lib\_footprint\_mismatch；级别：warning；Footprint 'LED\_0603\_1608Metric' does not match copy in library 'LED\_SMD'；位置与对象：器件 D1 的封装 / 引擎原始对象描述：Footprint D1 / (146.8525, 98.48) mm / 对象 ID：fcdeb957-701e-4fb2-9595-d80090a24960；原始分类：violations；排除状态：false；优化建议：核对对应库版本及项目库表，再重跑相同规则；不能仅凭库告警判定电气故障。
- drc / lib\_footprint\_mismatch；级别：warning；Footprint 'SolderJumper-2\_P1.3mm\_Open\_TrianglePad1.0x1.5mm' does not match copy in library 'Jumper'；位置与对象：器件 JP1 的封装 / 引擎原始对象描述：Footprint JP1 / (148.875, 108.0) mm / 对象 ID：5dc81914-6065-4e1c-8baf-b07be88af9b7；原始分类：violations；排除状态：false；优化建议：核对对应库版本及项目库表，再重跑相同规则；不能仅凭库告警判定电气故障。
- drc / lib\_footprint\_mismatch；级别：warning；Footprint 'PinHeader\_1x07\_P2.54mm\_Vertical' does not match copy in library 'Connector\_PinHeader\_2.54mm'；位置与对象：器件 J1 的封装 / 引擎原始对象描述：Footprint J1 / (156.375, 111.23) mm / 对象 ID：b4cb3257-2a1e-4aa5-aced-c9af80d337c9；原始分类：violations；排除状态：false；优化建议：核对对应库版本及项目库表，再重跑相同规则；不能仅凭库告警判定电气故障。
- erc / lib\_symbol\_mismatch；级别：warning；Symbol 'C\_Small' doesn't match copy in library 'Device'；位置与对象：原理图页：/；页标识：/ba694707-55c1-41d4-b2e7-4006a8fc6a7f；器件 C2 的原理图符号 / 引擎原始对象描述：Symbol C2 \[C\_Small\] / (40.64, 69.85) mm / 对象 ID：17fb0378-cd2f-4fd9-89d9-d4302e95ca73；原始分类：violations；排除状态：false；优化建议：核对对应库版本及项目库表，再重跑相同规则；不能仅凭库告警判定电气故障。
- erc / lib\_symbol\_mismatch；级别：warning；Symbol 'C\_Small' doesn't match copy in library 'Device'；位置与对象：原理图页：/；页标识：/ba694707-55c1-41d4-b2e7-4006a8fc6a7f；器件 C3 的原理图符号 / 引擎原始对象描述：Symbol C3 \[C\_Small\] / (81.28, 68.58) mm / 对象 ID：bff2b4d7-3398-4916-b4ea-f953d4851033；原始分类：violations；排除状态：false；优化建议：核对对应库版本及项目库表，再重跑相同规则；不能仅凭库告警判定电气故障。
- erc / lib\_symbol\_mismatch；级别：warning；Symbol 'C\_Small' doesn't match copy in library 'Device'；位置与对象：原理图页：/；页标识：/ba694707-55c1-41d4-b2e7-4006a8fc6a7f；器件 C1 的原理图符号 / 引擎原始对象描述：Symbol C1 \[C\_Small\] / (91.44, 68.58) mm / 对象 ID：e45677fd-c09c-4d17-a7a4-c8ae315340ca；原始分类：violations；排除状态：false；优化建议：核对对应库版本及项目库表，再重跑相同规则；不能仅凭库告警判定电气故障。
- erc / lib\_symbol\_mismatch；级别：warning；Symbol 'LED\_Small' doesn't match copy in library 'Device'；位置与对象：原理图页：/；页标识：/ba694707-55c1-41d4-b2e7-4006a8fc6a7f；器件 D1 的原理图符号 / 引擎原始对象描述：Symbol D1 \[LED\_Small\] / (118.11, 76.2) mm / 对象 ID：cff5d8cc-c02b-4522-a71d-218652239bfb；原始分类：violations；排除状态：false；优化建议：核对对应库版本及项目库表，再重跑相同规则；不能仅凭库告警判定电气故障。
- erc / lib\_symbol\_issues；级别：warning；Symbol 'Q\_Dual\_NMOS\_G1S2G2D2S1D1' not found in symbol library 'Device'；位置与对象：原理图页：/；页标识：/ba694707-55c1-41d4-b2e7-4006a8fc6a7f；器件 Q2 的原理图符号 / 引擎原始对象描述：Symbol Q2 \[Q\_Dual\_NMOS\_G1S2G2D2S1D1\] / (179.07, 83.82) mm / 对象 ID：4dea13bb-9313-49b8-bf86-721fea738b60；原始分类：violations；排除状态：false；优化建议：核对对应库版本及项目库表，再重跑相同规则；不能仅凭库告警判定电气故障。
- erc / lib\_symbol\_issues；级别：warning；Symbol 'Q\_Dual\_NMOS\_G1S2G2D2S1D1' not found in symbol library 'Device'；位置与对象：原理图页：/；页标识：/ba694707-55c1-41d4-b2e7-4006a8fc6a7f；器件 Q2 的原理图符号 / 引擎原始对象描述：Symbol Q2 \[Q\_Dual\_NMOS\_G1S2G2D2S1D1\] / (186.69, 73.66) mm / 对象 ID：2920a843-7cbc-4eb8-a0d0-213e7873eb87；原始分类：violations；排除状态：false；优化建议：核对对应库版本及项目库表，再重跑相同规则；不能仅凭库告警判定电气故障。
- erc / lib\_symbol\_mismatch；级别：warning；Symbol 'SolderJumper\_2\_Open' doesn't match copy in library 'Jumper'；位置与对象：原理图页：/；页标识：/ba694707-55c1-41d4-b2e7-4006a8fc6a7f；器件 JP1 的原理图符号 / 引擎原始对象描述：Symbol JP1 \[SolderJumper\_2\_Open\] / (199.39, 138.43) mm / 对象 ID：a9937430-f59c-4ff3-962f-4a9b14cbeafe；原始分类：violations；排除状态：false；优化建议：核对对应库版本及项目库表，再重跑相同规则；不能仅凭库告警判定电气故障。

</details>

<details>
<summary>展开证据来源与范围限制</summary>

- 原始证据：{"after": "final.json", "after\_sha256": "afb8fe09c26165001a96a28e8744e4c3fd4823117c3f380117887d5b7804390a", "before": "initial.json", "before\_sha256": "ce3b25b495350d9b898bf5bec3358141f023466dc3b843cab387bb2baeb61e26", "engine": "10.0.8", "policy": {"drc": {"ignored\_rules": \["footprint\_filters\_mismatch", "footprint\_type\_mismatch", "missing\_courtyard", "npth\_inside\_courtyard", "pth\_inside\_courtyard", "track\_not\_centered\_on\_via", "tuning\_profile\_track\_geometries"\], "included\_severities": \["error", "exclusion", "warning"\]}, "erc": {"ignored\_rules": \["footprint\_filter", "four\_way\_junction", "simulation\_model\_issue", "single\_global\_label"\], "included\_severities": \["error", "exclusion", "warning"\]}}, "source": "source-check.json", "source\_sha256": "49303222937d36b990017e174e38979ce385ddd66b702eac65ec93685ff4b97a"}
- 只验证保存的证据间一致性，未重新执行引擎，哈希并非数字签名。
- 判词减少不等于电路正确；原理图设计意图、实际电气性能、阻抗、热、EMC、制造与实物均须独立验证。
- 含排除项或忽略规则的检查不能当成全板无误。候选须工程师确认，不覆盖原工程。
- DRC：PCB 设计规则检查；ERC：原理图电气规则检查；对象 ID 是编辑器中定位对象的标识。
- mil 是英制长度单位；1 mil = 0.0254 mm。坐标保留原引擎单位及原点。

</details>
