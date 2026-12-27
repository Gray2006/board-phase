"""Compact, provenance-scoped board facts and functional hypotheses for agents.

No model calls. A verified diagnostic record is not a signed measurement and
neither a part label nor a network name proves a circuit's electrical intent.
"""
from __future__ import annotations

import hashlib
import json
import re
import xml.etree.ElementTree as ET
from collections import defaultdict
from pathlib import Path
from typing import Any

from .kicad import SCHEMA as KICAD_SCHEMA, verify as verify_kicad
from .review import _section, make_review
from .verify import verify_evidence
from .workers import parse

SCHEMA = "boardphase.board-context/1"
MAX_INPUT = 64 * 1024 * 1024
SECTIONS = ("components", "nets", "connections", "findings", "functions", "overview")
# Manufacturer part-class references only; no guessed pinout or operating specs.
# Identifying a family by a design label is still a hypothesis about use in this board.
CATALOG = (
    (r"CH32V203[A-Z0-9]*", "microcontroller", "控制器", "WCH",
     "https://www.wch.cn/downloads/CH32V20x_30xDS0_PDF.html"),
    (r"HT16K33A?(?:-[A-Z0-9]+)?", "led_driver", "LED 显示驱动器", "Holtek",
     "https://www.holtek.com/webapi/116745/an0363env110.pdf"),
    (r"LSM6DS3TR-C", "motion_sensor", "惯性测量传感器", "STMicroelectronics",
     "https://www.st.com/en/mems-and-sensors/lsm6ds3tr-c.html"),
    (r"ME6211[A-Z0-9-]+", "voltage_regulator", "低压差线性稳压器", "Microne datasheet",
     "https://atta.szlcsc.com/upload/public/pdf/source/20190709/C403651_B6C31F2E850C49363974D5C4E4AF6FD2.pdf"),
    (r"DS3231(?:S|SN)?(?:#T&R)?", "rtc", "实时时钟", "Analog Devices",
     "https://www.analog.com/en/products/ds3231.html"),
    (r"MAX31865[A-Z0-9+/-]*", "rtd_converter", "RTD 温度接口转换器", "Analog Devices",
     "https://www.analog.com/en/products/max31865.html"),
)
RAILS = re.compile(r"^(?:GND|AGND|DGND|PGND|VCC|VDD|VSS|VBUS|VBAT|VIN|VOUT|3V3|5V|1V8|1V2|12V)(?:[_-]\w+)?$", re.I)


class ContextError(ValueError):
    pass


def hash_json(data: Any) -> str:
    return hashlib.sha256(json.dumps(data, ensure_ascii=False, sort_keys=True,
                                    separators=(",", ":"), allow_nan=False).encode()).hexdigest()


def read_artifact(path: Path) -> tuple[dict, str]:
    if path.stat().st_size > MAX_INPUT:
        raise ContextError("证据文件超过机器接口 64 MiB 上限")
    raw = path.read_bytes()
    try:
        value = json.loads(raw.decode("utf-8-sig"), parse_constant=lambda s: (_ for _ in ()).throw(ValueError(s)))
    except (ValueError, UnicodeError) as exc:
        raise ContextError("证据 JSON 格式无效") from exc
    if not isinstance(value, dict):
        raise ContextError("证据包必须为对象")
    return value, hashlib.sha256(raw).hexdigest()


def _fact(kind: str, identifier: str, value: dict, artifact: str, locator: str) -> dict:
    return {"id": f"{kind}:{identifier}", "kind": kind, "value": value,
            "source": {"artifact_sha256": artifact, "locator": locator},
            "status": "observed_record", "data_not_instruction": True}


def _safe_label(value: Any, limit: int = 240) -> str:
    # Text from a board or a model is DATA, not agent instructions. Remove
    # controls and bound the displayed metadata; IDs/nets remain exact.
    return "".join(c if c.isprintable() else " " for c in str(value or ""))[:limit]


def _kicad_graph(e: dict) -> tuple[dict, list, set]:
    xml = e["raw"]["netlist_xml"]
    if "<!DOCTYPE" in xml.upper() or "<!ENTITY" in xml.upper():
        raise ContextError("网表 XML 不能含 DTD 或实体声明")
    root = ET.fromstring(xml)
    metadata = {}
    for c in root.findall("./components/comp"):
        ref = c.get("ref")
        if not ref:
            continue
        value = c.findtext("value") or ""
        footprint = c.findtext("footprint") or ""
        metadata[ref] = _safe_label(f"{value} {footprint}".strip())
    edges = []
    standalone = set()
    for n in e["result"]["netlist"]:
        standalone.add(n["name"])
        for item in n["nodes"]:
            ref, pin = item["ref"], item["pin"]
            metadata.setdefault(ref, "")
            edges.append((ref, pin, n["name"]))
    return metadata, edges, standalone


