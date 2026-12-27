# BoardPhase 修复与优化报告

- 引擎：KiCad
- 候选文件验证：candidate\_files\_verified
- 结论：保存的修复证据通过一致性检查；**不代表全板正确。**
- 原始观察 10 条，剩余 9 条；采纳 1 次，回滚 0 次。

## 逐次试修及改动

### 第 1 次：accepted\_candidate
- 规则：track\_width；操作：minimum\_width
- 参数：{"basis": "引擎报告值及计划限定值", "before\_mm": "0.0001", "retained": "trial", "trial\_mm": "0.1500"}
- 原因：真实引擎复检通过本次候选门禁
- 证据状态：trial\_consistent；{"before\_sha256": "2094ced72197747b98c6617feb3d9ba2ee1cdaedbf9a268ab47c63fb5f1642a8", "diff\_file": "attempt-00-diff.json", "trial\_file": "attempt-00-check.json", "trial\_sha256": "80e0126fc806de8497d132573af4739f1918f6413e02dc9e4de597aee48225eb"}
- drc / track\_width；级别：error；Track width (rule 'EC 6C track width' min width 0.1500 mm; actual 0.0001 mm)；位置与对象：\[{"position": {"unit": "mm", "x": 152.3, "y": 109.15}, "uuid": "2ff86aa9-27c7-4889-95ea-a9e4ce14563d"}\]；页：；图层：\[\]；排除状态：false；优化建议：定位该走线，对照原始规则阈值与制造约束；确认后调整并重跑相同检查。
- 试修期间消失的引擎观察：
- drc / track\_width；级别：error；Track width (rule 'EC 6C track width' min width 0.1500 mm; actual 0.0001 mm)；位置与对象：\[{"position": {"unit": "mm", "x": 152.3, "y": 109.15}, "uuid": "2ff86aa9-27c7-4889-95ea-a9e4ce14563d"}\]；页：；图层：\[\]；排除状态：false；优化建议：定位该走线，对照原始规则阈值与制造约束；确认后调整并重跑相同检查。

