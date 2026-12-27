"""Offline repair-evidence report. Does not invoke an engine or change a design."""
from __future__ import annotations

import hashlib
import json
import math
from pathlib import Path

from . import eda_repair, kicad, repair
from .review import _action

SCHEMA = "boardphase.repair-report/1"


class RepairReportError(ValueError):
    """Repair evidence is missing, contradictory or unsafe to read."""


def _require(condition, message):
    if not condition:
        raise RepairReportError(message)


def _path(root, name):
    p = Path(name)
    _require(not p.is_absolute() and ".." not in p.parts and bool(p.parts),
             "不安全的证据相对路径")
    candidate = root
    for part in p.parts:
        candidate = candidate / part
        _require(not candidate.is_symlink(), "报告拒绝读取符号链接")
    _require(candidate.resolve().is_relative_to(root), "证据路径超出目录")
    return candidate


def _json(root, name):
    path = _path(root, name)
    _require(path.is_file(), f"缺少证据：{name}")
    _require(path.stat().st_size <= 64 * 1024 * 1024, "单个证据文件超过报告 64 MiB 上限")
    with path.open(encoding="utf-8-sig") as f:
        return json.load(f)


def _equal(actual, expected, label):
    _require(actual == expected, f"证据不一致：{label}")


def _kissue(row):
    return {k: row[k] for k in ("side", "group", "sheet", "sheet_id", "rule",
                                 "severity", "excluded", "message", "identity",
                                 "category", "action")} | {
        "objects": [{"uuid": o.get("uuid"), "position": o.get("position")}
                    for o in row["objects"]]
    }


def _native_issue(row):
    rule = row["ruleName"]
    typ = row["errorType"]
    category, action = _action(f"{rule}_{typ}".replace(" ", "_").upper())
    if typ == "Track Error":
        category = "制造线宽复核"
        action = "在引擎中定位走线，确认具体线宽规则、制造能力和空间约束，复查后才决定调整。"
    position = row.get("position") if row.get("obj1") or row.get("obj2") else None
    return {"side": "drc", "rule": rule, "group": typ, "category": category,
            "action": action, "message": row.get("explanation"),
            "objects": [{"uuid": row[k], "position": (position | {"unit": "mil"})
                         if position else None}
                        for k in ("obj1", "obj2") if row.get(k)],
            "layer_ids": row.get("layerIds", []), "excluded": None}


def _native_schematic(raw):
    result = []
    for row in raw["value"]["violations"]:
        rule = row["rule"]
        category, action = _action(rule)
        result.append({"side": "erc", "rule": rule, "severity": row.get("type"),
                       "sheet": row.get("sheetName"), "sheet_id": row.get("sheetUuid"),
                       "objects": [{"uuid": p.get("primitiveId")}
                                   for p in row.get("primitives", [])],
                       "category": category, "action": action})
    return result


def _manifest_verify(root, summary, expected, native=False):
    name = summary["candidate"]
    _require(Path(name).parts[0] == "candidate" and len(Path(name).parts) == 2,
             "候选路径必须在 candidate 目录")
    target = _path(root, name)
    if not target.exists() and not target.parent.exists():
        return "candidate_files_missing"
    _require(target.is_file(), "候选工程文件缺失")
    for p in target.parent.rglob("*"):
        _require(not p.is_symlink(), "候选目录包含符号链接")
    if not expected:
        return "candidate_manifest_missing"
    if native:
        current = {}
        for relative in expected:
            file = _path(target.parent, relative)
            _require(file.is_file(), "候选清单所列文件缺失")
            current[relative] = hashlib.sha256(file.read_bytes()).hexdigest()
        # Reject additional documents which would have changed the producer manifest.
        _equal(eda_repair._files(target.parent), current, "候选工程文件集合")
    else:
        current = kicad._manifest(target)
    _equal(current, expected, "候选工程哈希")
    return "candidate_files_verified"


