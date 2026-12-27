# 真实 DeepSeek Flash 冒烟实测（可选）

默认持续集成不发送材料到模型服务，也不消耗 API 配额。此独立工作流仅在手动触发、选择 `main` 且明确勾选实际调用时，使用已发布 v0.10.1 的公开示例工程执行一轮五视角诊断；若输出不完整则失败。它不修改原始工程或模型权重，也不使用用户私有 PCB 文件。

## GitHub 上运行（无需本地电脑）

1. 在仓库 [Actions Secrets](https://github.com/Gray2006/board-phase/settings/secrets/actions/new) 中添加 `DEEPSEEK_API_KEY`。请使用自己有权限、有可用配额的 DeepSeek API 密钥。不要把密钥发在聊天、提交、Issue 或日志中。
2. [Actions → BoardPhase DeepSeek live smoke test](https://github.com/Gray2006/board-phase/actions/workflows/cloud-smoke.yml)，选择 `Run workflow`，分支 `main`，勾选真实调用确认，再运行。未配置密钥会失败，不会发送模型请求。
3. 查看真实调用步骤、离线证据验证步骤和 `boardphase-deepseek-smoke-v0.10.1` 工件。工件仅在五视角成功且离线核验通过时上传，有效期 14 天；公开仓库工件可能对其他有权访问的用户可见，所以固定使用公开示例材料。结果不会自动提交到仓库。

`deepseek-flash` 是服务端模型别名，具体映射以实际运行时 [官方模型表](https://api-docs.deepseek.com/quick_start/pricing/) 为准。实际 API 调用及可能的错误重试会消耗账户配额。工作流验证成功只说明真实服务返回了可重放的五视角读数，不能据此给出模型诊断准确率。

## 本地等价命令

通过安全的环境变量方式设置 `DEEPSEEK_API_KEY` 后：

```bash
python -m pip install -e . 'agh-gestalt==5.14.0'
bs diagnose --project tests/fixtures/eprj3-example --llm deepseek --llm-model deepseek-flash --rounds 1 --out evidence/deepseek-flash.bs.json --html evidence/deepseek-flash.html
bs verify evidence/deepseek-flash.bs.json
```

当前尚未配置云服务密钥，不能把接口测试或历史本地模型重放当作真实云模型成绩。