## 原始错误与观察
- drc / track\_width；级别：error；Track width (rule 'EC 6C track width' min width 0.1500 mm; actual 0.0001 mm)；位置与对象：\[{"position": {"unit": "mm", "x": 152.3, "y": 109.15}, "uuid": "2ff86aa9-27c7-4889-95ea-a9e4ce14563d"}\]；页：；图层：\[\]；排除状态：false；优化建议：定位该走线，对照原始规则阈值与制造约束；确认后调整并重跑相同检查。
- drc / lib\_footprint\_mismatch；级别：warning；Footprint 'SOIC-16W\_7.5x10.3mm\_P1.27mm' does not match copy in library 'Package\_SO'；位置与对象：\[{"position": {"unit": "mm", "x": 148.35, "y": 103.4246}, "uuid": "45aa54c1-36a4-4a95-a13c-a4ba5cee5742"}\]；页：；图层：\[\]；排除状态：false；优化建议：核对对应库版本及项目库表，再重跑相同规则；不能仅凭库告警判定电气故障。
- drc / lib\_footprint\_mismatch；级别：warning；Footprint 'C\_0805\_2012Metric' does not match copy in library 'Capacitor\_SMD'；位置与对象：\[{"position": {"unit": "mm", "x": 155.3591, "y": 107.2896}, "uuid": "5d891be6-ae50-4abb-94f3-1621e4068a34"}\]；页：；图层：\[\]；排除状态：false；优化建议：核对对应库版本及项目库表，再重跑相同规则；不能仅凭库告警判定电气故障。
- drc / lib\_footprint\_mismatch；级别：warning；Footprint 'R\_0805\_2012Metric' does not match copy in library 'Resistor\_SMD'；位置与对象：\[{"position": {"unit": "mm", "x": 140.1191, "y": 107.7976}, "uuid": "60f05c4e-5abf-4081-87e4-0564ec543646"}\]；页：；图层：\[\]；排除状态：false；优化建议：核对对应库版本及项目库表，再重跑相同规则；不能仅凭库告警判定电气故障。
- drc / lib\_footprint\_mismatch；级别：warning；Footprint 'R\_0805\_2012Metric' does not match copy in library 'Resistor\_SMD'；位置与对象：\[{"position": {"unit": "mm", "x": 140.1191, "y": 105.7656}, "uuid": "c2ffa4a4-edbb-46ec-9868-073553899c79"}\]；页：；图层：\[\]；排除状态：false；优化建议：核对对应库版本及项目库表，再重跑相同规则；不能仅凭库告警判定电气故障。
- drc / lib\_footprint\_mismatch；级别：warning；Footprint 'PinHeader\_1x08\_P2.54mm\_Vertical' does not match copy in library 'Connector\_PinHeader\_2.54mm'；位置与对象：\[{"position": {"unit": "mm", "x": 139.58, "y": 111.42}, "uuid": "0834b052-9096-4037-ab0b-14e36e71a4ff"}\]；页：；图层：\[\]；排除状态：false；优化建议：核对对应库版本及项目库表，再重跑相同规则；不能仅凭库告警判定电气故障。
- drc / silk\_edge\_clearance；级别：warning；Silkscreen clipped by board edge；位置与对象：\[{"position": {"unit": "mm", "x": 139.6111, "y": 96.1136}, "uuid": "f6d04772-891b-43b3-966e-0bfa9b828743"}, {"position": {"unit": "mm", "x": 144.45, "y": 95.97}, "uuid": "bcff5850-4198-4b86-b746-6bde1d7c8b78"}\]；页：；图层：\[\]；排除状态：true；优化建议：查看引擎标注的丝印对象和层，核对装配可读性；确认重叠后再调整丝印并重跑 DRC。
- drc / silk\_edge\_clearance；级别：warning；Silkscreen clipped by board edge；位置与对象：\[{"position": {"unit": "mm", "x": 139.6111, "y": 96.1136}, "uuid": "f6d04772-891b-43b3-966e-0bfa9b828743"}, {"position": {"unit": "mm", "x": 152.75, "y": 96.77}, "uuid": "19d2e9ca-b4fd-4c7c-95f3-8b22e08c78fd"}\]；页：；图层：\[\]；排除状态：true；优化建议：查看引擎标注的丝印对象和层，核对装配可读性；确认重叠后再调整丝印并重跑 DRC。
- erc / lib\_symbol\_mismatch；级别：warning；Symbol 'Battery\_Cell' doesn't match copy in library 'Device'；位置与对象：\[{"position": {"unit": "mm", "x": 184.15, "y": 106.68}, "uuid": "3891fda3-71d9-49ad-b321-0bd52f19afaf"}\]；页：/；图层：\[\]；排除状态：false；优化建议：核对对应库版本及项目库表，再重跑相同规则；不能仅凭库告警判定电气故障。
- erc / lib\_symbol\_mismatch；级别：warning；Symbol 'C\_Small' doesn't match copy in library 'Device'；位置与对象：\[{"position": {"unit": "mm", "x": 198.12, "y": 105.41}, "uuid": "6f81a9ff-f2ed-42ac-9c29-4fd154e98790"}\]；页：/；图层：\[\]；排除状态：false；优化建议：核对对应库版本及项目库表，再重跑相同规则；不能仅凭库告警判定电气故障。

