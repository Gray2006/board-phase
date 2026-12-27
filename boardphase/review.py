"""Actionable, evidence-linked review. No new model calls or electrical simulation.

The input is a diagnostic snapshot. A DRC record is a report from an imported
engine output, not independent proof of electrical correctness. In particular,
material/replay verification does not authenticate the source of location metadata.
"""
from __future__ import annotations

from collections import Counter, defaultdict
from html import escape
import re
from typing import Any

from .workers import parse


LEVELS = {
    "reported_drc": "引擎报告违规（导入）",
    "incomplete_drc": "未核实判词",
    "structural_conflict": "结构记录矛盾",
    "review_candidate": "待复核线索",
    "missing_data": "检查资料缺失或矛盾",
    "model_candidate": "模型线索（非确定错误）",
}


def _section(material: str, label: str) -> list[str]:
    selected = False
    result = []
    for line in material.splitlines():
        if line.startswith("## "):
            selected = line.startswith(label)
            continue
        if selected and line.startswith("- "):
            result.append(line)
    return result


def _material_findings(material: str) -> list[dict[str, str]]:
    findings = []
    for line in _section(material, "## L2 约束层"):
        head, _, message = line.partition(" — ")
        match = re.fullmatch(r"- \[([^\]]+)\] (\S+)(?: (\S+))?", head)
        if match:
            severity, rule, target = match.groups()
            findings.append(dict(severity=severity, rule=rule, target=target or "", message=message))
    return findings


def _record_key(record: dict[str, Any]) -> tuple[str, ...]:
    return tuple(str(record.get(k, "")) for k in ("severity", "rule", "target", "message"))


def _action(rule: str) -> tuple[str, str]:
    """Recognize stable engine rule names, not natural-language model guesses."""
    name = rule.upper()
    if "NETLIST_ERROR" in name:
        return "原理图/PCB 网表一致性", "打开编辑器的 Import Changes 对比，核对原理图和 PCB 的实际差异；确认设计意图后同步，再重跑两侧 DRC。"
    if "ATTRMATCHCODE" in name:
        return "器件库属性复核", "根据原理图位号及器件属性核对供应商编号和实际料号；确认不一致的字段再调整，重跑原理图 DRC。"
    if "SILK" in name:
        return "可制造性/可读性", "查看引擎标注的丝印对象和层，核对装配可读性；确认重叠后再调整丝印并重跑 DRC。"
    if any(token in name for token in ("CLEARANCE", "SPACING", "DISTANCE")):
        return "间距复核", "在编辑器定位两对象，核对适用的设计规则及实际间距；确认违规后调整布局或走线，再重跑 DRC。"
    if any(token in name for token in ("NO_CONNECTION", "NO_CONNECTIONS", "CHECKFLOATPIN", "UNCONNECTED")):
        return "连接复核", "对照原理图、意图网表和引擎当前位置；排除有意未连接后处理，并重跑对应 DRC。"
    if any(token in name for token in ("REPEATREFDES", "IRRREFDES", "AUTOREFDES")):
        return "位号复核", "核对涉及器件的位号和原理图页；确认后按项目命名规则处理并复查。"
    if "SHORT" in name or "OUT-OUT" in name or "OUT_OUT" in name:
        return "连接冲突复核", "检查引擎涉及的对象、网络和原理图意图；不要仅凭规则名称修改设计，确认后重查。"
    return "规则复核", "按导入的原始规则、对象和说明在编辑器定位，核对规则阈值与设计约束后再决定修改。"


