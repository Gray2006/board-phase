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
