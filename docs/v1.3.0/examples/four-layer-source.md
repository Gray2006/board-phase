# BoardPhase 多层物理记录与定位报告

**4 层铜**：Top Layer → Inner1 → Inner2 → Bottom Layer

- 走线记录 2475，过孔记录 380，焊盘记录 719，铺铜/区域声明 4。
- 已识别声明跨层的过孔 380 个，跨层未知 0 个。
- 原生 PCB 检查提示 0 条，其中按唯一对象 ID 关联 0 条。
- 未提供绑定的原生检查证据；以上是源记录盘点，不能据此判为零错误。
- 磁盘物理叠层仅有 2 条铜厚记录，不足以代表所有铜层。

## 每层记录

| 铜层（顺序） | 走线 | 最小记录线宽 mm | 声明跨越的过孔 | 区域声明 |
|---|---:|---:|---:|---:|
| 1. Top Layer | 1965 | 0.127 | 380 | 1 |
| 2. Inner1 | 0 | 未记录 | 380 | 1 |
| 3. Inner2 | 0 | 未记录 | 380 | 1 |
| 4. Bottom Layer | 510 | 0.1651 | 380 | 1 |

最小记录线宽不是设计规则阈值；过孔跨越不表示在每层均有连接铜环或实际导通。

## 叠层尺寸

- Top Silkscreen Layer：0 mm。
- Top Paste Mask Layer：0 mm。
- Top Solder Mask Layer：0.0100076 mm。
- Top Layer：0.0350266 mm。
- Dielectric1：1.5100046 mm。
- Bottom Layer：0.0350012 mm。
- Bottom Solder Mask Layer：0.0100076 mm。
- Bottom Paste Mask Layer：0 mm。
- Bottom Silkscreen Layer：0 mm。

## 原生问题精细定位（预览）

无可显示的绑定原生提示；不代表没有错误。

## 范围限制

- 不计算阻抗、实际过孔连通、铜皮填充、实际板厚或工艺能力。
- 数值是源记录的单位换算，不代表物理测量精度；焊盘局部坐标不冒充板坐标。
- 无法解析的过孔跨层或 DRC 对象保持未知，不猜测名称或位置。