def _kicad(root, summary):
    def read(name):
        return kicad.verify(_json(root, name))

    def compare(before, after, filename, target=None):
        passed, reason, delta = repair._guard(before, after, target)
        _equal(_json(root, filename), delta, filename)
        return passed, reason, delta

    source, current = read("source-check.json"), read("initial.json")
    _equal(summary["before_sha256"], source["sha256"], "原始快照")
    _equal(source["project_files"], current["project_files"], "初始复制")
    _require(compare(source, current, "copy-baseline-diff.json")[0], "初始复制门禁失败")
    initial = current
    attempts = []
    warnings = []
    attempted=set()
    for i, attempt in enumerate(summary["attempts"]):
        prefix = f"attempt-{i:02d}"
        status, plan = attempt["status"], attempt["plan"]
        _require(status in ("skipped", "accepted_candidate", "rolled_back"), "未知试修状态")
        _equal(attempt["before_sha256"], current["sha256"], "试修前快照")
        pending=[p for p in repair.plans(current) if repair._plan_key(p) not in attempted]
        _require(plan in pending, "试修方案与当时证据不匹配或重复")
        attempted.add(repair._plan_key(plan))
        targets = [r for r in current["result"]["issues"] if r["identity"] == plan["identity"]]
        _require(bool(targets), "试修目标不在前次 DRC")
        if plan["kind"] == "minimum_width":
            params = {"before_mm": plan["reported_actual_mm"], "trial_mm": plan["min_width_mm"],
                      "basis": "引擎报告值及计划限定值"}
        elif plan["kind"] == "move_silk_text":
            params = {"delta_x_mm": plan["dx_mm"], "delta_y_mm": plan["dy_mm"],
                      "basis": "计划偏移量；引擎位置不等于对象中心"}
        else:
            raise RepairReportError("未知试修种类")
        row = {"index": i, "status": status, "recorded_reason": attempt["reason"],
               "uuid": plan["uuid"], "kind": plan["kind"], "rule": plan["rule"],
               "target_observations": [_kissue(r) for r in targets], "parameters": params,
               "evidence": {"before_sha256": current["sha256"]}}
        if "ordering" in attempt:
            ordering=attempt["ordering"]
            _require(isinstance(ordering,dict) and set(ordering)=={"context","history_weight","baseline_index","eligible_count","scope"},
                     "排序记录格式无效")
            _equal(ordering["context"],repair.priority_context(plan),"排序上下文")
            _equal(ordering["baseline_index"],pending.index(plan),"原始顺序位置")
            _equal(ordering["eligible_count"],len(pending),"可尝试方案数量")
            _require(type(ordering["history_weight"]) is int and ordering["history_weight"] in (-1,0,1)
                     and ordering["scope"]=="recorded_order_only_not_acceptance_evidence","排序权重或范围无效")
            row["ordering"]=ordering
        if status == "skipped":
            _require(not any(_path(root, prefix + suffix).exists() for suffix in
                             ("-check.json", "-diff.json", "-rollback.json", "-rollback-diff.json")),
                     "跳过的试修包含意外复检证据")
            row["verification"] = "skipped_recorded"
            params["retained"] = "before"
        else:
            if status == "accepted_candidate" or _path(root, prefix + "-check.json").exists():
                trial = read(prefix + "-check.json")
                passed, reason, delta = compare(current, trial, prefix + "-diff.json", plan["identity"])
                _equal(passed, status == "accepted_candidate", "试修门禁")
                _equal(reason, attempt["reason"], "试修原因")
                row["trial_new_observations"] = [_kissue(x) for x in delta["new_observations"]]
                row["trial_cleared_observations"] = [_kissue(x) for x in delta["cleared_observations"]]
                row["evidence"].update(trial_sha256=trial["sha256"],
                                       trial_file=prefix + "-check.json", diff_file=prefix + "-diff.json")
                old_files = {k: v for k, v in current["project_files"].items() if k != current["board"]}
                new_files = {k: v for k, v in trial["project_files"].items() if k != trial["board"]}
                _equal(old_files, new_files, "试修中非目标工程文件")
            else:
                warnings.append(f"第 {i + 1} 次试修缺少失败前独立引擎复检；仅验证恢复后的状态。")
            if status == "accepted_candidate":
                _equal(attempt["after_sha256"], trial["sha256"], "采纳快照")
                row["verification"] = "trial_consistent"
                params["retained"] = "trial"
                current = trial
            else:
                rollback = read(prefix + "-rollback.json")
                _require(compare(current, rollback, prefix + "-rollback-diff.json")[0], "回滚门禁失败")
                _equal(current["project_files"], rollback["project_files"], "回滚工程哈希")
                _equal(attempt["rollback_sha256"], rollback["sha256"], "回滚快照")
                row["evidence"].update(rollback_sha256=rollback["sha256"],
                                       rollback_file=prefix + "-rollback.json",
                                       rollback_diff_file=prefix + "-rollback-diff.json")
                row["verification"] = "rollback_consistent"
                params["retained"] = "before"
                current = rollback
        attempts.append(row)
    final = read("final.json")
    _equal(current, final, "最终快照")
    _equal(summary["final_sha256"], final["sha256"], "最终快照哈希")
    _equal(summary["remaining_engine_observations"], len(final["result"]["issues"]), "剩余观察数量")
    _equal(summary["remaining_eligible"], len(repair.plans(final)), "剩余可试修方案数量")
    _equal(Path(summary["candidate"]).name, final["board"], "候选板文件名")
    _require(summary["source_unchanged"] is True, "原工程未保持不变")
    candidate_status = _manifest_verify(root, summary, final["project_files"])
    return attempts, [_kissue(x) for x in initial["result"]["issues"]], [
        _kissue(x) for x in final["result"]["issues"]], candidate_status, warnings, {
        "source": "source-check.json", "before": "initial.json", "after": "final.json",
        "source_sha256": source["sha256"], "before_sha256": initial["sha256"],
        "after_sha256": final["sha256"], "engine": final["engine_version"],
        "policy": final["result"]["policy"]}