def make_review(payload: dict[str, Any]) -> dict[str, Any]:
    material = payload["material"]
    diagnosis = payload.get("diagnosis") or {}
    graph = parse("\n".join(_section(material, "## L1 结构层 · 器件") +
                            _section(material, "## L1 结构层 · 连接")))
    devices = set(graph.devices)
    pins = defaultdict(set)
    net_refs = defaultdict(set)
    device_refs = defaultdict(set)
    for part, pad, net in graph.edges:
        if not part or not net:
            continue
        ref = (part, pad)
        net_refs[net].add(ref)
        device_refs[part].add((pad, net))
        if pad:
            pins[ref].add(net)
    findings = _material_findings(material)
    remaining = Counter(_record_key(row) for row in findings)
    rows: list[dict[str, Any]] = []

    def add(level: str, priority: int, target: str, title: str, source: str,
            evidence: Any, action: str, **extra: Any) -> None:
        rows.append(dict(level=level, priority=priority, target=target, title=title,
                         source=source, evidence=evidence, action=action, **extra))

    drc = diagnosis.get("drc")
    reports = drc.get("reports", []) if isinstance(drc, dict) else []
    if not isinstance(reports, list):
        reports = []
    coverage_drc = "missing"
    def declared_complete(report: Any) -> bool:
        return (isinstance(report, dict) and report.get("complete") is True
                and report.get("state") in ("passed", "failed")
                and type(report.get("totalCount")) is int and report["totalCount"] >= 0
                and type(report.get("failedItems")) is int and report["failedItems"] == 0)

    if isinstance(drc, dict):
        coverage_drc = "declared_complete" if (drc.get("complete") is True and
            diagnosis.get("drc_complete") is True and isinstance(reports, list) and reports and
            all(declared_complete(r) for r in reports) and type(drc.get("totalCount")) is int
            and drc["totalCount"] == sum(r["totalCount"] for r in reports)) else "incomplete"
    if coverage_drc != "declared_complete":
        add("missing_data", 0, "DRC", "未提供完整引擎检查", "diagnosis.drc",
            "未提供 DRC" if coverage_drc == "missing" else "导入的 DRC 未查完或明细不完整",
            "先采集并核验 PCB 与原理图 DRC；不要把零记录当成没有错误。")
    side_coverage = {side: "missing" for side in ("pcb", "schematic")}
    for side in side_coverage:
        side_reports = [r for r in reports if isinstance(r, dict) and r.get("source") == side]
        if side_reports:
            side_coverage[side] = ("declared_complete" if all(declared_complete(r) for r in side_reports)
                                   else "incomplete")
        elif reports:
            add("missing_data", 0, side + " DRC", "未确认此侧引擎检查覆盖", "diagnosis.drc.reports",
                "没有此侧来源明确的报告（旧格式可能未记录来源）",
                "补采对应 PCB 或原理图 DRC，不能将另一侧检查通过当作本侧通过。")

    # Freshly exported structured locations are matched against the exact hashed
    # material row before use. External engine metadata is still source-attested,
    # not authenticated by bs verify. Old snapshots fall back to the literal rows.
    for report in reports if isinstance(reports, list) else []:
        if not isinstance(report, dict):
            continue
        locations = report.get("locations")
        if not isinstance(locations, list):
            continue
        loc_keys = Counter(_record_key(loc["record"]) for loc in locations
                           if isinstance(loc, dict) and isinstance(loc.get("record"), dict))
        consistent = (type(report.get("totalCount")) is int
                      and len(locations) == sum(loc_keys.values()) == report["totalCount"]
                      and all(remaining[key] >= n for key, n in loc_keys.items()))
        complete = declared_complete(report) and consistent
        if not consistent:
            coverage_drc = "incomplete"
            if report.get("source") in side_coverage:
                side_coverage[report["source"]] = "incomplete"
            add("missing_data", 0, "DRC", "定位记录与材料不一致", "diagnosis.drc.reports",
                "定位行、引擎数量或材料明细无法逐条对应",
                "重新导入原始 DRC；不采用无法关联的定位数据。")
            continue
        for loc in locations:
            record = loc["record"]
            key = _record_key(record)
            remaining[key] -= 1
            severity, rule, target, message = key
            category, action = _action(rule)
            # Coordinate must agree with the coordinate rendered in material.
            # On mismatch don't display a fabricated pinpoint.
            position = loc.get("position")
            details = {k: loc[k] for k in ("objects", "layers", "primitives", "net") if k in loc}
            if isinstance(position, dict):
                x, y = position.get("x"), position.get("y")
                if type(x) in (int, float) and type(y) in (int, float) and position.get("unit") == "mil":
                    try:
                        if f"@({x:.1f},{y:.1f})mil" in message:
                            details["position"] = position
                    except (ValueError, OverflowError):
                        pass
            global_netlist = "NETLIST_ERROR" in rule.upper() and not details.get("objects") and not details.get("primitives")
            if global_netlist:
                # The engine may return (0, 0) for a project-wide mismatch.
                # Preserve the literal report row, but do not show it as a location.
                details.pop("position", None)
            level = "reported_drc" if complete else "incomplete_drc"
            priority = 1 if complete and severity in ("ERROR", "FATAL", "VIOLATION") else 2
            add(level, priority, target or "未提供目标", rule, str(report.get("source") or "engine"),
                record, action, category=category, location=details,
                source_sha256=report.get("source_sha256", ""), severity=severity,
                location_note=("全板网表一致性判词，没有确定的物理定位；原始坐标不代表单个故障点。"
                               if global_netlist else
                               "原始引擎定位；目标未解析时按记录 ID、坐标及图层复核。"))
    for record in findings:
        key = _record_key(record)
        if remaining[key] <= 0:
            continue
        remaining[key] -= 1
        category, action = _action(record["rule"])
        add("incomplete_drc", 2, record["target"] or "未提供目标", record["rule"], "material",
            record, action, category=category, severity=record["severity"],
            location_note="仅有材料内的简化目标/说明；来源或定位元数据未对应。")

    for (part, pad), nets in sorted(pins.items()):
        if len(nets) > 1:
            add("structural_conflict", 1, f"{part}.{pad}", "同一连接点记录多个不同网络", "material.L1",
                [f"{part}.{pad} -> {net}" for net in sorted(nets)],
                "先核对原始 PAD_NET/引擎网表是否重复、错映射或有设计意图；不能直接判定实际短路。")
    # Missing records and single-device nets are deliberately not confirmed defects.
    for part in sorted(devices - set(device_refs)):
        add("review_candidate", 2, part, "当前材料无该器件连接记录", "material.L1",
            [part, "没有可见连接行"],
            "对照当前原理图页、网表及是否未布局；确认实际引脚应连接后再处理。")
    for net, refs in sorted(net_refs.items()):
        if len({part for part, _ in refs}) == 1:
            add("review_candidate", 2, net, "仅一独立器件出现在网络记录中", "material.L1",
                [f"{part}.{pad} -> {net}" for part, pad in sorted(refs)],
                "核对是否是测试点、预留网络或未布局器件；只有与设计意图不符时才修改。")
    covered_targets = {row["target"] for row in rows}
    known = devices | set(net_refs) | {f"{part}.{pad}" for part, pad in pins}
    if diagnosis.get("worker") == "llm":
        for gap in sorted(set(x for x in diagnosis.get("open_gaps", []) if isinstance(x, str))):
            if gap in known and gap not in covered_targets:
                add("model_candidate", 3, gap, "模型过半视角提出的待核实项", "diagnosis.open_gaps",
                    [gap], "查看原始视角读数及相关工程材料，取得独立证据后才能决定修改。")
    for gap in diagnosis.get("hard_gaps", []):
        if isinstance(gap, str):
            add("missing_data", 0, "叠层", "物理前提需核对", "diagnosis.hard_gaps",
                gap, "补齐或复核编辑器的叠层单位、层厚、介质参数，不据缺数据直接改板。")
    coverage = {"drc": coverage_drc, "pcb_drc": side_coverage["pcb"],
                "schematic_drc": side_coverage["schematic"],
                "connectivity": "engine_netlist" if diagnosis.get("netlist") else "PAD_NET_snapshot",
                "stackup": "provided" if payload.get("stackup") or diagnosis.get("stackup") else "missing",
                "electrical_intent": "not_validated"}
    if coverage["connectivity"] == "PAD_NET_snapshot":
        add("missing_data", 0, "网表", "未提供引擎网表", "diagnosis.netlist",
            "连接仅来自当前 PAD_NET 快照", "采集实际原理图网表，并与设计意图核对。")
    if coverage["stackup"] == "missing":
        add("missing_data", 0, "叠层", "未提供物理叠层", "evidence.stackup",
            "无法判断阻抗与物理约束", "如需评估阻抗、板厚或制造约束，请提供编辑器叠层。")
    rows.sort(key=lambda row: (row["priority"], row["level"], row["target"], row["title"]))
    for i, row in enumerate(rows, 1):
        row["id"] = f"R{i:03d}"
    return {"schema": "boardphase.review/1", "project": payload.get("project", ""),
            "material_sha256": payload.get("material_sha256", ""), "coverage": coverage,
            "counts": {key: sum(row["level"] == key for row in rows) for key in LEVELS},
            "items": rows,
            "limits": "仅对导入判词与当前结构材料定位、分级和建议复核步骤；证据回放不认证外部引擎记录、设计意图或电气正确性。未提供资料不意味着零缺陷。"}


