# ChatGPT 辅助五视角诊断验证

2026-12-27。BoardPhase v0.10.1（发布提交 `4a44f162feb4f48c47631f5aa3a38fa4f8109e5d`），Python 3.12.16，agh-gestalt 5.14.0。仅使用公开的官方格式示例 `tests/fixtures/eprj3-example`，无需 API 密钥、额外模型服务调用或人工标注。

## 方式与证据来源

1. 使用发布代码读取材料并按照 `BOARD_FRAMES` 与 `agh.hive_llm.build_reading_prompt` 产生五份真实视角提示词（包含板级项名规范），记录材料与提示词哈希。
2. 在同一个 ChatGPT Dot 会话中根据这五个提示生成 JSON 读数，保存为 [chatgpt-readings.json](chatgpt-readings.json)。不是通过 `build_completion` 发出的五次独立 HTTP 请求，也未取得可核验的具体底层 GPT 模型版本。五个读数处于共享会话上下文，部署中的视角隔离未验证；此前已观察过该样例，不能作为盲测。
3. 将读数按固定视角顺序及对应哈希导入现有 `--llm-replay`，生成 [chatgpt.bs.json](chatgpt.bs.json) 与 HTML 报告。证据包的 `llm_calls` 是五份导入的读数记录，**并非五次 API 调用**。模型标识使用 `ChatGPT-Dot-assisted-single-context`，不冒充具体 API 模型。

## 实测结果

| 项目 | 结果 |
| --- | --- |
| 读数导入、解析与离线重放 | 5/5，VERIFIED |
| 原始材料、逐格读数、合并结论 | 一致 |
| 前景/背景重叠 | 0 |
| 前景、背景和缺口中的不存在于材料的字面项 | 0 |
| 过半共缺口 | U1、U2 |
| 一致图形 | C1、GND、L1、R1、VCC |
| 立场冲突 | C2、L2、R2 |

U1、U2 的 PAD_NET 反推材料没有包含可见连接记录。三个视角把它们列为需要复核的缺口；这不是已证实的断路，原理图网表、真实布线及 DRC 证据仍未取得。场景 14 个器件、2 个网络、24 个焊盘、7 份文档；`findings=0` 是没有引擎判词，而非 EDA 检查通过。模型读数的 `closure` 不是电气缺陷概率。

## 无需密钥复现

```bash
python -m pip install -e . 'agh-gestalt==5.14.0'
bs verify docs/chatgpt-assisted/chatgpt.bs.json
bs diagnose --project tests/fixtures/eprj3-example --llm-replay docs/chatgpt-assisted/chatgpt.bs.json --rounds 1 --out evidence/chatgpt-copy.bs.json --html evidence/chatgpt.html
bs verify evidence/chatgpt-copy.bs.json
```

此记录验证 ChatGPT 辅助读数能够通过 BoardPhase 的解析、合并和证据核验，不能替代真实 OpenAI/DeepSeek API 调用、独立上下文的模型对比、真实 EDA 联调或人工准确率评估。若用户以后需要自动云端运行，可以启用独立云模型工作流；此次未发起任何新的第三方 API 请求。
