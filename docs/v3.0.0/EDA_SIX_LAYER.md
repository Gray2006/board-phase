# 嘉立创 EDA 六层板布线验证

[离线结果](optochess-plan.json) · [验证脚本](../../scripts/verify_eda_six_layer.py) · [上游工程](https://github.com/linbing-wolf/optochess-v2/tree/0b7201566e17079657862ab1f96077132516a645/hardware/optochess-v2-r12) · [MIT 许可](https://github.com/linbing-wolf/optochess-v2/blob/0b7201566e17079657862ab1f96077132516a645/LICENSE)

## 实测范围

采用 linbing-wolf 的 OptoChess r12 六层主板。脚本核对固定版本的六个工程文件，单独复制主板、原理图、面板和清单，仅在副本清单移除 CAN 适配板条目。源工程保留两块 PCB。仓库不附带第三方工程。

这是**真实工程上的受控断线与离线寻路**。原设计已有走线。脚本在副本中移除 PB11_USART3_RX 的 10 段线及 1 个过孔，保留 R2 和 JP2 的焊盘。没有将工程原本的布线称为软件生成的结果。

| 检查 | 结果 |
|---|---|
| 板框 | 通过四条轴对齐线段闭合的矩形，拒绝斜边、缺口、非数值坐标与复合路径 |
| 保护层 | 单独请求 In1 GND、In3 VBAT / 5V_REG 和 In4 GND 走线均被拒绝 |
| 禁用过孔 | 当前搜索预算内未找到路径 |
| 允许过孔 | Top Layer → In2 Signal → Top Layer，8 段线、2 个通孔，线宽 0.254 mm，间距参数 0.1524 mm，起始网格 0.2 mm |
| 参考地铜 | In2 中心线 23.6 mm，投影在已存 In1 地铜之外约 0.5105 mm，位于第一处换层附近 |
| 文件保护 | 原工程与断线基线的设计文件哈希在离线寻路前后一致 |

旧填充数据未反映新过孔避空，投影只用于筛查。地面连续性、实际回流、阻抗及生产可行性仍需工程复核。本次未运行六层原生编辑器，未声称 DRC 通过或回滚成功。另有合成板寻路和异常输入单测，未计入真实板数量。此前国内版四层原生复验见 [验证记录](VALIDATION.md)。

## 复现

使用 Python 3.11+，在仓库根目录执行。输出须为工程外的新目录。

```bash
python -m pip install -e '.[dev]'
git clone https://github.com/linbing-wolf/optochess-v2.git opto
git -C opto checkout --detach 0b7201566e17079657862ab1f96077132516a645
python scripts/verify_eda_six_layer.py opto/hardware/optochess-v2-r12 six-preview
python -m pytest -q tests/test_eda_router.py
```

查看 six-preview/preview/plan.json 和 six-preview/summary.json。使用 Git 时应保留原始文件换行，摘要不一致会拒绝运行。

在已配置嘉立创 EDA 专业版离线 CLI 的隔离环境中，用新的输出目录，并提供实际 CLI 路径。

```bash
python scripts/verify_eda_six_layer.py opto/hardware/optochess-v2-r12 six-native --engine "$EDA_EXE"
```

原生模式先复现离线结果，再在工作副本中执行。要求编辑器发现目标飞线、换层重铺铜区、保存重开、目标飞线消失、未连接数下降、没有新增 PCB 判词、网表和叠层不变，并核对保存后的新增图元。脚本另从保存结果读取地铜投影。发生异常时检查 native/rejected.json 和已有的 native/native.json，拒绝候选不能单独证明编辑器已经成功恢复。手动触发 eda-live.yml 且 routing_only=true 时会在四层用例通过后运行此六层用例。
