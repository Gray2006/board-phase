"""工程布局自检：清单文件与文档目录是否在同一层。

为什么单独一个模块：这是踩过的坑，而且症状极具误导性。

嘉立创专业版的 `.eprj3` 工程清单要靠**目录约定**找文档——清单里 `profile`
的 `source` 字段实测都是空字符串，真正的定位靠「`pcb/` 与 `sch/` 就在清单
旁边」。工程目录被移动过一层（比如导出时套了个 `源文件/`），编辑器就
找不到文档，`waitForReady` 永远返回 false，而 `open` 照旧返回 ok:true。

真实现场：555 呼吸灯工程的清单在 `out/`，文档在 `out/源文件/pcb`、
`out/源文件/sch`。采集脚本干等 60 秒，报「可能工程很大」——完全误导。

本模块不做修复动作，只回答两个问题：
1. 布局对不对
2. 如果不对，正确的布局长什么样、怎么改

**不自动搬用户的文件**。工程目录是用户的东西，挪动它可能破坏他的版本管理
或引用。给诊断 + 可执行的修法，让用户自己决定。
"""

from __future__ import annotations

import shutil
from dataclasses import dataclass, field
from pathlib import Path

# 编辑器靠约定去找的文档目录名。实测这两个是必需的
DOC_DIRS = ("pcb", "sch")


@dataclass
class LayoutCheck:
    """工程布局体检结果。"""

    project: Path
    ok: bool
    manifest_dir: Path
    doc_dir: Path | None = None
    """文档实际所在的目录。`ok` 为真时与 `manifest_dir` 相同。"""
    missing: list[str] = field(default_factory=list)
    """清单旁边缺哪些目录。"""
    found_elsewhere: dict[str, Path] = field(default_factory=dict)
    """在哪个子目录里找到了它们。"""

    def render(self) -> str:
        lines: list[str] = []
        if self.ok:
            lines.append(f"布局正常：{self.manifest_dir}")
            return "\n".join(lines)

        lines.append(f"布局不对：{self.manifest_dir}")
        lines.append(
            f"  清单 {self.project.name} 旁边缺少：{', '.join(self.missing) or '（无）'}"
        )
        for name, path in self.found_elsewhere.items():
            lines.append(f"  {name}/ 实际在：{path}")
        lines.append("")
        lines.append("  编辑器靠目录约定找文档，清单里没记文件位置。")
        lines.append("  两者不在同一层时，编辑器会开一个空壳，却仍然返回 ok。")
        lines.append("")
        lines.append("  改法（选一个；也可以什么都不改，直接让 bs collect 去采——")
        lines.append("  它会在临时副本上修好再采，原工程不被动）：")
        lines.append(
            f"    a) 把 {', '.join(self.found_elsewhere)} 移到 {self.manifest_dir}"
        )
        lines.append(f"    b) 把清单复制到 {self.doc_dir} 一起（别移动，复制）")
        return "\n".join(lines)


def check_layout(project: Path) -> LayoutCheck:
    """检查工程清单与文档目录是否在同一层。

    找不到任何文档目录时 `ok` 仍为 True——那可能是另一种工程类型，
    不该被这个检查误判。只有「清单旁边没有、但子目录里找到了」才算错位。
    """
    project = Path(project).resolve()
    manifest_dir = project.parent
    if project.is_dir():
        # 传进来的是目录，找里面唯一的 .eprj3
        candidates = sorted(project.glob("*.eprj3"))
        if candidates:
            project = candidates[0]
            manifest_dir = project.parent

    present = [name for name in DOC_DIRS if (manifest_dir / name).is_dir()]
    missing = [name for name in DOC_DIRS if name not in present]

    if not missing:
        return LayoutCheck(project=project, ok=True, manifest_dir=manifest_dir)

    # 清单旁边一个文档目录都没有——不是错位，是另一种东西，不判
    if not present:
        found: dict[str, Path] = {}
        for sub in _subdirs(manifest_dir):
            for name in DOC_DIRS:
                if (sub / name).is_dir():
                    found[name] = sub / name
        if not found:
            return LayoutCheck(project=project, ok=True, manifest_dir=manifest_dir)
        return LayoutCheck(
            project=project,
            ok=False,
            manifest_dir=manifest_dir,
            doc_dir=next(iter(found.values())).parent,
            missing=missing,
            found_elsewhere=found,
        )

    # 部分存在（有 pcb 没 sch）：也算错位，去子目录找缺的那个
    found = {}
    for sub in _subdirs(manifest_dir):
        for name in missing:
            if (sub / name).is_dir():
                found[name] = sub / name
    if not found:
        return LayoutCheck(project=project, ok=True, manifest_dir=manifest_dir)
    return LayoutCheck(
        project=project,
        ok=False,
        manifest_dir=manifest_dir,
        doc_dir=next(iter(found.values())).parent,
        missing=missing,
        found_elsewhere=found,
    )


def _subdirs(root: Path, *, depth: int = 2) -> list[Path]:
    """列出可能藏着文档的子目录，浅层优先。

    只走两层：文档目录套在两层的工程见过（`源文件/pcb`），
    再深的就让它报出来人工看，不要在地毯式搜索上耗时间。
    """
    result: list[Path] = []
    frontier = [root]
    for _ in range(depth):
        next_frontier: list[Path] = []
        for parent in frontier:
            try:
                children = [p for p in parent.iterdir() if p.is_dir()]
            except OSError:
                continue
            for child in children:
                result.append(child)
                next_frontier.append(child)
        frontier = next_frontier
    return result


def stage_fixed_copy(project: Path, target: Path) -> Path:
    """在 `target` 里拼一份布局正确的副本，**不动原工程**。

    采集流程用它：布局错位时，先在一份临时副本上修好再采，
    用户既能拿到数据，原工程也一个字节没变。
    """
    project = Path(project).resolve()
    check = check_layout(project)
    target = Path(target).resolve()
    if target.exists():
        shutil.rmtree(target)

    if check.ok:
        # 布局本来就对，整体复制
        if project.is_dir():
            shutil.copytree(project, target)
        else:
            target.mkdir(parents=True)
            shutil.copytree(project.parent, target, dirs_exist_ok=True)
        return target / project.name

    target.mkdir(parents=True)
    manifest_copy = target / project.name
    shutil.copy2(project, manifest_copy)
    # 清单旁边的其它文件（比如 .md 说明）一并带上
    for sibling in project.parent.iterdir():
        if sibling.name in (project.name,) or sibling.is_dir():
            continue
        try:
            shutil.copy2(sibling, target / sibling.name)
        except OSError:
            continue
    # 文档目录从它实际所在的位置搬过来
    for name, source in check.found_elsewhere.items():
        shutil.copytree(source, target / name, dirs_exist_ok=True)
    # 已经在对的位置的目录也要带
    for name in DOC_DIRS:
        source = project.parent / name
        if source.is_dir() and not (target / name).exists():
            shutil.copytree(source, target / name, dirs_exist_ok=True)
    return manifest_copy
