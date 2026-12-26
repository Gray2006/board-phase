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
        if board_id in (".", "..") or any(x in board_id for x in ("/", "\\", ":")):
            raise CorpusError("样本 id 不能包含路径")
        if not board_id:
            raise CorpusError("有一条记录缺少 id")
        keys = raw.get("key_items", [])
        if not isinstance(keys, list) or not all(isinstance(x, str) and x.strip() for x in keys):
            raise CorpusError(f"{board_id} 的 key_items 应为非空项名组成的数组")
        if not isinstance(raw.get("labeled_by", ""), str):
            raise CorpusError(f"{board_id} 的 labeled_by 必须是字符串")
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


def _project_fingerprint(project_path: Path) -> str:
    """工程指纹：把工程里所有文件的路径与内容揉成一个哈希。

    为什么要它：题库保存的是材料快照，不是工程本身。原始工程在临时目录、
    在别人的仓库、在某个会被清理的地方——都可能消失或被人改动。
    快照必须能证明「我确实来自那块板」，否则它只是一段无法追溯的文本。

    排序后逐个喂进 hasher，保证同一份工程每次算出同一个值。
    读不了的文件跳过，不让一个权限问题毁掉整块板的指纹。
    """
    hasher = hashlib.sha256()
    if project_path.is_file():
        files = [project_path]
    else:
        files = sorted(
            path for path in project_path.rglob("*") if path.is_file()
        )

    for path in files:
        try:
            rel = path.relative_to(project_path.parent).as_posix()
            hasher.update(rel.encode("utf-8"))
            hasher.update(b"\x00")
            hasher.update(path.read_bytes())
            hasher.update(b"\x00")
        except (OSError, ValueError):
            continue
    return hasher.hexdigest()


def _project_mtime(project_path: Path) -> str:
    """工程清单的修改时间。人读的旁证，不参与指纹计算。"""
    try:
        target = project_path if project_path.is_file() else project_path
        import datetime

        stamp = target.stat().st_mtime
        return datetime.datetime.fromtimestamp(stamp).strftime("%Y-%m-%d %H:%M:%S")
    except OSError:
        return ""


def _netlist_brief(payload: dict) -> dict[str, object]:
    """网表摘要：只留能对得上材料的三个数。

    材料快照里已经有完整连接关系，网表原文是引擎的原始输出。摘要够用来
    交叉核对「材料里的器件数/网络数与引擎说的一致吗」，原文则牵扯来源许可。
    """
    try:
        components = payload["value"]["netlist"]["jlcEda"]["components"]
    except (KeyError, TypeError):
        return {"source": "JLCEDA", "components": 0, "nets": 0}

    if not isinstance(components, dict):
        return {"source": "JLCEDA", "components": 0, "nets": 0}

    nets: set[str] = set()
    for component in components.values():
        if not isinstance(component, dict):
            continue
        pins = component.get("pinInfoMap")
        if not isinstance(pins, dict):
            continue
        for pin in pins.values():
            if isinstance(pin, dict) and pin.get("net"):
                nets.add(str(pin["net"]))

    return {"source": "JLCEDA", "components": len(components), "nets": len(nets)}


def _slim_netlist(payload: dict) -> dict:
    """网表瘦身：只留连接关系，砍掉器件属性。

    实测 295 器件板的网表 1464KB，其中每个器件的 `props`（3D 模型路径、
    供应商、封装名等）占 42%。这些是**器件库的元数据**，不是「这块板怎么连的」。

    题库要的是连接关系——位号、引脚、网络。3D 模型路径对诊断没有贡献，
    但它会让一块板的快照从几百 KB 涨到一兆多。三块板就 1.7MB，三十块要 17MB。

    保留 `pinInfoMap` 与 `altLibs`：前者是连接本体，后者是「这个位号来自哪个
    库器件」，出了问题时用来溯源。
    """
    try:
        components = payload["value"]["netlist"]["jlcEda"]["components"]
    except (KeyError, TypeError):
        return payload  # 结构认不出就原样存，不猜

    if not isinstance(components, dict):
        return payload

    slimmed: dict[str, dict] = {}
    for key, component in components.items():
        if not isinstance(component, dict):
            slimmed[key] = component
            continue
        slimmed[key] = {
            field_name: component[field_name]
            for field_name in ("pinInfoMap", "altLibs")
            if field_name in component
        }

    result = dict(payload)
    value = dict(result.get("value") or {})
    netlist = dict(value.get("netlist") or {})
    jlc = dict(netlist.get("jlcEda") or {})
    jlc["components"] = slimmed
    netlist["jlcEda"] = jlc
    value["netlist"] = netlist
    result["value"] = value
    return result


