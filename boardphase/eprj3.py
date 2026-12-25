""".eprj3 工程读取：把磁盘上的工程变成可诊断的材料。

工程布局（依据官方 example 与 easyeda-eprj3-format 仓库）
------------------------------------------------------
`.eprj3` **不是一个目录，而是一个 JSON 文件**，与它同名的目录平级存在：

    myproject/
      myproject.eprj3          ← 工程清单（JSON）
      sch/Schematic1/P1.esch2  ← 原理图页，一行一条记录
      pcb/PCB1.epcb2           ← PCB，一行一条记录
      panel/Panel1.epan2

清单里 `profile.schematics` / `profile.pcbs` / `profile.sheets` 给出文档 uuid 与
所在子目录的对应关系；文档文件本身用 uuid 或标题命名，两种都见过，所以按「目录下
所有同后缀文件」收，再从记录里读 docType 判别，比按名字猜稳。

记录格式
--------
每行两个 JSON 对象，`||` 分隔，行尾 `|`：

    {"type":"PAD_NET","ticket":1129,"id":"[...]"}||{"padNet":"VCC",...}|

外层的 `type` / `ticket` / `id` 属于最终一致性框架；**文档头行例外**，
`{"type":"DOCHEAD"}` 只有 type，uuid 与 docType 都在载荷里。

为什么直读磁盘而不走编辑器
--------------------------
诊断结果要能被别人离线复核。材料若来自编辑器内存态，复核者就得装同版本编辑器、
打开同一工程、指望内存态一致——那不叫复核。所以这里只读磁盘，不连编辑器。
编辑器只用来取 DRC 判词（那是引擎自己的结论，我们复现不了，也不该复现）。
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path

MANIFEST_SUFFIX = ".eprj3"

# 文档后缀 → 域。epan2 是拼板，诊断用不到，但读进来无害。
DOC_SUFFIXES = {
    ".esch2": "schematic",
    ".epcb2": "pcb",
    ".epan2": "panel",
}

_ELEMENT_SEP = "||"


class ProjectError(RuntimeError):
    """工程读不了。带路径与原因，调用方据此给 BAD_PROJECT。"""


@dataclass(frozen=True)
class Record:
    """一条图元记录。外壳与载荷分开存，因为诊断只用载荷。"""

    elem_type: str
    elem_id: str
    payload: dict[str, object]
    line_no: int
    deleted: bool = False
    """删除标记记录：载荷是空字符串（盘上写作 `|||`）。

    官方格式里删除是把内层数据置空、记录本身**保留在日志中**。所以读工程必须按
    type+id 做一次「后写覆盖」，否则会把已删图元当成存在，材料立刻失真。
    """

    def get(self, key: str, default: object = "") -> object:
        return self.payload.get(key, default)


@dataclass
class Document:
    """工程里的一个文档。"""

    path: Path
    kind: str
    doc_type: str = ""
    """载荷里的 docType；判别这份文件到底是原理图、PCB 还是符号库。"""
    records: list[Record] = field(default_factory=list)
    bad_lines: int = 0
    """外壳或载荷解析失败的行数。真实工程里夹带坏行是常见的，不因此整份作废。"""

    @property
    def name(self) -> str:
        return self.path.name

    @property
    def stem(self) -> str:
        return self.path.stem

    def by_type(self, elem_type: str) -> list[Record]:
        return [r for r in self.records if r.elem_type == elem_type]

    def count(self, elem_type: str) -> int:
        return sum(1 for r in self.records if r.elem_type == elem_type)

    def live(self) -> list[Record]:
        """按最终一致性折叠：同 type+id 取最后写入的一条；若那条是删除标记则该图元不存在。

        用行号代替 ticket：同一文档内 ticket 与行号都单调递增，两者等价，
        而行号不必改 Record 结构就能拿到。
        """
        best: dict[tuple[str, str], Record] = {}
        for rec in self.records:
            if rec.elem_type == "DOCHEAD":
                continue
            key = (rec.elem_type, rec.elem_id)
            current = best.get(key)
            if current is None or rec.line_no >= current.line_no:
                best[key] = rec
        return [r for r in best.values() if not r.deleted]

    def as_dict(self) -> dict[str, object]:
        return {
            "file": self.name,
            "kind": self.kind,
            "docType": self.doc_type,
            "records": len(self.records),
            "live": len(self.live()),
            "bad_lines": self.bad_lines,
        }


@dataclass
class Project:
    """一个已读取的工程。字段全部来自磁盘，不含推测。"""

    root: Path
    manifest: dict[str, object] = field(default_factory=dict)
    documents: list[Document] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    @property
    def name(self) -> str:
        raw = self.manifest.get("name")
        if isinstance(raw, str) and raw:
            return raw
        return self.root.name

    @property
    def schematics(self) -> list[Document]:
        return [d for d in self.documents if d.kind == "schematic"]

    @property
    def pcbs(self) -> list[Document]:
        return [d for d in self.documents if d.kind == "pcb"]

    def as_dict(self) -> dict[str, object]:
        return {
            "root": str(self.root),
            "name": self.name,
            "manifest": {
                "schematics": len(self.schematics),
                "pcbs": len(self.pcbs),
                "documents": len(self.documents),
            },
            "documents": [d.as_dict() for d in self.documents],
            "warnings": list(self.warnings),
        }


def _find_manifest(directory: Path) -> Path | None:
    """在一个目录里找工程清单。

    清单是 `<name>.eprj3` 文件。目录本身也可能就叫 xxx.eprj3（导出时常见），
    所以两种布局都认。
    """
    if directory.is_file() and directory.suffix.lower() == MANIFEST_SUFFIX:
        return directory

    candidates = sorted(
        p for p in directory.glob(f"*{MANIFEST_SUFFIX}") if p.is_file()
    )
    if len(candidates) == 1:
        return candidates[0]
    if len(candidates) > 1:
        names = "、".join(p.name for p in candidates)
        raise ProjectError(f"目录下有多个工程清单，请指定其一：{names}")
    return None


def open_project(path: str | Path) -> Project:
    """读一个 .eprj3 工程。

    三种入口都接受：
    - 直接给 `<name>.eprj3` 清单文件
    - 给工程目录（内含 `<name>.eprj3`）
    - 给一个父目录，里面只有一个工程目录
    """
    target = Path(path).expanduser().resolve()

    if not target.exists():
        raise ProjectError(f"路径不存在：{target}")

    if target.is_file():
        if target.suffix.lower() != MANIFEST_SUFFIX:
            raise ProjectError(f"不是 .eprj3 清单文件：{target}")
        manifest_path = target
        root = target.parent
    else:
        manifest_path = _find_manifest(target)
        if manifest_path is not None:
            root = target
        else:
            subdirs = [p for p in sorted(target.iterdir()) if p.is_dir()]
            found: list[Path] = []
            for sub in subdirs:
                candidate = _find_manifest(sub)
                if candidate is not None:
                    found.append(candidate)
            if len(found) == 1:
                manifest_path = found[0]
                root = manifest_path.parent
            elif len(found) > 1:
                names = "、".join(p.parent.name for p in found)
                raise ProjectError(f"目录下有多个工程，请指定其一：{names}")
            else:
                raise ProjectError(
                    f"不是 .eprj3 工程（没找到 *{MANIFEST_SUFFIX} 清单）：{target}"
                )

    try:
        # 用 utf-8-sig：Windows 上的编辑器会往 UTF-8 文件头写 BOM，json.loads
        # 遇到 BOM 直接抛错，用户会以为是工程坏了，其实只是编码标记。
        manifest = json.loads(
            manifest_path.read_text(encoding="utf-8-sig", errors="replace")
        )
    except json.JSONDecodeError as exc:
        raise ProjectError(f"工程清单不是合法 JSON：{exc}") from exc
    if not isinstance(manifest, dict):
        raise ProjectError("工程清单顶层不是对象")

    project = Project(root=root, manifest=manifest)

    for child in sorted(root.rglob("*")):
        if not child.is_file():
            continue
        kind = DOC_SUFFIXES.get(child.suffix.lower())
        if kind is None:
            continue
        try:
            text = child.read_text(encoding="utf-8", errors="replace")
        except OSError as exc:
            project.warnings.append(f"{child.name} 读取失败：{exc}")
            continue
        project.documents.append(parse_document(text, path=child, kind=kind))

    if not project.documents:
        project.warnings.append("工程里没有可识别的文档（.esch2 / .epcb2）")

    return project


def parse_document(text: str, *, path: Path, kind: str) -> Document:
    """把一个文档的全文解析成记录列表。"""
    doc = Document(path=path, kind=kind)
    seen_head = False

    for line_no, raw in enumerate(text.splitlines(), start=1):
        line = raw.strip()
        if not line:
            continue

        # 删除标记在盘上写作 `...}|||`：外壳 + 分隔符 `||` + 空载荷 + 终结符 `|`。
        # 必须在剥终结符之前认出来，否则会被当成「载荷是 `|`」的坏行。
        deleted = False
        if line.endswith(_ELEMENT_SEP + "|"):
            line = line[: -len(_ELEMENT_SEP + "|")]
            deleted = True
        elif line.endswith("|"):
            line = line[:-1]
        if not line:
            continue

        if _ELEMENT_SEP in line:
            head, _, body = line.partition(_ELEMENT_SEP)
        else:
            head, body = line, ""

        try:
            shell = json.loads(head)
        except json.JSONDecodeError:
            doc.bad_lines += 1
            continue
        if not isinstance(shell, dict):
            doc.bad_lines += 1
            continue

        elem_type = str(shell.get("type", ""))

        payload: dict[str, object] = {}
        if deleted:
            pass
        elif body:
            try:
                parsed = json.loads(body)
            except json.JSONDecodeError:
                doc.bad_lines += 1
                continue
            if isinstance(parsed, dict):
                payload = parsed
            else:
                doc.bad_lines += 1
                continue

        if elem_type == "DOCHEAD":
            seen_head = True
            doc_type = payload.get("docType")
            if isinstance(doc_type, str) and doc_type:
                doc.doc_type = doc_type
                # 文档头声明的 docType 比后缀更权威：官方 example 里 pcb/*.epcb2
                # 开头的 DOCHEAD 就写着 SYMBOL，那是库文档。
                if doc_type in ("PCB", "FOOTPRINT"):
                    doc.kind = "pcb"
                elif doc_type in ("SCH_PAGE", "SYMBOL", "SIMULATION", "SCH"):
                    doc.kind = "schematic"
                elif doc_type == "PANEL":
                    doc.kind = "panel"

        doc.records.append(
            Record(
                elem_type=elem_type,
                elem_id=_id_to_str(shell.get("id")),
                payload=payload,
                line_no=line_no,
                deleted=deleted,
            )
        )

    if not seen_head:
        doc.bad_lines += 0  # 文档头缺失不是坏行，交给调用方看 doc_type 是否为空
    return doc


def _id_to_str(value: object) -> str:
    """图元 id 有多种形态：随机 hex、固定单例名、键式数组串、复合拼接。

    键式 id 在盘上是落成字符串的 JSON 数组，如 `'["PAD_NET","af90...","2","e15"]'`。
    这里还原成 `PAD_NET:af90...:2:e15`，便于在材料里当项名引用，也便于人看。
    """
    if value is None:
        return ""
    if isinstance(value, str):
        stripped = value.strip()
        if stripped.startswith("[") and stripped.endswith("]"):
            try:
                decoded = json.loads(stripped)
            except json.JSONDecodeError:
                return stripped
            if isinstance(decoded, list):
                return ":".join(str(x) for x in decoded)
        return stripped
    if isinstance(value, list):
        return ":".join(str(x) for x in value)
    return str(value)


_SAFE_NAME = re.compile(r"[^0-9A-Za-z_\-\.#\$]")


def safe_item_name(raw: str) -> str:
    """把任意名字折成可跨视角合并的项名。

    材料里的项名会被五个视角各自引用，然后按字符串相等判断「是不是同一项」。
    所以规范化必须在读到材料之前做一次、只做一次，五格看到的是同一份写法。
    """
    name = (raw or "").strip()
    if not name:
        return ""
    return _SAFE_NAME.sub("_", name)
