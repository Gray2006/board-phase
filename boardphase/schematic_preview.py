"""Read-only native schematic previews for the selected, verified KiCad snapshot."""
from __future__ import annotations

import json
from hashlib import sha256
import math
from pathlib import Path, PurePosixPath
import re
import shutil
import tempfile
import xml.etree.ElementTree as ET

from . import kicad
from .preview3d import _digest, _run, _valid_file
from .repair import Atom, _atoms, _kind

MAX_FILE = 32 * 1024 * 1024
MAX_PROJECT = 128 * 1024 * 1024
SVG_NS = "{http://www.w3.org/2000/svg}"
# KiCad emits this exact external declaration even for purely local vector plots.
# Remove it before parsing/preview; reject any other DTD or entity declarations.
KICAD_DTD = re.compile(rb'<!DOCTYPE svg PUBLIC "-//W3C//DTD SVG 1\.1//EN"\s+"http://www\.w3\.org/Graphics/SVG/1\.1/DTD/svg11\.dtd">')
SAFE_TAGS = {"svg", "g", "path", "rect", "circle", "ellipse", "line", "polyline",
             "polygon", "text", "tspan", "title", "desc"}


def sanitize_svg(data: bytes) -> bytes:
    if not 0 < len(data) <= MAX_FILE:
        raise ValueError("原理图 SVG 太大或为空")
    try:
        data.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise ValueError("仅支持 UTF-8 原理图 SVG") from exc
    if b"\x00" in data:
        raise ValueError("原理图 SVG 包含非法字符")
    data = KICAD_DTD.sub(b"", data, count=1)
    if re.search(rb'<!DOCTYPE|<!ENTITY|<\?', data.replace(b'<?xml version="1.0" standalone="no"?>', b''), re.I):
        raise ValueError("原理图 SVG 包含不支持的声明")
    # Allow only native local geometry/text, not active content or external resources.
    try:
        root = ET.fromstring(data)
        box = [float(v) for v in root.attrib["viewBox"].split()]
    except (ET.ParseError, ValueError, KeyError) as exc:
        raise ValueError("原理图 SVG 格式无效") from exc
    if (root.tag != SVG_NS+"svg" or len(box)!=4 or not all(map(math.isfinite,box)) or
            not 0 < box[2] <= 10000 or not 0 < box[3] <= 10000):
        raise ValueError("原理图 SVG 视窗无效")
    allowed={SVG_NS+t for t in SAFE_TAGS}
    for i, node in enumerate(root.iter()):
        if i > 500_000 or node.tag not in allowed:
            raise ValueError("原理图 SVG 包含不支持的内容")
        for key,value in node.attrib.items():
            key=key.rsplit("}",1)[-1].lower()
            if key.startswith("on") or key in {"href","src"} or re.search(r"url\s*\(|@import|javascript:",value,re.I):
                raise ValueError("原理图 SVG 包含外部或活动内容")
    return data


def _checked_rel(name: str) -> PurePosixPath:
    rel=PurePosixPath(name)
    if (not rel.parts or rel.is_absolute() or ".." in rel.parts or
            "\\" in name or ":" in name or "$" in name):
        raise ValueError("原理图含外部或不安全的工程路径")
    return rel


def _check_sheets(project: Path, names: set[str], root_name: str) -> None:
    """Reject hierarchy links outside the frozen project; don't guess missing sheets."""
    todo=[(root_name,())]
    seen=set()
    while todo:
        name,ancestors=todo.pop()
        if name in ancestors or len(ancestors)>64:
            raise ValueError("层次原理图存在循环或嵌套过深")
        if name in seen:
            continue
        seen.add(name)
        tree=_atoms((project/name).read_text(encoding="utf-8"),root_kind="kicad_sch")
        if _kind(tree)!="kicad_sch":
            raise ValueError("原理图文件格式无效")
        for row in tree[1:]:
            if not isinstance(row,list) or _kind(row)!="sheet":
                continue
            props=[p[2].value for p in row[1:] if isinstance(p,list) and _kind(p)=="property"
                   and len(p)>2 and isinstance(p[1],Atom) and isinstance(p[2],Atom)
                   and p[1].value.replace(" ","").lower()=="sheetfile"]
            if len(props)!=1:
                raise ValueError("无法确认层次原理图文件")
            child=(_checked_rel(name).parent/_checked_rel(props[0])).as_posix()
            if child not in names:
                raise ValueError("层次原理图缺失或不在工程快照内")
            todo.append((child,(*ancestors,name)))


