# 真实嘉立创 EDA Pro 联调记录（2026-12-27）

## 环境及测试材料

- BoardPhase 发布提交 `4a44f162feb4f48c47631f5aa3a38fa4f8109e5d`（v0.10.1）。
- 官方 EasyEDA Pro Linux x64 **4.1.140.8cc86230**，从[官方下载页](https://easyeda.com/page/download)的[安装包](https://image.easyeda.com/files/easyeda-pro-linux-x64-4.1.140.zip)解压至隔离目录，无账户登录、不修改原始工程。
- 仅使用仓库的 `tests/fixtures/eprj3-example` 副本，来源 [官方格式示例](https://github.com/easyeda/easyeda-eprj3-format/tree/211ebee8cb269a7c7b05950e4f9f1d443b293859/example/eprj3-example)，复核 PCB1、Panel1、P1 文件 SHA-256 与上游相同。
- [官方 CLI 文档](https://prodocs.lceda.cn/en/api/guide/cli.html)和[客户端 CLI 源仓库](https://github.com/easyeda/easyeda-client-cli)。

## 实际运行结果

真实厂商二进制可运行 CLI 帮助、`doctor` 及 `format validate`，不是使用模拟编辑器。以下为当前版本默认严格 schema 检查（未使用 `--lenient`、`--no-schema`）；不执行实际电气 DRC。

| 官方示例文件 | 校验错误数 | 主要报告 |
| --- | ---: | --- |
| `Panel1.epan2` | 0 | 通过 |
| `P1.esch2` | 1 | 未解析的 BLOB 引用 |
| `P2.esch2` | 1 | 未解析的 BLOB 引用 |
| `P3.esch2` | 1 | 未解析的 BLOB 引用 |
| `PCB1.epcb2` | 5 | 缺少 `preferenceConfig`、`display` |
| `Simulide1.esch2` | 15 | 缺少 `locked`、`strikeout` 及 BLOB 引用 |
| `NGspice1.esch2` | 20 | 缺少 `locked`、`strikeout`、`mcSetting`、`wcSetting` 及 BLOB 引用 |

外层 CLI `ok:true` 表示校验命令成功执行；只有 Panel1 的内层 `value.ok` 为真。这些是旧官方格式示例与新版严格校验器之间的兼容性问题，不能视为电气 DRC 违规。没有为了通过新版校验而篡改官方回归样本。重复验证示例：

```bash
/path/to/easyeda-pro format validate --file /absolute/path/to/Panel1.epan2 --max-problems 100
```

当前云环境使用了 Chromium headless 参数 `--ozone-platform=headless --disable-gpu`。运行 `doctor` 时真实结果为 `connected:false`、`bridgeVersion:null`；启动编辑器的本地 Unix socket 无法创建。`open --path ... --headless true --mode offline` 实际返回退出码 3、`SPAWN_OWNER_TIMEOUT`（15 秒内服务未就绪）。随后通过 BoardPhase 真正的 `bs collect` 入口连接同一厂商二进制，也返回退出码 3；输出目录为空。**未取得新的 DRC、原理图 DRC、网表、叠层引擎数据，不能宣称真实 EDA 联调通过。**

## 在有桌面编辑器的电脑上继续

使用支持 CLI bridge 的官方嘉立创 EDA Pro 安装及 **当前版本可正常打开的工程副本**（旧示例适合解析回归，不一定适合新版严格校验）。以下操作不需要额外人工标注。先确认 CLI `doctor` 连接情况，再运行正式入口：

```bash
python -m pip install -e .
bs collect --project path/to/current-board-copy --engine /path/to/lceda-pro --out evidence/eda-live --json
```

仅当采集成功、引擎返回的判词完整性及数据格式检查都通过后，根据采集输出的下一步命令执行 `bs diagnose`（传入实际导出的 `--drc`、`--netlist`、`--stackup`），再执行 `bs verify` 核验实际证据包。若 `bs collect` 或 `bs diagnose` 返回非零，保留真实失败结果，不将旧证据或模拟数据替换为实测结果。可以在本地连接已安装 EDA 的电脑后继续自动处理。

## 2026-12-27：独立 CI 环境已真实打通原生桌面桥

上面的失败记录保留作为当时环境的证据，**不再代表全部可用环境**。在 GitHub Ubuntu 22.04 标准托管运行器上使用 Xvfb 与独立 D-Bus 会话，运行官方 EasyEDA Pro 国际版 **4.1.140.8cc86230**，无需账号、密钥、远程暴露端口、关闭浏览器沙箱或用户桌面。只检查固定公开工程副本。

- [真实联调运行 52051184473](https://github.com/Gray2006/board-phase/actions/runs/52051184473)，实验提交 `0453b5b2bb74e563490e785db1f141eea54178bd`。官网客户端压缩包 SHA256 `16337af2a30a3f792641b4712e0fb1114b07cc42f593c5b36ec2251ea94f90f3`，下载后校验匹配。
- 测试工程为 [EasyEDA 官方 CLI 四层 LED badge 示例](https://github.com/easyeda/using-easyeda-cli-to-design-pcb-with-ai/tree/84560a02a06ae3804fc7fb548f816f890463e947/board/rev3-4layer)，固定提交 `84560a02a06ae3804fc7fb548f816f890463e947`。未分发原始工程，输出资料仅用于公开样例验证。
- 裸编辑器 `open` 返回成功，模式 OFFLINE；`doctor` 确认 connected:true、versionMatch:true、resultChannel:true。在此编辑器会话内执行 BoardPhase 采集脚本。
- 实际执行 `bs collect`、`bs diagnose`、`bs verify`、`bs review`，全部退出 0；报告自校验重放 5 条视角读数，非模拟引擎。PCB DRC 明确标记 `checkDetailed`（重新检查，不是缓存）。
- 实际输出 295 器件、74 网络、693 引脚连接，叠层 4 铜层、引擎板厚 1.694 mm。PCB DRC 1 条全板网表不一致错误（没有图元位置），原理图 DRC 2 条警告：U1 器件属性/供应商编号差异，以及涉及 U4/U1/U5/J1 的悬空引脚。3/3 判词均进入复核报告，但不等于三个已独立确认的实际硬件缺陷。
- 原始网表导出显示 Protel2 的 USB-C 字母数字引脚（如 A1B12）被旧解析器漏掉。修复后对**同一份原生采集资料**重新解析，JLCEDA 与 Protel2 均有 693 个连接点，74 个网络的成员集合全部一致。此处是两种原理图网表格式相互一致，不表示 PCB 实际铜连接或原理图与 PCB 一致。
- 本轮不修改公开设计、不宣称修复上述实际检查观察项，不把新采集结果当作电气准确率或物理实板测试。

### 可复用的操作

在主仓库 Actions 手动选择 Native EasyEDA offline verification，默认使用已验证的国际版；可另选国内版官方固定包。工作流检查固定公开示例，不读取自定义工程、无密钥，并在验证实际项目 session 模式为 OFFLINE 后导出 DRC/网表/叠层。原生引擎不连接时失败退出，不自动切换为模拟数据。证据保留在运行的短期 artifact，复制前检查数据授权。普通 push 与 PR 不下载桌面编辑器。

国内版官网压缩包已在隔离环境下载校验，CLI 帮助确认 `JLCEDA Pro 4.1.140.8cc86230`。独立国内版 CI 下载尚待完成，所以不能以国际版运行冒充国内版实际连接。两版的真实运行记录应分别核验。

候选复跑 52051908772 再次真实连接桥接，但采集初期通用窗口标题持续超过 8 秒，旧逻辑错判空壳并提前退出。改为以 API 就绪探针为主、标题仅作失败线索，路径不符仍拒绝；新增相应回归测试。

1.0.0 仍需要更多不同类型工程与原生引擎修改后复检的实际验证，以区分已知规则观察、记录差异及实际电气设计意图。
