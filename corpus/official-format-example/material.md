# 板相材料 · eprj3-example

## 计数
- components: 14
- nets: 2
- pads: 24
- findings: 15
- documents: 7

## L1 结构层 · 器件
- C1 [UMK105CG181JV-F]
- C2 [UMK105CG181JV-F]
- C3 [UMK105CG181JV-F]
- L1 [SMMS0850-100M]
- L2 [SMMS0850-100M]
- L3 [SMMS0850-100M]
- R1 [CR0201-FW-4701GLF]
- R2 [CR0201-FW-4701GLF]
- R3 [CR0201-FW-4701GLF]
- R4 [CR0201-FW-4701GLF]
- R5 [CR0201-FW-4701GLF]
- R6 [CR0201-FW-4701GLF]
- U1
- U2 [74XX104_Sim_]

## L1 结构层 · 连接
- C1.1 -> GND
- C1.2 -> VCC
- C2.1 -> GND
- C2.2 -> VCC
- C3.1 -> GND
- C3.2 -> VCC
- L1.1 -> GND
- L1.2 -> VCC
- L2.1 -> GND
- L2.2 -> VCC
- L3.1 -> GND
- L3.2 -> VCC
- R1.1 -> GND
- R1.2 -> VCC
- R2.1 -> GND
- R2.2 -> VCC
- R3.1 -> GND
- R3.2 -> VCC
- R4.1 -> GND
- R4.2 -> VCC
- R5.1 -> GND
- R5.2 -> VCC
- R6.1 -> GND
- R6.2 -> VCC

## L1 结构层 · 网络清单
- GND [power] 12
- VCC [power] 12

## L2 约束层 · 引擎判词
- [VIOLATION] COMMON__NO_CONNECTION R2 — @(288.9,173.7)mil
- [VIOLATION] COMMON__NO_CONNECTION C1 — @(288.9,251.3)mil
- [VIOLATION] COMMON__NO_CONNECTION R1 — @(288.9,118.1)mil
- [VIOLATION] COMMON__NO_CONNECTION R2 — @(288.9,192.7)mil
- [VIOLATION] COMMON__NO_CONNECTION C1 — @(288.9,284.3)mil
- [VIOLATION] COMMON__NO_CONNECTION C2 — @(442.9,135.1)mil
- [VIOLATION] COMMON__NO_CONNECTION L2 — @(759.6,603.9)mil
- [VIOLATION] COMMON__NO_CONNECTION R4 — @(795.0,786.6)mil
- [VIOLATION] COMMON__NO_CONNECTION R5 — @(981.7,786.6)mil
- [VIOLATION] COMMON__NO_CONNECTION R6 — @(1168.5,786.6)mil
- [VIOLATION] COMMON__NO_CONNECTION R3 — @(608.2,786.6)mil
- [VIOLATION] COMMON__NO_CONNECTION C3 — @(638.3,135.1)mil
- [VIOLATION] COMMON__NO_CONNECTION L3 — @(1204.6,573.9)mil
- [VIOLATION] COMMON__NO_CONNECTION L1 — @(288.9,659.5)mil
- [ERROR] IMPORT_CHANGES__NETLIST_ERROR — PCB and schematic netlist does not match. You can click on the rule name "Import Changes" to view the difference.；@(0.0,0.0)mil

## 材料告警
- P1.esch2: COMPONENT a792f4a55a9289c3 无有效位号，已跳过
- P1.esch2: COMPONENT fd6cecd6cedf2593 无有效位号，已跳过
- P1.esch2: COMPONENT 7cc95e83a8a3559f 无有效位号，已跳过
- P2.esch2: COMPONENT 0087d297a0279528 无有效位号，已跳过
- P2.esch2: COMPONENT 6615d7c74c8cc458 无有效位号，已跳过
- P2.esch2: COMPONENT 6bbc9a8c474e1121 无有效位号，已跳过
- P3.esch2: COMPONENT 9ad05b2794154b20 无有效位号，已跳过
- P3.esch2: COMPONENT 6ff03130857d51a3 无有效位号，已跳过
- P3.esch2: COMPONENT c39f1235eb5f93e7 无有效位号，已跳过
- Simulide1.esch2: COMPONENT c608eb84b4e92802 无有效位号，已跳过
- NGspice1.esch2: COMPONENT 75527bd60eeb4e2a 无有效位号，已跳过
- 连接关系来自 PAD_NET 反推，未使用引擎网表
