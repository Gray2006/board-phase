# 板相桌面客户端 · Windows x64

下载下方 Assets 中的 **BoardPhase-2.0.0-windows-x64.exe** 并运行，安装后打开 BoardPhase，点击「体验示例」。无需另装 Python 或 Git 即可看板和查询位号。安装包未做代码签名，请核对同名 .sha256 文件。

- 「生成原型」支持分压、RC 低通和高通三种固定参数 KiCad 教学电路。需 KiCad 10，外部库警告需复核，不能直接投产。
- 「查手册」需 Poppler pdftotext。工程问答可使用最近三轮历史，引脚网络优先读取工程记录。
- 拖入嘉立创 EDA 的 .eprj3 或 KiCad 的 .kicad_pcb，在画布上输入位号或网络后按 Enter 定位。支持切层、缩放和原板与候选同步查看。
- 「模型与引擎」可设置 Ollama、DeepSeek、OpenAI、通义千问，以及编辑器程序位置。默认离线查询。云端请求逐次确认，密钥仅保留在当前会话。
- 「原生审板」调用本机嘉立创 EDA 专业版 CLI 或 KiCad 10。安装包不含引擎、模型权重或云端配额。
- 「预览试修」在确认后比较两个独立副本。发现新增违规时按原生门禁回滚，工程师可复核候选文件。原板不会被覆盖。
- 保留命令行接口。源码安装桌面依赖后支持 bs desktop 和可选本地 GGUF 问答。

[入门与验证说明](https://github.com/Gray2006/board-phase/blob/v2.0.0/docs/v2.0.0/README.md)

#嘉立创EDA AI生态热身赛
