"""题库：一批真实工程的搬运、校验与标注。

为什么要题库
------------
单块板上跑出来的漂亮结论，可能只是这块板的巧合。「五视角合并比平铺告警更有用」
这种话，必须在一批来源不同的真实工程上都能成立，才算主张。没有题库，这个项目
只有演示价值。

三件事分开做
------------
1. **搬运**：把工程的材料 + DRC + 网表落到 `corpus/<id>/`，这一步不许手工干预
2. **校验**：30 块够不够、每块数据齐不齐、来源与许可有没有记
3. **标注**：这块板「真正该看的关键项」是什么——人工判断，工具只提供候选

标注不做自动判定。灰风可以给候选，但 `key_items` 落盘前必须有人看过。
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .eprj3 import ProjectError, open_project
from .material import build_material
from .report import read_json

CORPUS_FORMAT = "boardphase.corpus/1"
TARGET_SIZE = 30
"""比赛要求 30 块板。这个数字写死，改它要同时改文档。"""


class CorpusError(RuntimeError):
    """题库操作失败。"""


@dataclass
class BoardEntry:
    """题库里的一块板。"""

    id: str
    name: str
    project: str
    """工程路径。相对 `corpus.toml` 所在目录，或绝对路径。"""
    source: str = ""
    """来源。写清是官方样例、公开仓库、还是自有工程。"""
    license: str = ""
    """许可。没有明确许可的工程不收——那是法律风险，不是技术问题。"""
    url: str = ""
    note: str = ""
    key_items: list[str] = field(default_factory=list)
    """这块板真正该看的关键项。人工标注，工具只给候选。"""
    candidates: list[str] = field(default_factory=list)
    """工具给的候选（一致图形 / 冲突对 / 诊断线索）。人工复核后搬进 key_items。"""
    labeled_by: str = ""
    """谁确认过标注。空 = 未标注。"""

    def as_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "project": self.project,
            "source": self.source,
            "license": self.license,
            "url": self.url,
            "note": self.note,
            "key_items": self.key_items,
            "candidates": self.candidates,
            "labeled_by": self.labeled_by,
        }


@dataclass
class Corpus:
    """一整个题库。"""

    entries: list[BoardEntry] = field(default_factory=list)
    root: Path = field(default_factory=Path)

    @property
    def size(self) -> int:
        return len(self.entries)

    def missing_license(self) -> list[BoardEntry]:
        return [e for e in self.entries if not e.license.strip()]

    def unlabeled(self) -> list[BoardEntry]:
        return [e for e in self.entries if not e.labeled_by.strip()]

    def as_dict(self) -> dict[str, Any]:
        return {
            "format": CORPUS_FORMAT,
            "target": TARGET_SIZE,
            "size": self.size,
            "entries": [e.as_dict() for e in self.entries],
        }


# ---- 清单读写 ----
#
# 用 JSON 而不是 TOML：Python 标准库自带 json，不引额外依赖；这个文件由工具生成，
# 人只需要读，不需要手写得舒服。要手写的话注释也没地方放，反而误导。


def load_corpus(path: str | Path) -> Corpus:
    """读题库清单。"""
    target = Path(path)
    if not target.is_file():
        raise CorpusError(f"题库清单不存在：{target}")
    try:
        payload = read_json(target)
    except json.JSONDecodeError as exc:
        raise CorpusError(f"题库清单不是合法 JSON：{exc}") from exc

    if not isinstance(payload, dict):
        raise CorpusError("题库清单顶层应为对象")

    root = target.parent
    entries: list[BoardEntry] = []
    for raw in payload.get("entries") or []:
        if not isinstance(raw, dict):
            continue
        board_id = str(raw.get("id", "")).strip()
        if not board_id:
            raise CorpusError("有一条记录缺少 id")
        entries.append(
            BoardEntry(
                id=board_id,
                name=str(raw.get("name", "") or board_id),
                project=str(raw.get("project", "") or ""),
                source=str(raw.get("source", "") or ""),
                license=str(raw.get("license", "") or ""),
                url=str(raw.get("url", "") or ""),
                note=str(raw.get("note", "") or ""),
                key_items=[str(x) for x in raw.get("key_items") or []],
                candidates=[str(x) for x in raw.get("candidates") or []],
                labeled_by=str(raw.get("labeled_by", "") or ""),
            )
        )

    return Corpus(entries=entries, root=root)


def save_corpus(corpus: Corpus, path: str | Path) -> Path:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(
        json.dumps(corpus.as_dict(), ensure_ascii=False, indent=2, sort_keys=True),
        encoding="utf-8",
    )
    return target


# ---- 采集 ----


@dataclass
class CollectedBoard:
    """一块板采集后的结果。"""

    id: str
    ok: bool
    material_path: str = ""
    material_chars: int = 0
    components: int = 0
    nets: int = 0
    errors: list[str] = field(default_factory=list)

    def as_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "ok": self.ok,
            "material_path": self.material_path,
            "material_chars": self.material_chars,
            "components": self.components,
            "nets": self.nets,
            "errors": self.errors,
        }


def collect_board(corpus: Corpus, entry: BoardEntry, out_root: Path | None = None) -> CollectedBoard:
    """把一块板的材料落到磁盘。

    只采材料，不采 DRC 与网表——那两个要开编辑器，属于另一条链路
    （`scripts/collect_drc.js` / `collect_netlist.js`）。这里保持「无编辑器也能跑」，
    因为题库采集要能批量、离线、可重复。

    工程读不了不算崩溃：记进 errors 返回，让校验器把这块板标成不可用。
    一块坏板不该让整个采集停掉。
    """
    out_root = out_root or corpus.root
    board_dir = out_root / entry.id
    result = CollectedBoard(id=entry.id, ok=False)

    project_path = Path(entry.project)
    if not project_path.is_absolute():
        project_path = (corpus.root / project_path).resolve()

    if not project_path.exists():
        result.errors.append(f"工程不存在：{project_path}")
        return result

    try:
        project = open_project(project_path)
    except ProjectError as exc:
        result.errors.append(f"工程读不了：{exc}")
        return result

    try:
        material = build_material(project)
    except Exception as exc:  # noqa: BLE001 - 一块坏板不该停掉整批采集
        result.errors.append(f"材料构造失败：{exc}")
        return result

    text = material.as_text()
    board_dir.mkdir(parents=True, exist_ok=True)
    material_path = board_dir / "material.md"
    material_path.write_text(text, encoding="utf-8")

    meta = {
        "id": entry.id,
        "name": entry.name,
        "source": entry.source,
        "license": entry.license,
        "url": entry.url,
        "project": entry.project,
        "material_sha256": hashlib.sha256(text.encode("utf-8")).hexdigest(),
        "material_chars": len(text),
        "counts": {
            "components": len(material.components),
            # `material.nets` 是**连接点**列表（每个器件每个焊盘一条），不是网络名集合。
            # 直接用 len() 会把 693 个连接点报成 693 个网络——数字虚高 10 倍，
            # 看着像板子有几百个网络。网络数要用去重后的 `net_names`。
            "nets": len(material.net_names),
            "connections": len(material.nets),
            "findings": len(material.findings),
        },
        "warnings": list(material.warnings),
    }
    (board_dir / "meta.json").write_text(
        json.dumps(meta, ensure_ascii=False, indent=2, sort_keys=True), encoding="utf-8"
    )

    result.ok = True
    result.material_path = str(material_path.relative_to(out_root))
    result.material_chars = len(text)
    result.components = len(material.components)
    result.nets = len(material.net_names)
    result.errors.extend(material.warnings)
    return result


# ---- 校验 ----


@dataclass
class CorpusCheck:
    """题库体检结果。"""

    total: int = 0
    usable: int = 0
    missing_license: list[str] = field(default_factory=list)
    missing_project: list[str] = field(default_factory=list)
    not_collected: list[str] = field(default_factory=list)
    unlabeled: list[str] = field(default_factory=list)
    problems: list[str] = field(default_factory=list)

    @property
    def short_of_target(self) -> int:
        return max(0, TARGET_SIZE - self.total)

    @property
    def ready(self) -> bool:
        """能不能拿出去说「我们在一批真实工程上验证过」。

        三条都满足才行：够 30 块、每块有许可、每块都被标过。
        「查得到工程」不等于「能拿来用」。
        """
        return (
            self.total >= TARGET_SIZE
            and not self.missing_license
            and not self.missing_project
            and not self.unlabeled
        )

    def render(self) -> str:
        lines = [
            f"题库：{self.total} / {TARGET_SIZE} 块"
            + (f"（还差 {self.short_of_target} 块）" if self.short_of_target else "（已够数）")
        ]
        lines.append(f"采集可用：{self.usable} 块")
        if self.missing_license:
            lines.append(f"缺许可 {len(self.missing_license)} 块：{', '.join(self.missing_license[:5])}")
        if self.missing_project:
            lines.append(f"工程找不到 {len(self.missing_project)} 块：{', '.join(self.missing_project[:5])}")
        if self.not_collected:
            lines.append(f"未采集 {len(self.not_collected)} 块：{', '.join(self.not_collected[:5])}")
        if self.unlabeled:
            lines.append(f"未标注 {len(self.unlabeled)} 块：{', '.join(self.unlabeled[:5])}")
        for problem in self.problems:
            lines.append(f"! {problem}")
        lines.append("")
        lines.append("可以对外说「在一批真实工程上验证过」" if self.ready
                     else "还不能对外这么说")
        return "\n".join(lines)


def check_corpus(corpus: Corpus) -> CorpusCheck:
    """体检。只看磁盘，不开编辑器。"""
    check = CorpusCheck(total=corpus.size)

    seen: set[str] = set()
    for entry in corpus.entries:
        if entry.id in seen:
            check.problems.append(f"id 重复：{entry.id}")
        seen.add(entry.id)

        if not entry.license.strip():
            check.missing_license.append(entry.id)

        project_path = Path(entry.project)
        if not project_path.is_absolute():
            project_path = (corpus.root / project_path).resolve()
        if not project_path.exists():
            check.missing_project.append(entry.id)

        material = corpus.root / entry.id / "material.md"
        if material.is_file():
            check.usable += 1
        else:
            check.not_collected.append(entry.id)

        if not entry.labeled_by.strip():
            check.unlabeled.append(entry.id)

    return check
