"""Read-only native KiCad 10 checks and before/after evidence.

The reports are engine observations, not proof of electrical correctness.
A saved JSON is self-consistent, not an authenticated engine attestation.
"""
from __future__ import annotations

import hashlib
import json
import math
import os
import re
import shutil
import subprocess
import tempfile
import xml.etree.ElementTree as ET
from collections import defaultdict
from pathlib import Path
from typing import Any

from .review import _action

SCHEMA = "boardphase.kicad-check/1"
DIFF_SCHEMA = "boardphase.kicad-recheck/1"
SEVERITIES = {"error", "warning", "exclusion"}


class KiCadError(ValueError):
    pass


def _digest(value: Any) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False,
                                    separators=(",", ":"), allow_nan=False).encode()).hexdigest()


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _run(engine: str, args: list[str], cwd: Path, timeout: float,
         accepted: tuple[int, ...] = (0,)) -> subprocess.CompletedProcess:
    try:
        result = subprocess.run([engine, *args], cwd=cwd, capture_output=True,
                                text=True, encoding="utf-8", errors="replace",
                                timeout=timeout, check=False)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise KiCadError(f"KiCad 引擎未完成：{exc}") from exc
    if result.returncode not in accepted:
        raise KiCadError(f"KiCad {args[0]} 失败（{result.returncode}）：{result.stderr[-1000:]}")
    return result


def _manifest(board: Path) -> dict[str, str]:
    """Hash relevant project files, including hierarchical sheets and local libraries."""
    root = board.parent
    names = {"fp-lib-table", "sym-lib-table"}
    suffixes = {".kicad_pro", ".kicad_dru", ".kicad_pcb", ".kicad_sch",
                ".kicad_sym", ".kicad_mod", ".kicad_wks"}
    result = {}
    for path in root.rglob("*"):
        rel = path.relative_to(root)
        if any(part.startswith(".") or part in {"backups", "node_modules"} or
               part.endswith("-backups") for part in rel.parts):
            continue
        if path.is_file() and (path.suffix in suffixes or path.name in names):
            result[rel.as_posix()] = _sha(path)
    return result


def _global_tables(version: str) -> dict[str, str]:
    # This is not a complete snapshot of system libraries or environment.
    root = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config")) / "kicad" / ".".join(version.split(".")[:2])
    return {name: _sha(root / name) for name in ("fp-lib-table", "sym-lib-table")
            if (root / name).is_file()}


def _list(value: Any, label: str) -> list:
    if not isinstance(value, list):
        raise KiCadError(f"缺少或无效的 {label}")
    return value


