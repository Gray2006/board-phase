# 嘉立创 EDA 四层板复核与双方案试修

#嘉立创EDA AI生态热身赛

使用场景是审查四层板上的电源线宽、参考层与传感器去耦。BoardPhase 从本地工程提取引脚和铜层，按型号查阅资料。模型只选择优先复核项，改板须单独执行原生副本试修。

## 安装和三个可复现案例

在仓库根目录用 Python 3.11 或 3.12 执行。报告请保存在工程外的新路径。下面案例默认离线，无需模型、账号或 EDA 编辑器。

```bash
python -m pip install -e ".[dev]"
```

| 案例 | 命令 | 预期 |
|---|---|---|
| 嘉立创四层工程、文档隔离、铜层切换 | `python -m pytest tests/test_v15.py::test_eda_design` | 生成交互 HTML，缺少地铜数据时显示未知 |
| 信号完整覆盖和跨缺口的对照 | `python -m pytest tests/test_v15.py::test_return_projection` | 同一信号在两种地铜几何下分别标为覆盖、需复核 |
| 试修并列及禁止写回原工程 | `python -m pytest tests/test_v15.py::test_trials_rank_and_protect` | 并列保留、无改善不推荐、非法目录或预算被拒 |
| 完整回归 | `python scripts/verify_release.py` | 单元测试、证据重放、30 块题库和评测命令成功 |

前三项为自动化小样本。真实板另行复现，公开工程固定版本如下。

## 官方 Prompt Badge 实测

```bash
git clone https://github.com/easyeda/using-easyeda-cli-to-design-pcb-with-ai.git badge
git -C badge checkout 84560a02a06ae3804fc7fb548f816f890463e947
bs design --board badge/board/rev3-4layer --intent "SPI 运动传感器供电、去耦与接口复核" --out badge.html
```

