# BoardPhase 1.2：自主复核、拓扑理解与跨进程记忆

沿用 [1.1 Agent 指南](../v1.1.0/AGENT_GUIDE.md) 的安装、工作目录与原生引擎配置。没有新增模型依赖。工程事实来自证据包的重新核验；板级用途仍为假设；真实电气功能仍需工程师和实物验证。

## 一次有界的任务

操作方在工作目录下准备专用工程子目录，一个独立日志，以及可使用的真实 EDA 引擎。调用：

```bash
bs agent --describe
bs agent --workspace /path/to/workspace --request cycle.json --journal board-history.sqlite3
```

```json
{"schema":"boardphase.agent-request/1","id":"rtc-review","action":"review_cycle","args":{"engine":"kicad","project":"rtc/board.kicad_pcb","out":"review-rtc","board_key":"rtc-demo"}}
```

默认只读源工程、运行实际检查并生成新 `check/` 证据，聚合接口线索、持久记录结构指纹。设置 `"repair":true,"max_attempts":1` 则额外在新 `repair/` 副本走既有试修事务，强制重新检查及回滚，保存 `repair-report.md/json`。完整流程写 `workflow.json`。不允许原地保存、任意脚本、放宽规则或自动换件接线。任何源工程哈希变化都会停止工作流；候选指纹不写成原始工程历史。可重复对同一板子运行，但输出目录每次必须是全新目录。

## 给 AI 查数据而不是猜

| 动作 | 参数 |
|---|---|
| topology | evidence；section=component/net（必须给出精确 target）、interfaces/power；offset/limit 1–100 |
| compare_boards | before/after；section=connections/components/nets/metadata/pin_attributes；offset/limit |
| remember_board | evidence、board_key；核验证据后保存指纹 |
| board_history | board_key、offset/limit；跨进程读取，不重跑模型 |
| cgk_learn_connection | project、netlist、ref、pin、net；需显式允许 CGK |

```json
{"schema":"boardphase.agent-request/1","id":"net-lookup","action":"topology","args":{"evidence":"review-rtc/check/evidence.json","section":"net","target":"/SDA","limit":20}}
```

精确按证据所用的位号、引脚号和网络名返回连接记录，不用模糊子串；EasyEDA 旧材料中的名称已被规范化，查询的是该材料里的记录而非原始逐字符名字。KiCad 引脚属性由已经核验的 raw XML 网表提取，仍然只是库属性（不是测量结果）。`interfaces` 要求 I²C/SPI 相关网络标签成组并共享至少两个实际器件，或同一个 IC 的明确库引脚标签且均有其他连线器件。仅依据名字不判定接口。两个证据基础分开显示，不合并为置信概率。电源段显示已记录的 `power_in/power_out` 类型，不推断实际供电、电流或电压。

比较精确**记录集合**，即使计数完全相同也能发现交叉误接记录；不检测铜箔连通或制造安全，不替代原生前后 DRC（也不证明两个文件来自同一个物理板）。不同 EDA 证据格式拒绝比较。有界器件标注、引脚属性与拓扑指纹独立；原始完整库信息或位号规范化可能有损失。

## 持久记忆和主动学习

`board_key` 是操作者/调用方标识，不是已认证的板子身份。日志只保留结构摘要、哈希、证据哈希和计数，旧 1.1 日志自动做增量迁移；相同结构和有界元数据的再次捕获不产生新结构版本。判词变化可通过原生检查/报告另行复核。历史不复制整份原始网表，重新分析时应保留源证据。相同内容的多次捕获不是独立物理训练样本。

对 EasyEDA，在 [已核验的 CGK 环境](../v1.1.0/AGENT_GUIDE.md#agh-cgk-可选接入) 下添加 CLI 参数 `--enable-cgk-local-learning`，在复核请求中明确提供 `"cgk_learning_budget":2`（0–3）。AI 自主选择已经观察到的精确 IC 连接，优先关注接口相关网络；假设只用于选取关注点，不能作为学习证据。每次重新比对源 PCB 的真实 PAD_NET 字面记录和官方原理图网表中的对应 pin/net，后者还需双格式成员一致、页 UUID 匹配、无已知解析缺口。名称碰撞、歧义、冲突或缺失立即拒绝，任务报告中列明实际成功与失败；不额外请求模型或网络。单独使用 `cgk_learn_connection` 时亦有同样门禁。

CGK v0.15.0 的真实学习循环将一致记录写入可核验记忆，BoardPhase 持久保存最小回执；例如 `U1.21` 与 `SCL2` 的一致性，而非「接口已经正确工作」。CGK 治理只读工具扩展为拓扑、差异和历史查询。长时检查/试修仍使用有界 Agent；不更改 CGK 核心，也不更新模型权重。

## 实测示例

实际 KiCad 10.0.8 的两个公开样板由 Agent 自主复核、试修并生成详细报告。RTC 工程 8 器件 / 8 网络 / 32 连接点，发现两种 I²C 线索（网络标签和芯片库引脚）；温度传感器工程 22 / 21 / 71，依据 U1 引脚标签发现 SPI 线索；两次分别 10→9 和 28→27 原生判词，均接受一个修复候选，网表拓扑指纹保持不变。此为受控真实引擎测试而不是所有故障准确率。

现有官方四层 LED 工程真实捕获数据 295 / 74 / 693，三项接口假设（两组 I²C 和一组 SPI），另可得到器件职责线索；CGK 实际学习具体引脚事实并拒绝不一致网络。详见 [跨板型复核摘要](examples/real-cycles.json) 与 [CGK 连接学习回执](examples/cgk-connection-receipt.json)。

后续 1.2.1 修正学习经验跨参数错误迁移，见[真实持出板对照评估](../v1.2.1/LEARNING_VALIDATION.md)。
