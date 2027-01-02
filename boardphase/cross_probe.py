"""Read-only native issue localization; exact UUIDs, no text/nearest-point joins."""
from __future__ import annotations

import math
import re
from pathlib import Path

from .repair import Atom,_atoms,_kind

UUID=re.compile(r"^[0-9A-Fa-f]{8}(?:-[0-9A-Fa-f]{4}){3}-[0-9A-Fa-f]{12}$")


def _rows(node,kind):
    return [row for row in node[1:] if isinstance(row,list) and _kind(row)==kind]


def _scalar(node,kind):
    rows=_rows(node,kind)
    return rows[0][1].value if len(rows)==1 and len(rows[0])>1 and isinstance(rows[0][1],Atom) else None


def _reference_property(node):
    rows=[p for p in _rows(node,"property") if len(p)>2 and isinstance(p[1],Atom)
          and p[1].value=="Reference" and isinstance(p[2],Atom)]
    return rows[0] if len(rows)==1 else None


def _reference(node):
    prop=_reference_property(node)
    return prop[2].value if prop else None


def _reference_position(node):
    prop=_reference_property(node)
    rows=_rows(prop,"at") if prop else []
    if len(rows)!=1 or len(rows[0])!=4 or not all(isinstance(x,Atom) for x in rows[0][1:]):
        return None
    try:
        x,y,angle=map(lambda a:float(a.value),rows[0][1:])
    except ValueError:
        return None
    if angle!=0 or not all(math.isfinite(v) and abs(v)<10000 for v in (x,y)):
        return None
    return [x,y]


def _properties(node,kind):
    return [p[2].value for p in _rows(node,"property") if len(p)>2
            and isinstance(p[1],Atom) and isinstance(p[2],Atom)
            and p[1].value.replace(" ","").lower()==kind]


def _instances(node,project,path):
    return [p for i in _rows(node,"instances") for pr in _rows(i,"project")
            if len(pr)>1 and isinstance(pr[1],Atom) and pr[1].value==project
            for p in _rows(pr,"path") if len(p)>1 and isinstance(p[1],Atom) and p[1].value==path]


def sheet_inventory(project_dir,root_name,manifest):
    """Bounded, project-local instance graph; identity is the full UUID path."""
    from .schematic_preview import _checked_rel, MAX_FILE, MAX_PROJECT
    from hashlib import sha256
    from .preview3d import _valid_file
    project_dir=Path(project_dir).resolve()
    project=Path(root_name).stem
    cache={}
    total=0

    def read(name):
        nonlocal total
        if name in cache:
            return cache[name]
        rel=_checked_rel(name)
        src=project_dir/rel
        if (name not in manifest or src.suffix!=".kicad_sch"
                or not src.resolve().is_relative_to(project_dir)
                or any((project_dir/Path(*rel.parts[:i])).is_symlink() for i in range(1,len(rel.parts)+1))):
            raise ValueError("无法核对层次原理图源文件")
        _valid_file(src,MAX_FILE)
        with src.open("rb") as stream:
            data=stream.read(MAX_FILE+1)
        total+=len(data)
        if len(data)>MAX_FILE or total>MAX_PROJECT or sha256(data).hexdigest()!=manifest[name]:
            raise ValueError("层次原理图过大或已变化")
        tree=_atoms(data.decode("utf-8"),root_kind="kicad_sch")
        uuid=_scalar(tree,"uuid")
        if not uuid or not UUID.fullmatch(uuid):
            raise ValueError("无法核对原理图身份")
        cache[name]=tree
        return tree

    root_tree=read(root_name)
    root_id=_scalar(root_tree,"uuid")
    root_pages=[_scalar(p,"page") for i in _rows(root_tree,"sheet_instances") for p in _rows(i,"path")
                if len(p)>1 and isinstance(p[1],Atom) and p[1].value=="/"]
    root_page=root_pages[0] if len(root_pages)==1 else None
    if _rows(root_tree,"sheet") and (not root_page or not re.fullmatch(r"[1-9][0-9]{0,5}",root_page)):
        raise ValueError("无法核对根原理图页编号")
    records={}
    todo=[("/"+root_id,root_name,(),(),root_page)]
    while todo:
        path,name,names,ancestors,page=todo.pop()
        if path in records or name in ancestors or len(ancestors)>32 or len(records)>=128:
            raise ValueError("层次原理图循环、路径冲突或超限")
        tree=read(name)
        records[path]={"source":name,"names":names,"tree":tree,"page":page}
        for sheet in _rows(tree,"sheet"):
            sheet_id=_scalar(sheet,"uuid")
            files=_properties(sheet,"sheetfile")
            titles=_properties(sheet,"sheetname")
            if not sheet_id or not UUID.fullmatch(sheet_id) or len(files)!=1 or len(titles)!=1:
                raise ValueError("无法核对子页身份")
            instances=_instances(sheet,project,path)
            if len(instances)!=1:
                raise ValueError("无法核对子页实例")
            child_page=_scalar(instances[0],"page")
            if not child_page or not re.fullmatch(r"[1-9][0-9]{0,5}",child_page):
                raise ValueError("不支持的原理图页编号")
            child=(_checked_rel(name).parent/_checked_rel(files[0])).as_posix()
            todo.append((path+"/"+sheet_id,child,(*names,titles[0]),(*ancestors,name),child_page))
        if len(todo)+len(records)>128:
            raise ValueError("原理图页数超限")
    return records


