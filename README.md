# 板相 · BoardPhase

**把一块板同时交给五个互不相见的视角，回答「这块板整体缺什么」，而不是「哪条规则没过」。**

`#嘉立创EDA AI生态热身赛` `#工具生态`

---

## 它解决什么问题

现有 DRC 回答的是「第 37 条规则在 U3 附近不满足」。工程师拿到几十条这种判词，
真正想知道的是另一类问题：

- 这块板的**主体**是什么，外围有没有反过来压过主体
- 哪些问题**不止一个角度**都指向同一个地方
- 哪两处判断**互相矛盾** —— 一个视角把它当前景，另一个把它当背景
- 五路看法合起来，**共同的缺口**在哪

规则清单答不了这些。它们不是「某条规则没过」，而是「这块板整体缺什么」。

## 它怎么回答

固定五个视角，取自格式塔组织原则，事先声明、不针对任何板型调过：

| 视角 | 在板上的读法 | 典型产物 |
|---|---|---|
| 邻近 proximity | 谁和谁挤在一起：共享回流、热耦合、密集扇出 | 成组的器件与网络 |
| 相似 similarity | 同类器件是否被一致对待：去耦是否处处到位 | 该有同伴却没有的孤例 |
| 连续 continuity | 源到负载的链路是否完整 | 断点、绕路、点对点无扇出 |
| 闭合 closure | 电源树与地回流是否闭合 | 悬空网络、单端连接 |
| 图形背景 figure-ground | 主体是什么，外围有没有拖后腿 | 被外围压倒的主体 |

合并**不靠投票，靠立场**：

- **共缺口** —— 过半视角都报同一个地方
- **冲突对** —— 一个镜头当前景、另一个当背景，同一条材料给出相反判断
- **一致图形** —— 过半视角都把它放前景
- **诊断线索** —— 少数看见、但没有任何视角反对

冲突对是这套方法最独特的地方：它不产生新告警，它产生的是**工程师应该亲眼看一眼的地方**。

## 安装

```bash
pip install agh-gestalt>=5.14
git clone https://github.com/Gray2006/board-phase.git
cd board-phase
pip install -e .
```

只需要 Python 3.10+。**不需要启动嘉立创EDA**就能做诊断与核验 —— 直读磁盘工程。

## 跑起来

```bash
# 看五个视角各自怎么定义
bs frames

# 读工程，打印三层材料（结构层 / 约束层 / 物料层）
bs read --project path/to/MyBoard

# 五视角诊断，输出结论与证据包
bs diagnose --project path/to/MyBoard

# 带上引擎 DRC 与引擎网表（推荐：这两个是权威数据源）
bs diagnose --project path/to/MyBoard \
    --drc drc.json --netlist netlist.json

# PCB 与原理图两侧判词可以同时给（项名会带 PCB_/SCH_ 前缀区分来源）
bs diagnose --project path/to/MyBoard \
    --drc pcb-drc.json --drc sch-drc.json --netlist netlist.json

# 用模型格子读材料（每次调用落盘，可用 --llm-replay 离线回放）
bs diagnose --project path/to/MyBoard --llm command-code
bs diagnose --project path/to/MyBoard --llm-replay evidence/MyBoard.llm.json

# 题库：批量采集材料 / 体检够不够 30 块
bs corpus collect
bs corpus check

# 单独检查一份 DRC 结果（结果不完整时退出码为 5）
bs drc drc.json --project path/to/MyBoard

# 离线核验：不联网、不开EDA，重放一遍并逐位比对
bs verify evidence/MyBoard.bs.json

# 演示篡改检测：改一个字段再验，看能不能抓到
bs tamper evidence/MyBoard.bs.json --field readings
```

`.eprj3` 工程有三种给法：清单文件 `<name>.eprj3`、工程目录、或内含唯一工程的父目录。

## 从引擎取权威数据

板相直读磁盘能做出诊断，但有两类数据只有引擎自己知道：**DRC 判词**与**网表**。

一条命令取齐：

```bash
bs collect --project path/to/MyBoard
#   [ok] drc      PCB DRC 已落盘（failed，15 条）
#   [ok] sch_drc  原理图 DRC 已落盘（3 页）
#   [ok] netlist  网表已落盘
#
# 接着跑诊断：
#   bs diagnose --project path/to/MyBoard --drc ... --drc ... --netlist ...
```

它自己开会话、等工程加载、切画布、原样落盘、回读校验。有同工程的活会话就复用，
不重开；用完不关——关掉会让人正在看的窗口消失。

要手工做的话，采集脚本在 `scripts/` 下，通过官方 `invoke` 在编辑器命令空间里跑：

```bash
# 打开工程（注意：--path 要指到 .eprj3 清单文件，不是目录）
lceda-pro open --path MyBoard/MyBoard.eprj3 --headless true

# 取 DRC（需要 PCB 画布激活，脚本会自己切）
lceda-pro invoke --session <id> --code-file scripts/collect_drc.js > drc.json

# 取网表（需要原理图画布激活，脚本会自己切）
lceda-pro invoke --session <id> --code-file scripts/collect_netlist.js > netlist.json
```

