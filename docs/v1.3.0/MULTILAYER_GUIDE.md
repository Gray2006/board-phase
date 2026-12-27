# 多层 PCB 精细诊断：图层、过孔与精确对象

BoardPhase 1.3 新增独立的**源记录物理视图**。对于四层、六层或更多铜层，先确认真实启用的图层和记录的叠层；每条走线的源端点、实际记录宽度、所属层和网络可精确查询。过孔区分已知声明跨度与未知跨度，区域/铺铜声明与实际填充铜分开。不能将源记录视为实物测量、制造许可或真实电气连通。

## 人类与 AI 如何调用

首先检查已批准的本地工程；以下仅只读源文件，不保存 PCB。

    bs physical --engine kicad --project project/board.kicad_pcb
    bs physical --engine easyeda --project project/board.eprj3

可选择机器 JSON、具体查询段和精确目标，例如：

    bs physical --engine kicad --project project/board.kicad_pcb --section traces --target In2.Cu --limit 20 --json

| 查询段 | 内容 |
|---|---|
| overview / layers | 铜层顺序、层别名称/别名、声明叠层、逐层走线数、最小记录线宽、过孔跨度数、区域数（不是 DRC 规则或实物属性） |
| traces / vias | 唯一对象 ID、精确记录网络与层、毫米化端点或中心、线宽、孔径、外径、已明确声明的过孔跨度 |
| pads / components / graphics | KiCad 焊盘局部坐标、器件锚点及声明层；EasyEDA PAD_NET 连接记录和器件锚点（不猜焊盘几何）；板框/丝印等源对象 |
| zones / nets | 区域声明的图层与网络、按网络归组的记录数；不模拟铺铜 |
| findings / anomalies | 已绑定原生 PCB 判词的精确 ID 关联、源记录问题或未知项（例如缺失跨度）；不把记录异常认定为实际电气故障 |

KiCad 已有真实原生 DRC 证据时：

    bs kicad-check --board project/board.kicad_pcb --out check.json
    bs physical --engine kicad --project project/board.kicad_pcb --evidence check.json --section findings --json

证据必须匹配工程完整文件摘要。采用已核验的原生规则判词和对象 ID 关联当前源记录，未关联的对象保持未知；可显示实际源线宽、引擎原始显示值及其报告的规则最低要求。这是精确定位，不是新的电气判断。

EasyEDA 在现有 Agent 原生检查之后，提供对应的原生报告目录和本地采集回执：

    bs physical --engine easyeda --project project/board.eprj3 --native-dir diagnosis/native --capture-receipt diagnosis/capture-receipt.json

必须验证四个报告文件摘要、原工程目录摘要、PCB 文档 UUID、离线状态以及真实重检记录。回执不是数字签名，不能认证实际制造或引擎身份。仅有历史网表、层清单或诊断 JSON 时不可冒充这一绑定关系。磁盘已声明 4 个铜层但 LAYER_PHYS 只有 2 个铜厚记录的情况，在报告中明确标出；原生叠层补充可见的编辑器层数据而不是实物测量。

## 自主复核及试修差异

在已有 review_cycle 请求添加 "physical_review":true。完成真实原生检查后，自动保存 physical-report.md 与 physical-report.json。显式启用试修时，另生成 physical-diff.json，比较源工程和候选选定的物理字段，包括网络、层、线宽、端点、过孔跨度及区域边界摘要。不会代替原先强制的真实 DRC/ERC、网表、源文件不变和回滚门禁。默认不启用该附加解析，因此旧工作流兼容。

单独给 AI 比较两个源工程：

    {"schema":"boardphase.agent-request/1","id":"compare","action":"physical_compare","args":{"engine":"kicad","before":"project/before.kicad_pcb","after":"candidate/after.kicad_pcb","limit":20}}

不同 EDA 格式拒绝直接比较。无法唯一对应的 ID 单独统计；位置/图层字段的变化不证明同一个物理板的合法修订，或证明电气性能改善。

## 精度与范围

- KiCad 从 [官方 S 表达式 PCB 格式](https://dev-docs.kicad.org/en/file-formats/sexpr-pcb/) 读取具名铜层、叠层、走线、过孔端点层与原始毫米值。源旧版本文件可读；实际原生 KiCad 10 检查使用明确升级后的独立副本，不改原始工程。通过源文件中区分常规通孔、盲埋孔、微孔的声明得到层跨度；不声称每层均形成有效铜连接。
- EasyEDA [官方记录坐标单位](https://prodocs.lceda.cn/en/format/index/) 为 mil，用十进制精确换算（1 mil = 0.0254 mm）；[过孔定义](https://prodocs.lceda.cn/en/format/primitives/footprint/via/) 中普通无命名跨度规则的过孔按声明贯穿铜层，盲埋/缝合等没有核实跨度规则的过孔明确未知。原始导入数字可能仅有有限位数；转换不增加物理测量精度。
- 过孔记录的外径与钻孔之差的一半只是**声明同心圆环宽度**，不是实际电镀、对位或层连接。
- KiCad 焊盘局部坐标不冒充板绝对坐标；EasyEDA PAD_NET 是源连接声明，未读取嵌入封装的绝对变换几何。区域仅声明，未模拟铜皮填充。当前不计算阻抗、回流路径、热、EMC、层间实际可靠性或制造安全。

## 真实样例

- [四层 EasyEDA 官方公开 LED 样例](https://github.com/easyeda/using-easyeda-cli-to-design-pcb-with-ai/tree/84560a02a06ae3804fc7fb548f816f890463e947)：源声明四个铜层、2,475 条直线走线记录、380 个普通过孔跨度、4 条区域声明；1,965 条顶层、510 条底层，两个内部铜层各有区域声明、未记录直线走线。不能据此断言内层物理连通。见 [源记录报告](examples/four-layer-source.md)。
- [六层 KiCad 公共音频 DAC 工程](https://github.com/ERDALECE/ZeyBack/tree/57f0c95ff2905fd9cea43c359137010a1105f00e)：六铜层（四内层）、11,398 条走线记录、1,647 个过孔声明、3,645 个焊盘记录、940 个封装。独立副本经 KiCad 10.0.8 升级后实际原生 DRC 检查，570 条 PCB 提示全部按唯一 ID 关联到对象；主要为库及封装字段提示，不等于 570 个电气故障或精度真值。见 [原生物理报告](examples/six-layer-native.md)。

### 六层板内层受控试修

在已升级的独立测试副本上人为设置一处内层最小线宽违规。真实 AI 自主任务定位 In2.Cu（第三铜层）、STP 网络，源宽度 0.0001 mm，原生 DRC 最低 0.1000 mm。受约束试修恢复 0.1 mm，PCB 提示 571→570，全量 PCB/ERC 提示 8,025→8,024；一项采纳，无回滚。前后物理字段对比只发现目标走线宽度变化，其端点、网络、铜层顺序和层叠均不变。候选文件哈希和原生复检通过，注入前公开原工程和注入后试修源副本均未被自动覆盖。

[实测摘要与精细差异](examples/six-layer-repair-validation.json) · [故障定位报告](examples/six-layer-fault.md)。

两个样例验证源记录解析和真实引擎的定位关联，以及一个明确的受控内层线宽修复，不是任意 PCB 自动修复、盲埋孔实物评估或实物电气验证。