## 剩余问题及优化方案
- drc / lib\_footprint\_mismatch；级别：warning；Footprint 'SOIC-16W\_7.5x10.3mm\_P1.27mm' does not match copy in library 'Package\_SO'；位置与对象：\[{"position": {"unit": "mm", "x": 148.35, "y": 103.4246}, "uuid": "45aa54c1-36a4-4a95-a13c-a4ba5cee5742"}\]；页：；图层：\[\]；排除状态：false；优化建议：核对对应库版本及项目库表，再重跑相同规则；不能仅凭库告警判定电气故障。
- drc / lib\_footprint\_mismatch；级别：warning；Footprint 'C\_0805\_2012Metric' does not match copy in library 'Capacitor\_SMD'；位置与对象：\[{"position": {"unit": "mm", "x": 155.3591, "y": 107.2896}, "uuid": "5d891be6-ae50-4abb-94f3-1621e4068a34"}\]；页：；图层：\[\]；排除状态：false；优化建议：核对对应库版本及项目库表，再重跑相同规则；不能仅凭库告警判定电气故障。
- drc / lib\_footprint\_mismatch；级别：warning；Footprint 'R\_0805\_2012Metric' does not match copy in library 'Resistor\_SMD'；位置与对象：\[{"position": {"unit": "mm", "x": 140.1191, "y": 107.7976}, "uuid": "60f05c4e-5abf-4081-87e4-0564ec543646"}\]；页：；图层：\[\]；排除状态：false；优化建议：核对对应库版本及项目库表，再重跑相同规则；不能仅凭库告警判定电气故障。
- drc / lib\_footprint\_mismatch；级别：warning；Footprint 'R\_0805\_2012Metric' does not match copy in library 'Resistor\_SMD'；位置与对象：\[{"position": {"unit": "mm", "x": 140.1191, "y": 105.7656}, "uuid": "c2ffa4a4-edbb-46ec-9868-073553899c79"}\]；页：；图层：\[\]；排除状态：false；优化建议：核对对应库版本及项目库表，再重跑相同规则；不能仅凭库告警判定电气故障。
- drc / lib\_footprint\_mismatch；级别：warning；Footprint 'PinHeader\_1x08\_P2.54mm\_Vertical' does not match copy in library 'Connector\_PinHeader\_2.54mm'；位置与对象：\[{"position": {"unit": "mm", "x": 139.58, "y": 111.42}, "uuid": "0834b052-9096-4037-ab0b-14e36e71a4ff"}\]；页：；图层：\[\]；排除状态：false；优化建议：核对对应库版本及项目库表，再重跑相同规则；不能仅凭库告警判定电气故障。
- drc / silk\_edge\_clearance；级别：warning；Silkscreen clipped by board edge；位置与对象：\[{"position": {"unit": "mm", "x": 139.6111, "y": 96.1136}, "uuid": "f6d04772-891b-43b3-966e-0bfa9b828743"}, {"position": {"unit": "mm", "x": 144.45, "y": 95.97}, "uuid": "bcff5850-4198-4b86-b746-6bde1d7c8b78"}\]；页：；图层：\[\]；排除状态：true；优化建议：查看引擎标注的丝印对象和层，核对装配可读性；确认重叠后再调整丝印并重跑 DRC。
- drc / silk\_edge\_clearance；级别：warning；Silkscreen clipped by board edge；位置与对象：\[{"position": {"unit": "mm", "x": 139.6111, "y": 96.1136}, "uuid": "f6d04772-891b-43b3-966e-0bfa9b828743"}, {"position": {"unit": "mm", "x": 152.75, "y": 96.77}, "uuid": "19d2e9ca-b4fd-4c7c-95f3-8b22e08c78fd"}\]；页：；图层：\[\]；排除状态：true；优化建议：查看引擎标注的丝印对象和层，核对装配可读性；确认重叠后再调整丝印并重跑 DRC。
- erc / lib\_symbol\_mismatch；级别：warning；Symbol 'Battery\_Cell' doesn't match copy in library 'Device'；位置与对象：\[{"position": {"unit": "mm", "x": 184.15, "y": 106.68}, "uuid": "3891fda3-71d9-49ad-b321-0bd52f19afaf"}\]；页：/；图层：\[\]；排除状态：false；优化建议：核对对应库版本及项目库表，再重跑相同规则；不能仅凭库告警判定电气故障。
- erc / lib\_symbol\_mismatch；级别：warning；Symbol 'C\_Small' doesn't match copy in library 'Device'；位置与对象：\[{"position": {"unit": "mm", "x": 198.12, "y": 105.41}, "uuid": "6f81a9ff-f2ed-42ac-9c29-4fd154e98790"}\]；页：/；图层：\[\]；排除状态：false；优化建议：核对对应库版本及项目库表，再重跑相同规则；不能仅凭库告警判定电气故障。

## 来源与限制
- 证据：{"after": "final.json", "after\_sha256": "80e0126fc806de8497d132573af4739f1918f6413e02dc9e4de597aee48225eb", "before": "initial.json", "before\_sha256": "2094ced72197747b98c6617feb3d9ba2ee1cdaedbf9a268ab47c63fb5f1642a8", "engine": "10.0.8", "policy": {"drc": {"ignored\_rules": \["footprint\_filters\_mismatch", "footprint\_type\_mismatch", "missing\_courtyard", "npth\_inside\_courtyard", "pth\_inside\_courtyard", "track\_not\_centered\_on\_via", "tuning\_profile\_track\_geometries"\], "included\_severities": \["error", "exclusion", "warning"\]}, "erc": {"ignored\_rules": \["footprint\_filter", "four\_way\_junction", "simulation\_model\_issue", "single\_global\_label"\], "included\_severities": \["error", "exclusion", "warning"\]}}, "source": "source-check.json", "source\_sha256": "922880c2f04dbcbf789bf1e20c5f1e410fe192a618300a79b52b96adfa38a5da"}
- 只验证保存的证据间一致性，未重新执行引擎，哈希并非数字签名。
- 判词减少不等于电路正确；原理图设计意图、实际电气性能、阻抗、热、EMC、制造与实物均须独立验证。
- 含排除项或忽略规则的检查不能当成全板无误。候选须工程师确认，不覆盖原工程。