脚本都自己完成「激活对应画布」这一步。三处实测坑（都写进了 `bs collect`）：

- 在错误的画布上调接口会**静默返回空**，不报错
- `open` 返回后可以立刻调用，但工程还没加载完（约 1 秒），此时所有 `dmt_*`
  查询返回 null，采集脚本报 `NO_SCH`——看着像「没有原理图」，其实还没加载
- `--path` 只认 `.eprj3` 清单文件，传目录报 `INVALID_ARGS`

## 报错会带下一步

```
$ bs drc drc.json
错误：DRC 结果文件不存在：drc.json
  下一步：用 scripts/collect_drc.js 从编辑器取，或在 --drc 里换成已有文件
```

认不出的错误不编建议——编错建议比没建议更坏，人会照着做。

### DRC 结果不完整的语义

引擎在「有规则检查失败」时会把 `state` 置为 `incomplete`、`failedItems` 大于 0。
此时**不能当成检查通过**，也不能当成板子有问题——是「这次没查完」。

板相把它当成独立状态：

- `bs drc` 与 `bs diagnose` 遇到不完整结果时**退出码为 5**
- 诊断输出里明确写「判词只作线索，不能当结论」
- 证据包里 `drc_complete` 为 `false`

退出码 5 与「板子有问题」（退出码 0，结论里写违规）分开，是刻意的：
混成一个，CI 会把没查完当成通过，也会把没查完当成板子坏了。

### 网表优先于 PAD_NET 反推

不给 `--netlist` 时，连接关系从工程文件的 `PAD_NET` 记录反推。那有两个短板：

1. 原理图侧的网络只能看到「存在」，看不到它连了哪些器件
2. `PAD_NET` 只覆盖 PCB 已布局的器件，原理图里有、PCB 里还没摆的会整个丢掉

给了 `--netlist` 就用引擎网表——它由原理图连接关系生成，不受布局进度影响。
两种格式都取（`JLCEDA` JSON 拿器件属性，`Protel2` 文本拿网络分组），互相交叉校验：
两份对同一网络的连接点数不一致时会记进 `caveats`，不悄悄采信一份。

### 案例：官方样例工程

仓库里带了一个真实的嘉立创EDA官方工程作为回归样例：

```bash
bs diagnose --project tests/fixtures/eprj3-example
```

输出（实际运行结果）：

```
板相诊断 · eprj3-example
材料：14 器件 / 2 网络 / 0 判词 / 7 文档
读数：5 次，1 轮，终止原因 gaps_closed

共缺口：无
冲突对：无
一致图形（过半视角都上前景）：GND, VCC
诊断线索（少数看见、无人反对）：C, C1, C2, C3, L, L1, L2, R, U

判为多义：consensus 0.154 / entropy 0.726
```

这块板结构简单，五视角读出的东西也简单 —— 这本身是对的：**工具不该在没有问题的地方
制造问题**。可疑的地方会以冲突对或共缺口的形式出现。

## 两种读法：规则格子与模型格子

同一套材料，同一个蜂巢，两种格子去读。

| | 规则格子（默认） | 模型格子（`--llm`） |
|---|---|---|
| 判据 | 字面规则，纯函数 | 模型理解 |
| token | 零 | 每轮 5 次调用 |
| 重放 | 重跑就一致 | 用落盘回答回放，**不调模型** |
| 用途 | 基准、离线核验、把「链路坏」与「读不懂」分开 | 真的换个角度重看 |

规则格子有个固有局限：它是纯函数，reframe 给它换视角，它照样按同一套字面判据算。
所以没判词时第 1 轮就 `gaps_closed` 终止——它没有「换个角度重看」这个动作。
模型格子会看到「上一轮打架的是这些项」，于是真的调整优先级，通常跑满 3 轮收敛。

**模型输出不确定，重跑必然不同。** 所以模型格子每次调用都落盘（提示词、回答、两者哈希），
核验时用落盘回答回放而不是重新问模型。声称「重跑模型得到同样结论」是骗人的。

## 题库：为什么非要 30 块板

单块板上跑出漂亮结论，可能只是这块板的巧合。「五视角合并比平铺告警更有用」
这种主张，必须在一批来源不同的真实工程上都成立才算数。

`bs corpus` 管三件事，分开做：

1. **搬运** —— 材料落到 `corpus/<id>/`，不开编辑器，可批量离线重复
2. **体检** —— 够不够 30 块、每块有没有许可、有没有被标过
3. **标注** —— 这块板真正该看的关键项。**工具只给候选，`labeled_by` 必须有人填**

体检有硬门槛：

```
$ bs corpus check
题库：3 / 30 块（还差 27 块）
采集可用：3 块
未标注 3 块：official-format-example, ...

还不能对外这么说
```