def _absorb_engine_files(
    board_dir: Path,
    *,
    drc_files: list[Path] | None,
    netlist_file: Path | None,
    stackup_file: Path | None,
    keep_raw: bool = False,
) -> dict[str, object]:
    """把引擎采到的 DRC / 网表 / 叠层搬进题库目录。

    三步：原样复制 → 回读确认里面真有数据 → 记摘要。
    **回读那一步不能省**：上一版手工存盘存进过空串，`bs drc` 把空串读成
    「未检查、零违规」——一个看起来完全正常的结论。写盘成功不等于数据对。

    `keep_raw=True` 才保存网表原文。默认只留摘要，见下面那段注释。
    """
    stats: dict[str, object] = {}

    if drc_files:
        saved: list[str] = []
        summaries: list[dict[str, object]] = []
        for index, source in enumerate(drc_files):
            source = Path(source)
            if not source.is_file():
                continue
            target = board_dir / f"drc-{index}.json"
            try:
                payload = read_json(source)
            except Exception:  # noqa: BLE001 - 读不了就不收，不猜
                continue
            if not isinstance(payload, dict) or not payload.get("ok"):
                continue

            # DRC 原文留着，与网表不同：
            # DRC 是**引擎对这块板出的判词**，不是用户的设计数据。它是材料里
            # L2 层那几十条判词的出处——删了就没人能核对「这些判词真是引擎说的吗」。
            # 而网表是完整引脚映射，属于设计数据，默认不搬（见下）。
            target.write_text(
                json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True),
                encoding="utf-8",
            )
            saved.append(target.name)
            summaries.append(_drc_brief(payload))
        if saved:
            stats["drc_files"] = saved
            stats["drc"] = summaries

    if netlist_file:
        source = Path(netlist_file)
        if source.is_file():
            try:
                payload = read_json(source)
            except Exception:  # noqa: BLE001
                payload = None
            if isinstance(payload, dict) and payload.get("ok"):
                # 🔴 默认不存网表原文，只存摘要。这是许可决策，不是体积优化。
                #
                # 网表是引擎的原始输出，含每个器件的完整引脚映射。它的来源
                # 仓库如果没有 LICENSE 声明，那就是**保留所有权利**——把原文
                # 搬进公开仓库属于再分发，不该默认做。
                #
                # 而诊断只从网表里取三个数（器件数、网络数、来源），材料快照
                # 里已经有完整的连接关系。所以原文对结论没有贡献，只在有人
                # 想复用原始数据时才有用。
                #
                # 想留原文就显式加 `keep_raw=True`，让这个决定有痕迹。
                stats["netlist"] = _netlist_brief(payload)
                if keep_raw:
                    (board_dir / "netlist.json").write_text(
                        json.dumps(
                            _slim_netlist(payload),
                            ensure_ascii=False,
                            indent=2,
                            sort_keys=True,
                        ),
                        encoding="utf-8",
                    )
                    stats["netlist_raw"] = "netlist.json"

    if stackup_file:
        source = Path(stackup_file)
        if source.is_file():
            try:
                payload = read_json(source)
            except Exception:  # noqa: BLE001
                payload = None
            if isinstance(payload, dict) and payload.get("ok"):
                (board_dir / "stackup.json").write_text(
                    json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True),
                    encoding="utf-8",
                )
                stats["stackup"] = "stackup.json"

    return stats


def _drc_brief(payload: dict) -> dict[str, object]:
    """一份 DRC 结果的摘要。认不出是哪一侧就照实说。"""
    value = payload.get("value")
    if not isinstance(value, dict):
        return {"side": "unknown"}

    # 原理图侧：有 sheets 列表
    sheets = value.get("sheets")
    if isinstance(sheets, list):
        # 🔴 `violations` 是**计数**不是列表。实测单页 `violations: 53`
        # （int），我早先当 list 取 len() 直接 TypeError。
        # 引擎有时给列表有时给计数，所以两种都认——不要假设。
        total = 0
        for sheet in sheets:
            if not isinstance(sheet, dict):
                continue
            for key in ("errors", "violations"):
                raw = sheet.get(key)
                if isinstance(raw, int):
                    total += raw
                    break
                if isinstance(raw, list):
                    total += len(raw)
                    break
        return {"side": "sch", "sheets": len(sheets), "violations": total}

    # PCB 侧：value 里再包一层 IPCB_DrcResult
    inner = value.get("value")
    if isinstance(inner, dict) and "state" in inner:
        return {
            "side": "pcb",
            "state": inner.get("state"),
            "violations": inner.get("totalCount", 0),
        }
    return {"side": "unknown"}


