"""Pinned EasyEDA Prompt Badge tutorial. Never bundle the upstream design."""
from hashlib import sha256
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.request import urlopen
from zipfile import ZipFile, BadZipFile

REV = "84560a02a06ae3804fc7fb548f816f890463e947"
REPO = "easyeda/using-easyeda-cli-to-design-pcb-with-ai"
SOURCE = f"https://github.com/{REPO}/tree/{REV}/board/rev3-4layer"
ARCHIVE = f"https://codeload.github.com/{REPO}/zip/{REV}"
PREFIX = f"{REPO.split('/')[-1]}-{REV}/board/rev3-4layer/"
PROJECT = "prompt-badge-4layer.eprj3"
FILES = {
    "panel/Panel1.epan2": "f92103c51948700b235ffbeaa6ade9ad94c019cb0a7483291b55acb31bc70a88",
    "pcb/PCB1.epcb2": "0536f385f9fd4093fc865629a34dd69347afbb7f13863bf1e8d77bb8db64d7e0",
    "prompt-badge-4layer.eprj3": "eba66527fe7da35f4ed1c98c41ff2b30c3366ef10e3890b9925cd1e041615cb3",
    "sch/Schematic1/P1.esch2": "0c718e85bf852c3bbc1a85151d45428a8e1d5aeb25afb103c7c3e02baaf72d62",
    "sch/Schematic1/Schematic1.ecfg": "8c368a1c5d5e299d6002368ae8c33f7dd6f5db066a7a97331b17e41029152b13",
}
LIMIT = 24 * 1024 * 1024


def cached(root):
    return Path(root).parent / "tutorials" / REV / PROJECT


def unpack(data, folder):
    with ZipFile(BytesIO(data)) as archive:
        for name, digest in FILES.items():
            entry = archive.getinfo(PREFIX + name)
            if entry.file_size > LIMIT:
                raise ValueError("教程文件过大")
            content = archive.read(entry)
            if sha256(content).hexdigest() != digest:
                raise ValueError("官方示例校验失败，请检查下载来源")
            dest = folder / name
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(content)


def prepare(root):
    project = cached(root)
    folder = project.parent
    if not folder.exists():
        folder.parent.mkdir(parents=True, exist_ok=True)
        try:
            with urlopen(ARCHIVE, timeout=20) as response:
                data = response.read(LIMIT + 1)
            if len(data) > LIMIT:
                raise ValueError("教程压缩包超过大小限制")
            with TemporaryDirectory(dir=folder.parent) as temp:
                staging = Path(temp) / "board"
                unpack(data, staging)
                staging.rename(folder)
        except (OSError, KeyError, BadZipFile, EOFError) as exc:
            raise ValueError("无法获取官方示例，请检查 GitHub 连接后重试，或先打开离线实验板。") from exc
    if folder.is_symlink() or any(p.is_symlink() for p in folder.rglob("*")) or {
        p.relative_to(folder).as_posix(): sha256(p.read_bytes()).hexdigest()
        for p in folder.rglob("*") if p.is_file()
    } != FILES:
        raise ValueError(f"教程缓存已变化。请先移走此目录再重试，软件不会覆盖它。\n{folder}")
    return project


STEPS = [
    ("认识四层板", "先看全板。滚轮缩放，按住拖动。四个铜层从顶层依次到 Inner1、Inner2 和底层。", "reset"),
    ("观察内层", "已筛选 Inner1。观察内层铜区与过孔，再用图层下拉框切换到 Inner2 对比。空白处也可能是缺少填充数据。", "Inner1"),
    ("定位运动传感器", "已定位 U5。试着在图上方搜索 C17 或 C16 并回车，看看它们与 U5 的相对位置。距离近只能说明它可能是去耦电容。", "U5"),
    ("追踪 3V3 供电", "已放大报告中 3V3 最窄直线段。线宽 0.1778 mm，直线总长约 135.35 mm。判断载流能力还需要铜厚和负载电流。", "3V3"),
    ("读懂复核结果", "查看报告里的回流与参考层提示。投影缺口需要复核，不能据此判定电气故障。完成后可在右栏询问「哪些回流区域需要复核？」。原生审板另需嘉立创 EDA 专业版。", "report"),
]