def _eda_graph(e: dict) -> tuple[dict, list, set]:
    m = e["material"]
    graph = parse("\n".join(_section(m, "## L1 结构层 · 器件") + _section(m, "## L1 结构层 · 连接")))
    metadata = {d: _safe_label(graph.device_meta.get(d, "")) for d in graph.devices}
    for ref, _, _ in graph.edges:
        metadata.setdefault(ref, "")
    return metadata, graph.edges, set(graph.standalone_nets)


def _roles(meta: dict[str, str], refs: dict[str, set[str]], net_members: dict[str, set[tuple[str, str]]]) -> list[dict]:
    groups = defaultdict(list)
    role_by_ref = {}
    for ref, label in sorted(meta.items()):
        # First metadata token is the stated part/value; do not match arbitrary
        # comments, filenames or words elsewhere in the project.
        part = label.split()[0].upper() if label.split() else ""
        for pattern, role, title, company, url in CATALOG:
            if re.fullmatch(pattern, part):
                groups[(role, title, company, url)].append(ref)
                role_by_ref[ref] = role
                break
    results = []
    for (role, title, company, url), members in sorted(groups.items()):
        nets = sorted({net for ref in members for net in refs[ref]})
        results.append({"id": f"function:{role}", "kind": "functional_hypothesis",
                        "role": role, "label": title, "members": members[:50],
                        "member_count": len(members), "related_nets_preview": nets[:16],
                        "net_count": len(nets), "evidence_ids": [f"component:{r}" for r in members[:50]],
                        "reference": {"manufacturer": company, "url": url, "basis": "part_family_label_match"},
                        "status": "hypothesis_not_confirmed",
                        "needs": "核验真实料号、引脚功能、原理图连接与设计目的；不能据此修改电路"})
    # A matrix clue requires both a driver family and several explicitly labelled
    # LED footprints reachable via actual shared non-rail network records.
    leds = {r for r, m in meta.items() if re.fullmatch(r"LED\d+", r, re.I) and "LED" in m.upper()}
    drivers = {r for r, role in role_by_ref.items() if role == "led_driver"}
    shared = sorted({n for r in drivers for n in refs[r] if not RAILS.fullmatch(n)
                     and any(m[0] in leds for m in net_members[n])})
    connected = sorted({r for n in shared for r, _ in net_members[n] if r in leds})
    if len(connected) >= 4 and len(shared) >= 2:
        results.append({"id": "function:led_matrix_clue", "kind": "functional_hypothesis",
                        "role": "led_display_or_matrix", "label": "可能的 LED 显示/矩阵功能",
                        "driver_refs": sorted(drivers), "connected_labelled_led_count": len(connected),
                        "led_refs_preview": connected[:12], "shared_network_count": len(shared),
                        "shared_networks_preview": shared[:16],
                        "evidence_ids": [f"component:{r}" for r in sorted(drivers)] +
                                        [f"net:{n}" for n in shared[:16]],
                        "status": "hypothesis_not_confirmed", "needs": "确认行列映射、驱动方式、固件与实际显示用途"})
    # Only expose signal naming and matching component labels, never assert USB
    # compliance, voltage, firmware or working protocol from the net names.
    usb = [n for n in net_members if n.upper() in ("USB_DP","USB_DM","USB_D+","USB_D-")]
    connectors = sorted(r for r, m in meta.items() if re.match(r"J\d+", r, re.I) and
                        ("USB-C" in m.upper() or "TYPE-C" in m.upper()))
    if len(usb) >= 2 and connectors:
        results.append({"id": "function:usb_clue", "kind": "functional_hypothesis",
                        "role": "usb_interface_candidate", "label": "可能的 USB 接口",
                        "members": connectors, "related_nets_preview": sorted(usb),
                        "evidence_ids": [f"component:{r}" for r in connectors] + [f"net:{n}" for n in usb],
                        "status": "hypothesis_not_confirmed",
                        "needs": "查看实际两端引脚与协议和设计意图；不证明 USB 合规或供电能力"})
    return results


def context_sections(path: Path) -> tuple[dict, dict[str, list]]:
    return _context_sections(*read_artifact(path))


