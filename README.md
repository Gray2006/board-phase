<div align="center">

# <img src="assets/brand/project-icon.png" width="24" height="24" alt="" /> BoardPhase · 板相

**让 AI 从多视角读懂电路，辅助设计、审板、修复与可验证的工程协作。**

An open-source PCB engineering workspace for multi-perspective review, design assistance, and verifiable changes.

<sub>板相 · Understand circuits. Design. Verify.</sub>

[![BoardPhase PCB Engineering](assets/brand/boardphase-badge.svg)](#核心能力)
[![Latest release](https://img.shields.io/github/v/release/Gray2006/board-phase)](https://github.com/Gray2006/board-phase/releases/latest)
[![CI](https://github.com/Gray2006/board-phase/actions/workflows/verify.yml/badge.svg)](https://github.com/Gray2006/board-phase/actions/workflows/verify.yml)
[![Python 3.11+](https://img.shields.io/badge/Python-3.11%2B-3776AB)](pyproject.toml)
[![MIT License](https://img.shields.io/badge/License-MIT-16856A)](LICENSE)

[核心能力](#核心能力) · [快速开始](#windows-桌面版) · [自动布线](#自动布线kicad-10) · [设计与原型](#从电路目标到可检查的原型) · [模型接入](#模型诊断与对比) · [诊断评估](#诊断评估) · [更新记录](CHANGELOG.md) · [正式版本](https://github.com/Gray2006/board-phase/releases)

</div>

BoardPhase 是一个面向 PCB 工程师与智能体开发者的开源工具。用五种相互独立的视角看同一块板，找出需要复核的器件、网络和物理条件，并结合原生编辑器检查结果进行受约束的工程修改。支持嘉立创 EDA 的 `.eprj3` 工程及 KiCad 10。

## Windows 桌面版

[Windows x64 安装程序](https://github.com/Gray2006/board-phase/releases/download/v2.2.0/BoardPhase-2.2.0-windows-x64.exe) · [ZIP 备用下载](https://github.com/Gray2006/board-phase/releases/download/v2.2.0/BoardPhase-2.2.0-windows-x64.zip) · [全部版本与校验文件](https://github.com/Gray2006/board-phase/releases) · [图形界面入门](docs/v2.0.0/README.md)

开发版首次使用可打开 [嘉立创 Prompt Badge 四层板新手教程](docs/PROMPT_BADGE_TUTORIAL.md)，从切换内层到定位传感器和查看供电线宽。

开发版可点击桌面窗口右下角的 **检查更新**，按需联网查询 GitHub 最新正式版。发现新版后可打开发布页手动下载。检查时不上传工程，也不会自动安装。

## 核心能力

- **多视角电路理解与智能审板**：结合结构、物料、约束、物理层和原生 DRC 判词审视工程，定位器件、网络和待复核问题。[工程理解](#先读懂一块板) · [诊断评估](#诊断评估)
- **设计辅助与可检查的原型**：在目标和约束内生成受支持的 KiCad 教学原型，查询器件手册，辅助理解原理图和 PCB。[原型设计](#从电路目标到可检查的原型)
- **受约束布线与试修**：支持符合条件的低速双焊盘网络补线及部分原生编辑器试修；修改在副本上进行，并通过重新检查与回滚保留原工程。[自动布线](#自动布线kicad-10) · [自动修复闭环](#自动修复闭环10)
- **多模型协作与工程记忆**：支持按需接入模型、记录已确认的预算、选型和待办；云端问答发送前可预览。模型结论仍须核对工程证据。[模型诊断与对比](#模型诊断与对比)
- **桌面与命令行工作流**：Windows 桌面客户端可以导入工程、切层定位、查看离线报告；命令行支持批量诊断和证据回放。[Windows 桌面版](#windows-桌面版) · [源码安装](#从源码安装命令行)

**当前正式版本：** [v2.2.0](https://github.com/Gray2006/board-phase/releases/tag/v2.2.0) · [发布说明与使用边界](docs/v2.2.0/RELEASE.md)

BoardPhase 的原生自动修改能力受编辑器、板型、几何和规则范围限制，不替代工程师的电气、工艺与安全复核。详见[已知边界](#已知边界)。

#嘉立创EDA AI生态热身赛

## 自动布线（KiCad 10）

打开 `.kicad_pcb` 后，点击 **自动布线**，选择网络、线宽、间距、是否允许换层和尝试次数。默认只使用 F.Cu 与 B.Cu。六层或更多层的板可在允许列表中加入指定信号内层，例如 `F.Cu,In2.Cu,B.Cu`。请先核对叠层，避免把参考面用于走线。

开发分支已在 [CM5 Minima 六层实板工程副本](docs/v3.0.0/SIX_LAYER.md) 上用 KiCad 10 验证单网内层补线、通孔换层、重铺地铜和失败回滚。原板已有 4 条 DRC 错误，补线未新增错误。

```bash
bs autoroute --board project/main.kicad_pcb --out route-result --width 0.2 --gap 0.2 --width-for GND=0.35 --budget 16
bs autoroute --board project/main.kicad_pcb --out route-clk --net CLK --layer F.Cu --layer In2.Cu --layer B.Cu
```

- 输入需要闭合的 Edge.Cuts 轮廓和带 UUID 的焊盘。KiCad CLI 10 提供未连接项。仅处理两端均能定位到同一网络焊盘的项目。已有走线不会被删除或移动。
- 搜索使用水平、垂直和 45° 线段，可增加直径 0.6 mm、孔径 0.3 mm 的通孔。使用 `--no-vias` 禁止新孔。按网络设置线宽时要匹配完整网络名。路径受局部搜索窗口、网格和节点数限制，失败时会尝试更细网格。
- 程序只写入工程外的新目录。同网路径成组复检，目标未连接须消失且不能增加违规、未连接或原理图差异。失败时回滚并复检。只有接受了走线才会保留 `candidate/`。查看 `routing.json`、`before.json` 和 `final.json` 核对结果。退出码 0 表示没有剩余未连接项，5 表示仍有未连接项或检查未完成。已有 DRC 警告仍需人工核查。
- 适用于普通低速信号补线。搜索考虑焊盘包围盒、已布走线、过孔、板框和板级多边形禁布区，其他几何约束依赖原生 DRC。封装内禁布区或特殊板框可能被拒绝。没有自动处理差分、等长、阻抗、回流或功率要求。

### 嘉立创 EDA 专业版自动补线（实验）

打开 `.eprj3`，在「自动布线」里选择一个尚无走线、过孔或覆铜的双焊盘网络。当前限矩形或圆角矩形板框、最多 64 段（含换层）。优先同层，默认可在顶层和底层间通过直径 0.6 mm、孔径 12 mil 的通孔换层。可用 `--no-vias` 禁用。使用桌面铜层列表或重复 `--layer` 指定实际层名，例如 `--layer "Top Layer" --layer Inner1 --layer "Bottom Layer"`。内层仅允许明确标记为信号层且没有覆铜声明的层。请自行核对参考平面、回流和过孔工艺。请仅用于普通低速信号。

```bash
bs autoroute --board project/main.eprj3 --net BOOT1 --out preview --width 0.1778 --gap 0.127 --grid 0.1 --plan-only
```

预览成功退出码为 0，`plan.json` 中 points 和 width 单位为 mil，path 单位为 mm。预览不写板，未验证覆铜间距、特殊规则及电气性能。省略 `--plan-only` 或使用桌面按钮会尝试调用本机编辑器在离线副本内布线。程序要求原生未连接项与焊盘匹配，保存重开后目标消失、无新增判词、网表和叠层不变、仅新增计划走线。失败丢弃工作副本。

已在 [Prompt Badge 官方样例](https://github.com/easyeda/using-easyeda-cli-to-design-pcb-with-ai/tree/84560a02a06ae3804fc7fb548f816f890463e947/board/rev3-4layer) 副本上验证离线寻路。复现命令为 `python scripts/verify_eda_route.py board/rev3-4layer/prompt-badge-4layer.eprj3 demo-route --plan-only`，脚本只在副本中移除 BOOT1 的两段线。加上 `--cross` 并换用新的输出目录可测试 KEY 网络跨层寻路（移除 9 段线和 2 个过孔）。以下为 BOOT1 和 KEY 各自独立的测试结果。[嘉立创国内版](https://github.com/Gray2006/board-phase/actions/runs/52409526266)和 [EasyEDA 国际版](https://github.com/Gray2006/board-phase/actions/runs/52409520477) 4.1.140 均已通过原生补线验证。保存重开后未连接判词由 2 条降至 0 条，仍有 1 条其他 DRC 记录。KEY 走线使用顶层、底层和两个通孔，编辑器重算覆铜后复检。开发分支已在 [OptoChess 六层主板副本](docs/v3.0.0/EDA_SIX_LAYER.md) 上完成内层离线寻路，六层原生复检待验证。此处的原生工作流只运行布线专项，未复跑独立线宽回滚挑战。

[下载 Windows x64 正式版](#windows-桌面版)

## 先读懂一块板

拖入工程，查看「原板电路推断」，再问「这块板的用途是什么」「各内层有哪些参考面」。以官方 Prompt Badge 四层板为例，板相会列出 CH32V203 与两颗 HT16K33 的两组疑似 I²C 总线，展示 Inner1 地铜与 Inner2 的 5V 铜。下方的原生检查单独列出编辑器判词。

「工程记忆」用来保存已确认的预算、选型理由、否决方案和待办。内容以明文保存在本机应用数据目录，按工程路径恢复，清空保存即可删除。覆盖同名工程后请重新核对。不要记录密钥。模型问答会带上这些笔记，云端发送前可预览并取消。

[本版说明与使用边界](docs/v2.2.0/RELEASE.md) · [Windows 下载](#windows-桌面版)

## 从电路目标到可检查的原型

**生成原型** 可创建分压、RC 高通或低通 KiCad 教学工程，完成原理图、布局、走线和原生错误检查。打开真实工程后，使用 **查手册** 获取厂商页码，再结合原板引脚与最近三轮对话追问。支持范围见[三个可复现实例与验证边界](docs/v2.0.0/README.md#从意图到教学原型)。复杂板仍需工程师设计，嘉立创试修限受支持的顶层直线线宽，KiCad 另支持部分独立丝印移动。

## Windows 安装与下载说明

下载中断时，可在 PowerShell 中进入下载目录，使用以下命令断点续传。若文件校验失败请勿运行。也可从 [v2.0.0](https://github.com/Gray2006/board-phase/releases/tag/v2.0.0) 获取上一版。

```powershell
$file = "BoardPhase-2.2.0-windows-x64.zip"
$url = "https://github.com/Gray2006/board-phase/releases/download/v2.2.0/$file"
curl.exe -fL --retry 3 -C - -o $file $url
if ($LASTEXITCODE) { throw "下载未完成" }
$expected = ((Invoke-RestMethod "$url.sha256") -split '\s+')[0]
if ((Get-FileHash $file -Algorithm SHA256).Hash -ne $expected) { throw "校验失败" }
Expand-Archive $file -DestinationPath BoardPhase-2.2.0
```

安装后打开 **BoardPhase → 体验示例**，正式版输入 `U1` 并按 Enter 定位。无需 Python、Git 或模型密钥。安装包未签名，请核对 SHA-256。

拖入嘉立创 EDA 或 KiCad 工程后，可切层、缩放和定位器件。在「模型与引擎」设置本地或云端模型以及原生编辑器路径。点击「原生审板」后，可预览受支持的试修、确认执行并对照副本。程序不会覆盖原板。原生检查需另装对应编辑器，模型服务按需配置。

**命令行用户** 可继续使用下面的入口。 在四层板上切换铜层，定位最窄的电源走线，查看信号线与邻层地铜的覆盖关系，再用芯片手册复核去耦布局。

```bash
bs design --board "项目/板子.eprj3" --intent "SPI 运动传感器供电与去耦" --out review.html
```

[安装、可运行案例、官方四层板复现与视频简介](docs/v1.5.0/README.md) · [真实提交](https://github.com/Gray2006/board-phase/commits/main/) · [PR 记录](https://github.com/Gray2006/board-phase/pulls?q=is%3Apr)

### 目标验收表

| 目标 | 验收方法与结果 |
|---|---|
| 桌面原型生成 | 分压、低通和高通三例通过 KiCad 10.0.8 错误级 ERC、DRC 与一致性检查，仍有库警告 |
| 工程追问 | BME680 手册与引脚复核、低通原型 R1 跨轮定位，刷新工程清除短期对话，保留手动记录的工程记忆 |
| 嘉立创 EDA 工程审板 | 官方四层 Prompt Badge 可读取、切层和定位，映射 719 个焊盘 |
| 按型号查手册 | 5 家厂商 9 份固定版 PDF 通过下载和指纹校验，U5 由本地模型选择复核项 |
| PCB 图形对照 | 两版同步缩放与定位。KiCad 可附原生逐层 SVG，嘉立创图为源记录投影，仍有未覆盖图元 |
| 多层板实测 | [4、6、8、10、12 层工程](docs/v2.1.0/RELEASE.md#多层板实测)逐层报告，6、8 层另跑 KiCad 原生检查。16 层为构造测试 |
| 电源、回流与布局 | 可查最窄线段、邻层地铜覆盖、地过孔和供电电容距离。仅做几何筛查 |
| 三种顺序试修 | 正序、逆序、最小改动优先。KiCad 分压板注入线宽错误后三份副本均从 16 条观察降到 15 条，结果相同。原板哈希未变 |
| 异常处理 | 拒绝不完整源记录、证据错配与覆盖原板，未提供原生证据时标明未知 |

版本采用 x.y.z，x 用于重大突破，y 用于新增功能，z 用于优化和修复。

[查看真实 BME680 试修对照与复现步骤](docs/v1.4.0/README.md) · [下载交互式 PCB 示例](docs/v1.4.0/bme680.html)

## 从源码安装命令行

安装 Git 和 Python 3.11 或更新版本，在终端依次执行。默认使用本机规则，无需密钥、模型或 EDA 编辑器。

```bash
git clone https://github.com/Gray2006/board-phase.git
cd board-phase
python -m pip install -e .
bs demo
```

用浏览器打开终端打印的 `evidence/demo/0.html`。看到「核验通过」说明示例已完成诊断、生成报告，并成功重放 JSON。若找不到 `bs` 命令，试试 `python -m boardphase.cli demo`。Windows 若只有 `py` 命令，可用 `py -3.12` 代替 `python`。

**用 KiCad 画板时**，输入设计目标，先看走线和器件位置。已有原生检查 JSON 时加 `--evidence before.json` 高亮问题，追加 `--after candidate/board.kicad_pcb` 同步放大两版差异。

```bash
bs design --board board.kicad_pcb --intent "I2C 温湿度采集" --out design.html
```

桌面端和 `bs design` 的「原板电路推断」可离线列出部分型号对应的功能模块、疑似供电网络及焊盘。若同一器件接入成对命名的 SCL 和 SDA，会逐线查找连接到疑似电源的双引脚 R 位号器件。未找到时请核查模块内置上拉、板外上拉和自定义网络名。候选关系不能证明实际工作模式、装配状态或电阻取值。

默认只读、离线。装好 pdftotext 后可加 `--fetch` 自动查阅5 家厂商的 9 个已登记型号手册及部分 TI、ST 系列官网 PDF（非固定版本只校对前三页型号），或用 `--manuals manuals` 检索本地型号 PDF。可选本地 GGUF 模型为有依据的检查项排序。设计意图、引脚线索和原生违规分开展示，模型建议不会触发改板。

**接下来检查自己的板。** 将下方引号里的路径换成你的工程目录或清单文件。

```bash
bs diagnose --project "你的工程目录" --html evidence/review.html --out evidence/review.bs.json
bs verify evidence/review.bs.json
bs review evidence/review.bs.json
```

先看报告顶部的检查状态，再展开「问题位置与优化复核」，查看完整 DRC 目标、坐标、图层或原理图页，以及逐项证据和复核建议。旧证据仍可用 `bs review`，但没有原始定位字段时仅显示材料内的简化位置。未传入 DRC 时，只能看到工程文件中可读的结构信息。请保留配套 JSON，分享前检查工程名称、位号、网络和提示词是否可公开。

| 想做什么 | 命令 |
|---|---|
| 检查模型配置，不发请求 | `bs models` |
| 自动注入故障并生成评测报告 | `bs benchmark` |
| 批量诊断自带题库 | `bs corpus diagnose` |
| 导出定位与复核建议 JSON | `bs review evidence/review.bs.json --json` |
| 查看复核清单的结构评测 | `bs corpus evaluate --task review-list` |
| 阅读命令选项 | `bs diagnose --help` |


## 给 AI 自主调用

BoardPhase 同时提供人类可读报告和机器接口。AI 可以在操作方授权的工作目录内完成核验、分页理解器件及连接、调用原生检查、在新副本内试修，并根据证据积累经验；普通规则诊断、报告和查询不需要额外模型请求。

```bash
bs agent --describe
bs agent --workspace "/path/to/workspace" --request request.json --journal boardphase-learning.sqlite3
bs repair-report repair-kicad
```

## 多层板与精细定位

```bash
bs physical --engine kicad --project "board.kicad_pcb" --evidence "check.json"
bs physical --engine easyeda --project "board.eprj3"
```

按实际铜层声明、层叠与走线/过孔记录做分页查询；精确标识关联绑定源工程的真实原生 DRC，展示网络、层、坐标和数值。EasyEDA 原生采集回执可绑定引擎叠层与源工程；6 层 KiCad 支持内层走线与过孔跨度记录。保留精确源单位，不把记录当成实物测量或电气连通。Agent 可以开启 `physical_review`，附加人类及机器物理报告和前后物理字段对比。

[开发版 CGK 桌面学习与本地数据回馈](docs/CGK_LOCAL.md) · [v3 工程计划与验收状态](docs/v3.0.0/VALIDATION.md)

[多层板报告、命令与真实样例](docs/v1.3.0/MULTILAYER_GUIDE.md)

新增 `review_cycle` 一次完成原生检查、拓扑理解、持久结构指纹、按需试修、复检与报告；默认只检查，明确选择才试修。支持精确位号/网络查找、原理图引脚类型、I²C/SPI 接口假设、前后连接差异和历史检索。CGK 可在显式预算内自动学习 PCB 焊盘记录与原理图网表一致的连接事实。

自动修复结束后生成 `repair-report.md`（人类易读版）和 `repair-report.json`（AI 机器版）。人类报告先给出结论、具体器件/网络/层、修改前后和剩余优化方案；重复提示按类别汇总，完整原始记录和哈希放在可展开技术附录。功能理解报告严格区分实际器件/连接记录与功能假设。可选 AGH-CGK 接入支持核验后本地学习与治理下的只读工具调用；不自动放宽修复规则、修改模型权重或覆盖原工程。

[新版易读报告与阅读指南](docs/v1.2.2/REPORT_GUIDE.md) · [自主学习真实对照评估](docs/v1.2.1/LEARNING_VALIDATION.md) · [自主复核与板级记忆](docs/v1.2.0/AUTONOMOUS_REVIEW.md) · [AI 接入与学习指南](docs/v1.1.0/AGENT_GUIDE.md) · [修复报告样例](docs/v1.1.0/examples/rtc-repair-report.md) · [板级功能查询样例](docs/v1.1.0/examples/badge-context.json)

## 自动修复闭环（1.0）

1.0.0 的主要变化：不只是报告问题，而是由确定性策略在工程副本尝试修正，经真实编辑器重新检查决定保留或回滚。可由 AI/其他程序调用，不需要额外模型请求。**原工程不会被自动覆盖，副本仍须工程师复核，不能直接投产。**

```bash
# KiCad 10：明确的走线最小线宽违规、独立丝印文字位置
bs kicad-repair --board "project/board.kicad_pcb" --out "repair-kicad"
# 嘉立创 / EasyEDA Pro 4.1.140：明确规则的未锁定顶层直线最小线宽
bs eda-repair --project "project/board.eprj3" --engine "/path/to/lceda-pro" --out "repair-eda"
```

输出目录必须为工程目录外的**新目录**，并保存原生检查、试修结果与回滚结果。只有通过门禁的内容才会以 `candidate/` 副本提供；失败且无法核验回滚时丢弃工作副本。成功退出仅表示试修流程完成，具体是否接受候选看 `repair.json`，不是整个 PCB 已无错误。

| 功能 | 范围和门禁 |
|---|---|
| KiCad 线宽 | 引擎明确报告最小线宽并精确关联 UUID；仅未锁定、有网络的直线/圆弧；修改唯一线宽数字，不改网、中心线或规则。自动试修的目标宽度上限 1 mm。 |
| KiCad 丝印 | 仅独立板级未锁定文字，限定 1–2 mm 位移；保持文字内容、角度与图层；中心须处于可确认的单一凸形板框内部，再由实际 DRC 检查全部文字。 |
| EasyEDA 线宽 | 只识别原生 Track Error、顶层唯一未锁定直线、可核实的明确规则阈值；拒绝差分对和等长组；调用官方编辑器 API，检查所有直线状态及规则，保存并重开复检。 |
| 安全验收 | 不增加或恶化已记录的 DRC/ERC 观察、网表和连接记录不变；EasyEDA 还比较重开后的实际持久源记录、原理图及叠层。失败回滚并重新核验，不能确认则不提供候选。 |

不支持自动改电源架构、换器件、自动接线、推定悬空引脚意图、改差分/阻抗、改变规则或删除警告；不能保证各种电气错误的准确率、制造安全或实物功能。真实验证覆盖 RTC、温度传感器及 295 器件四层 LED 工程：[实测及约束](docs/v1.0.0/VALIDATION.md)。

## 修改前后复检

**KiCad 10（已实际运行原生引擎）**：安装 KiCad，确保 `kicad-cli` 可执行，PCB、原理图与工程设置文件同名。对同一工程的副本，在相同规则及库环境中检查、修改、再检查：

```bash
bs kicad-check --board "board.kicad_pcb" --out evidence/before.json
bs verify evidence/before.json
bs review evidence/before.json
# 在编辑器中确认问题并修改副本，再运行：
bs kicad-check --board "board.kicad_pcb" --out evidence/after.json
bs kicad-recheck --before evidence/before.json --after evidence/after.json --out evidence/delta.json
```

输出原生 DRC、ERC、原理图一致性检查、实际导出的原理图网表、逐条坐标与对象 UUID、独立走线网络记录差异，以及前后新增、消失、仍存在和无法跟踪的判词。原始报告包含库、项目及路径信息，分享前请确认。不会自动改板，不调用云模型。不相同的规则配置或库表会拒绝直接比较；外部库完整性、叠层和设计意图尚未验证。退出码 0 只表示命令完成。

**嘉立创 EDA**：先按 [实时采集说明](docs/EDA_LIVE_VALIDATION.md) 分别采集修改前后的 DRC、网表和叠层，使用 `bs diagnose` 得到两份证据，然后：

```bash
bs recheck --before evidence/before.bs.json --after evidence/after.bs.json --out evidence/delta.json
```

此路径仅比较完整导入判词；相同报告可能是旧数据。当前已通过独立 Linux CI 连接官方 EasyEDA Pro 4.1.140 国际版原生桌面桥，实际采集四层公开工程 PCB/原理图 DRC、网表和叠层。默认每次采集重新运行 PCB DRC。主分支 Actions 中可手动运行 Native EasyEDA, agent and CGK verification（不需要账号或密钥，仅验证固定公开样例）。详见 [原生联调报告](docs/EDA_LIVE_VALIDATION.md)。

## 能准确检测哪些问题？

| 检查对象 | 可提供的结论 | 不能据此断言 |
|---|---|---|
| PCB / 原理图 DRC | 逐条显示导入的规则、位号、图元 ID、PCB 坐标与图层或原理图页、引脚记录，给出有针对性的复核步骤 | 导入数据就是最新设计；没有违规即设计正确 |
| 同一引脚记录多个网络 | 明确定位记录矛盾 | 已证实实际电气短路 |
| 单器件网络、无可见连接的器件 | 精确列出材料中的标识与相关连接，提示对照原理图、实际网表、测试点和未布局情况 | 已证实断路或悬空引脚 |
| 丝印、间距、连接等导入判词 | 根据对应规则给出复核及优化方向，确认后再修改和重跑 DRC | 不需设计意图就可以自动修改硬件 |
| 模型过半缺口 | 只把实际存在于材料的目标列为待核实项 | 模型共识等于确定错误 |

`bs review` 是离线复核，不调用模型，不修改原工程；P0 先补资料、P1 优先复核、P2 普通复核、P3 模型线索，不是硬件安全或风险等级。没有 DRC、引擎网表或叠层时会明确显示缺失。用同一历史官方样例的两份引擎报告复测，15/15 条违规逐条进入定位报告，包括同一器件不同图元；不是新 EDA 联调或真实缺陷准确率。[验证明细](docs/v0.11.0/VALIDATION.md)。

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

## 离线报告

用浏览器打开 `evidence/demo/0.html`，无需启动服务或加载外部资源。报告和 JSON 都可能含有工程信息，分享前请检查内容。

1. 先看顶部的 DRC 提示，区分未提供、数据不完整和数据完整。数据完整时也可能有违规。
2. 在「优先复核」查看物理前提、共缺口和冲突项。展开少数视角的缺口，查看尚待确认的建议。
3. 展开「五视角读数」查看每次读数的前景、背景和缺口。条形长度表示对象数量，不能用来比较风险高低。
4. 在「证据索引」查找材料摘要，用 `bs verify` 重放同一次诊断的 JSON。HTML 本身不参与核验。

```bash
bs diagnose --project path/to/MyBoard --drc pcb.json --drc sch.json --html evidence/review.html --out evidence/review.bs.json
```

`--html` 可与 `--json` 一起使用，标准输出仍为 JSON。DRC 不完整时保留报告和证据，退出码为 5。

## 跑起来

```bash
# 看五个视角各自怎么定义
bs frames

# 读工程，打印四层材料（结构层 / 约束层 / 物料层 / 物理层）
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
bs diagnose --project path/to/MyBoard --llm-replay evidence/MyBoard.bs.json --out evidence/replay.bs.json

# 补上 L4 物理层（几层板、多厚、什么板材）
bs diagnose --project path/to/MyBoard --stackup stackup.json

# 采集前先查布局（清单与 pcb/、sch/ 是否同层）
bs check-layout --project path/to/MyBoard

# 题库：批量采集材料 / 体检够不够 30 块
bs corpus collect
bs corpus check

# 题库级诊断：一批板一起跑，看工具表现而不是单块板结论
bs corpus diagnose

# 把引擎数据一并收进题库（会把判词并进材料）
bs corpus collect --engine-dir .tmp/engine

# 单独检查一份 DRC 结果（结果不完整时退出码为 5）
bs drc drc.json --project path/to/MyBoard
bs drc sch-drc.json --json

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

板相也会检查数据是否齐全。PCB 结果缺少有效计数、违规明细缺失或条数不符时，
即使引擎返回 `passed`，也会标记 `complete: false`。原理图结果需要提供
`sheetCount`、各页唯一的 `uuid` 和 `violations` 数组。缺页、重复页或采集报错
都会影响完整性。CI 应检查退出码和 `complete` 字段。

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
## 模型诊断与对比

`bs models` 会根据安装的 AGH 版本列出供应商、默认模型和环境变量。配置状态只反映本机设置，不能证明服务在线、账户有余额或模型可用。默认诊断不调用模型。

### v0.9.0 实测记录

Qwen2.5-0.5B-Instruct 和 SmolLM2-360M-Instruct 两种 GGUF 模型已在示例工程各完成五视角真实 CPU 推理，10 次模型调用均成功，三个证据包（含规则基线）均通过离线核验。详见 [验证记录和可重放证据](docs/v0.9.0/VALIDATION.md)。模型可能在同一视角内给出相反立场，报告会提示复核。云端接口仅做契约测试，尚未实测云服务；人工标注仍为 0/30，因此没有 AI 诊断准确率成绩。

### 本地 GGUF

先准备可信来源的指令模型 GGUF 文件。可选依赖可能需要 C++ 编译工具链。以下示例在仓库目录使用本地权重，路径请替换为实际文件。

```bash
python -m pip install -e ".[local]"
bs diagnose --project tests/fixtures/eprj3-example --llm gguf --llm-model "models/qwen.gguf" --rounds 1 --out evidence/local.bs.json --html evidence/local.html
bs verify evidence/local.bs.json
```

也可用 `BOARDPHASE_GGUF` 指定文件。默认使用 2 个 CPU 线程，机器繁忙时可将环境变量 `BOARDPHASE_THREADS` 设为 1。进度输出到标准错误，不会干扰 JSON。本地后端通过结构化生成约束引用范围，使用 4096 token 上下文。过长输入会失败，请先尝试小工程。模型仍可能混淆前景和背景，或在摘要中作出错误解释。

### 多模型比较

已有 Ollama 本地服务时可直接用 `--llm ollama`。使用云端模型前请按 `bs models` 的提示在本机配置环境变量。**选择云模型会把工程材料发给对应服务，可能产生费用。** 请确认你有权发送这些材料。

```bash
bs compare --project tests/fixtures/eprj3-example --model ollama:qwen2.5:7b --model gguf:models/qwen.gguf --out evidence/compare
```

每个 `--model` 指定一组「供应商:模型」，也可以只填供应商，如 `--model deepseek`。规则基线编号 0，各模型按顺序编号。每组运行一轮、五个视角。失败可能触发重试。打开输出目录中的 `index.html` 比较各组读数。各组独立写入 HTML 与证据包，`summary.json` 列出相对基线的共同项、新增项、缺失项和回放结果。差异不能证明哪个模型更准确。某组失败会保留其他组的输出并返回 5。请为不同实验指定不同的输出目录。

证据包含提示词和模型回答。使用相同工程、输入和轮数即可离线回放，不需要再次加载权重或调用云服务。

```bash
bs diagnose --project tests/fixtures/eprj3-example --llm-replay evidence/local.bs.json --rounds 1 --out evidence/replay.bs.json
```

## 无需标注的结构变化评测

在仓库根目录运行 `bs benchmark`，浏览器打开 `evidence/benchmark/index.html`。默认离线执行，每块板每类最多 10 个场景，可用 `--limit` 调整。JSON 保存变化位置、五视角响应和各策略判断，SQLite 在同一输出目录保留历次得分和策略切换记录。原始工程保持不变。

本次共生成 2,017 个场景。信号断开 290、器件断连 299、改接网络 300、电源断开 254、地线断开 274、保持度数的交叉误接 300、顺序扰动对照 300。电源及地线按名称识别，每次变异均检查能否逆向还原原连接。对照只改变记录顺序，输入经过排序，不能据此推断真实工程误报率。

按原板 ID 稳定分组，18 块训练、6 块验证、6 块留出。仅使用器件和连接，排除原始判词和故障标签。每个视角分别比较前景、背景与缺口。训练集从五种固定策略中选择候选，验证集 F1 提升且误报不增加才替换当前策略。留出集只计分。本轮开发中曾检查过该留出集，结果属于回归基准，仍需要全新工程做独立验证。

| 留出集策略 | 检出 / 变化 | 误报 / 对照 | F1 |
|---|---:|---:|---:|
| 至少两个视角变化 | 146 / 346 | 0 / 60 | 59.35% |
| 任一视角变化 | 249 / 346 | 0 / 60 | 83.70% |
| 器件或网络连接数量变化 | 286 / 346 | 0 / 60 | 90.51% |
| 任一视角或连接数量变化 | 296 / 346 | 0 / 60 | 92.21% |
| 精确连接记录比较（`edge-identity`） | 346 / 346 | 0 / 60 | 100% |

旧策略漏掉的 50 个场景均为保持度数的交叉误接。新版直接比较 `(器件, 引脚, 网络)` 记录多重集合，保留重复连接并忽略记录顺序；同一批留出集 346/346 检出，包含全部 60 个交叉误接。该结果是精确差异比较的预期性质，不是学习得到的诊断准确率。网络或器件重命名也会被视作变化，缺失引脚信息时无法比较实际引脚对应关系。详见 [复现与边界](docs/v0.10.1/VALIDATION.md)。评测目标是检测与已知基线的差异，不能证明原设计正确、单板缺陷检出率或 AI 准确率。题库中 6 份历史 DRC 的完整性和判词总数会单独与 3 份材料核对。

```bash
bs benchmark
bs benchmark --before baseline/material.md --after revised/material.md
bs benchmark --rollback
```

第二条命令使用同一输出目录最近一次的策略，返回策略 `alert`、独立的精确差异 `structural_change` 和增删连接。旧策略或回滚后可能仍有 `alert=false`、`structural_change=true`，这时应复核明细。旧历史数据库可在相同数据集上重新评测并升级策略。回滚时请保持相同 manifest、limit 和 out。自动选择仅用于差异复核，不修改模型权重、原有单板诊断或历史证据。每次运行覆盖最新 HTML 和 JSON，历史汇总保存在 history.sqlite。跨项目请使用不同的 `--out` 目录。

`bs compare` 另生成 `review.json`。相同供应商和模型名只计一次，规则基线与失败组不投票。至少两个成功模型才统计过半支持与未获全票项，模型票数不能充当人工标签。使用不同本地模型时请确保文件名不同。

## 诊断评估

题库共 30 块。3 块带有引擎判词，另 27 块是从不同 Adafruit EAGLE 设计提取的器件与网络邻接快照，均已固定来源版本。它们用于结构回归，不含引脚编号、几何信息或 EDA 判词。详见 [样本来源与许可](corpus/SOURCES.md)。

| 评测对象 | 样本 | 命中 / 参考项 | 精确率 | 召回率 | F1 |
|---|---:|---:|---:|---:|---:|
| 闭合视角展示的单器件网络 | 27 | 13 / 21 | 100% | 61.90% | 76.47% |
| HTML 完整复核清单 | 27 | 21 / 21 | 100% | 100% | 100% |
| 工程师标注的关键项 | 0 | 暂无 | — | — | — |

参考项由原始 XML 中只连接一个独立器件的网络提取。闭合视角排除了 VIN 并最多展示六项，另有七项被截掉。复核清单单独展示所有匹配项，保留证据的原有五视角语义。以上结果仅衡量结构提取与参考数据是否一致。单器件网络可以是正常设计，**该分数不能表示 AI 诊断准确率或电气缺陷检出率**。

```bash
bs corpus diagnose
bs corpus evaluate --task single-device --json
bs corpus evaluate --task review-list --json
bs corpus check
bs corpus evaluate --task human
```

人工评测请在题库副本的 `corpus.json` 中独立填写 `labeled_by` 与非空 `key_items`，保留同目录下各板的材料文件。标注者应先看原理图和设计目标，避免直接照抄算法候选项。使用 `--manifest 路径/corpus.json` 切换题库。默认评估规则，也可给 `human` 加 `--llm gguf --llm-model 文件路径` 评估本地模型。

评分以一轮中的一致图形和冲突项的并集为预测，逐板按名称精确匹配并去重，再汇总 TP、FP、FN 计算微平均。分母为零返回 null。未标注样本跳过，完全无标注时返回 5。用 `--json` 查看每块板的命中、多报、漏报及跳过清单。当前 `check` 和人工评测返回 5 属预期。


## 题库的许可边界

题库存的是**提炼产物**（位号、网络名、判词摘要），不是原始工程。

这条边界是踩出来的。最初三块板共 1.7MB 原始数据全推到了公开仓库，其中两块
来自**没有 LICENSE 文件**的官方样例仓库。没有许可声明就是保留所有权利，
把原始数据搬进公开仓库属于再分发。

| 内容 | 存不存 | 为什么 |
|---|---|---|
| `material.md` 材料快照 | 存 | 提炼产物，诊断的唯一输入 |
| `drc-*.json` 引擎判词 | 存 | 是材料里 L2 层判词的出处，删了没法核对 |
| `netlist.json` 网表原文 | **默认不存** | 含完整引脚映射的设计数据，再分发有风险 |
| 网表摘要（器件数/网络数/来源） | 存 | 够用来交叉核对材料，不含设计数据 |
| 原始 `.eprj3` 工程 | 不存 | 只记 `project` 路径与 `project_sha256` 指纹 |

想留网表原文得显式 `keep_raw=True`。`bs corpus check` 会报出库里残留的原文。

新增结构样本通过 `scripts/check_sources.py` 对照原始 XML。原始设计文件不随仓库分发。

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
四层材料 ──── L1 结构：器件 + 连接 + 网络
    │        L2 约束：引擎判词
    │        L3 物料：位号 + 料号 + 类别
    │        L4 物理：板型 + 板厚 + 板材 + 介电常数
    ▼
五个视角（固定集，事先声明）
    │  每格只看材料 + 自己那个视角，互相看不见
    ▼
按立场合并 ── 硬缺口 / 共缺口 / 冲突对 / 一致图形 / 诊断线索
    │
    ▼
证据包 + 人读结论
```

视角之间**不通信**。它们唯一共享的是材料本身。这一点是硬约束：如果格子之间能通气，
「多视角」就退化成一次讨论，而讨论会收敛到最先开口的那个。

## 未达门槛的缺口为什么要端出来

合并层里缺口按**字符串严格相等**计票，至少要过半格都报才进共缺口。五个视角
各说各话时，同一件事被两种措辞说出就拆成两票，谁都不够

实测三块板全中：每条缺口最多两个视角提，共缺口恒为空。「共缺口：无」于是成了
三块板的一致结论——而这个「无」不是板上真没缺口，是计票方式决定的必然结果。
**看起来像结论的空，比报错危险**

不改门槛（那是 AGH 的合并规则，动它就不可核验了），而是把落选的原样端出来，
标题里写明它们没通过门槛：

`
共缺口：无
  （门槛是「过半视角都报」。下面 3 条都没够到，不等于板上没有，只是没有多视角共识）

未达门槛的缺口（各有视角提过）：3
  · 1 个器件只接一个网络：U6  ← similarity
  · 12 个点对点网络：BOOT1  ← continuity
  · 2 个器件被判词点到：U1  ← figure-ground
`

报出来不等于当结论。用户看到「continuity 说 12 个点对点网络」仍然可以自己
判断要不要管，比看到一个空列表好

## 硬缺口为什么不投票数

共缺口的门槛是「过半视角都报」，这是对的：单个视角看见的东西不该冒充共识

但有一类缺口不适用这个门槛：**物理前提坏了**。五个视角里只有 `closure` 与
`figure-ground` 会去看叠层，2/5 永远够不到过半线 —— 实测造一块板厚与逐层
合计差 30% 的板，合并结果一个字都不提

叠层矛盾不是「某个视角的见解」，是所有视角共用的前提。所以它单独走
`hard_gaps`，直接进结论头

```
硬缺口（物理前提坏了，不投票数）：1
  · 叠层自相矛盾：板厚 1.6 mm，逐层合计 1 mm，差 0.6 mm
```

## 已知边界

- **规则格子不做电气推断**。它只认字面结构：谁和谁同名、谁只出现一次、谁连了几条。
  「这块板缺去耦」这类判断需要模型格子（`--llm`），规则格子做不了。
- **封装名与器件名**在工程文件里是库文档 uuid，可读名在库文档里，而库文档不在工程目录内。
  材料里不会把 uuid 当名字显示。
- **一个焊盘挂两个网络**这类真实冲突会保留两条记录，不悄悄去重。
- 可用 `bs collect` 连接编辑器采集判词。离线诊断只读取已导出的判词，不复现引擎检查。
- **题库的关键项待人工复核**。工具给了候选（一致图形 / 冲突对 / 诊断线索），
  `labeled_by` 为空表示还没人确认过。
- **云端模型需要密钥**。板相不管理密钥，只从环境变量读（如 `COMMAND_CODE_API_KEY`）。
  没配密钥时用规则格子或 `--llm-replay` 回放落盘记录，都不需要联网。
- **单页 DRC 会漏**。`sch_Drc.check` 只查当前激活页，所以采集脚本逐页跑；
  引擎每页返回**整张原理图**的违规，本工具按 `primitiveId + sheet` 去重，
  否则 1 条违规会被报成 N 条。
- **L4 物理层要连编辑器才拿得到**。叠层数据（板厚、铜厚、介电常数）磁盘上
  没有换算好的值，只能问引擎。`bs read` 不连编辑器，所以默认没有 L4 层；
  给 `--stackup` 才有。
- **叠层单位认不出就不报厚度**。引擎返回的 `unit` 实测是 `mil`，但不保证
  永远是。认不出时标 `unit_known:false` 并把厚度置空——报一个可能差 25 倍
  的数字，比不报危险得多。
- **L4 不参与「谁当图形」的投票**。它进的是缺口与摘要，因为叠层描述的是
  前提，不是一个可当前景的项。想让板型影响结论，看 `hard_gaps` 与各视角
  的 `summary`。
- **未达门槛的缺口不是结论**。它只是「计票规则丢掉了什么」的透视窗。
  一块板报出 12 条落选缺口，不代表这 12 条都该改。
- **空壳检测靠窗口标题**。标题里没有工程名才判空壳，这是启发式。若编辑器
  改标题格式，检测会失效——失效方向是「漏报」不是「误报」，因为查不到
  会话标题时它不判。
- **布局自检要工程套了一层子目录才判得出来**。清单旁边一个文档目录都没有、
  子目录里也找不到时，视为另一种工程而不判——宁可漏判，不误判。

## 开发

```bash
pip install -e ".[dev]"
python scripts/verify_release.py
```

验证脚本会运行全部测试，再用示例工程生成 HTML、核验 JSON，并批量诊断题库。题库规模和标注进度由 `bs corpus check` 单独检查。

GitHub Actions 在 Linux 和 Windows 上使用 Python 3.11、3.12 执行相同脚本。

326 个测试，覆盖解析层、材料层、五视角、诊断、核验、题库与三类篡改检测。
测试用真实的官方 eprj3 工程作为输入，见 [tests/fixtures/README.md](tests/fixtures/README.md)。

## 许可

项目代码采用 MIT。第三方材料保留各自许可，新增结构数据见 [来源与许可](corpus/SOURCES.md)。

### 开发版自动设计与板子预览

点击「离线实验板」离线查看 24 × 30 mm 三路实验板。从上到下为分压、RC 低通、RC 高通，每路独立接地。输入 R1 或 /OUT2 定位，滚轮缩放，拖动平移。打开自己的工程后可通过右下角「板子预览」和「返回报告」切换。二维预览以源坐标绘制，器件标签为辅助标注，复杂板框和封装可能显示不完整。

安装 KiCad 10 后，点击「自动设计」选择三路实验板，或按空载分压比、RC 截止频率生成单路电路。选择「生成并预览」，通过错误级 ERC、DRC 和一致性检查后，从「设计目录」打开可编辑工程与 BOM.csv。电阻按理想公式计算，未匹配库存、标准阻值、功率或器件容差。板上使用贴片测试点，送板前仍需工程复核。

### 开发版工作区快捷操作

「最近工程」仅在本机保存最近成功打开的 8 个工程路径，排除内置示例与官方教程。清空记录不会删除文件。拖动右侧分隔条可调整并记住侧栏宽度。生成候选后再显示对照选择和返回原板按钮。

|操作|快捷方式|
|---|---|
|打开工程|Ctrl + O|
|聚焦位号或网络搜索框|Ctrl + F，输入后回车|
|切换专注看板|F11，Esc 恢复原视图|
|查看密集走线|板子预览中关闭「标注」，用 ＋ / − 缩放，点击「全板」复位|

问答草稿按原板路径隔离。切换工程时，当前进程在内存中保留最多 8 个其他工程的未发送草稿，退出软件后清除。回答失败或取消云端发送时可以继续编辑。等待答复时输入下一条问题，收到答复后新内容会保留。