def _location_text(location: dict[str, Any]) -> str:
    parts = []
    pos = location.get("position")
    if isinstance(pos, dict):
        parts.append(f"坐标 X={pos.get('x')}，Y={pos.get('y')} {pos.get('unit', '')}")
    if isinstance(location.get("layers"), list) and location["layers"]:
        parts.append("图层 ID " + "、".join(map(str, location["layers"])))
    for key, label in (("objects", "图元"), ("primitives", "原理图图元")):
        if not isinstance(location.get(key), list):
            continue
        for obj in location[key]:
            if not isinstance(obj, dict):
                continue
            fields = [str(obj[k]) for k in ("target", "name", "type") if obj.get(k)]
            if obj.get("id"):
                fields.append("ID " + str(obj["id"]))
            if obj.get("sheet"):
                fields.append("页 " + str(obj.get("sheet_name") or obj["sheet"]) +
                              " (" + str(obj["sheet"]) + ")")
            if fields:
                parts.append(label + " " + " / ".join(dict.fromkeys(fields)))
    if location.get("net"):
        parts.append("网络 " + str(location["net"]))
    return "；".join(parts)


def render_review(report: dict[str, Any]) -> str:
    """Plain text CLI summary. All items remain available in JSON."""
    lines = [f"定位复核 · {report['project']}", report["limits"]]
    for row in report["items"]:
        lines.append(f"{row['id']} P{row['priority']} [{LEVELS[row['level']]}] {row['target']} · {row['title']}")
        if row.get("location"):
            lines.append("    定位：" + _location_text(row["location"]))
        lines.append("    依据：" + str(row["evidence"]))
        lines.append("    建议：" + row["action"])
    return "\n".join(lines)


