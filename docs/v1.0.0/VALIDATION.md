# 1.0.0 原生自动修复闭环验收

## 重大突破与范围

本次从诊断/建议推进到实际调用编辑器或安全修改独立候选副本。管线：**实际引擎报告 → 有限策略 → 试修 → 实际 DRC/ERC、结构与网表复检 → 接受候选或回滚并再次验证**。不使用大模型推断规则阈值，不自动修改原设计、同步不明网表、改走线路径、换件、改变规则或投产。所有修改保留工程师确认步骤。

- KiCad：支持明确最小线宽的未锁定直线、圆弧，以及独立板级丝印文字有限位置修复。只能改一个宽度原子或两个坐标原子；接受候选时必须消除对应原生观察项，不能新增、恶化/改变其他观察明细，网表、路径的网络记录、规则以及其它工程文件摘要不变。丝印仅可移动到可确认的单一凸形板框内；无法跟踪的观察导致拒绝。
- EasyEDA：仅处理原生 Track Error，确定关联未锁定顶层铜箔直线的 UUID、读取真实 Physics/Track 规则表和单位，排除差分和等长组，严格限制宽度。仅调用官方图元 API。核对所有直线几何/网络/锁状态及设计规则。保存、关闭、重开后再次采集 DRC、网表和叠层并比较持久文档记录；未能证明只改变预期线宽则丢弃候选，不覆盖源文件。两种工具都不证明阻抗或电气意图正确，也不自动制造。

## 实测 A：KiCad 10.0.8（Linux）

固定来源：
- [DS3231 RTC，UHasselt / Lowie Van Vyve，基于 Adafruit](https://github.com/solar-cooker-UHasselt/kicad-adafruit-ds3231/tree/8fbc5a9e655ebda5d5584384a06ec621eab71373)，CC BY-SA 4.0。
- [MAX31865 RTD 温度接口，UHasselt / Lowie Van Vyve，基于 Adafruit](https://github.com/solar-cooker-UHasselt/kicad-adafruit-max31865/tree/9f91b838c44d7f188a2bd9703504cdda08646a3e)，CC BY-SA 4.0。两者的本地库子模块固定 `48e211393536db7952c789447752ffda3eab9f8d`。

每次在测试副本中独立制造缺陷，调用用户 CLI `bs kicad-repair`，输入文件始终保持不变。没有重分发上游工程，只有派生统计。

| 场景 | 接受候选 | 引擎发现新观察后回滚 | 结果 |
|---|---:|---:|---|
| RTC 线宽违规 | 1 | 0 | 目标原生 track_width 消失 |
| 温度传感器 4 个不同网络的线宽违规 | 4 | 0 | 四次目标观察均消失 |
| RTC 独立丝印跨板边 | 1 | 0 | 仅移动文字、目标原生判词消失 |
| RTC 受控高冲突线宽规则挑战 | 0 | 5 | 每次引入新增引擎判词全部拒绝；每次原字节恢复并重新验证 |
| 未改变 RTC 基线 | 0 | 0 | 不产生额外修改 |

原本存在器件库差异等观察仍保留，不将上述结果表述为板子完全正确。复现（同一 KiCad 版本及默认全局库表）：

```bash
python scripts/verify_kicad_repair.py --rtc /path/to/pinned-rtc --sensor /path/to/pinned-sensor --out evidence/kicad-repair
```

## 实测 B：官方 EasyEDA Pro 4.1.140 国际版（GitHub Ubuntu 22.04、Xvfb、离线）

固定公开 [295 器件/74 网络 LED 四层板](https://github.com/easyeda/using-easyeda-cli-to-design-pcb-with-ai/tree/84560a02a06ae3804fc7fb548f816f890463e947/board/rev3-4layer)，693 个连接点、2475 条直线，板厚 1.694 mm。仅在一次性本地副本注入测试线宽问题，仍保留原有全板网表不一致判词等历史问题。

- [原生探针实测](https://github.com/Gray2006/board-phase/actions/runs/52053321779)：原始 8 mil 线宽变成 0.1 mil，真实 Track Error 出现，恢复到 8 mil 后消失。真实规则表明确最小值 0.127 mm（5 mil），而非猜测 DRC 文本距离。
- [自动修复实际运行](https://github.com/Gray2006/board-phase/actions/runs/52053993018)：不以原始 8 mil 作为修复答案，程序由真实规则给出 5 mil；唯一图元 `00098704fda1815c` 被接受为候选。在保存、关闭及新建离线会话重开后的引擎检查中，PCB 判词 2→1；原理图判词、网表、叠层、规则和持久文档中其余设计记录不变。输入工程摘要不变。
- 原生验证工作流只运行公开样板，包含可控缺陷注入、API 修复与重开复检；可手动运行。国内版官方包已校验但托管机 CDN 下载超时，不以国际版证明国内版的实际联调。
- 独立原生冲突挑战若能构造，则真实验证回滚；若不能构造则明确报告无此项结果，不把未运行的挑战当通过。KiCad 回滚已实际验证 5 次。

[机器可读初次实测汇总](repair-validation.json)；最终 Release/PR 应链接最终提交的全部 CI 与真实引擎运行。以上仅是工程样例与明确规则的受控测试，不能外推成任意电气缺陷的精确率、召回率或实板制造认证。
