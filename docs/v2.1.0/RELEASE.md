# 板相 BoardPhase v2.1.0 · 工程记忆与多层板复核

#嘉立创EDA AI生态热身赛

Windows x64 用户可选择 Assets 中的 EXE 或 ZIP。ZIP 内为同一安装程序，解压后核对 EXE 的 SHA-256 再运行。安装程序未签名。Source code 为源码包。

- 打开嘉立创 EDA 专业版 .eprj3 或 KiCad .kicad_pcb，查看器件功能、疑似总线、供电关联和待确认问题。
- 逐层显示电源及地铜、走线、过孔跨度和邻层投影。不同地网分开判断。几何筛查无法证明实际回流、阻抗或制造可靠性。
- 「工程记忆」保存用户确认的需求、预算和决策。按路径恢复，清空可删除。云端问答仍需逐次确认。
- 「查手册」支持固定版本缓存和部分 TI、ST 系列的官网查询。需要 pdftotext。仅型号匹配的资料需人工核实版本。
- 「预览试修」在三个独立副本上比较正序、逆序、最小改动优先，复检后列出候选与重复文件。需要原生编辑器。嘉立创限符合条件的顶层直线线宽，KiCad 另支持受限的独立丝印移动。请人工核实候选。

## 多层板实测

| 工程 | 铜层 | 走线记录 | 过孔 | 验证范围 |
|---|---:|---:|---:|---|
| Prompt Badge | 4 | 2,475 | 380 | 嘉立创源记录、两组总线、内层 GND 与 5V |
| CM5 Minima | 6 | 2,084 | 444 | 报告、KiCad 原生检查，295 条观察 |
| RoyalBlue54L Feather | 8 | 943 | 183 | 报告、KiCad 原生检查，509 条观察 |
| Jetson AGX Thor Baseboard | 10 | 22,151 | 3,235 | 源记录与逐层报告 |
| VME WREN | 12 | 26,650 | 4,374 | 源记录与逐层报告 |

嘉立创案例来自 [官方示例](https://github.com/easyeda/using-easyeda-cli-to-design-pcb-with-ai/tree/84560a02a06ae3804fc7fb548f816f890463e947/board/rev3-4layer)。其余板来自 Debian trixie-backports 的 kicad-demos 10.0.9+dfsg-1~bpo13+1，使用 KiCad CLI 10.0.9。观察含排除项和库警告，并非错误数。使用命令 `bs design --board 文件.kicad_pcb --intent 多层板 --out report.html` 可生成报告。未重新分发工程。

KiCad PCB 文件读取上限 96 MiB。大文件可能占用数 GB 内存。无法可靠解析的填充只作近似显示，不纳入覆盖结论。16 层仅跑构造测试。尚未验证多层自动布线或制造可行性。

## 模型与试修验证方法

在源码版选用本地 GGUF，问「列出疑似 I2C 总线的网络名」。模型负责把问题分到 I2C、电源、地或其他类别，程序从工程快照提取候选名。前述 Prompt Badge 的期望集合为 SCL1、SDA1、SCL2、SDA2。模型截断或越界选择会被拒绝。这项检查不测量通用问答准确率。

使用 [DS3231 和 MAX31865 的固定提交与配套库](../v1.0.0/VALIDATION.md) 运行 `scripts/verify_kicad_repair.py`。KiCad 10.0.9 下，RTC 和温度接口分别接受 1、4 处线宽修改，独立丝印案例接受 1 处移动。强制规则冲突的案例回滚 5 次，无故障对照组未修改。五组输入 PCB 均通过哈希复核。
