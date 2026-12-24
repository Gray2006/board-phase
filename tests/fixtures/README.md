# 测试样例来源

`eprj3-example/` 来自嘉立创 EDA 官方仓库
[easyeda/easyeda-eprj3-format](https://github.com/easyeda/easyeda-eprj3-format)
的 `example/` 目录，未做任何修改。

用途：作为真实工程的回归测试输入。用官方样例而不是本项目自造的工程，是因为
自造工程只能验证「我们对格式的理解」，验证不了「格式实际长什么样」——这两件事
在开发中确实分开了：手写工程被官方 `format validate` 连报三类错误，而官方样例
一次通过。

它同时暴露了一个真实数据缺陷：`pcb/PCB1.epcb2` 最后一行是被截断的记录
（只有 `||`，没有载荷与终结符）。解析器把它记为 `bad_lines` 而不是崩溃，
`test_truncated_record_is_counted_not_crashed` 守着这条行为。

样例里的器件名（如 `UMK105CG181JV-F`）与网络名（`VCC` / `GND`）属于原始工程。
