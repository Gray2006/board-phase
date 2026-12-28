# 用板相打开第一块板

[Windows x64 安装包](https://github.com/Gray2006/board-phase/releases/download/v1.6.0/BoardPhase-1.6.0-windows-x64.exe) · [SHA-256](https://github.com/Gray2006/board-phase/releases/download/v1.6.0/BoardPhase-1.6.0-windows-x64.exe.sha256)

安装包尚未签名。可在 PowerShell 执行下面的命令，比对下载页的 SHA-256，确认来源再安装。

```powershell
Get-FileHash .\BoardPhase-1.6.0-windows-x64.exe -Algorithm SHA256
```

### 先看教学板

1. 从开始菜单启动 BoardPhase，点击「体验示例」。内置教学片段用于界面演示，不能投产。
2. 输入 U1 并按 Enter。点击走线查看名称，拖动画布平移，滚轮缩放。图层选择器可只看某个铜层。
3. 在右侧询问「U1 接到了哪些网络？」或「哪些电源线最窄？」。离线模式从工程记录查询，不调用模型。

### 审查自己的工程

- 打开 .eprj3 工程清单或 .kicad_pcb 文件，保留关联文件。拖入目录时，目录顶层应只有一个工程入口。嘉立创工程需要唯一 PCB 文档。
- 「模型与引擎」中可直接浏览选择 lceda-pro.exe 或 kicad-cli.exe。KiCad 10 原生检查还需要同名 .kicad_pro 与 .kicad_sch 文件。普通浏览不要求安装编辑器。
- 运行「原生审板」。对嘉立创使用受控离线副本，对 KiCad 调用原生检查。没有原生证据时，界面显示未检查。红色表示原生提示，黄色为可匹配对象的源记录变化。
- 「预览试修」只在原生检查完成后启用。KiCad 给出拟调整对象和参数，嘉立创显示允许范围，具体违规由离线重检确认。确认后正序和逆序各尝试一次，可能得到相同结果。原板变化后须重新加载。新增问题会触发回滚或安全退出。
- 从下拉菜单切换原板和候选对照，打开「报告目录」查看 HTML、证据和 candidate 副本。返回原板只切换视图，不删除副本。用户数据目录的 reviews 保留本地工程数据，分享或卸载前请自行复核和清理。

### 问答与隐私

本地选择 Ollama，确保服务在 127.0.0.1:11434 可用，并填入已经安装的模型名称。选择云服务时，输入密钥或使用 DEEPSEEK_API_KEY、OPENAI_API_KEY、DASHSCOPE_API_KEY。模型名称和程序路径会保存在本机设置中，手动输入的密钥不写入设置。请求前可预览问题和选中的原板数据，可能包含网络名称、器件位号及检查信息。无权外发时请取消。每次提问独立处理，回答不驱动改板。

默认显示原板信息，即使正在查看候选对照。摘要最多包含 10 组电源、10 条布局候选、6 条检查提示和 32 条匹配记录。完整数据请在报告和编辑器中核对。图形为源记录投影，未解析的形状、回流连通性和制造可行性需另行确认。

### 源码使用与测试

```bash
python -m pip install -e ".[desktop,dev]"
bs desktop
python -m boardphase.desktop --self-test
python scripts/verify_release.py
```

可传入工程路径，例如 `bs desktop "D:\PCB\board.kicad_pcb"`。从源码额外安装 `python -m pip install -e ".[local]"` 后可选择 GGUF 文件。Windows 安装包通过 Ollama 提供本地模型接入，不包含 llama-cpp-python。

Windows 构建需要 Python 3.12、PyInstaller 6.16+ 和 Inno Setup 6，安装上面的源码依赖后运行 packaging/windows/build.ps1。桌面端使用 PySide6 和 Qt WebEngine。Windows 验证在独立目录中静默安装、启动真实窗口、加载教学板、验证 U1 和铜层菜单，然后卸载。

[嘉立创四层工程、试修实验与赛事验收](../v1.5.0/README.md)