def export_schematic(snapshot, out: Path, engine: str = "kicad-cli") -> dict:
    """Use the same snapshot as the PCB report, never draw an inferred schematic."""
    if snapshot.candidate or snapshot.board.engine!="kicad":
        raise ValueError("请选择已读取或复检的 KiCad 工程，而非自动候选比较页")
    snapshot.check()
    board=snapshot.source
    root_name=board.with_suffix(".kicad_sch").name
    if root_name not in snapshot.manifest:
        raise ValueError("当前工程没有同名原理图；不会用 PCB 推测替代")
    out=Path(out).resolve()
    if out.is_relative_to(board.parent) or out.exists():
        raise ValueError("输出须为工程目录以外的新目录")
    with tempfile.TemporaryDirectory(prefix="boardphase-schematic-") as tmp:
        scratch=Path(tmp)
        project=scratch/"project"
        project.mkdir()
        total=0
        for name, expected in snapshot.manifest.items():
            rel=_checked_rel(name)
            source=board.parent/rel
            if (not source.resolve().is_relative_to(board.parent) or
                    any((board.parent/Path(*rel.parts[:i])).is_symlink() for i in range(1,len(rel.parts)+1))):
                raise ValueError("拒绝原理图工程符号链接")
            _valid_file(source,MAX_FILE)
            total+=source.stat().st_size
            if total>MAX_PROJECT:
                raise ValueError("原理图工程快照过大")
            target=project/rel
            target.parent.mkdir(parents=True,exist_ok=True)
            shutil.copyfile(source,target)
            if _digest(target)!=expected:
                raise ValueError("复制时工程已变化，请重新导入")
        _check_sheets(project,set(snapshot.manifest),root_name)
        version=_run(engine,["version"],scratch).stdout.strip()
        if not version.startswith("10."):
            raise ValueError("原生原理图预览需要 KiCad 10")
        plots=scratch/"plots"
        plots.mkdir()
        _run(engine,["sch","export","svg","--exclude-drawing-sheet","--output",str(plots),
                     str(project/root_name)],scratch)
        sheets=sorted(plots.glob("*.svg"))
        if not 0<len(sheets)<=128:
            raise ValueError("原理图未导出或页数超限")
        # Optional cross-probe for hierarchies: native netlist must independently
        # confirm the source instance graph and complete, unambiguous plot names.
        bindings={}
        identity_digest=None
        if len(sheets)>1:
            try:
                from .cross_probe import sheet_inventory
                from .schematic_identity import page_bindings
                inventory=sheet_inventory(project,root_name,snapshot.manifest)
                netlist=scratch/"native-sheet-identities.xml"
                _run(engine,["sch","export","netlist","--format","kicadxml",
                             "--output",str(netlist),str(project/root_name)],scratch)
                _valid_file(netlist,MAX_FILE)
                data=netlist.read_bytes()
                bindings=page_bindings(data,inventory,root_name,{s.name for s in sheets})
                identity_digest=sha256(data).hexdigest()
            except (OSError,ValueError,TypeError,KeyError,ET.ParseError):
                bindings={}
        # Source and copy are both frozen; no results if input changed.
        snapshot.check()
        if kicad._manifest(project/board.name)!=snapshot.manifest:
            raise ValueError("原生导出期间工程快照变化")
        contents=[]
        size=0
        if bindings:
            sheets.sort(key=lambda sheet:int(bindings[sheet.name]["page_number"]))
        for sheet in sheets:
            _valid_file(sheet,MAX_FILE)
            size+=sheet.stat().st_size
            if size>MAX_PROJECT:
                raise ValueError("原理图输出总量超限")
            contents.append((sheet.name,sanitize_svg(sheet.read_bytes())))
        out.mkdir(parents=True,exist_ok=False)
        outputs=[]
        for name,data in contents:
            target=out/name
            target.write_bytes(data)
            outputs.append({"name":name,"sha256":_digest(target),"bytes":len(data),**bindings.get(name,{})})
        result={"schema":"boardphase.native-schematic/1","status":"native_schematic_exported",
                "engine_version":version,"root_schematic":root_name,
                "pcb_sha256":snapshot.manifest[board.name],"source_manifest":snapshot.manifest,
                "pages":outputs,"hierarchical_page_identity":bool(bindings),
                "native_identity_sha256":identity_digest,
                "electrical_check":"not_performed_by_preview"}
        (out/"schematic.json").write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding="utf-8")
        return result
