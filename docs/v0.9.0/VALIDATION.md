# v0.9.0 验证记录

2026-12-26，Linux / Python 3.12 / agh-gestalt 5.14.0 / llama-cpp-python 0.3.16，CPU 2 线程，4096 token 上下文，温度 0。仅使用仓库自带的 `tests/fixtures/eprj3-example`，一轮五视角，不调用云服务，不含模型密钥。证据只含示例材料的提炼信息、提示词、模型读数和合并结果。

| 方式 | 读数 / 预期 | 模型成功调用 | 离线核验 |
|---|---:|---:|---|
| 规则基线 | 5 / 5 | 不适用 | VERIFIED |
| Qwen2.5-0.5B-Instruct Q4_K_M | 5 / 5 | 5 / 5 | VERIFIED |
| SmolLM2-360M-Instruct Q4_K_M | 5 / 5 | 5 / 5 | VERIFIED |

本次规则基线的关键项为 GND、VCC。Qwen 保留两项，新增 C1.1、C1.2、C2.1、C2.2；连续性与闭合视角里 GND、VCC 同时出现在前景和背景，新版 HTML 会提示重叠。SmolLM2 新增七个标识，没有保留这两个基线项。两个模型的 figure、ground、gaps 引用均能在材料中找到；语义正确性仍需工程师判断。结果可重放不代表电气判断正确。

## 权重来源与 SHA-256

- [Qwen 权重](https://huggingface.co/Qwen/Qwen2.5-0.5B-Instruct-GGUF/resolve/main/qwen2.5-0.5b-instruct-q4_k_m.gguf)，本地名 qwen.gguf，`74a4da8c9fdbcd15bd1f6d01d621410d31c6fc00986f5eb687824e7b93d7a9db`。
- [SmolLM2 权重](https://huggingface.co/bartowski/SmolLM2-360M-Instruct-GGUF/resolve/main/SmolLM2-360M-Instruct-Q4_K_M.gguf)，本地名 smol.gguf，`2fa3f013dcdd7b99f9b237717fa0b12d75bbb89984cc1274be1471a465bac9c2`。

权重未附在仓库中，使用时请遵守各模型许可。

## 无模型回放

```bash
bs verify docs/v0.9.0/rule.bs.json
bs verify docs/v0.9.0/qwen.bs.json
bs verify docs/v0.9.0/smollm2.bs.json
```

重新推理（将示例路径换成实际权重路径）：

```bash
python -m pip install -e ".[local]"
bs compare --project tests/fixtures/eprj3-example --model gguf:models/qwen.gguf --model gguf:models/smol.gguf --out evidence/compare
```

## 验证范围

- 题库 30/30 批量诊断成功，新增 27 块为结构快照；另外 3 块有引擎判词。
- 单器件网络复核清单命中 21/21 个结构参考项，精确率、召回率和 F1 均为 100%。仅适用于这项结构基准。
- 人工关键项标注 0/30，尚不能给出 AI 诊断准确率。
- 云端 API 和 Ollama/vLLM 运行中的服务未进行真实调用；接口契约通过模拟测试。
- 本轮未连接真实 EDA 编辑器，也未做电气设计签核。