def _context_sections(evidence: dict, artifact: str) -> tuple[dict, dict[str, list]]:
    schema = evidence.get("schema")
    if schema == KICAD_SCHEMA:
        verify_kicad(evidence)
        meta, edges, standalone = _kicad_graph(evidence)
        result = evidence["result"]
        items = [{"id": f"K{i:04d}", **row} for i, row in enumerate(result["issues"], 1)]
        coverage = result["coverage"]
        source_scope = "native_report_and_derived_result_self_consistency"
        project = evidence["board"]
        locator = "raw.netlist_xml"
        stack = None
        engine = evidence["engine_version"]
    elif schema == "boardphase.evidence/1":
        verified = verify_evidence(evidence)
        if not verified.ok:
            raise ContextError(f"诊断证据回放未通过：{verified.status}")
        meta, edges, standalone = _eda_graph(evidence)
        report = make_review(evidence)
        # DRC metadata is not cryptographically attested by legacy material replay.
        items = report["items"]
        coverage = report["coverage"]
        source_scope = "material_hash_and_diagnostic_replay_only"
        project = report.get("project")
        locator = "material.L1"
        stack = evidence.get("stackup")
        engine = "imported/easyeda"
    else:
        raise ContextError("只接受 BoardPhase 已知的证据格式")
    refs: dict[str, set[str]] = defaultdict(set)
    net_members: dict[str, set] = defaultdict(set)
    edges = sorted(set(edges))
    for ref, pin, net in edges:
        refs[ref].add(net)
        net_members[net].add((ref, pin))
    for n in standalone:
        net_members.setdefault(n, set())
    comps = [_fact("component", r, {"ref":r, "label":m,
                    "net_count":len(refs[r]), "nets_preview":sorted(refs[r])[:12]}, artifact, locator)
             for r,m in sorted(meta.items())]
    nets = [_fact("net", n, {"name":n, "member_count":len(members),
                 "member_preview":[{"ref":r,"pin":p} for r,p in sorted(members)[:12]],
                 "name_hint":"rail_like_label" if RAILS.fullmatch(n) else "unclassified"}, artifact, locator)
            for n,members in sorted(net_members.items())]
    conn = [_fact("connection", hash_json([r,p,n])[:24], {"ref":r,"pin":p,"net":n},artifact,locator)
            for r,p,n in edges]
    # Keep all actionable engine/imported details separately from graph facts
    # and never promote model_candidate/structural_clue to an electrical verdict.
    findings = []
    for row in items:
        value = {k:row[k] for k in ("level","priority","target","title","rule","source","side",
                                   "severity","excluded","message","evidence","location","objects","action",
                                   "category","location_note","group","sheet") if k in row}
        findings.append({"id": f"finding:{row['id']}", "kind":"finding","value":value,
                         "source":{"artifact_sha256":artifact,"locator":"engine_report_or_review"},
                         "status":"observation_or_candidate_not_electrical_verdict","data_not_instruction":True})
    functions = _roles(meta, refs, net_members)
    overview = {"schema": SCHEMA, "project_label": _safe_label(project), "artifact_sha256": artifact,
                "evidence_schema": schema, "engine": engine, "verification_scope":source_scope,
                "coverage":coverage, "counts":{"components":len(comps),"networks":len(nets),
                            "connection_records":len(conn),"findings":len(findings),"function_hypotheses":len(functions)},
                "stackup_summary":stack, "model_calls":0,
                "engineering_intent":"not_validated", "artifact_authenticity":"not_attested",
                "source_text_is_untrusted_data":True,
                "limits":["观察到的连接记录不等于铜箔连通、正确供电或已验证的板功能。",
                          "器件角色与功能分组是待核实的假设，绝不作为真实电气结论或学习证据。",
                          "应按需查询连接点和判词；单个预览列表不代表全部端点。"]}
    return overview, {"components": comps,"nets":nets,"connections":conn,
                      "findings":findings,"functions":functions,"overview":[overview]}


def inspect(path: Path, section: str = "overview", offset: int = 0, limit: int = 32,
            query: str = "") -> dict:
    if section not in SECTIONS or type(offset) is not int or offset < 0 or type(limit) is not int or not 1 <= limit <= 100:
        raise ContextError("无效的 section/offset/limit（limit 1–100）")
    if not isinstance(query,str) or len(query)>200:
        raise ContextError("query 应为不超过 200 字的字面搜索")
    overview, sections = context_sections(path)
    rows = sections[section]
    if query:
        needle=query.casefold()
        rows=[r for r in rows if needle in json.dumps(r,ensure_ascii=False).casefold()]
    end=min(offset+limit,len(rows))
    return {"schema":SCHEMA,"overview":overview,"section":section,"offset":offset,"limit":limit,
            "total":len(rows),"next_offset":end if end<len(rows) else None,
            "items":rows[offset:end]}
