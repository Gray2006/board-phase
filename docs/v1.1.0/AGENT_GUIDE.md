# BoardPhase 1.1：AI 自主使用、修复报告、经验与 CGK 接入

BoardPhase 1.0 的修复安全约束保持不变。AI 不是任意代码执行者，不能自动覆盖原始工程、改变规则阈值或把诊断/功能猜测当成真实电气结论。

## 人和 AI 共用的报告

CLI 的 `bs kicad-repair`、`bs eda-repair` 以及 Agent 的 `repair_copy` 在事务结束后自动重新核验证据并写两个文件：`repair-report.md` 人类报告、`repair-report.json` 机器报告。包含逐项原生判词、对象与位置、规则、尝试的参数和采纳/回滚原因、证据哈希与引用、尚未解决的问题和对应优化方案。

```bash
bs repair-report repair-kicad
bs repair-report repair-kicad --json
# 如果旧结果目录还没有报告，生成新文件；不会覆盖已有报告
bs repair-report repair-kicad --write
```

[实际 KiCad 修复报告（Markdown）](examples/rtc-repair-report.md) · [机器 JSON](examples/rtc-repair-report.json)。实测来源：v1.0 的 RTC 公开工程受控违规，1.1 的 Agent 调用真实修复引擎后自动生成。报告中的原始观察不等于全部证实的电气错误；未认证来源或缺少候选文件时明确降级。

## AI 工具调用

操作方把工程和输出所在目录设为 workspace。工程须单独放在其子目录；新输出目录不得位于源工程内。请求使用严格 JSON，未知键、绝对路径、目录穿越、符号链接与任意引擎命令拒绝。引擎可执行路径仅由操作方的 CLI 参数设置，不是模型请求的一部分。

```bash
bs agent --describe
bs agent --workspace /path/to/workspace --request request.json --journal boardphase-learning.sqlite3
```

`--request -` 支持 stdin。响应为 `boardphase.agent-response/1`，有明确 status、id、action、result，失败为结构化 error 与非零退出码。过程不请求模型 API；库也可通过 `from boardphase.agent import Agent`，`Agent(workspace).execute(request)` 使用。

| action | 目的 |
|---|---|
| describe | 工具列表及参数契约 |
| inspect | 已核验证据，overview/components/nets/connections/findings/functions 分页与字面查询 |
| diagnose_easyeda | 给出源工程与可选已采集 DRC/网表/叠层文件，离线规则诊断 |
| native_check | KiCad 原生 DRC/ERC；EasyEDA 仅离线副本实际采集，输出证据与本地采集回执 |
| repair_copy | 两种引擎受支持的现有试修，报告文件与修复统计 |
| repair_report | 详细报告逐段分页，按需新建报告文件 |
| learn_feedback、strategy | 重新核验保存的证据，去重统计经验并输出排序建议 |
| cgk_learn_presence、cgk_receipts | 操作方显式启用的可选 CGK 学习与回执 |

例如，实际引擎检查请求：

```json
{"schema":"boardphase.agent-request/1","id":"check-1","action":"native_check","args":{"engine":"easyeda","project":"project/board.eprj3","out":"diagnosis"}}
```

AI 可调用 repair_copy（同样的 engine/project/out 参数，另有 max_attempts 1–8），但只能写新副本并遵守原有门禁。未知问题、功能意图不确定的接线、换件一律人工复核。

## 板子功能理解：事实和假设分离

核验记录可按组件、网络、引脚连接、引擎判词逐条查询，原始文字视为数据而非指令。每条事实关联证据文件哈希和来源段；哈希校验不认证外部引擎身份。EasyEDA 历史诊断包核验覆盖材料及回放，不对外部定位元数据作签名认证。