def _native(root, summary):
    for side in ("before", "after"):
        for f in ("pcb-drc.json", "sch-drc.json", "netlist.json", "stackup.json"):
            _require(_path(root, f"{side}/{f}").is_file(), f"缺少证据：{side}/{f}")
    before, after = eda_repair._load(root / "before"), eda_repair._load(root / "after")
    native = _json(root, "native-attempts.json")
    _require(native["ok"] is True and native["value"]["ok"] is True, "原生试修未完成")
    native = native["value"]
    _equal(native["attempts"], summary["attempts"], "原生试修记录")
    _require(native["ruleConfigUnchanged"] is True and native["allAcceptedLineChangesBounded"] is True,
             "原生试修范围未验证")
    _require(summary["source_unchanged"] is True and summary["reopened_verified"] is True,
             "重新打开的候选未获验证")
    _equal(native["beforeCount"], len(before["pcb"]), "原生试修前 DRC")
    _equal(native["afterCount"], len(after["pcb"]), "原生试修后 DRC")
    _equal(summary["pcb_observations_before"], len(before["pcb"]), "修复前 DRC")
    _equal(summary["pcb_observations_after"], len(after["pcb"]), "修复后 DRC")
    eda_repair._gate(before, after, summary["attempts"])
    attempts = []
    for i, attempt in enumerate(summary["attempts"]):
        status = attempt["status"]
        _require(status in ("accepted_candidate", "rolled_back"), "未知原生试修状态")
        targets = [r for r in before["pcb"] if r.get("obj1") == attempt["uuid"]
                   and r.get("ruleName") == attempt["rule"] and r.get("errorType") == "Track Error"]
        _require(bool(targets), "原生试修目标不存在于初始 DRC")
        for key in ("beforeMil", "afterMil", "minMm"):
            n = attempt[key]
            _require(type(n) in (int, float) and math.isfinite(n) and n >= 0, "非法线宽参数")
        _require(attempt["beforeMil"] < attempt["afterMil"] <= 1 / 0.0254 + 1e-9
                 and attempt["afterMil"] * 0.0254 >= attempt["minMm"] - 1e-9, "试修宽度超出限定范围")
        attempts.append({"index": i, "kind": "minimum_width", "status": status,
                         "uuid": attempt["uuid"], "rule": attempt["rule"],
                         "target_observations": [_native_issue(r) for r in targets],
                         "recorded_reason": attempt.get("reason", "原生记录采纳并重新打开复检"),
                         "parameters": {"before_mil": attempt["beforeMil"], "trial_mil": attempt["afterMil"],
                                        "minimum_mm": attempt["minMm"],
                                        "retained": "trial" if status == "accepted_candidate" else "before",
                                        "basis": "原生试修记录值"},
                         "verification": "aggregate_recheck_only",
                         "evidence": {"attempt_file": "native-attempts.json"}})
    candidate_status = _manifest_verify(root, summary, summary.get("candidate_files_sha256"), native=True)
    warnings = ["原生 EasyEDA 仅提供逐次日志，独立重检覆盖整体最终副本，不具备逐次试修、回滚的独立 DRC 快照。",
                "原生输出未签名，不能离线证明记录确由引擎产生或未被整体重写。"]
    return attempts, [_native_issue(r) for r in before["pcb"]] + _native_schematic(
        _json(root, "before/sch-drc.json")), [_native_issue(r) for r in after["pcb"]] + _native_schematic(
        _json(root, "after/sch-drc.json")), candidate_status, warnings, {
        "before": ["before/pcb-drc.json", "before/sch-drc.json"],
        "after": ["after/pcb-drc.json", "after/sch-drc.json"],
        "netlist_unchanged": True, "stackup_unchanged": True}


