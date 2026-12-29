# v3.0.0 工程智能体验证记录（开发中）

本页记录验证分支的实际结果。正式版仍是 v2.2.0。

## 复现一次检查

在工程目录外运行。KiCad 需要同名工程、原理图和 PCB 以及 KiCad CLI 10。嘉立创需要专业版离线 CLI。安装本地内核见 [CGK 接入](../CGK_LOCAL.md)。

```bash
bs engineer --board project/main.kicad_pcb --out reviews --intent "供电、去耦和接口"
bs engineer --board project/main.kicad_pcb --out reviews --repair
bs engineer --board project/main.kicad_pcb --out reviews --route-net /OUT --width 0.2 --gap 0.2
bs engineer --board badge/main.eprj3 --out reviews --learn-connections
```

默认只读。每次新建 review-* 目录，查看 plan.json、step-*.json、engineering.json 和 review.html。桌面原生审板也会执行只读计划。CGK 根据可用的原生观察、接口、电源、器件和授权操作选择满足依赖的执行顺序。没有内核时使用本机固定顺序。手册默认只查本地，显式 --fetch 才访问厂商。--repair 比较三个独立试修副本，--route-net 限指定网络，--fallback-width 仅用于 KiCad 单个双焊盘网络且要明确给出备用线宽。各候选独立，不自动合并或覆盖。检查 blocked 和 skipped，执行成功不表示全板无违规。

## 已复现

- [CM5 Minima 六层真实工程单网补线、地铜检查与回滚](SIX_LAYER.md)

- KiCad 10.0.9 随附示例 ecc83、multichannel_mixer 和 tinytapeout-demo 通过只读计划。Tiny Tapeout 的 130 个 STITCH1 缝合孔共用位号，几何检查仍保留这些记录，功能推断排除重复缝合孔。
- Tiny Tapeout 试修遇到 multiple_net_names 判词指向不同 QSPI_SS 标签的情况，副本基线被拒绝。保留为失败案例，未认定修复。
- 分压板 /OUT 补线接受两条连接，剩余两条未连接，未宣称整板通过。
- test_cgk_transfer_with_native_control 验证同一合成样本的有历史和无历史对照。通过原生回滚与重开检查后才复用线宽顺序。
- [首次内置 CGK 的 Windows 安装验证](https://github.com/Gray2006/board-phase/actions/runs/52453732802) 对应 65c4ccb，早于工程计划入口。

## 后续验收

- [ ] 陌生板的模块依赖、供电和信号链与可追溯的设计意图冲突。
- [ ] 厂商资料检索、型号及页码证据和无法确定时的提问。
- [ ] 规划器能根据原生复检结果重新规划，失败与未知结果停止，原工程哈希不变。
- [ ] 多种修改类型、走线间距、过孔避障、多网络顺序、去耦与真实工程经验迁移。
- [ ] 嘉立创真实编辑器与 CGK 连接学习、独立进程回读、无 CGK 降级、证据污染拒绝。
- [ ] 未参与开发的样本对照、全量回归、桌面安装与核心操作、正式交付材料。

## Prompt Badge 国内版回滚专项

[国内版历史运行 52454407874](https://github.com/Gray2006/board-phase/actions/runs/52454407874) 停在 rollback injection。该阶段负责在公开样板的独立副本中构造冲突，尚未执行后续 eda-repair 回滚验收。日志和附件下载返回 403，无法从阶段名判定具体异常。常规跨平台 CI 通过不能替代这项原生验证。

在本地安装 Node.js 后运行 `python -m pytest -q tests/test_rollback_fixture.py`。这些测试使用模拟编辑器和 CLI 响应，覆盖延迟刷新、判词变化、重复判词、线宽未生效、检查不完整、超时与异常响应。未访问真实编辑器。

下次原生验证时查看 stage.txt 和 challenge.json。构造过程中必须回读 5 mil 试验线宽，无论试验检查是否成功都尝试恢复 0.1 mil 并核对原有违规及其重复次数。仅在副本上构造出有效冲突后才进入生产修复器验证。验收要求回滚一次、接受零次、源文件未改变、重新打开复检通过。异常时不自动重试写入。

### 国内版复验通过 · e00e6ff

[国内版完整运行 52548311178](https://github.com/Gray2006/board-phase/actions/runs/52548311178) 和 [跨平台验证 52547922240](https://github.com/Gray2006/board-phase/actions/runs/52547922240) 均成功。以下依据 GitHub 作业结论、布线通知与该提交的 [验收断言](https://github.com/Gray2006/board-phase/blob/e00e6ff814dc3156ff68453d1ef337a77bd64d0b/scripts/verify_eda_live.sh) 整理。

嘉立创 EDA 专业版国内版 4.1.140 在离线会话中打开官方 Prompt Badge 四层工程。故障仅在独立副本中注入。

| 实测场景 | 证据 |
|---|---|
| CGK 本机学习 | 核验器件存在及 U1 第 21 脚与 SCL2 的连接，写入本机回执，两项均为 0 次模型调用 |
| 线宽试修 | 正序、逆序和最小改动策略各接受 1 次，违规数量下降。三种策略可能得到相同修改 |
| 冲突回滚 | 回滚 1 次，接受 0 次，源文件未改变，重新打开复检通过 |
| KEY 跨层补线 | 未连接判词 2 → 0，接受 1 次，回滚 0 次，另有 1 条 DRC 记录 |
| BOOT1 补线 | 未连接判词 2 → 0，接受 1 次，回滚 0 次，另有 1 条 DRC 记录 |

两组补线独立运行。结果不能证明整板无违规、嘉立创六层内层布线通过或云模型有效。本轮通过也无法倒推出上次注入失败的原因。