def _text(value: Any, label: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise KiCadError(f"缺少或无效的 {label}")
    return value


def _rule_policy(raw: dict, kind: str, source: str, version: str) -> dict:
    expected = f"https://schemas.kicad.org/{kind}.v1.json"
    if (not isinstance(raw, dict) or raw.get("$schema") != expected
            or raw.get("coordinate_units") != "mm" or raw.get("source") != source
            or raw.get("kicad_version") != version):
        raise KiCadError(f"{kind} 来源、版本、格式或坐标单位不一致")
    if set(_list(raw.get("included_severities"), "included_severities")) != SEVERITIES:
        raise KiCadError(f"{kind} 未包含全部严重级别与排除项")
    ignored = []
    for row in _list(raw.get("ignored_checks"), "ignored_checks"):
        if not isinstance(row, dict):
            raise KiCadError("无效的 ignored_checks")
        ignored.append(_text(row.get("key"), "ignored rule"))
    return {"ignored_rules": sorted(set(ignored)), "included_severities": sorted(SEVERITIES)}


def _rows(raw: dict, kind: str) -> list[dict]:
    groups = []
    if kind == "drc":
        for group in ("violations", "unconnected_items", "schematic_parity"):
            groups.append((group, "", "", _list(raw.get(group), group)))
    else:
        for sheet in _list(raw.get("sheets"), "sheets"):
            if not isinstance(sheet, dict):
                raise KiCadError("无效原理图页")
            groups.append(("violations", _text(sheet.get("path"), "sheet path"),
                           _text(sheet.get("uuid_path"), "sheet uuid_path"),
                           _list(sheet.get("violations"), "sheet violations")))
        if not groups:
            raise KiCadError("ERC 没有页记录")
    output = []
    for group, sheet, sheet_id, rows in groups:
        for row in rows:
            if not isinstance(row, dict):
                raise KiCadError("无效判词")
            rule = _text(row.get("type"), "rule")
            severity = _text(row.get("severity"), "severity")
            if severity not in SEVERITIES or type(row.get("excluded", False)) is not bool:
                raise KiCadError("无效严重级别或排除标志")
            objects = []
            for item in _list(row.get("items"), "items"):
                if not isinstance(item, dict):
                    raise KiCadError("无效定位对象")
                pos = item.get("pos")
                if not isinstance(pos, dict) or any(type(pos.get(k)) not in (int, float)
                    or not math.isfinite(pos[k]) for k in ("x", "y")):
                    raise KiCadError("无效定位坐标")
                objects.append({"uuid": str(item.get("uuid") or ""), "description":
                                _text(item.get("description"), "object description"),
                                "position": {"x": pos["x"], "y": pos["y"], "unit": "mm"}})
            message = _text(row.get("description"), "rule description")
            category, action = _action(rule)
            if group == "unconnected_items" or rule == "track_dangling":
                category, action = _action("UNCONNECTED")
            if rule == "track_width":
                category, action = "制造线宽复核", "定位该走线，对照原始规则阈值与制造约束；确认后调整并重跑相同检查。"
            if group == "schematic_parity":
                category, action = "原理图与PCB一致性", "查看两侧对象、网络和原理图意图；确认同步差异后重新检查两侧。"
            if "lib_" in rule or "footprint_link" in rule:
                category, action = "库或环境复核", "核对对应库版本及项目库表，再重跑相同规则；不能仅凭库告警判定电气故障。"
            # Stable identity uses objects and sheet instance, not coordinates/order.
            # Without reliable object IDs do not assert persistence or clearance.
            identity = None
            if objects and all(re.fullmatch(r"[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}",
                                            o["uuid"]) and o["uuid"] != "00000000-0000-0000-0000-000000000000"
                                            for o in objects):
                identity = _digest([kind, group, sheet_id, rule, severity, row.get("excluded", False),
                                    sorted(o["uuid"].lower() for o in objects)])
            output.append(dict(side=kind, group=group, sheet=sheet, sheet_id=sheet_id,
                               rule=rule, severity=severity, excluded=row.get("excluded", False),
                               message=message, objects=objects, identity=identity,
                               category=category, action=action))
    return output


def _netlist(xml: str) -> list[dict]:
    try:
        root = ET.fromstring(xml)
    except ET.ParseError as exc:
        raise KiCadError("无效的 KiCad XML 网表") from exc
    nets = root.find("nets")
    if root.tag != "export" or nets is None:
        raise KiCadError("KiCad 网表缺少 nets")
    result = []
    for net in nets.findall("net"):
        nodes = [{"ref": _text(n.get("ref"), "net ref"), "pin": _text(n.get("pin"), "net pin")}
                 for n in net.findall("node")]
        result.append({"name": _text(net.get("name"), "net name"),
                       "nodes": sorted(nodes, key=lambda n: (n["ref"], n["pin"]))})
    return sorted(result, key=lambda n: n["name"])


def _derive(evidence: dict) -> dict:
    source, version = evidence["board"], evidence["engine_version"]
    reports = evidence["raw"]
    if not re.fullmatch(r"10\.\d+\.\d+(?:[-+].*)?", version):
        raise KiCadError("目前仅支持 KiCad 10.x 原生报告")
    policy, rows = {}, []
    for kind, name in (("drc", source), ("erc", Path(source).with_suffix(".kicad_sch").name)):
        raw = reports[kind]
        policy[kind] = _rule_policy(raw, kind, name, version)
        rows.extend(_rows(raw, kind))
    return {"policy": policy, "issues": rows, "netlist": _netlist(reports["netlist_xml"]),
            "coverage": {"pcb_drc": "engine_reported", "schematic_erc": "engine_reported",
                         "schematic_parity": "requested", "electrical_intent": "not_validated",
                         "stackup_and_simulation": "not_validated"}}


def _routing_assignments(board: Path) -> dict[str, dict]:
    """Read literal top-level KiCad 10 segment/arc/via net assignments.

    This does not solve copper connectivity: native loaders may normalize assignments.
    """
    text = board.read_text(encoding="utf-8-sig")
    token = re.compile(r'\s+|\(|\)|"(?:\\.|[^"\\])*"|[^\s()"]+')
    stack: list[list] = []
    result = {}
    cursor = 0
    root = None
    for match in token.finditer(text):
        if match.start() != cursor:
            raise KiCadError("PCB 文件含无法解析的记录")
        cursor = match.end()
        part = match.group()
        if part.isspace():
            continue
        if part == "(":
            stack.append([])
        elif part == ")":
            if not stack:
                raise KiCadError("PCB 括号不匹配")
            row = stack.pop()
            if len(stack) == 1 and row and row[0] in ("segment", "arc", "via"):
                fields = {child[0]: child[1:] for child in row[1:]
                          if isinstance(child, list) and child and isinstance(child[0], str)}
                identifier = fields.get("uuid", [""])[0]
                if not identifier or identifier in result:
                    raise KiCadError("路径图元缺少唯一 UUID")
                net = fields.get("net", [""])
                if len(net) != 1 or not isinstance(net[0], str):
                    raise KiCadError("路径网络记录异常")
                result[identifier] = {"type": row[0], "net": net[0]}
            if stack:
                stack[-1].append(row)
            elif root is None:
                root = row
            else:
                raise KiCadError("PCB 存在多个顶层记录")
        elif stack:
            # KiCad uses quoted strings with escaped quotes/backslashes.
            if part.startswith('"'):
                part = re.sub(r'\\(["\\])', r'\1', part[1:-1])
            stack[-1].append(part)
        else:
            raise KiCadError("PCB 顶层记录异常")
    if stack or cursor != len(text) or not root or root[0] != "kicad_pcb":
        raise KiCadError("PCB 格式不完整")
    return result


def _copy_project(source: Path, dest: Path, manifest: dict[str, str]) -> Path:
    for name in sorted(manifest):
        original = source.parent / name
        if not original.resolve().is_relative_to(source.parent) or original.is_symlink():
            raise KiCadError("工程文件引用外部路径或符号链接，拒绝自动试修")
        output = dest / name
        output.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(original, output)
    return dest / source.name


def collect(board: Path, engine: str = "kicad-cli", timeout: float = 120) -> dict:
    """Run native checks with no board-saving or zone-refilling switches."""
    board = board.resolve()
    schematic = board.with_suffix(".kicad_sch")
    project = board.with_suffix(".kicad_pro")
    if board.suffix != ".kicad_pcb" or not all(p.is_file() for p in (board, schematic, project)):
        raise KiCadError("需要同名 .kicad_pcb、.kicad_sch 与 .kicad_pro 文件")
    if not math.isfinite(timeout) or timeout <= 0:
        raise KiCadError("timeout 必须为正数")
    if os.sep in engine or (os.altsep and os.altsep in engine):
        engine = str(Path(engine).resolve())
    manifest = _manifest(board)
    with tempfile.TemporaryDirectory(prefix="bp-kicad-") as tmp:
        # Even read-only ERC may create or update .kicad_prl next to the schematic.
        # Run the entire toolchain on one verified snapshot, including the version probe.
        draft = _copy_project(board,Path(tmp)/"project",manifest)
        if board.name not in manifest or _manifest(draft)!=manifest:
            raise KiCadError("无法建立完整的原生检查副本")
        version = _run(engine, ["version"], draft.parent, timeout).stdout.strip()
        if not re.fullmatch(r"10\.\d+\.\d+(?:[-+].*)?", version):
            raise KiCadError(f"当前支持 KiCad 10.x；检测到 {version}")
        routing = _routing_assignments(draft)
        tables = _global_tables(version)
        drc, erc, net = [Path(tmp) / p for p in ("drc.json", "erc.json", "net.xml")]
        switches = ["--format", "json", "--severity-all", "--units", "mm", "--exit-code-violations"]
        d = _run(engine, ["pcb", "drc", *switches, "--all-track-errors", "--schematic-parity",
                          "-o", str(drc), board.name], draft.parent, timeout, (0, 5))
        e = _run(engine, ["sch", "erc", *switches, "-o", str(erc), schematic.name],
                 draft.parent, timeout, (0, 5))
        _run(engine, ["sch", "export", "netlist", "--format", "kicadxml", "-o", str(net), schematic.name],
             draft.parent, timeout)
        if _manifest(draft)!=manifest:
            raise KiCadError("检查期间原生工程副本变化，拒绝使用证据")
        try:
            raw = {"drc": json.loads(drc.read_text(encoding="utf-8-sig")),
                   "erc": json.loads(erc.read_text(encoding="utf-8-sig")),
                   "netlist_xml": net.read_text(encoding="utf-8-sig")}
        except (OSError, UnicodeError, json.JSONDecodeError) as exc:
            raise KiCadError(f"缺失或损坏的引擎输出：{exc}") from exc
    if _manifest(board) != manifest or _global_tables(version) != tables:
        raise KiCadError("采集期间工程或库表发生变化，重新检查")
    evidence = {"schema": SCHEMA, "board": board.name, "engine_version": version,
                "project_files": manifest, "global_library_tables": tables,
                "routing_assignments": routing,
                "exit_codes": {"drc": d.returncode, "erc": e.returncode}, "raw": raw}
    evidence["result"] = _derive(evidence)
    evidence["sha256"] = _digest(evidence)
    return evidence


def verify(evidence: dict) -> dict:
    try:
        if evidence["schema"] != SCHEMA or evidence["sha256"] != _digest(
            {k: v for k, v in evidence.items() if k != "sha256"}
        ) or evidence["result"] != _derive(evidence):
            raise KiCadError("证据不一致")
        return evidence
    except (KeyError, ValueError, TypeError, AttributeError, OverflowError) as exc:
        raise KiCadError(f"证据不完整或已变化：{exc}") from exc


def recheck(before: dict, after: dict) -> dict:
    before, after = verify(before), verify(after)
    # The same design filename and project constraints are required.
    # Other PCB/schematic documents may legitimately change; all config and local
    # libraries must remain identical. External material is not fully attested.
    def settings(e):
        return {p: v for p, v in e["project_files"].items()
                if Path(p).suffix not in {".kicad_pcb", ".kicad_sch"}}

    if (before["board"] != after["board"] or before["engine_version"] != after["engine_version"]
            or before["result"]["policy"] != after["result"]["policy"]
            or before["global_library_tables"] != after["global_library_tables"]
            or settings(before) != settings(after)):
        raise KiCadError("前后工程名、检查版本、规则、库表或工程设置不同；不能直接判定问题消失")
    old, new = defaultdict(list), defaultdict(list)
    untracked = {"before": [], "after": []}
    for label, ev, bucket in (("before", before, old), ("after", after, new)):
        for issue in ev["result"]["issues"]:
            if issue["identity"] is None:
                untracked[label].append(issue)
            else:
                bucket[issue["identity"]].append(issue)
    added, cleared, persisted = [], [], []
    for key in sorted(old.keys() | new.keys()):
        a, b = old[key], new[key]
        matched = min(len(a), len(b))
        persisted.extend(b[:matched])
        cleared.extend(a[matched:])
        added.extend(b[matched:])
    a, b = before["routing_assignments"], after["routing_assignments"]
    assignment_changes = [{"uuid": key, "before": a[key], "after": b[key]}
                          for key in sorted(a.keys() & b.keys()) if a[key] != b[key]]
    return {"schema": DIFF_SCHEMA, "before_sha256": before["sha256"], "after_sha256": after["sha256"],
            "cleared_observations": cleared, "new_observations": added, "persisted_observations": persisted,
            "untracked": untracked,
            "netlist_unchanged": before["result"]["netlist"] == after["result"]["netlist"],
            "route_record_changes": {"changed_assignments": assignment_changes,
                                     "removed": sorted(a.keys() - b.keys()),
                                     "added": sorted(b.keys() - a.keys())},
            "no_new_active_observations": not any(not r["excluded"] for r in added)
                and not untracked["after"],
            "limitations": ["仅代表相同已记录规则下引擎观察差异，不证明实物已修好。",
                            "排除项、忽略规则及未跟踪项不可当作通过。",
                            "未完整核验外部库、仿真、叠层、设计意图或实物。"]}


def render(evidence: dict) -> str:
    result = verify(evidence)["result"]
    rows = result["issues"]
    lines = [f"KiCad {evidence['engine_version']} · {evidence['board']} · {len(rows)} 条引擎观察（含排除项）",
             "检查完成不代表设计通过。"]
    for kind, policy in result["policy"].items():
        lines.append(f"{kind.upper()} 忽略规则：{'、'.join(policy['ignored_rules']) or '无记录'}")
    for row in rows:
        lines.append(f"[{row['side'].upper()}/{row['severity']}{' / 已排除' if row['excluded'] else ''}] "
                     f"{row['rule']}：{row['message']}")
        if row["sheet"]:
            lines.append(f"  原理图页：{row['sheet']}")
        for obj in row["objects"]:
            pos = obj["position"]
            lines.append(f"  {obj['description']} · ID {obj['uuid']} · ({pos['x']}, {pos['y']}) mm")
        lines.append(f"  建议：{row['action']}")
    return "\n".join(lines)


def write_json_new(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    # Exclusive create: never overwrite a project file or old evidence.
    with path.open("x", encoding="utf-8") as out:
        json.dump(payload, out, indent=2, ensure_ascii=False, allow_nan=False)
        out.write("\n")