def build_report(root: Path) -> dict:
    """Build a data-only projection of complete evidence; never reads source design path."""
    root = Path(root).resolve()
    try:
        _require(not _path(root, "failed.json").exists(), "事务失败、候选已丢弃；不得出具完成报告")
        summary = _json(root, "repair.json")
        if summary["schema"] == repair.SCHEMA:
            engine = "KiCad"
            data = _kicad(root, summary)
        elif summary["schema"] == eda_repair.SCHEMA:
            engine = "EasyEDA"
            data = _native(root, summary)
        else:
            raise RepairReportError("未知修复证据版本")
        attempts, before, after, candidate_status, warnings, evidence = data
        accepted = sum(a["status"] == "accepted_candidate" for a in attempts)
        rolled_back = sum(a["status"] == "rolled_back" for a in attempts)
        _equal(summary["accepted_count"], accepted, "采纳次数")
        _equal(summary["rolled_back_count"], rolled_back, "回滚次数")
        if candidate_status != "candidate_files_verified":
            warnings.append("候选工程文件或清单缺失；仅核对保存的报告证据，未验证当前候选文件。")
        return {"schema": SCHEMA, "engine": engine, "verification": "evidence_consistent",
                "candidate_verification": candidate_status, "whole_board_verified": False,
                "evidence": evidence, "counts": {"before": len(before), "after": len(after),
                 "attempted": len(attempts), "accepted": accepted, "rolled_back": rolled_back},
                "attempts": attempts, "original_observations": before, "remaining_observations": after,
                "warnings": warnings, "limitations": [
                    "只验证保存的证据间一致性，未重新执行引擎，哈希并非数字签名。",
                    "判词减少不等于电路正确；原理图设计意图、实际电气性能、阻抗、热、EMC、制造与实物均须独立验证。",
                    "含排除项或忽略规则的检查不能当成全板无误。候选须工程师确认，不覆盖原工程。"]}
    except RepairReportError:
        raise
    except (OSError, TypeError, ValueError, KeyError, AttributeError, RuntimeError, IndexError) as exc:
        raise RepairReportError("证据无法验证或不完整") from exc