函数分组以可见料号、连接记录与小型固定厂商资料目录作为证据。匹配 USB-C 标签和 USB 网络名仅提示接口候选；LED 显示假设须存在真实驱动器和多颗 LED 在共享非电源网络上的连接记录。部件类别及功能组始终标为 `hypothesis_not_confirmed`，不证明设计用途、协议功能、电气正确性或真实工作电压。无资料则保留未知。首次词表参考 [WCH CH32V203](https://www.wch.cn/downloads/CH32V20x_30xDS0_PDF.html)、[Holtek HT16K33A](https://www.holtek.com/webapi/116745/an0363env110.pdf)、[ST LSM6DS3TR-C](https://www.st.com/en/mems-and-sensors/lsm6ds3tr-c.html)、[ADI DS3231](https://www.analog.com/en/products/ds3231.html)、[ADI MAX31865](https://www.analog.com/en/products/max31865.html) 等原厂资料；不复制 pinout、电气参数或臆造设计功能。见[真实四层公开工程功能查询样例](examples/badge-context.json)。

## 自主学习、迭代、安全边界

本地 SQLite 日志由操作方通过 --journal 指定且须在工程外，不依赖网络。每次 Agent repair_copy 完成自动尝试重新核验报告并反馈到日志，也可另调 learn_feedback；只有候选文件哈希一致及真实逐次证据完整的 KiCad 采纳/回滚才进入逐次统计。原生 EasyEDA 的 v1.0 证据覆盖整体重新打开复检，只有逐次日志，作为**整体经验**保存，不冒充独立逐次训练样本。报告缺失、回滚证据缺失、重复案例、冲突结果不会虚增经验。不同源设计摘要不是独立物理板，更不是真实错误准确率。

排序只调整本来已允许的 KiCad 候选顺序，且只参考相同引擎版本、规则和操作类型下的观测与回滚；没有证据就保守，中途实际验证仍然强制。不可学习修改规则、放宽 DRC、扩充可执行动作、更新模型参数或认定设计正确。

## AGH-CGK 可选接入

实际核查 CGK v0.15.0 提交 [432728c](https://github.com/Gray2006/AGH-CGK/tree/432728cea84bd0e0f60c38f8a6a141e3f19a3be6)。使用既有 `CGKContext`、`LearningLoop`、`RetrievalResult`、`FrameworkRun/ToolSpec`，无需更改 CGK 核心、无需发起模型请求。CGK 与 BoardPhase 对 AGH 的依赖版本约定不同，已实际用当前 BoardPhase AGH 5.14.0 + CGK v0.15.0 源码验证最小调用；不宣称全部 CGK 功能兼容。不把 CGK 强制进 BoardPhase 安装依赖，不在同一环境擅自替换 AGH。

```bash
# 在已核验的兼容 Python 环境中，使用固定源码
git clone https://github.com/Gray2006/AGH-CGK.git cgk
git -C cgk checkout 432728cea84bd0e0f60c38f8a6a141e3f19a3be6
# Linux/macOS 示例；Windows PowerShell 使用 $env:PYTHONPATH
PYTHONPATH="$PWD/cgk/src:$PYTHONPATH" bs agent --workspace /path/to/workspace --journal boardphase-learning.sqlite3 --enable-cgk-local-learning --request cgk-request.json
```

CGK 学习请求：

```json
{"schema":"boardphase.agent-request/1","id":"learn-component","action":"cgk_learn_presence","args":{"project":"project/board.eprj3","netlist":"diagnosis/native/netlist.json","ref":"U1"}}
```

门禁将源工程文档记录与原生原理图网表作为两种不同来源，核对页 UUID、位号、可见器件描述以及两种官方导出格式的精确成员一致性。两个导出格式来自一个引擎，不能冒充两个独立证据。学习内容仅是具体哈希对应记录的器件存在一致事实；不是硬件真值或设计功能证明。CGK 原生记忆为当前上下文内存态，BoardPhase 持久保存可复核的最小回执；未来可用相同源证据重新学习，不自动训练模型权重。操作方显式批准本地学习，不发布原始工程数据。

可从 CGK 的治理工具调用只读接口：

```python
from pathlib import Path
from agh_cgk.loop import CGKContext
from boardphase.agent import Agent
from boardphase.cgk_bridge import build_cgk_read_tools

ctx = CGKContext()
agent = Agent(Path("/path/to/workspace"))
tools = build_cgk_read_tools(agent, ctx)
result = tools["boardphase_inspect"](
    evidence="diagnosis/evidence.bs.json", section="functions",
    idempotency_key="board-roles",
)
```

CGK 真实 FrameworkRun 预算与审计事件仅用于短时只读查询；长时间编辑器修复仍由受约束 Agent 动作运行，不能冒用短时 lease 或绕开原生门禁。
