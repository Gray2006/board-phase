# 原生模块开发

`mesh_core` 是纯 Rust 库，负责三角形顶点顺序、索引边界、数值有效性与几何容量限制。它不导入 Python、界面或模型 SDK。`geometry` 依赖该库，负责 Python 接口和错误转换。宿主负责输入来源、调用权限和对外报告。这个拆分不修改存储格式，不自动启用扩展。
`mesh_core::transform` 按列主序组合场景节点变换，按宿主版本选择顺序求和或补偿求和。节点合法性和组件归属仍由宿主核验。

## 独立验证

在仓库根目录使用稳定版 Rust 运行以下命令。第一条仅测试核心规则，无需安装 Python 或链接解释器。

```sh
cargo test --locked --manifest-path native/Cargo.toml -p mesh_core
cargo fmt --manifest-path native/Cargo.toml --all -- --check
cargo clippy --locked --manifest-path native/Cargo.toml -p mesh_core --all-targets -- -D warnings
```

## 集成验证

同一仓库的原生模块共用 `native/Cargo.lock`。在已安装项目依赖的隔离 Python 3.12 环境中运行 `python -m pip install ./native/geometry`。双平台工作流位于 `.github/workflows/rust-core.yml`。模块内部版本独立于应用版本。调用方按 API 版本 1 检查兼容性，旧宿主可继续使用 Python 路径。