def _text(value):
    # Plain escaped data, never interpret imported strings as HTML or Markdown directives.
    s = json.dumps(value, ensure_ascii=False, sort_keys=True) if not isinstance(value, str) else value
    s = "".join(c if c.isprintable() else " " for c in s)
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace(
        "\\", "\\\\").replace("|", "\\|").replace("`", "\\`").replace("[", "\\[").replace(
        "]", "\\]").replace("*", "\\*").replace("_", "\\_")


def render_markdown(report: dict) -> str:
    """Human review report; details stay structured in companion JSON."""
    c = report["counts"]
    lines = ["# BoardPhase 修复与优化报告", "", f"- 引擎：{_text(report['engine'])}",
             f"- 候选文件验证：{_text(report['candidate_verification'])}",
             "- 结论：保存的修复证据通过一致性检查；**不代表全板正确。**",
             f"- 原始观察 {c['before']} 条，剩余 {c['after']} 条；采纳 {c['accepted']} 次，回滚 {c['rolled_back']} 次。",
             "", "## 逐次试修及改动"]
    def issue(r):
        return (f"- {_text(r['side'])} / {_text(r['rule'])}；级别：{_text(r.get('severity', '未单独提供'))}；{_text(r.get('message', ''))}；"
                f"位置与对象：{_text(r.get('objects', []))}；页：{_text(r.get('sheet', ''))}；"
                f"图层：{_text(r.get('layer_ids', []))}；排除状态：{_text(r.get('excluded'))}；优化建议：{_text(r['action'])}")
    for row in report["attempts"]:
        lines.extend(["", f"### 第 {row['index'] + 1} 次：{_text(row['status'])}",
                      f"- 规则：{_text(row['rule'])}；操作：{_text(row['kind'])}",
                      f"- 参数：{_text(row['parameters'])}",
                      f"- 原因：{_text(row['recorded_reason'])}",
                      f"- 证据状态：{_text(row['verification'])}；{_text(row['evidence'])}"])
        if row.get("ordering"):
            lines.append(f"- 排序记录（不是验收依据）：{_text(row['ordering'])}")
        lines.extend(issue(r) for r in row["target_observations"])
        if row.get("trial_cleared_observations"):
            lines.append("- 试修期间消失的引擎观察：")
            lines.extend(issue(r) for r in row["trial_cleared_observations"])
        if row.get("trial_new_observations"):
            lines.append("- 试修期间新增观察：")
            lines.extend(issue(r) for r in row["trial_new_observations"])
    if not report["attempts"]:
        lines.append("无试修记录；这不代表没有设计问题。")
    for title, key in (("原始错误与观察", "original_observations"),
                       ("剩余问题及优化方案", "remaining_observations")):
        lines.extend(["", "## " + title])
        lines.extend(issue(r) for r in report[key])
        if not report[key]:
            lines.append("没有记录到该范围内观察；不得视为全板无误。")
    lines.extend(["", "## 来源与限制", f"- 证据：{_text(report['evidence'])}"])
    lines.extend("- " + _text(x) for x in report["warnings"] + report["limitations"])
    return "\n".join(lines) + "\n"


def write_report(root: Path) -> dict:
    """Emit new report JSON and Markdown without overwriting any existing files."""
    root = Path(root).resolve()
    report = build_report(root)
    outputs = [(root / "repair-report.json", json.dumps(report, ensure_ascii=False, indent=2) + "\n"),
               (root / "repair-report.md", render_markdown(report))]
    for path, _ in outputs:
        _require(not path.exists() and not path.is_symlink(), "报告输出已存在，拒绝覆盖")
    created = []
    try:
        for path, content in outputs:
            with path.open("x", encoding="utf-8") as f:
                created.append(path)
                f.write(content)
    except OSError:
        for path in created:
            path.unlink(missing_ok=True)
        raise
    return report
