# 桌面渲染候选 2.2.0+rustpreview1

适用场景为本地 GLB 旋转预览。该候选保持原有 KiCad 导出、诊断、工程文件格式及设置格式。必须保留 Python 参考实现。

## 安装和撤回

在独立 Linux 虚拟环境中，先安装 AGH 5.16.0 和 PySide6 6.10.3。使用本候选仓库的根目录执行以下命令。

```bash
python -m pip install '.[desktop,dev]' ./native/geometry
cargo install --locked --path native/raster --root "$VIRTUAL_ENV"
boardphase-desktop --rust-preview
```

程序只使用当前 Python 环境 bin 目录中的 bp-raster，绝不从项目目录搜索可执行文件。启动开关必须放在项目路径之前。去掉开关即使用 Python，无需删除设置。清理独立工作进程程序可运行 `cargo uninstall --root "$VIRTUAL_ENV" bp-raster`。如只安装 wheel，需从源代码另行编译工作进程。

## 边界

每个面板独立持有渲染函数，交互线程只提交任务。Qt 后台任务继续负责丢弃过期帧。小于 1,706 个三角形直接走 Python。上限为 40,000 个三角形、每边 896 像素。投影、光照和透明面排序仍由 NumPy 执行。输入采用 BPR1 头、三个小端 u32（宽、高、面数）、每面九个小端 f64 和四字节 RGBA。响应为 RGBA 标记及按行排列的图像。工作进程拒绝非法尺寸、坐标、顺序、包长度和超预算绘制。

输入不受支持时仅回退当帧。进程不存在、超过 3 秒、非零退出或响应帧长度或标记错误时，余下生命周期使用 Python。禁止从损坏数据推断预览结果。新面板重新判断。当前阈值取自实验样本，未经 Windows 或全部视角性能验证。

## 验收

```bash
(cd native/raster && cargo test --locked && cargo clippy --locked --all-targets -- -D warnings)
QT_QPA_PLATFORM=offscreen boardphase-desktop --rust-preview --self-test
QT_QPA_PLATFORM=offscreen python -m pytest -rs tests/test_mesh_view.py tests/test_rust_view.py
```

桌面自测检查资源和报告互动。应另外确认 test_installed_window 实际执行，以验证 Rust 进程和 Qt 图像逐字节相同。不要将缺少可选依赖造成的跳过计作通过。
