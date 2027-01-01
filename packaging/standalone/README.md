# BoardPhase Preview

Windows x64 当前用户独立安装，桌面及开始菜单均可启动。在 Windows 已安装应用中按项目名卸载。个人文件请保存在安装目录外。安装包无需外部 Python。模型、行情服务和 KiCad 需另备。

## 在 Windows 重新构建

使用带 Tcl/Tk 的 CPython 3.12 x64 和 Inno Setup 7.1.1，解压 AGH-v1.1-runtime.zip，在本目录执行以下命令。构建过程从 PyPI 安装锁定版本的依赖。使用全新目录，避免混入其他项目。

    py -3.12 build.py C:\runtime --iscc "C:\path\to\ISCC.exe"

Output 中生成独立 EXE。交付文件由 Wine 下的 ISCC 和预先解包的同版 Windows 组件编译。上述原生 Windows 复建脚本未在实机运行。