def collect_board(
    corpus: Corpus,
    entry: BoardEntry,
    out_root: Path | None = None,
    *,
    drc_files: list[Path] | None = None,
    netlist_file: Path | None = None,
    stackup_file: Path | None = None,
    keep_raw: bool = False,
) -> CollectedBoard:
    """把一块板的材料落到磁盘。

    材料始终采——它直读磁盘，不需要编辑器，可以批量、离线、可重复。

    DRC / 网表 / 叠层要开编辑器（另一条链路 `bs collect`），所以由调用方
    采好之后传进来。**不传就不采**，题库照样能用，只是少了 L2 与 L4 层。

    这个分工是有意的：材料是无条件的，引擎数据是可选的。
    没有引擎数据的板仍能跑诊断，只是读出来的东西少一路证据——
    这比「没装编辑器就一块板都采不了」健康得多。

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
        # 先解析引擎数据，好把判词并进材料 L2 层。
        #
        # 这一步做与不做，材料是两个东西：只有连接关系的材料，五个视角读不出
        # 冲突对（实测三块板全是零冲突）；带上判词之后才读得出
        # 「哪些项有的视角当前景、有的当背景」——那才是这个项目的主张。
        #
        # 🔴 调用方没给引擎数据时，**沿用题库里已有的那份**。
        #
        # 不这么做的话会静默丢数据：`.tmp/engine` 被清掉之后重采一次，没传
        # --engine-dir，材料就用空判词重建了，15 条判词悄悄变回 0，而材料与
        # meta 全都「看起来正常」。这类丢失最难发现——数字不会报警，只会变小。
        drc_files = list(drc_files or [])
        if not drc_files:
            existing = sorted(board_dir.glob("drc-*.json"))
            if existing:
                drc_files = existing

        findings: list = []
        designators: dict[str, str] = {}
        try:
            from .material import designator_map

            designators = designator_map(project)
        except Exception:  # noqa: BLE001 - 建不出位号表就退化为只用材料
            designators = {}

        for source in drc_files:
            try:
                from .drc import load_any_result

                report = load_any_result(source, designators)
                findings.extend(report.findings)
            except Exception:  # noqa: BLE001 - 一份判词读不了不毁整块板
                continue

        material = build_material(project, findings=findings)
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
        # 工程指纹：材料快照要能证明「我是从哪块板来的」。
        # 原始工程可以消失（临时目录会被清理、开源仓库会改），但快照必须
        # 自带凭据，否则事后没人能核对它是不是真的来自那块板。
        "project_sha256": _project_fingerprint(project_path),
        "project_mtime": _project_mtime(project_path),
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

    # 引擎数据：原样搬进题库，一个字段都不改。
    # 搬之前先回读校验，读不出来就不收——一个看起来正常的空文件比没有更糟。
    engine_stats = _absorb_engine_files(
        board_dir,
        drc_files=drc_files,
        netlist_file=netlist_file,
        stackup_file=stackup_file,
        keep_raw=keep_raw,
    )
    if engine_stats:
        meta["engine"] = engine_stats
        (board_dir / "meta.json").write_text(
            json.dumps(meta, ensure_ascii=False, indent=2, sort_keys=True),
            encoding="utf-8",
        )
    elif drc_files or netlist_file or stackup_file:
        # 传了引擎数据但一条都没收进来——这时材料里不会有判词，而题库目录里
        # **可能还留着上次的好数据**。不能就这么用空材料把好的覆盖掉。
        #
        # 实测踩过：`.tmp/engine` 被清掉之后重采一次，某块板的 15 条判词
        # 悄悄变回 0，而材料、meta 都「看起来正常」。这类静默丢失最难查。
        result.errors.append(
            "引擎数据一条都没收进来（文件读不了或结构不对），"
            "题库里原有的判词未更新"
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
    missing_source: list[str] = field(default_factory=list)
    """没记来源的板。来源是「这材料从哪来」的凭据，不是文件路径。

    旧版这里叫 `missing_project`，查的是原始工程路径在不在。那是错的：
    题库存的是材料快照，原始工程是来源证明，两者不是一回事。
    """
    not_collected: list[str] = field(default_factory=list)
    unlabeled: list[str] = field(default_factory=list)
    problems: list[str] = field(default_factory=list)
    raw_data: list[str] = field(default_factory=list)
    """还留着引擎原始数据的板。

    🔴 这不是体积问题，是**再分发问题**。

    网表原文含每个器件的完整引脚映射，是引擎的原始输出。来源仓库如果没写
    许可，那就是保留所有权利——把它搬进公开仓库属于再分发。

    实测踩过：最初三块板共 1.7MB 原始数据全被推到了 GitHub，其中两块来自
    没有 LICENSE 的官方样例仓库。发现后改成默认只存提炼产物，体积降到 150KB，
    诊断能力一点没少（材料快照里本来就有完整连接关系）。

    这条检查留着，防止以后又顺手把原文收回来。
    """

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
            and not self.missing_source
            and not self.unlabeled
            and not self.problems and not self.not_collected and not self.raw_data
        )

    def render(self) -> str:
        lines = [
            f"题库：{self.total} / {TARGET_SIZE} 块"
            + (f"（还差 {self.short_of_target} 块）" if self.short_of_target else "（已够数）")
        ]
        lines.append(f"采集可用：{self.usable} 块")
        if self.missing_license:
            lines.append(f"缺许可 {len(self.missing_license)} 块：{', '.join(self.missing_license[:5])}")
        if self.missing_source:
            lines.append(f"没记来源 {len(self.missing_source)} 块：{', '.join(self.missing_source[:5])}")
        if self.raw_data:
            lines.append(
                f"含原始引擎数据 {len(self.raw_data)} 块：{', '.join(self.raw_data[:5])}"
            )
            lines.append(
                "  网表原文属于引擎输出。来源仓库若无许可声明，再分发需谨慎——"
                "bs corpus collect 默认只存摘要，这几块是被 keep_raw 收进来的"
            )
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
    """体检。只看磁盘，不开编辑器。

    🔴 这里**不检查原始工程路径还在不在**，这是设计修正。

    旧版把「工程路径存在」当成必要条件，结果整个题库随着临时目录被清理而
    全面失效：3 块板全被标成「工程找不到」，而它们的 `material.md` 快照
    一直好好的躺在磁盘上。

    题库的用途是**拿着一批材料跑诊断**，材料快照才是本体。原始工程是来源证明，
    记在 `project` 与 `source` 里备查，但它是不是还在本机磁盘上，与题库
    能不能用无关——没人会指望一个开源样例永远躺在你的 `../.tmp/` 里。

    所以判据改成：**有没有材料快照**。有快照就能跑诊断，这就是可用。
    """
    check = CorpusCheck(total=corpus.size)

    seen: set[str] = set()
    for entry in corpus.entries:
        if entry.id in seen:
            check.problems.append(f"id 重复：{entry.id}")
        seen.add(entry.id)

        if not entry.license.strip():
            check.missing_license.append(entry.id)

        # 来源可以是仓库名、网址、或「自有工程」一句话。空的才叫没记来源
        if not (entry.source.strip() or entry.url.strip()):
            check.missing_source.append(entry.id)

        material = corpus.root / entry.id / "material.md"
        if material.is_file():
            check.usable += 1
        else:
            check.not_collected.append(entry.id)

        # 库里还躺着原始引擎数据？那是有再分发风险的东西
        board_dir = corpus.root / entry.id
        if (board_dir / "netlist.json").is_file():
            check.raw_data.append(entry.id)

        if not entry.labeled_by.strip():
            check.unlabeled.append(entry.id)

    return check

# ---- 题库级诊断 ----


@dataclass
class BoardReading:
    """一块板的诊断摘要。"""

    id: str
    ok: bool
    reads: int = 0
    rounds: int = 0
    closed_reason: str = ""
    contested: int = 0
    agreed: int = 0
    open_gaps: int = 0
    supported: int = 0
    findings: int = 0
    error: str = ""

    def as_dict(self) -> dict[str, object]:
        return {
            "id": self.id,
            "ok": self.ok,
            "reads": self.reads,
            "rounds": self.rounds,
            "closed_reason": self.closed_reason,
            "contested": self.contested,
            "agreed": self.agreed,
            "open_gaps": self.open_gaps,
            "supported": self.supported,
            "findings": self.findings,
            "error": self.error,
        }


@dataclass
class CorpusDiagnosis:
    """整批板的诊断汇总。

    这一层要回答的不是「某块板怎么样」，而是**这个工具在一批来源不同的板上
    表现如何**：多少块读出了冲突、多少块一块冲突都没有、有没有失败。

    单块板跑出漂亮结论可能只是巧合。批量跑才能看出「五视角合并」这种主张
    是否真的稳定。
    """

    boards: list[BoardReading] = field(default_factory=list)

    @property
    def total(self) -> int:
        return len(self.boards)

    @property
    def failed(self) -> list[BoardReading]:
        return [b for b in self.boards if not b.ok]

    @property
    def with_contested(self) -> list[BoardReading]:
        return [b for b in self.boards if b.ok and b.contested > 0]

    @property
    def without_contested(self) -> list[BoardReading]:
        return [b for b in self.boards if b.ok and b.contested == 0]

    @property
    def with_findings(self) -> list[BoardReading]:
        return [b for b in self.boards if b.ok and b.findings > 0]

    def render(self) -> str:
        lines = [f"题库诊断：{self.total} 块"]
        ok = [b for b in self.boards if b.ok]
        lines.append(f"  跑通 {len(ok)} 块，失败 {len(self.failed)} 块")
        lines.append(f"  读出冲突对 {len(self.with_contested)} 块")
        lines.append(f"  零冲突 {len(self.without_contested)} 块")
        lines.append(f"  带引擎判词 {len(self.with_findings)} 块")

        if self.without_contested:
            # 零冲突不等于工具坏——干净板子本来就该零冲突。
            # 但**一块板都没判词**时零冲突是必然的：没有 L2 层，
            # 视角读不出「谁在拖后腿」。这两种零要分开说。
            silent = [b for b in self.without_contested if b.findings == 0]
            if silent:
                lines.append(
                    f"  其中 {len(silent)} 块没有判词：仅可依据结构检查，仍需复核"
                )

        if self.failed:
            lines.append("")
            lines.append("失败的板：")
            for board in self.failed:
                lines.append(f"  · {board.id}：{board.error}")

        return "\n".join(lines)


def diagnose_corpus(corpus: Corpus, *, max_rounds: int = 3) -> CorpusDiagnosis:
    """对着题库里的材料快照逐块跑五视角。

    **不需要工程**：`run_hive_chain` 只吃材料文本，而材料已经在
    `corpus/<id>/material.md` 里。这就是题库保存全文快照的价值——
    原始工程消失了也照样能跑。

    一块板失败不影响其它块。批量跑最怕「第 3 块崩了，剩下 27 块全没跑」。
    """
    from agh.hive import HiveConfig, run_hive_chain

    from .frames import BOARD_FRAMES
    from .workers import BoardRuleWorker

    result = CorpusDiagnosis()

    for entry in corpus.entries:
        material_path = corpus.root / entry.id / "material.md"
        if not material_path.is_file():
            result.boards.append(
                BoardReading(id=entry.id, ok=False, error="没有材料快照")
            )
            continue

        try:
            text = material_path.read_text(encoding="utf-8")
        except OSError as exc:
            result.boards.append(
                BoardReading(id=entry.id, ok=False, error=f"材料读不了：{exc}")
            )
            continue

        try:
            report = run_hive_chain(
                text,
                [BoardRuleWorker()],
                frames=BOARD_FRAMES,
                cfg=HiveConfig(max_rounds=max_rounds),
            )
        except Exception as exc:  # noqa: BLE001 - 一块板崩了不该带走整批
            result.boards.append(
                BoardReading(id=entry.id, ok=False, error=f"诊断失败：{exc}")
            )
            continue

        final = report.rounds[-1].merge if report.rounds else None
        result.boards.append(
            BoardReading(
                id=entry.id,
                ok=True,
                reads=report.reads,
                rounds=len(report.rounds),
                closed_reason=report.closed_reason,
                contested=len(final.contested) if final else 0,
                agreed=len(final.agreed_figure) if final else 0,
                open_gaps=len(final.open_gaps) if final else 0,
                supported=len(final.supported) if final else 0,
                findings=_count_findings(text),
            )
        )

    return result


def _count_findings(material_text: str) -> int:
    """材料里有几条引擎判词。

    直接数 `- [severity]` 开头的行，不用解析整个材料——这里只要数量。
    """
    count = 0
    for line in material_text.splitlines():
        if line.startswith("- [") and "] " in line:
            count += 1
    return count
