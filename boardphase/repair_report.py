"""Offline repair-evidence report. Does not invoke an engine or change a design."""
from __future__ import annotations

import copy
import hashlib
import json
import math
import re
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


def _kissue(row, *, _human=False):
    return {k: row[k] for k in ("side", "group", "sheet", "sheet_id", "rule",
                                 "severity", "excluded", "message", "identity",
                                 "category", "action")} | {
        "objects": [{"uuid": o.get("uuid"), "position": o.get("position"),
                     **({"description":o["description"]} if _human and o.get("description") else {})}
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


def _kicad(root, summary, *, _human=False):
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
               "target_observations": [_kissue(r,_human=_human) for r in targets], "parameters": params,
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
                row["trial_new_observations"] = [_kissue(x,_human=_human) for x in delta["new_observations"]]
                row["trial_cleared_observations"] = [_kissue(x,_human=_human) for x in delta["cleared_observations"]]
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
    return attempts, [_kissue(x,_human=_human) for x in initial["result"]["issues"]], [
        _kissue(x,_human=_human) for x in final["result"]["issues"]], candidate_status, warnings, {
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


def build_report(root: Path, *, _human=False) -> dict:
    """Build a data-only projection of complete evidence; never reads source design path."""
    root = Path(root).resolve()
    try:
        _require(not _path(root, "failed.json").exists(), "事务失败、候选已丢弃；不得出具完成报告")
        summary = _json(root, "repair.json")
        if summary["schema"] == repair.SCHEMA:
            engine = "KiCad"
            data = _kicad(root, summary,_human=_human)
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


# Human presentation only. The verified JSON contract remains unchanged.
_RULE_TITLES = {
    "track_width": "走线宽度低于规则要求",
    "silk_edge_clearance": "丝印靠板边或被裁切",
    "silk_over_copper": "丝印与铜面重叠",
    "silk_overlap": "丝印重叠",
    "silk_over_silk": "丝印重叠",
    "lib_footprint_mismatch": "封装与当前器件库不一致",
    "lib_symbol_mismatch": "原理图符号与当前库不一致",
    "lib_symbol_issues": "原理图库符号问题",
    "lib_footprint_issues": "封装库问题",
    "clearance": "对象间距需复核",
    "short": "网络连接冲突需复核",
    "shorting_items": "网络连接冲突需复核",
    "unconnected_items": "连接未完成需复核",
    "unconnected": "连接未完成需复核",
    "netlist_error": "原理图与 PCB 网表不一致",
}
_STATUS_TITLES = {"accepted_candidate":"已保留修复", "rolled_back":"已回滚（未保留修改）",
                  "skipped":"未执行修改"}
_VERIFICATION_TITLES = {
    "trial_consistent":"本次试修的前后引擎证据一致",
    "rollback_consistent":"回滚后的工程重新核验通过",
    "aggregate_recheck_only":"最终副本整体重开复检通过；没有独立的逐次复检快照",
    "skipped_recorded":"记录了跳过原因，没有本次修改的引擎证据",
}
_CANDIDATE_TITLES = {
    "candidate_files_verified":"候选副本文件完整，与已核验记录一致",
    "candidate_files_missing":"仅有报告证据，候选副本文件缺失，无法核验当前文件",
    "candidate_manifest_missing":"候选清单缺失，无法核验当前文件",
}
_REASON_TITLES = {
    "Error: NEW_OR_CHANGED_DRC_OBSERVATION":"试修产生了新的或变化的规则提示，因此恢复原状态",
    "NEW_OR_CHANGED_DRC_OBSERVATION":"试修产生了新的或变化的规则提示，因此恢复原状态",
    "真实引擎复检通过本次候选门禁":"试修通过原生引擎的前后对比，允许保留在候选副本",
    "原有观察的明细发生变化，拒绝自动确认":"试修改变了原有规则提示的明细，无法安全确认，因此恢复原状态",
}
_LIBRARY_RULES = {"lib_footprint_mismatch","lib_symbol_mismatch","lib_symbol_issues","lib_footprint_issues"}


def _rule_title(row):
    if row.get("rule") in _RULE_TITLES:
        return _RULE_TITLES[row["rule"]]
    if row.get("group")=="Track Error":
        return "走线规则提示"
    return row.get("category") or row.get("rule") or "未知规则提示"


def _severity_title(row):
    if row.get("excluded") is True:
        return "已排除"
    return {"error":"错误","warning":"警告","exclusion":"已排除",
            "info":"信息"}.get(str(row.get("severity","")).lower(),"引擎未明确分级")


def _side_title(row):
    return {"drc":"PCB","erc":"原理图"}.get(row.get("side"),row.get("side") or "来源未注明")


def _object_label(description):
    """Translate only exact recognizable engine description forms."""
    if not isinstance(description,str) or len(description)>240:
        return ""
    if m:=re.fullmatch(r"Track \[(.+)\] on ([A-Za-z0-9_.]+), length [0-9.]+ mm",description):
        layer={"F.Cu":"顶层铜","B.Cu":"底层铜"}.get(m[2],m[2])
        return f"网络 {_text(m[1])}（{_text(layer)}）走线"
    if m:=re.fullmatch(r"Footprint ([A-Za-z0-9_$.-]+)",description):
        return f"器件 {_text(m[1])} 的封装"
    if m:=re.fullmatch(r"Symbol ([A-Za-z0-9_$.-]+) \[(.+)\]",description):
        return f"器件 {_text(m[1])} 的原理图符号"
    if m:=re.fullmatch(r"PCB text '(.+)' on ([A-Za-z0-9_.]+)",description):
        layer={"F.Silkscreen":"顶层丝印","B.Silkscreen":"底层丝印","F.SilkS":"顶层丝印","B.SilkS":"底层丝印"}.get(m[2],m[2])
        return f"文字“{_text(m[1])}”（{_text(layer)}）"
    if description=="Segment on Edge.Cuts":
        return "板框边线"
    return ""


def _location(row, *, full=False):
    """Original recorded units/coordinates. Never infer a component or a layer."""
    fields=[]
    if row.get("sheet"):
        fields.append(f"原理图页：{_text(row['sheet'])}")
    if full and row.get("sheet_id"):
        fields.append(f"页标识：{_text(row['sheet_id'])}")
    if row.get("layer_ids"):
        fields.append("图层编号："+", ".join(_text(x) for x in row["layer_ids"]))
    objects=row.get("objects",[])
    for obj in (objects if full else objects[:2]):
        pos=obj.get("position")
        uid=obj.get("uuid")
        part=[]
        desc=obj.get("description")
        label=_object_label(desc)
        if label:
            part.append(label)
        if full and desc:
            part.append(f"引擎原始对象描述：{_text(desc)}")
        if isinstance(pos,dict) and "x" in pos and "y" in pos:
            unit=pos.get("unit") or "单位未注明"
            part.append(f"({_text(pos['x'])}, {_text(pos['y'])}) {_text(unit)}")
        if uid and (full or not isinstance(pos,dict) or "x" not in pos or "y" not in pos):
            part.append(f"对象 ID：{_text(uid)}")
        if part:
            fields.append(" / ".join(part))
    if not full and len(objects)>2:
        fields.append(f"另有 {len(objects)-2} 个对象，见技术附录")
    return "；".join(fields) if fields else "引擎未提供可定位信息"


def _number(value):
    return _text(value) if value is not None else "未提供"


def _mil_mm(value):
    from decimal import Decimal
    return format((Decimal(str(value))*Decimal("0.0254")).normalize(),"f")


def _change_lines(row):
    p=row["parameters"]
    status=row["status"]
    if row["kind"]=="minimum_width":
        if "before_mm" in p and "trial_mm" in p:
            before=f"{_number(p['before_mm'])} mm"
            trial=f"{_number(p['trial_mm'])} mm"
        elif "before_mil" in p and "trial_mil" in p:
            before=f"{_number(p['before_mil'])} mil（{_mil_mm(p['before_mil'])} mm）"
            trial=f"{_number(p['trial_mil'])} mil（{_mil_mm(p['trial_mil'])} mm）"
        else:
            return ["- 原始数值未提供，请查看技术附录。"]
        if status=="skipped":
            return [f"- 修改前：{before}；计划宽度：{trial}；未执行，保持原值。"]
        final=trial if status=="accepted_candidate" else before
        lines=[f"- 修改前：**{before}**；试修值：**{trial}**；本次最终保留：**{final}**。"]
        if "minimum_mm" in p:
            lines.append(f"- 引擎规则最低要求：{_number(p['minimum_mm'])} mm。")
        else:
            lines.append(f"- 引擎报告的最低线宽要求：{trial}。")
        return lines
    if row["kind"]=="move_silk_text":
        x,y=_number(p.get("delta_x_mm")),_number(p.get("delta_y_mm"))
        end=f"保留该偏移（X {x} mm，Y {y} mm）" if status=="accepted_candidate" else "保持修改前位置"
        verb="计划移动" if status=="skipped" else "试修移动"
        return [f"- {verb}：X {x} mm，Y {y} mm；本次最终：{end}。文字内容未改。"]
    return ["- 修改参数见技术附录。"]


def _remaining_groups(rows):
    from collections import defaultdict
    groups=defaultdict(list)
    for r in rows:
        key=(_side_title(r),r.get("rule",""),_severity_title(r),_rule_title(r),
             str(r.get("action") or "请在编辑器核对该规则后决定修改。"))
        groups[key].append(r)
    severity={"错误":0,"引擎未明确分级":1,"警告":2,"信息":3,"已排除":4}
    # Explicit severity first; library/environment warnings after other
    # warnings. This is reading order, not a new engineering risk score.
    return sorted(groups.items(),key=lambda item:(severity.get(item[0][2],5),
                         item[0][1] in _LIBRARY_RULES,item[0][0],item[0][3],item[0][1],item[0][4]))


def render_markdown(report: dict) -> str:
    """Reader-first report, with full literal technical evidence collapsed."""
    c=report["counts"]
    before,after=report["original_observations"],report["remaining_observations"]
    attempts=report["attempts"]
    skipped=sum(r["status"]=="skipped" for r in attempts)
    delta=c["before"]-c["after"]
    change=f"减少 {delta} 条" if delta>0 else f"增加 {-delta} 条" if delta<0 else "数量不变"
    candidate=_CANDIDATE_TITLES.get(report["candidate_verification"],"候选文件状态未知")
    if report["candidate_verification"]!="candidate_files_verified":
        headline="当前仅能核对保存的报告，候选文件尚未验证。"
    elif c["accepted"]>0:
        headline=f"已保留 {c['accepted']} 次修复，仍需复核剩余检查提示。"
    else:
        headline="没有采纳新的修复；请查看剩余问题和试修原因。"
    lines=["# BoardPhase 修复与优化报告","", "## 1. 先看结论","",
           f"**{headline}**","",f"- 检查引擎：{_text(report['engine'])}。",
           f"- 检查提示：修复前 **{c['before']}** 条 → 修复后 **{c['after']}** 条（{change}）。",
           f"- 试修 {c['attempted']} 次：保留 {c['accepted']} 次、回滚 {c['rolled_back']} 次、未执行 {skipped} 次。",
           f"- 候选状态：{candidate}。",
           "- 原工程未被试修覆盖；修改只保留在待复核副本中。",
           "- **不代表全板正确。** 检查提示包含错误、警告、库与环境提示等，并不是实际故障数量；不要直接投产。"]
    for label in ("错误","警告","引擎未明确分级","信息","已排除"):
        n=sum(_severity_title(r)==label for r in after)
        if n:
            lines.append(f"- {'尚未分级的提示' if label=='引擎未明确分级' else '剩余'+label}：{n} 条。")
    library=sum(r.get("rule") in _LIBRARY_RULES for r in after)
    if library:
        lines.append(f"- 其中 {library} 条为库或环境相关提示，不能仅凭这些提示判断电路损坏。")
    lines.extend(["","## 2. 本次改了哪里",""])
    for row in attempts:
        title="线宽调整" if row["kind"]=="minimum_width" else "独立丝印文字位置调整" if row["kind"]=="move_silk_text" else "受约束试修"
        lines.extend([f"### 第 {row['index']+1} 次 · {title} · {_STATUS_TITLES.get(row['status'],'状态未知')}","",
                      "- 发现的问题："+("走线宽度低于规则要求" if row["kind"]=="minimum_width" else _text(_rule_title(row["target_observations"][0])) if row.get("target_observations") else "见技术附录")])
        for target in row.get("target_observations",[]):
            lines.append(f"- 位置：{_location(target)}。")
        lines.extend(_change_lines(row))
        raw_reason=row.get("recorded_reason")
        reason=_REASON_TITLES.get(raw_reason,raw_reason) if isinstance(raw_reason,str) else "原始原因见技术附录"
        if len(reason)>180:
            reason=reason[:180]+"…（完整原因见技术附录）"
        lines.append(f"- 为什么这样处理：{_text(reason).rstrip('。')}。")
        lines.append(f"- 验证：{_VERIFICATION_TITLES.get(row['verification'],'详见技术附录')}。")
        if "trial_cleared_observations" in row:
            lines.append(f"- 本次试修复检：消失 {len(row['trial_cleared_observations'])} 条提示，新增 {len(row.get('trial_new_observations',[]))} 条提示。")
        for new in row.get("trial_new_observations",[]):
            lines.append(f"  - 新提示：{_text(_rule_title(new))}（{_location(new)}）。")
        if row["status"]=="rolled_back":
            lines.append("- 该次试修的变化已恢复，不计作修复成功。")
        lines.append("")
    if not attempts:
        lines.extend(["没有试修记录；这不代表没有设计问题。",""])
    lines.extend(["## 3. 剩余问题及优化方案","",
                  "先复核错误，再看其他提示。以下按引擎级别和类型汇总；完整位置见附录，不替代工程风险评估。",""])
    grouped=_remaining_groups(after)
    if not grouped:
        lines.append("该检查范围没有剩余记录，但不能据此认定全板无误。")
    else:
        for (side,rule,severity,title,action),rows in grouped:
            lines.extend([f"### {_text(title)} · {len(rows)} 条",f"- 来源：{_text(side)} / {_text(severity)}。",
                          f"- 怎么处理：{_text(action).rstrip('。')}。"])
            if len(rows)==1:
                lines.append(f"- 位置：{_location(rows[0])}。")
            else:
                lines.append(f"- 位置示例：{_location(rows[0])}；其余 {len(rows)-1} 条位置见技术附录。")
            lines.append("")
    lines.extend(["## 4. 下一步","",
                  "- 在原生 EDA 编辑器打开候选副本（若文件存在且已核验），按上述位置查看修复及剩余提示。",
                  "- 对照实际器件库、原理图、设计规则与制造约束，确认设计意图后处理剩余提示，再运行同样的检查。",
                  "- 通过检查仍需独立验证实际电气功能及制造条件。","","## 5. 技术附录（供复核与 AI 使用）","",
                  "以下为完整原始记录和证据标识，不需要逐行阅读才能理解结论。机器可直接读取 `repair-report.json`。","",
                  "<details>","<summary>展开逐次修复的原始规则、参数、证据与排序记录</summary>",""])
    def detail_issue(r):
        return (f"- {_text(r.get('side',''))} / {_text(r.get('rule',''))}；级别：{_text(r.get('severity','未单独提供'))}；"
                f"{_text(r.get('message') or '引擎未提供额外说明')}；位置与对象：{_location(r,full=True)}；"
                f"原始分类：{_text(r.get('group',''))}；排除状态：{_text(r.get('excluded'))}；优化建议：{_text(r.get('action',''))}")
    for row in attempts:
        lines.extend([f"### 第 {row['index']+1} 次：{_text(row['status'])}",
                      f"- 规则：{_text(row['rule'])}；操作：{_text(row['kind'])}；目标 ID：{_text(row['uuid'])}。",
                      f"- 原始参数：{_text(row['parameters'])}",
                      f"- 原始原因：{_text(row['recorded_reason'])}",
                      f"- 证据状态：{_text(row['verification'])}；{_text(row['evidence'])}"])
        if row.get("ordering"):
            lines.append(f"- 排序记录（不是验收依据）：{_text(row['ordering'])}")
        lines.extend(detail_issue(r) for r in row.get("target_observations",[]))
        for key,label in (("trial_cleared_observations","试修中消失的提示"),("trial_new_observations","试修中新增的提示")):
            if row.get(key):
                lines.append(f"- {label}：")
                lines.extend(detail_issue(r) for r in row[key])
        lines.append("")
    if not attempts:
        lines.extend(["无试修记录。",""])
    lines.extend(["</details>",""])
    for title,rows in (("修复前全部原始检查记录",before),("修复后全部剩余记录与精确位置",after)):
        lines.extend(["<details>",f"<summary>展开{title}（{len(rows)} 条）</summary>",""])
        if rows:
            lines.extend(detail_issue(r) for r in rows)
        else:
            lines.append("此检查范围没有记录。")
        lines.extend(["","</details>",""])
    lines.extend(["<details>","<summary>展开证据来源与范围限制</summary>","",
                  f"- 原始证据：{_text(report['evidence'])}"])
    lines.extend("- "+_text(x) for x in report["warnings"]+report["limitations"])
    lines.extend(["- DRC：PCB 设计规则检查；ERC：原理图电气规则检查；对象 ID 是编辑器中定位对象的标识。",
                  "- mil 是英制长度单位；1 mil = 0.0254 mm。坐标保留原引擎单位及原点。",
                  "","</details>"])
    return "\n".join(lines)+"\n"

def write_report(root: Path) -> dict:
    """Emit new report JSON and Markdown without overwriting any existing files."""
    root = Path(root).resolve()
    human = build_report(root,_human=True)
    # Display-only labels are derived from the same verified evidence but
    # removed from the machine report, preserving the exact pre-1.2.2 schema.
    report=copy.deepcopy(human)
    groups=[report["original_observations"],report["remaining_observations"]]
    for attempt in report["attempts"]:
        groups.extend(attempt.get(k,[]) for k in ("target_observations","trial_cleared_observations","trial_new_observations"))
    for rows in groups:
        for row in rows:
            for obj in row.get("objects",[]):
                obj.pop("description",None)
    outputs = [(root / "repair-report.json", json.dumps(report, ensure_ascii=False, indent=2) + "\n"),
               (root / "repair-report.md", render_markdown(human))]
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