def _root_symbols(snapshot,pcb,footprint_ids):
    """Exact root or nested instance paths; unsupported identities remain PCB-only."""
    name=snapshot.source.with_suffix(".kicad_sch").name
    if name not in snapshot.manifest:
        return [],None
    records=sheet_inventory(snapshot.source.parent,name,snapshot.manifest)
    project=Path(name).stem
    result=[]
    footprints=_rows(pcb,"footprint")
    for fp_id in footprint_ids:
        matches=[fp for fp in footprints if _scalar(fp,"uuid")==fp_id]
        if len(matches)!=1:
            continue
        fp=matches[0]
        path=_scalar(fp,"path")
        ref=_reference(fp)
        if not path or not ref or sum(_reference(f)==ref for f in footprints)!=1:
            continue
        sheet_path,_,symbol_id=path.rpartition("/")
        record=records.get(sheet_path)
        if not record or not UUID.fullmatch(symbol_id):
            continue
        symbols=[s for s in _rows(record["tree"],"symbol") if _scalar(s,"uuid")==symbol_id]
        if len(symbols)!=1 or _reference(symbols[0])!=ref:
            continue
        sym=symbols[0]
        instances=_instances(sym,project,sheet_path)
        if (len(instances)!=1 or _scalar(instances[0],"reference")!=ref
                or not _scalar(sym,"unit") or _scalar(instances[0],"unit")!=_scalar(sym,"unit")):
            continue
        result.append({"footprint_uuid":fp_id,"symbol_uuid":symbol_id,"instance_path":path,"reference":ref,
                       "sheet_instance":sheet_path,"source_schematic":record["source"],
                       "reference_at_mm":_reference_position(sym)})
    return result,name if result else None


def resolve_native_issue(snapshot,finding_id):
    """Resolve each native DRC endpoint via the verified current snapshot."""
    if snapshot.candidate or snapshot.board.engine!="kicad":
        raise ValueError("请选择已读取或复检的 KiCad 原板或手动副本")
    snapshot.check()
    board=snapshot.board
    if board.finding_scope!="native_evidence_matches_current_project_files":
        raise ValueError("当前没有匹配工程的原生检查证据")
    hits=[f for f in board.findings if f["id"]==finding_id and not f.get("excluded")]
    if len(hits)!=1:
        raise ValueError("当前版本没有该检查项")
    finding=hits[0]
    index=int(finding_id.split(":")[1])-1
    raw=board.raw_issues[index]
    if raw["side"]!="drc" or not raw.get("identity"):
        raise ValueError("当前检查项缺少可核对的 PCB 原生对象身份")
    endpoints=[]
    fp_ids=[]
    for obj in raw["objects"]:
        ident=obj["uuid"]
        rows=board.by_id.get(ident,[])
        pos=obj["position"]
        if len(rows)!=1 or pos.get("unit")!="mm" or any(not math.isfinite(pos[k]) or abs(pos[k])>1e7 for k in ("x","y")):
            continue
        record=rows[0]
        fp_id=(record.get("footprint_id") if record["kind"]=="pad" else
               record["id"] if record["kind"]=="component" else None)
        if fp_id and fp_id not in fp_ids:
            fp_ids.append(fp_id)
        endpoints.append({"uuid":ident,"x":pos["x"],"y":pos["y"],"reference":record.get("component_ref"),
                          "pin":record.get("pin"),"kind":record["kind"],"footprint_uuid":fp_id})
    if not endpoints:
        raise ValueError("当前检查项没有可唯一定位的源对象")
    pcb=_atoms(snapshot.source.read_text(encoding="utf-8"))
    try:
        symbols,sheet=_root_symbols(snapshot,pcb,fp_ids)
    except (OSError,ValueError,TypeError,KeyError):
        # PCB identity remains valid even when the optional schematic cannot be joined.
        symbols,sheet=[],None
    snapshot.check()
    return {"finding_id":finding_id,"identity":raw["identity"],"rule":finding["rule"],
            "pcb_sha256":snapshot.manifest[snapshot.source.name],"source_manifest":snapshot.manifest,
            "endpoints":endpoints,
            "unresolved_count":len(raw["objects"])-len(endpoints),"symbols":symbols,"root_schematic":sheet,
            "schematic_unmapped_count":len(fp_ids)-len(symbols)+sum(not e["footprint_uuid"] for e in endpoints)}
