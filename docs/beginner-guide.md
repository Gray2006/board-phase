# 零基础使用指南：用 BoardPhase 读懂和审查 PCB

适用正式版 BoardPhase v2.2.0。Windows 用户无需编程、Python、Git 或 AI 密钥就可以安装桌面版并体验。先用教学板熟悉界面，再打开自己的工程；不要直接在唯一的原工程上试修。

<a name="boardphase-guide-top"></a>

## 章节导航

- **一、入门与安装**
  - [1. BoardPhase 是什么？](#boardphase-guide-1)
  - [2. 选择适合你的使用方式](#boardphase-guide-2)
  - [3. 下载和安装桌面软件（Windows x64）](#boardphase-guide-3)
    - [正式下载](#boardphase-guide-3-1)
    - [如何核对安装文件](#boardphase-guide-3-2)
- **二、教学体验和工程检查**
  - [4. 先免费体验教学板](#boardphase-guide-4)
  - [5. 打开自己的工程](#boardphase-guide-5)
    - [导入嘉立创 EDA 工程](#boardphase-guide-5-1)
    - [导入 KiCad 工程](#boardphase-guide-5-2)
  - [6. 如何找到问题并读懂报告](#boardphase-guide-6)
    - [执行原生审板](#boardphase-guide-6-1)
    - [报告怎么看？](#boardphase-guide-6-2)
- **三、工程进阶与 AI 接入**
  - [7. 多层板、原型设计与试修](#boardphase-guide-7)
    - [多层板与精细定位](#boardphase-guide-7-1)
    - [设计辅助和教学原型](#boardphase-guide-7-2)
    - [受控试修与自动补线](#boardphase-guide-7-3)
  - [8. 接入 AI，帮助理解工程（可选）](#boardphase-guide-8)
    - [本地 AI](#boardphase-guide-8-1)
    - [GPT、DeepSeek 等云端模型](#boardphase-guide-8-2)
    - [问答、手册与工程记忆](#boardphase-guide-8-3)
  - [9. 给已有 AI 应用接入 BoardPhase](#boardphase-guide-9)
- **四、其他平台、维护与帮助**
  - [10. macOS / Linux 与命令行体验](#boardphase-guide-10)
  - [11. 常见问题、更新与隐私](#boardphase-guide-11)

<a name="boardphase-guide-1"></a>

## 1. BoardPhase 是什么？

BoardPhase（板相）是辅助 PCB 电路工程的软件，让人和 AI 都能读懂工程中的器件、连接、图层和检查记录，定位需要复核的问题，并在受支持的范围内试修或生成报告。

- **PCB**：印刷电路板；原理图描述连接关系，PCB 描述元件和实际布局走线。
- **DRC/ERC**：编辑器的设计规则/电气规则检查，是重要证据，但也可能不完整。
- **工程副本**：原板不动，在独立目录尝试修改，复查之后才决定是否采用。

BoardPhase 可以独立使用；接入模型或 CGK 是可选增强，而不是普通审板的必备条件。它不能替代 KiCad、嘉立创 EDA 或工程师的最终专业复核。

[↑ 返回目录](#boardphase-guide-top)

<a name="boardphase-guide-2"></a>

## 2. 选择适合你的使用方式

| 目标 | 这里开始 |
| --- | --- |
| Windows 普通用户，想打开图形界面 | 第 3～4 节 |
| 自己有嘉立创或 KiCad PCB | 第 5～6 节 |
| 想看多层板、对照和受控试修 | 第 7 节 |
| 希望 AI 帮忙理解工程 | 第 8 节 |
| 已有 AI 项目，要自主调用 BoardPhase | 第 9 节 |
| macOS/Linux 或命令行用户 | 第 10 节 |

[↑ 返回目录](#boardphase-guide-top)

<a name="boardphase-guide-3"></a>

## 3. 下载和安装桌面软件（Windows x64）

<a name="boardphase-guide-3-1"></a>

### 正式下载

- [Windows 安装程序 EXE](https://github.com/Gray2006/board-phase/releases/download/v2.2.0/BoardPhase-2.2.0-windows-x64.exe)
- [ZIP 备用下载](https://github.com/Gray2006/board-phase/releases/download/v2.2.0/BoardPhase-2.2.0-windows-x64.zip)
- [正式发布及 SHA-256 校验文件](https://github.com/Gray2006/board-phase/releases/tag/v2.2.0)

下载 EXE 后请先校验来源；ZIP 中也包含安装程序，下载后先完整解压。普通桌面体验不需要 Python、Git 或注册模型平台。当前安装包未签名，Windows 可能显示安全提示，不必也不应该为了安装关闭系统安全保护。若校验不一致，不要运行文件。

<a name="boardphase-guide-3-2"></a>

### 如何核对安装文件

打开下载所在文件夹，在地址栏输入 powershell 并按 Enter，执行：

```powershell
Get-FileHash .\BoardPhase-2.2.0-windows-x64.exe -Algorithm SHA256
```

如果下载的是 ZIP，将文件名改成 `BoardPhase-2.2.0-windows-x64.zip`。打开正式发布页对应的 .sha256 文件，检查两串字符是否一致。一致表示下载文件与公布摘要相同，不代表第三方安全认证。

确认后运行安装程序并按提示完成，打开开始菜单中的 BoardPhase。下载失败可尝试 ZIP 或重新检查网络，优先使用官方发布页；[断点续传及下载说明](../README.md#windows-安装与下载说明)。

[↑ 返回目录](#boardphase-guide-top)

<a name="boardphase-guide-4"></a>

## 4. 先免费体验教学板

1. 打开 BoardPhase，点击 **体验示例**。
2. 在定位输入框输入 `U1` 并按 Enter，观察器件位置。
3. 尝试用滚轮缩放、拖动画布、利用铜层选择器切换图层。
4. 点击走线、焊盘查看属性，在右侧问“U1 接到了哪些网络？”或“哪些电源线最窄？”

离线模式直接查询教学工程记录，不需要模型密钥。教学片段适合了解界面，不是可投产设计。显示的图形由工程记录生成，未解析的对象需要在实际编辑器中核对。

[↑ 返回目录](#boardphase-guide-top)

<a name="boardphase-guide-5"></a>

## 5. 打开自己的工程

<a name="boardphase-guide-5-1"></a>

### 导入嘉立创 EDA 工程

- 优先选择嘉立创 EDA 专业版的 `.eprj3` 工程清单，或拖入顶层只有一个工程入口的完整工程目录。
- 完整工程应保留关联文件，不要只复制一个画布截图；只有截图不能恢复完整网表或 DRC 数据。
- 能打开、读取已保存记录并不表示原生检查已经运行。需要原生审板时，安装对应支持 CLI 的专业版编辑器，在 **模型与引擎** 指定 lceda-pro.exe。

<a name="boardphase-guide-5-2"></a>

### 导入 KiCad 工程

- 打开 `.kicad_pcb` 文件，建议保留同名 `.kicad_pro` 和 `.kicad_sch`。
- 普通浏览不要求安装 KiCad；运行原生审板、教学原型或受控补线时，需要 KiCad 10 及可执行的 kicad-cli，在 **模型与引擎** 中选择路径。
- 先查看器件、网络和图层，确认打开的是正确工程，而非过期副本。

首次只做读取与检查。打开工程后，先记录你想了解的问题，例如“这个板的主要器件是什么？”、“哪些网络需要复查？”。

[↑ 返回目录](#boardphase-guide-top)

<a name="boardphase-guide-6"></a>

## 6. 如何找到问题并读懂报告

<a name="boardphase-guide-6-1"></a>

### 执行原生审板

1. 确认工程和编辑器路径正确。
2. 点击 **原生审板**。嘉立创路径使用受控离线副本，KiCad 使用原生检查。
3. 等待完成，查看提示是否说明 DRC/ERC 完整。缺少原生证据时，程序应标为未检查或提供线索，不能当通过。
4. 在报告中选择目标，按位号、网络、PCB 坐标、图层或原理图页面去核对实际对象。

<a name="boardphase-guide-6-2"></a>

### 报告怎么看？

| 看到的内容 | 普通人该怎样理解 |
| --- | --- |
| 原生违规 | 编辑器明确给出的规则记录，按定位复核 |
| 待复核线索 | 根据源记录或多个视角发现的可能问题，不等于确诊 |
| 缺资料 / 检查不完整 | 补齐工程、原生 DRC、网表或叠层再判断 |
| 前后对照 | 看哪些判词消失、仍存在或新增，不能只看总数 |
| 问题等级 P0～P3 | 工具的复核优先顺序，不代表硬件安全等级 |

点击 **报告目录**，可查看 HTML、JSON 证据及可能的候选副本。先看结论、位置、改动前后和未解决项，再查技术附录。JSON 用于机器核验，HTML/Markdown 更适合人阅读。建议把同一批源文件和报告一起留存。

[易读报告示例](v1.2.2/REPORT_GUIDE.md) · [真实验证与边界](v2.2.0/RELEASE.md)

[↑ 返回目录](#boardphase-guide-top)

<a name="boardphase-guide-7"></a>

## 7. 多层板、原型设计与试修

<a name="boardphase-guide-7-1"></a>

### 多层板与精细定位

用图层选择器切换板的实际铜层，定位器件和网络。结合原生编辑器的叠层、走线和过孔记录理解报告。内层几何、参考面线索不是实际测量结果；多层板仍须专业人员检查电气性能、回流、阻抗及制造约束。

<a name="boardphase-guide-7-2"></a>

### 设计辅助和教学原型

在 Windows 客户端中配置 KiCad 10 后，点击 **生成原型** 可体验已支持的分压、RC 低通或高通教学案例。结果包含原理图、PCB 与检查文件。输出通过错误级原生检查仍可能含库警告、未测试负载条件等限制，不可直接用于生产。

[已验证的教学原型及详细步骤](v2.0.0/README.md#从意图到教学原型)

<a name="boardphase-guide-7-3"></a>

### 受控试修与自动补线

原生审板完成后，受支持问题才会提供 **预览试修**，查看预期改动并明确确认。支持的布线功能面向有限条件下的普通低速网络，并非任意 PCB 全自动布线。选择 **自动布线** 时，先阅读界面限定范围与本版发布说明，不要把自动生成当成最终设计。

- 只尝试支持的原生规则与几何范围，原工程不会被自动覆盖。
- 查看候选副本与原板的对照，以及重新检查后的剩余问题。
- 出现新违规、证据不全或回滚无法确认时，不应采用候选。若想采用，通过原生编辑器和工程师复核后再决定。

v2.2.0 已在嘉立创国内/国际专业版官方四层工程副本实测两类补线，未连接由 2 条降至 0 条，仍有 1 条其他违规记录；六层嘉立创内层寻路仅模拟验证。不要误解为任意多层板全部错误已能自动修好。[范围和实测](v2.2.0/RELEASE.md)

[↑ 返回目录](#boardphase-guide-top)

<a name="boardphase-guide-8"></a>

## 8. 接入 AI，帮助理解工程（可选）

<a name="boardphase-guide-8-1"></a>

### 本地 AI

如果已在电脑上安装并运行 Ollama，在 **模型与引擎** 中选择 Ollama，填写本机已安装的模型名称，确认本地服务可用。这样不需要购买云 API 额度。模型大小和速度取决于电脑资源。

<a name="boardphase-guide-8-2"></a>

### GPT、DeepSeek 等云端模型

在 **模型与引擎** 中选择项目提供的云服务，配置已授权模型及自己的 API 密钥，并确认额度和计费。密钥只在本机应用的相应输入处设置，不上传到仓库或发给陌生人。已有官方网页会员不等于 API 额度。

云端问答发送前可以查看将要发送的内容，包括可能出现的网络名、位号、检查记录和工程笔记；无法确认是否获准外发就取消。普通离线审板和报告不需要模型。

<a name="boardphase-guide-8-3"></a>

### 问答、手册与工程记忆

可以先问“这块板有哪些功能模块？”、“这个位号连接了哪些网络？”、“有哪些信息还缺失？”。查手册功能需要按提示配置本地工具或网络；只使用许可范围内的厂商资料，并核对准确型号、版本、页码。

工程记忆适合保存已确认的预算、选型和待办，默认本机明文存储、按工程路径恢复。不要把它当密钥库；替换同名工程后重新核对。模型提供辅助建议，没有凭一句聊天就自动改板的权限。

[模型与引擎设置](v2.0.0/README.md#问答与隐私)

[↑ 返回目录](#boardphase-guide-top)

<a name="boardphase-guide-9"></a>

## 9. 给已有 AI 应用接入 BoardPhase

BoardPhase 同时提供给人阅读的报告和供 AI 调用的机器接口。若已有能实际运行本地命令的智能体或编码助手，可以让它在授权目录内用 BoardPhase 查阅工程记录、检查、复核证据和生成报告。CGK 可作为可选学习增强，普通功能不要求它。

可以复制以下指令给能实际连接项目的编码助手：

> 请在我的工程工作区接入 BoardPhase v2.2.0（https://github.com/Gray2006/board-phase）。先查看可用的只读接口，读取我明确授权的工程及相关原生报告，输出问题位置、证据、未核实内容和优化建议。不得直接改原工程、上传私密资料或调用收费模型。若需要试修，先说明支持范围和候选副本路径，得到许可再执行，并检查修改前后报告和原工程未改变。提供机器可读结果及普通人看得懂的结论，不把不完整检查当成通过。

验证时让助手提供真实工具调用记录、报告路径、完整性状态和失败原因，不要只信口头“已连接”。[AI 自主调用指南](v1.1.0/AGENT_GUIDE.md) · [学习验证](v1.2.1/LEARNING_VALIDATION.md)

[↑ 返回目录](#boardphase-guide-top)

<a name="boardphase-guide-10"></a>

## 10. macOS / Linux 与命令行体验

没有 Windows 桌面安装包的系统，可以使用源码版命令行（可尝试源码桌面依赖，不承诺所有系统的图形功能已经实测）。安装 Python 3.12 或 3.13、Git。执行：

```bash
git clone --branch v2.2.0 --depth 1 https://github.com/Gray2006/board-phase.git
cd board-phase
python3 -m venv .venv
.venv/bin/python -m pip install .
.venv/bin/python -m boardphase.cli demo
```

首次安装需要网络；演示无需模型、编辑器或 API 密钥。Windows 命令行用户可用 `py -3.13 -m venv .venv` 和 `.\.venv\Scripts\python.exe` 代替对应 Python 路径。

用浏览器打开输出的 `evidence/demo/0.html`，观察“核验通过”和检查状态。想查看 AI 接口，运行：

```bash
.venv/bin/python -m boardphase.cli agent --describe
```

只列出接口说明，不修改工程。[命令行使用说明](../README.md#从源码安装命令行)

[↑ 返回目录](#boardphase-guide-top)

<a name="boardphase-guide-11"></a>

## 11. 常见问题、更新与隐私

| 情况 | 处理方法 |
| --- | --- |
| 下载断开、校验不一致 | 使用正式 ZIP 备用链接或重新下载；校验不通过不要运行 |
| 安装后打不开 | 检查系统架构、文件是否解压完整、系统提示；先看官方发布说明 |
| 工程无法打开 | 确认是支持的工程文件、文件齐全且项目入口唯一 |
| 只看到材料线索，没有 DRC | 配置实际原生编辑器，再执行审板，不要假设没有错误 |
| 找不到器件或模型回答不准 | 先确认图层、位号、网表和源记录，通过原生编辑器核对 |
| 模型调用报错 | 回到离线模式；检查本机服务或云端模型授权、网络和额度 |
| 试修失败、没生成候选 | 阅读失败/回滚报告，不降低规则、不覆盖原板 |
| 想更新软件 | 到 [正式版本页](https://github.com/Gray2006/board-phase/releases) 查看最新安装包与校验摘要；升级前备份工程和应用数据 |
| 想清除记录 | 退出应用，按工程核查本机工程记忆和报告目录；确认后再清理自己的数据 |

报告、工程记忆、模型发送预览可能涉及设计资料，未经允许不要共享。工具辅助检查和模拟不证明实物正确、制造可行或安全。任何候选设计均须专业复核。

[↑ 返回目录](#boardphase-guide-top) · [项目主页](../README.md) · [问题反馈](https://github.com/Gray2006/board-phase/issues)
