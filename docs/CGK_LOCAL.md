# BoardPhase × AGH-CGK 本地学习（开发版）

已发布的 v2.2.0 不含此桌面入口。开发包附带 MIT 许可的 AGH-CGK 1.1.0 源码，来源为 Gray2006/AGH-CGK 的 947b20cb3d02151ff1fcd064a59d2bd9e08b55a1。首次安装 Python 依赖需要网络。Windows x64 使用 Python 3.12，在解压目录运行 PowerShell：

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e ".[desktop]" "pydantic>=2.7"
$env:PYTHONPATH = (Resolve-Path .\kernel\src).Path
.\.venv\Scripts\boardphase-desktop.exe
```

再次启动时执行最后两行。源码仓库用户可将对应的 AGH-CGK 检出到 kernel 目录。自动构建 Windows 包时会单独安装固定版本的内核。

1. 选择嘉立创 .eprj3 原板并运行原生检查。需要兼容 CLI 的本地编辑器。
2. 打开「CGK · 本地学习」，点击「从本次原生检查学习」。默认不自动学习。勾选自动学习后，该路径的后续版本也会在原生检查后学习。
3. 输入 CGK 或 CGK U1 可直接查询本地回执。这些查询不写入模型对话。面板可清除当前版本的回执并关闭该路径自动学习。其他版本的文件保留在桌面数据目录 reviews/cgk。
4. 单次尝试最多 3 条，优先检查 U 开头的器件和接口信号，每个版本最多 100 条。相同输入重复运行会跳过已收录项。核验不通过的连接不写入。回执含位号、引脚、网络名、哈希和验证范围，保存在本机 SQLite，未加密。仅证明 PCB 与网表记录一致。

## 在独立 CGK 程序中复用

在同一 Python 环境中使用板相的接口。root 应与桌面端的 reviews 目录一致，source 是相同路径和内容的原工程。重启后需先重新采集证据，恢复时逐条对照原板和原生网表，耗时随条数增长。

```python
from boardphase.workbench import inspect_board
from boardphase.cgk_local import restore_context, feedback

snap = inspect_board(source, root, native=True, engine=editor_path)
ctx = restore_context(root, snap)
print(feedback(root, snap, context=ctx))
for entry in ctx.memory.all():
    print(ctx.memory.retrieve_verified(entry.memory_id).content)
```

仅接受没有配置大模型的本地上下文。CGK 运行时记忆随进程结束而释放。删除回执不会撤销其他进程已取得的记忆。不会向远程仓库发送工程，不写模型权重，不授予 CGK 改板权限。没有安装 CGK 时，原有审板、布线和工程笔记仍可独立使用。

## KiCad 10 跨工程线宽试布

在自动布线中选择一个仅有两个焊盘的普通低速网络，勾选「CGK 本机复用线宽经验」，明确设置两个可接受的线宽。备用值须大于首选值。默认关闭。不要用于必须固定线宽的网络。

- 首次遇到仅新增 track_width 违规时，确认回滚复检与基线相符后，才会另建副本尝试备用值。最多两轮。找不到路径、发生其他违规或复检不完整时，不从中学习。
- 两轮形成失败与成功对照后，CGK 从原生检查和保存重开记录核验该次观察。在本机 reviews/review-*/routing 下保存 decision.json、每轮报告和通过核验的 experience.json。删除对应 experience.json 即停止复用该条经验。没有 CGK 时仍可以按声明顺序试布。
- 仅在最近 50 条经验中查找 KiCad 版本、工程规则文件内容、层名顺序、焊盘层、网络名、线宽和布线设置均匹配的记录。必须同时有 .kicad_pro 和 .kicad_dru。复用前重新核对历史回滚、候选文件和原生报告。历史回执属于本地一致性检查，不提供签名认证。两份报告来自同一个检查引擎，不能替代独立的电气验证。
- 有匹配经验时先试备用值，失败再试首选值。每个新副本均执行原生 DRC。程序不修改规则，不放宽间距，不覆盖原工程。

受控测试可在安装 KiCad CLI 10 和 CGK 的源码仓库运行：
`python -m pytest tests/test_router.py::test_cgk_transfer_with_native_control`。测试中的 CLK 是合成网络名，不代表完成了时钟信号完整性验证。
