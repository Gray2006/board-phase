# 从设计目标到试修复检

[下载双栏示例](bme680.html) 后用浏览器打开，点击差异行中的 UUID。两幅图会同时放大到同一坐标。红色表示原生检查提示，黄色表示已变化的源对象。图中线宽为显示用示意值，请看差异行的毫米数。

## 用自己的 KiCad 工程复现

在工程外的工作目录运行，保留同名原理图、工程文件与配套库。先安装 KiCad 10 并确认 kicad-cli 在 PATH 中。只看结构图可以省略所有证据参数。

```bash
bs kicad-check --board project/board.kicad_pcb --out before.json
bs design --board project/board.kicad_pcb --intent "SPI 环境采集" --evidence before.json --fetch --out review.html
bs kicad-repair --board project/board.kicad_pcb --out trial --max-attempts 1
bs repair-report trial
```

确认试修报告有候选文件后，按实际路径运行。原板和候选的检查证据必须各自匹配。只比较源记录时可省略两份 JSON。

```bash
bs design --board project/board.kicad_pcb --evidence before.json --after trial/candidate/board.kicad_pcb --after-evidence trial/final.json --intent "SPI 环境采集" --fetch --out compare.html
```

- 默认离线。读手册需要 Poppler 的 pdftotext。用 `--manuals manuals` 自动匹配可信目录内的大写型号 PDF，例如 `manuals/BME680.pdf`。IC 位号以 U 或 IC 开头，型号取 KiCad Value。普通本地手册仅核对前三页型号，来源需自行确认。最多读取 200 页、16 MiB，扫描件不做 OCR。
- `--fetch` 只允许从 Bosch 固定地址获取 BME680、BMP280 指定版本。下载会向厂商暴露请求型号，不发送板文件。哈希变化会停止引用。BME680 有专用引脚检查，其余手册按关键词定位段落。
- 可选安装 `python -m pip install -e ".[local]"`，追加 `--gguf path/to/model.gguf`。本地模型逐芯片选择优先复核项或回答证据不足。模型没有写板权限。原生试修需单独执行，默认保留原板。
- 图中仅投影直线、过孔和封装锚点。缺失 ID 单独计数，重复 ID 作为冲突。差异最多列出前 100 项。基于 ID 的匹配无法判断不同工程是否为同一板的两个版本。分享报告前检查网络名、引脚与手册片段。
- Agent 的 review_cycle 同时启用 physical_review 和 repair 时会另存 physical-comparison.html。EasyEDA 路径未在本轮进行原生实测。

## 真实工程记录

[公开 BME680 工程](https://github.com/solar-cooker-UHasselt/kicad-adafruit-bme680/tree/2e2203617b65cf5a46a29c17a8726624ca91002b) 使用 SPI。测试刻意提出“I2C 温湿度采集”作为改型需求。网表引脚提示 SPI，U1.2 接 /CS_3V，U1.6 接 3.3V。依据 [Bosch 手册 1.9](https://www.bosch-sensortec.com/media/boschsensortec/downloads/datasheets/bst-bme680-ds001.pdf) 第 39、44、45 页，需继续追踪 CSB 上拉、接口选择和 SDO 地址。不同网名本身不能判定误接。C1、C3 与供电和地同网，封装锚点分别距 U1 约 2.62、6.68 mm，不能据此判断实际回流路径。

Qwen2.5-0.5B-Instruct Q4_K_M 在首次自由回答中复述输入并截断。改用约束选项后，实测优先选择 CSB 与 VDDIO 的复核项。模型文件 SHA-256 为 `74a4da8c9fdbcd15bd1f6d01d621410d31c6fc00986f5eb687824e7b93d7a9db`。单次选择不代表诊断准确率。

在副本上使用 scripts/verify_kicad_repair.py 的 narrow 注入一处顶层 /SDO/ADR 走线过窄。KiCad 10.0.8 试修将 0.0001 mm 调整至规则下限 0.15 mm。[源字段对比](bme680-diff.json) 仅检出 width_mm 变化。PCB 提示 20 → 19，含 ERC 的总提示 84 → 83，新增 0 条，剩余 63 条与库或环境相关。这里验证了一个人为注入的故障，未验证实物、任意板型或自动布线能力。

示例中的板图来自 Limor Fried / Adafruit 原设计及 solar-cooker-UHasselt 的 KiCad 移植，经过受控修改和简化投影，按 [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/) 分享。[原始署名及说明](https://github.com/solar-cooker-UHasselt/kicad-adafruit-bme680/blob/2e2203617b65cf5a46a29c17a8726624ca91002b/README.md)。公开示例移除了手册原文，保留页码、判断依据与来源。