- 用浏览器打开 badge.html，切换 Inner1，滚轮缩放、拖动平移，点击 3V3 定位最窄直线段。实测 4 个铜层、2,475 条直线、380 个过孔、719 个焊盘映射。3V3 直线合计 135.35 mm，最窄 0.1778 mm。长度合计并非源到负载的路径长度。
- 本轮从 [官方参考工程](https://github.com/easyeda/using-easyeda-cli-to-design-pcb-with-ai/tree/84560a02a06ae3804fc7fb548f816f890463e947) 读取 28 个有效填充面、122 个描边和 1 个自交轮廓。自交轮廓只做近似显示。按本样例的 POURED 坐标比例、封装和旋转约定投影；不推断未识别封装的实际形状。交互图未覆盖全部文字、丝印、阻焊、异形焊盘及板框，不能替代原生编辑器或生产文件。
- 邻层地铜投影覆盖 1,125 条信号直线，595 条需核对，469 条未取得可用地参考。仅检查名称匹配的已读地铜与线段中心投影，不把电源层等同于地。换层时筛选覆盖相应跨度的地过孔，距离 2 mm、去耦候选 3 mm 都是复核提示阈值。没有求解电流、压降、阻抗或回流连通性，不能将提示数量当成缺陷数量。
- 安装 Poppler 的 pdftotext 后，在上面的命令加 `--fetch` 并换用新输出名。默认不联网，只向固定厂商地址请求手册，不上传板图。也可用 `--manuals 手册目录`。官方目录按 Value 或 DeviceName 精确匹配，版本 SHA-256 不符停止引用，通用本地 PDF 仅作未认证材料。
- 本轮下载并核对 Bosch BME680、BMP280，TI LM358、NE555、TPS63001，ST LSM6DS3TR-C、STM32F103C8，Diodes AP2112K-3.3 和 Espressif ESP32-S3-WROOM-1 的 9 份 PDF。[型号、来源和指纹](../../boardphase/design.py) 中 STM32F103C8 使用同系列 x8 手册。只有 BME680 和 LSM6DS3TR-C 配有专用引脚检查。
- 本地模型可选。安装 `python -m pip install -e ".[local]"` 后追加 `--gguf path/to/qwen.gguf`。本次 Qwen2.5-0.5B-Instruct Q4_K_M 首次选中目录行，过滤点线目录并加入专用检查后重跑，U5 优先复核 [ST 手册](https://www.st.com/resource/en/datasheet/lsm6ds3tr-c.pdf) 第 20、45 页的供电与去耦。两处候选为 C17、C16，焊盘中心距离约 1.48、1.69 mm。单次结果不代表通用诊断准确率。
- 异常演示可运行 `bs design --board tests/fixtures/eprj3-example --out broken.html`。该旧格式示例存在截断记录，预期以 5 退出，不生成报告。
- 提供 `--native-dir 采集目录 --capture-receipt 回执.json` 可绑定本工程的原生检查结果。没有证据时显示未提供。用 `bs trials --board 试验工程.eprj3 --engine /path/to/lceda-pro --budget 1 --out trials-eda` 在两个独立离线副本试修受支持的顶层线宽违规。本地编辑器会话启动超时，改用 GitHub 隔离环境的 EasyEDA Pro 4.1.140 国际版。官方四层工程副本上，两种顺序均通过独立复检，单处受控线宽试修使 PCB 提示 2 → 1。该案例仅一项目标可修，不能据此认定两种结果不同。验收还要求额外的冲突回滚测试通过，见 [原生验证流水线](https://github.com/Gray2006/board-phase/actions/workflows/eda-live.yml)。

## 两种修复顺序实测

安装 KiCad 10.0.8 后执行。试验复用 [Adafruit BME680 移植工程](https://github.com/solar-cooker-UHasselt/kicad-adafruit-bme680/tree/2e2203617b65cf5a46a29c17a8726624ca91002b)。注入仅用于实验副本，目标目录必须尚不存在。

```bash
git clone https://github.com/solar-cooker-UHasselt/kicad-adafruit-bme680.git sensor
git -C sensor checkout 2e2203617b65cf5a46a29c17a8726624ca91002b
git -C sensor submodule update --init
python -c "from pathlib import Path; from scripts.verify_kicad_repair import clone,narrow; clone(Path('sensor'),Path('dual')); print(narrow(Path('dual/BME680.kicad_pcb'),2))"
bs trials --board dual/BME680.kicad_pcb --out dualfix --budget 1
bs design --board dual/BME680.kicad_pcb --evidence dualfix/forward/source-check.json --after dualfix/forward/candidate/BME680.kicad_pcb --after-evidence dualfix/forward/final.json --native-svg --out compare.html
```

正序和逆序从同一原始基线分别尝试一项，分别修改 /SDO/ADR 和 3.3V 两条走线，各通过一次原生复检，提示数均为 85 → 84。[实测对比](kicad-trials.json) 两份文件不同且并列。只有一种可执行修改时两份结果可能相同。没有净改善则不推荐。不合并补丁，不覆盖原板，仍须检查余下提示。KiCad 原生图单独显示各铜层、板框与外层丝印，取自临时 PCB 副本，不重铺铜。

## 视频简介

#嘉立创EDA AI生态热身赛

BoardPhase v1.5.0 通过嘉立创官方 Prompt Badge 演示切层、定位电源、查看回流复核项和按 ST 手册检查传感器去耦。再用 KiCad BME680 副本展示双方案试修和同步对比，最后演示拒绝截断工程。画面为实测界面操作截帧和命令结果摘要。BME680 原设计为 Limor Fried / Adafruit，KiCad 移植为 solar-cooker-UHasselt，试修投影按 [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/) 分享，原始署名见上游 README。视频需另行发布并保留本话题。

交付视频 BoardPhase-v1.5.0-demo.mp4，时长 62 秒，SHA-256 为 `9ebcd383ce6d7facbfded0f3f961bc0d68d5055f5b1215e693ff5db9bfa71353`。视频单独交付，仓库未托管 MP4。

| 位置 | 画面 |
|---|---|
| 00:00 | 四层板审板与工程输入 |
| 00:08 | 顶层、内层及局部缩放 |
| 00:19 | 电源、回流与布局候选 |
| 00:30 | U5 手册与模型复核 |
| 00:35 | 双顺序试修、交互对照和原生图 |
| 00:57 | 截断工程的异常退出 |