def render_review_html(report: dict[str, Any]) -> str:
    """Self-contained HTML fragment. Treat every external field as plain text."""
    rows = []
    for row in report["items"]:
        location = _location_text(row["location"]) if row.get("location") else ""
        if row.get("location_note"):
            location = (location + " · " + row["location_note"]).strip(" ·")
        rows.append(f"""<details><summary><b>{escape(row['id'])} · P{row['priority']} · {escape(LEVELS[row['level']])}</b>
        <span>{escape(row['target'])} · {escape(row['title'])}</span></summary>
        <p>来源：{escape(row['source'])}</p><p>证据：{escape(str(row['evidence']))}</p>
        <p>定位：{escape(location or '见材料标识')}</p><p>建议：{escape(row['action'])}</p></details>""")
    stats = " · ".join(f"{LEVELS[level]} {n}" for level, n in report["counts"].items())
    names = {"declared_complete": "导入报告声明完整", "incomplete": "不完整", "missing": "未提供或未明确来源"}
    coverage = report["coverage"]
    sides = "PCB DRC：" + names[coverage["pcb_drc"]] + "；原理图 DRC：" + names[coverage["schematic_drc"]]
    return (f'<section id="actionable"><h2>问题位置与优化复核</h2><p>{escape(report["limits"])}</p>'
            f'<p>{escape(sides)}</p><p>{escape(stats)}</p><p>P0 先补资料、P1 优先复核、P2 普通复核、P3 模型线索；不是电气风险等级。</p>'
            + ("".join(rows) or "<p>当前材料没有产生复核项，不代表板级设计正确。</p>") + "</section>")
