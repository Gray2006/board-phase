# BoardPhase 多层物理记录与定位报告

**6 层铜**：F.Cu → In1.Cu → In2.Cu → In3.Cu → In4.Cu → B.Cu

- 走线记录 11398，过孔记录 1647，焊盘记录 3645，铺铜/区域声明 5346。
- 已识别声明跨层的过孔 1647 个，跨层未知 0 个。
- 原生 PCB 检查提示 571 条，其中按唯一对象 ID 关联 571 条。

## 每层记录

| 铜层（顺序） | 走线 | 最小记录线宽 mm | 声明跨越的过孔 | 区域声明 |
|---|---:|---:|---:|---:|
| 1. F.Cu | 6657 | 0.1 | 1647 | 3245 |
| 2. In1.Cu / GND1 | 50 | 0.1 | 1647 | 24 |
| 3. In2.Cu / SIGNAL1 | 639 | 0.0001 | 1647 | 101 |
| 4. In3.Cu / GND2 | 0 | 未记录 | 1647 | 4 |
| 5. In4.Cu / SIGNAL2 | 68 | 0.1 | 1647 | 32 |
| 6. B.Cu | 3984 | 0.1 | 1647 | 1947 |

最小记录线宽不是设计规则阈值；过孔跨越不表示在每层均有连接铜环或实际导通。

## 叠层尺寸

- F.Cu：0.035 mm。
- dielectric 1：0.1 mm。
- In1.Cu：0.035 mm。
- dielectric 2：0.535 mm。
- In2.Cu：0.035 mm。
- dielectric 3：0.1 mm。
- In3.Cu：0.035 mm。
- dielectric 4：0.535 mm。
- In4.Cu：0.035 mm。
- dielectric 5：0.1 mm。
- B.Cu：0.035 mm。

## 原生问题精细定位（预览）

- 规则 track\_width：Track width (board setup constraints min width 0.1000 mm; actual 0.0001 mm)。
  - 原生报告坐标：\[{"unit": "mm", "x": 81.90402, "y": 68.6562}\]（mm）。
  - 对象 0d41719c-f12e-424a-8f64-1e90cc32725d，网络 STP，层/声明跨度 \["In2.Cu"\]。
    - 源线宽 0.0001 mm；端点 \["81.90402", "68.6562"\] → \["82.11615", "68.86833"\] mm。
  - 引擎最低要求 0.1000 mm，报告实际值 0.0001 mm。
- 规则 lib\_footprint\_mismatch：Footprint 'CP\_EIA-3216-18\_Kemet-A' does not match copy in library 'Capacitor\_Tantalum\_SMD'。
  - 原生报告坐标：\[{"unit": "mm", "x": 97.3582, "y": 58.928}\]（mm）。
  - 器件 C209，对象 03a88264-9aa6-4d6a-a27c-b5a5871f5fef，网络 未注明，层/声明跨度 \["F.Cu"\]。
- 规则 lib\_footprint\_issues：The current configuration does not include the footprint library 'PCM\_Resistor\_SMD\_AKL'。
  - 原生报告坐标：\[{"unit": "mm", "x": 232.0448, "y": 108.945202}\]（mm）。
  - 器件 R208，对象 2aea1e93-5740-4363-9519-3a4d7fb74180，网络 未注明，层/声明跨度 \["F.Cu"\]。
- 规则 lib\_footprint\_mismatch：Footprint 'CP\_EIA-3216-18\_Kemet-A' does not match copy in library 'Capacitor\_Tantalum\_SMD'。
  - 原生报告坐标：\[{"unit": "mm", "x": 67.9577, "y": 94.3483}\]（mm）。
  - 器件 C29，对象 2b47ab07-9941-4518-aac4-ec686395b23e，网络 未注明，层/声明跨度 \["F.Cu"\]。
- 规则 lib\_footprint\_issues：The current configuration does not include the footprint library 'PCM\_Resistor\_SMD\_AKL'。
  - 原生报告坐标：\[{"unit": "mm", "x": 197.37415, "y": 87.1612}\]（mm）。
  - 器件 R156，对象 2b67eee8-7779-4095-851e-1c6b8ed166e2，网络 未注明，层/声明跨度 \["F.Cu"\]。
- 规则 lib\_footprint\_issues：The current configuration does not include the footprint library 'PCM\_Resistor\_SMD\_AKL'。
  - 原生报告坐标：\[{"unit": "mm", "x": 232.0448, "y": 110.697802}\]（mm）。
  - 器件 R204，对象 2c44917f-cb41-4a25-a21b-b16cd7933a05，网络 未注明，层/声明跨度 \["F.Cu"\]。
- 规则 lib\_footprint\_mismatch：Footprint 'Potentiometer\_Bourns\_3296W\_Vertical' does not match copy in library 'Potentiometer\_THT'。
  - 原生报告坐标：\[{"unit": "mm", "x": 271.0, "y": 137.0}\]（mm）。
  - 器件 RV8，对象 2c65e877-4604-486c-823b-dcb5382ab228，网络 未注明，层/声明跨度 \["F.Cu"\]。
- 规则 lib\_footprint\_issues：The current configuration does not include the footprint library 'PCM\_Resistor\_SMD\_AKL'。
  - 原生报告坐标：\[{"unit": "mm", "x": 187.78565, "y": 124.4934}\]（mm）。
  - 器件 R2，对象 2cba3673-6556-42ba-9540-050d1cf17347，网络 未注明，层/声明跨度 \["F.Cu"\]。
- 规则 lib\_footprint\_issues：The current configuration does not include the footprint library 'PCM\_Resistor\_SMD\_AKL'。
  - 原生报告坐标：\[{"unit": "mm", "x": 232.0448, "y": 114.177602}\]（mm）。
  - 器件 R196，对象 2cec0b4f-9c84-483a-994e-2b7b93f31b77，网络 未注明，层/声明跨度 \["F.Cu"\]。
- 规则 lib\_footprint\_issues：The current configuration does not include the footprint library 'PCM\_Resistor\_SMD\_AKL'。
  - 原生报告坐标：\[{"unit": "mm", "x": 228.8848, "y": 91.470002}\]（mm）。
  - 器件 R246，对象 2d125fcd-3ad0-4282-9710-53c42ba35535，网络 未注明，层/声明跨度 \["F.Cu"\]。
- 规则 lib\_footprint\_issues：The current configuration does not include the footprint library 'SOIC16'。
  - 原生报告坐标：\[{"unit": "mm", "x": 233.68, "y": 134.0}\]（mm）。
  - 器件 U17，对象 2d79d28a-3023-43ff-a0b3-e2a1d829671a，网络 未注明，层/声明跨度 \["F.Cu"\]。
- 规则 lib\_footprint\_issues：The current configuration does not include the footprint library 'XC7K325T\_Footprint'。
  - 原生报告坐标：\[{"unit": "mm", "x": 155.3972, "y": 83.7946}\]（mm）。
  - 器件 C11，对象 2e0a7960-f3d6-41c9-a262-f38edb5d4df5，网络 未注明，层/声明跨度 \["F.Cu"\]。

## 范围限制

- 不计算阻抗、实际过孔连通、铜皮填充、实际板厚或工艺能力。
- 数值是源记录的单位换算，不代表物理测量精度；焊盘局部坐标不冒充板坐标。
- 无法解析的过孔跨层或 DRC 对象保持未知，不猜测名称或位置。
