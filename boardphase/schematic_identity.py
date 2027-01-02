"""Optional native hierarchy page bindings; failure leaves normal SVG viewing intact."""
from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from pathlib import Path

from .cross_probe import UUID
from .schematic_preview import MAX_FILE


def page_bindings(data: bytes, inventory: dict, root_name: str, plot_names: set[str]) -> dict:
    """Join verified source UUID paths with native netlist sheets and plots.

    Only unambiguous plot naming is accepted. This deliberately does not infer
    mappings from a component label, page order, or the CLI --pages option.
    """
    if not 0<len(data)<=MAX_FILE or b"\x00" in data or re.search(rb"<!DOCTYPE|<!ENTITY",data,re.I):
        raise ValueError("原生页身份 XML 不安全")
    root=ET.fromstring(data)
    if root.tag!="export":
        raise ValueError("原生页身份 XML 无效")
    rows=root.findall("./design/sheet")
    if len(rows)!=len(inventory) or not 1<len(rows)<=128:
        raise ValueError("原生页数与源实例不一致")
    root_stem=Path(root_name).stem
    if not re.fullmatch(r"[\w ]{1,128}",root_stem):
        raise ValueError("不支持的原理图输出命名")
    expected={}
    used_pages=set()
    for path,entry in inventory.items():
        names=entry["names"]
        if any(not re.fullmatch(r"[\w ]{1,64}",name) for name in names):
            raise ValueError("不支持的层次页命名")
        stamps="/"+"/".join(path.split("/")[2:])+("/" if names else "")
        display="/"+"/".join(names)+("/" if names else "")
        hits=[s for s in rows if s.get("tstamps")==stamps]
        if (len(hits)!=1 or hits[0].get("name")!=display
                or hits[0].get("number")!=entry["page"]
                or hits[0].findtext("./title_block/source")!=entry["source"]):
            raise ValueError("原生页身份与源实例不一致")
        plotting=root_stem+("-"+"-".join(names) if names else "")+".svg"
        key=plotting.casefold()
        if key in expected or entry["page"] in used_pages:
            raise ValueError("原理图页名或编号冲突")
        used_pages.add(entry["page"])
        expected[key]={"name":plotting,"sheet_instance":path,"source_schematic":entry["source"],
                       "page_number":entry["page"],"native_sheet_name":display,"native_symbols":[]}
    if {v["name"] for v in expected.values()}!=plot_names:
        raise ValueError("原生 SVG 名单与页实例不匹配")
    pages={v["sheet_instance"]:v for v in expected.values()}
    root_path=next(path for path in inventory if path.count("/")==1)
    seen_refs=set()
    duplicated=set()
    for comp in root.findall("./components/comp"):
        ref=comp.get("ref")
        if not ref:
            continue
        if ref in seen_refs:
            duplicated.add(ref)
        seen_refs.add(ref)
        sheet=comp.find("sheetpath")
        stamps=comp.findtext("tstamps") or ""
        if sheet is None or not UUID.fullmatch(stamps):
            continue
        sub=sheet.get("tstamps")
        if not sub or not sub.startswith("/") or not sub.endswith("/"):
            continue
        path=root_path+sub.rstrip("/")
        page=pages.get(path)
        if page and sheet.get("names")==page["native_sheet_name"]:
            page["native_symbols"].append({"reference":ref,"symbol_uuid":stamps})
    for page in pages.values():
        page["native_symbols"]=[r for r in page["native_symbols"] if r["reference"] not in duplicated]
    return {v["name"]:v for v in pages.values()}



def probe_page_symbols(receipt,probe):
    """Bind a probe to specific exported pages, or return no association."""
    if (receipt["root_schematic"]!=probe["root_schematic"]
            or receipt["pcb_sha256"]!=probe["pcb_sha256"]
            or receipt["source_manifest"]!=probe["source_manifest"]):
        return {}
    results={}
    pages=receipt["pages"]
    for i,page in enumerate(pages):
        if receipt.get("hierarchical_page_identity"):
            native={(s["reference"],s["symbol_uuid"]) for s in page["native_symbols"]}
            symbols=[s for s in probe["symbols"] if s["sheet_instance"]==page["sheet_instance"]
                     and s["source_schematic"]==page["source_schematic"]
                     and (s["reference"],s["symbol_uuid"]) in native]
        elif len(pages)==1 and page["name"]==Path(probe["root_schematic"]).with_suffix(".svg").name:
            symbols=[s for s in probe["symbols"] if s["source_schematic"]==probe["root_schematic"]
                     and s["sheet_instance"].count("/")==1]
        else:
            symbols=[]
        if symbols:
            results[i]=symbols
    return results