`ready` 要三条同时满足：够 30 块、每块有许可、每块被标过。
**「查得到工程」不等于「能拿来用」。** 差 27 块就是差 27 块，不粉饰。

采集时网络数用去重后的网络名，不用 `len(material.nets)`——后者是连接点列表，
295 器件板的 693 个焊盘连接会被报成 693 个网络，虚高十倍。

## 可核验

每一份诊断产出一个证据包（`boardphase.evidence/1`），内含材料全文、材料哈希、五个视角
的定义、每次读数、每轮合并结果、最终结论。

`bs verify` 做三件事：

1. 比对材料哈希 —— 材料被改立刻发现
2. 本地重跑规则格子，与包内每条读数逐字段比对
3. 从重放读数重新合并，与包内结论比对

篡改会落在三层之一，定位能具体到字段：

```
核验结论：TAMPERED
  材料哈希一致：是
  重放读数：5 条
  不一致：1 处
  readings[0].figure
    期望 ['GND', 'C1', 'C2', 'C3', 'L1', 'VCC']
    实际 ['GND', 'C1', 'C2', 'C3', 'L1', 'VCC', 'FAKE']
```

它**不验**结论对不对 —— 那是工程师的判断。它验的是「这份记录确实是按这套规则算出来的，
没被改过」。

## 嘉立创EDA 官方接口的用法依据

本项目的引擎侧数据全部走官方对外开放的接口，不解析内存、不逆向：

| 用途 | 接口 | 依据 |
|---|---|---|
| DRC 检查 | `pcb_Drc.checkDetailed({includeGroups})` | `lceda-pro doc api --class-name PCB_Drc` |
| 读最近 DRC | `pcb_Drc.getDrcResult()` | 同上 |
| 网表 | `sch_Netlist.getNetlist('JLCEDA' \| 'Protel2')` | `doc api --class-name SCH_Netlist` |
| 激活画布 | `dmt_EditorControl.openDocument/activateDocument` | `doc api --class-name DMT_EditorControl` |
| 文件校验 | `lceda-pro format validate --file x.esch2` | `lceda-pro format --help` |

开发中靠 `format validate` 抓出的三处错误值得记下来：文档头 `type` 是 `DOCHEAD`
而不是 `DOCTYPE`、需要 `docType` 字段、行尾必须 LF。手写的工程在这些地方全错，
而官方样例一次通过——**这就是为什么测试用官方样例而不是自造工程**。

## 工作方式

```
.eprj3 工程（磁盘）
    │  直读，不连编辑器
    ▼
三层材料 ──── L1 结构：器件 + 连接 + 网络
    │        L2 约束：引擎判词
    │        L3 物料：位号 + 料号 + 类别
    ▼
五个视角（固定集，事先声明）
    │  每格只看材料 + 自己那个视角，互相看不见
    ▼
按立场合并 ── 共缺口 / 冲突对 / 一致图形 / 诊断线索
    │
    ▼
证据包 + 人读结论
```

视角之间**不通信**。它们唯一共享的是材料本身。这一点是硬约束：如果格子之间能通气，
「多视角」就退化成一次讨论，而讨论会收敛到最先开口的那个。

## 已知边界

- **规则格子不做电气推断**。它只认字面结构：谁和谁同名、谁只出现一次、谁连了几条。
  「这块板缺去耦」这类判断需要模型格子（`--llm`），规则格子做不了。
- **封装名与器件名**在工程文件里是库文档 uuid，可读名在库文档里，而库文档不在工程目录内。
  材料里不会把 uuid 当名字显示。
- **一个焊盘挂两个网络**这类真实冲突会保留两条记录，不悄悄去重。
- 引擎判词（L2 层）需要调用方自己取；本工具不连编辑器，也不复现 DRC 引擎的结论。
- **题库还没到 30 块**。当前 3 块（官方格式样例、官方 CLI 四层板、自有 555 呼吸灯），
  差 27 块。`bs corpus check` 会如实报差距，退出码 5。凑够之前不声称
  「在一批真实工程上验证过」。
- **题库的关键项待人工复核**。工具给了候选（一致图形 / 冲突对 / 诊断线索），
  `labeled_by` 为空表示还没人确认过。
- **模型格子需要密钥**。板相不管理密钥，只从环境变量读（如 `COMMAND_CODE_API_KEY`）。
  没配密钥时用规则格子或 `--llm-replay` 回放落盘记录，都不需要联网。
- **单页 DRC 会漏**。`sch_Drc.check` 只查当前激活页，所以采集脚本逐页跑；
  引擎每页返回**整张原理图**的违规，本工具按 `primitiveId + sheet` 去重，
  否则 1 条违规会被报成 N 条。

## 开发

```bash
pip install -e ".[dev]"
python -m pytest -q
```

27 个测试，覆盖解析层、材料层、五视角、诊断、核验与三类篡改检测。
测试用真实的官方 eprj3 工程作为输入，见 [tests/fixtures/README.md](tests/fixtures/README.md)。

## 许可

MIT
