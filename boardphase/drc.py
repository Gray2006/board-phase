"""从嘉立创EDA 引擎取 DRC 判词。

为什么需要这一层
----------------
材料的 L2 层（约束层）是引擎自己的判词。板相不复现 DRC——那是引擎的活，而且
规则实现细节只有引擎知道。我们只取它的结论，作为五个视角的一路证据。

接口（依据 `lceda-pro doc api --class-name PCB_Drc`）
----------------------------------------------------
    pcb_Drc.checkDetailed({ includeGroups?: boolean }) -> Promise<IPCB_DrcResult>
    pcb_Drc.getDrcResult()                            -> Promise<IPCB_DrcResult>

    IPCB_DrcResult {
      state: "notChecked" | "checking" | "passed" | "failed" | "incomplete"
      totalCount: number
      failedItems: number     # >0 表示结果不完整，不得当成通过
      violations: IPCB_DrcViolation[]
      checkedAt?: number
      groups?: { name: string; count: number }[]
    }

    IPCB_DrcViolation {
      ruleName, errorType, layerIds, position: {x,y},
      obj1, obj1Type, obj2?, obj2Type?, explanation, minDistance?, globalIndex
    }

三条必须尊重的约束
------------------
1. `checkDetailed` 是 **beta**，且「存在检查失败的规则时会抛 INCOMPLETE_RESULT」。
   抛错不等于板子有问题，也不等于板子没问题——它是「这次检查没查完」。必须单独
   标出来，不能混进违规列表，更不能当成通过。
2. 它是异步接口，且在编辑器命令空间里跑。本模块只负责「把引擎返回的 JSON 变成
   Finding」，不负责调用——调用要经过 `invoke`，那一步需要编辑器会话。
3. 引擎里的坐标单位是 mil；`minDistance` / `clearance` 是 10 mil。搬运时不换算，
   原样保留，免得下游又乘一次。
"""

from __future__ import annotations

import json
import hashlib
import math
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable

from .material import Finding, safe_item_name
from .report import read_json

# 状态里哪些算「有结论」
STATE_PASSED = "passed"
STATE_FAILED = "failed"
STATE_INCOMPLETE = "incomplete"
STATE_NOT_CHECKED = "notChecked"
STATE_CHECKING = "checking"


class DrcError(RuntimeError):
    """DRC 结果不可用。带原因，调用方据此决定是降级还是报错。"""


@dataclass
class DrcReport:
    """一次 DRC 的完整搬运结果。

    `complete` 是这里最要紧的字段：False 意味着「这次检查没查完」，
    此时 `findings` 只能当线索，不能当结论。
    """

    state: str = STATE_NOT_CHECKED
    total_count: int = 0
    failed_items: int = 0
    findings: list[Finding] = field(default_factory=list)
    groups: list[dict[str, Any]] = field(default_factory=list)
    checked_at: int | None = None
    caveats: list[str] = field(default_factory=list)

    details_complete: bool = True
    source: str = "unknown"
    source_sha256: str = ""
    locations: list[dict[str, Any]] = field(default_factory=list)

    @property
    def complete(self) -> bool:
        """结果是否完整。incomplete 或 failedItems>0 都不完整。"""
        if not self.details_complete or self.state == STATE_INCOMPLETE:
            return False
        if self.failed_items > 0:
            return False
        return self.state in (STATE_PASSED, STATE_FAILED)

    @property
    def checked(self) -> bool:
        return self.state not in (STATE_NOT_CHECKED, STATE_CHECKING)

    def as_dict(self) -> dict[str, Any]:
        return {
            "state": self.state,
            "totalCount": self.total_count,
            "failedItems": self.failed_items,
            "complete": self.complete,
            "checkedAt": self.checked_at,
            "groups": self.groups,
            "caveats": self.caveats,
            "source": self.source,
            "source_sha256": self.source_sha256,
            "locations": self.locations,
        }

    def render(self) -> str:
        lines = [f"DRC：{self.state}，违规 {self.total_count} 条，失败规则 {self.failed_items} 条"]
        if not self.complete:
            lines.append("  结果不完整 —— 只能当线索，不能当结论")
        for caveat in self.caveats:
            lines.append(f"  ! {caveat}")
        return "\n".join(lines)


def parse_result(
    payload: dict[str, Any],
    designators: dict[str, str] | None = None,
) -> DrcReport:
    """把 `IPCB_DrcResult` 折成 DrcReport。

    宽容对待字段缺失：接口是 beta，字段随版本变动是正常的。缺什么就记 caveat，
    不编造默认值——尤其不能把「没读到 violations」当成「零违规」。

    `designators` 是 `{器件 id: 位号}`，来自工程解析。给了它，判词的 target 才能
    折成 `C1` 这种材料里存在的项名，五个视角才关联得上。
    """
    if not isinstance(payload, dict):
        raise DrcError(f"DRC 结果不是对象：{type(payload).__name__}")

    report = DrcReport(source="pcb", source_sha256=_payload_digest(payload))

    state = payload.get("state")
    if isinstance(state, str) and state:
        report.state = state
    else:
        report.caveats.append("结果里没有 state 字段，按未检查处理")

    total = _count(payload.get("totalCount"))
    failed = _count(payload.get("failedItems"))
    if total is None:
        report.caveats.append("totalCount 缺失或不是非负整数，无法核对违规总数")
    if failed is None:
        report.caveats.append("failedItems 缺失或不是非负整数，无法确认检查完成")
    report.failed_items = failed or 0
    report.checked_at = _count(payload.get("checkedAt"))

    raw_groups = payload.get("groups")
    if isinstance(raw_groups, list):
        report.groups = [g for g in raw_groups if isinstance(g, dict)]

    violations = payload.get("violations")
    if isinstance(violations, list):
        if any(isinstance(v, dict) and not v for v in violations):
            report.details_complete = False
            report.caveats.append("PCB 违规明细包含空对象，已跳过")
        for raw in violations:
            if raw == {}:
                continue
            finding = _violation_to_finding(raw, report.caveats, designators)
            if finding is not None:
                report.findings.append(finding)
                report.locations.append(_pcb_location(raw, finding, designators or {}))
    elif violations is None:
        report.caveats.append("结果里没有 violations 字段，无法判断有没有违规")
    else:
        report.caveats.append(f"violations 字段类型异常：{type(violations).__name__}")

    report.total_count = total if total is not None else len(report.findings)
    mismatch = total is not None and total != len(report.findings)
    if mismatch:
        report.caveats.append(f"totalCount 为 {total}，可读违规明细为 {len(report.findings)} 条")

    if report.state == STATE_INCOMPLETE:
        report.caveats.append("引擎报 incomplete：有规则检查失败，本次结果不完整")
    if report.state == STATE_CHECKING:
        report.caveats.append("引擎报 checking：检查仍在进行，结果会变")
    if report.state == STATE_PASSED and report.findings:
        report.caveats.append(
            f"状态为 passed 但带了 {len(report.findings)} 条违规，以违规明细为准"
        )
    if report.state in (STATE_PASSED, STATE_FAILED) and (
        total is None or failed is None or mismatch or not isinstance(violations, list)
        or len(violations) != len(report.findings)
    ):
        report.details_complete = False
    return report


def _payload_digest(payload: dict[str, Any]) -> str:
    """Hash the unwrapped source record, not a proof of its authenticity."""
    encoded = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def _finite_number(value: object) -> bool:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return False
    try:
        return math.isfinite(value)
    except OverflowError:
        return False


def _finding_row(finding: Finding) -> dict[str, str]:
    return {"rule": finding.rule, "target": finding.target,
            "severity": finding.severity, "message": finding.message}


def _pcb_location(raw: dict[str, Any], finding: Finding, designators: dict[str, str]) -> dict[str, Any]:
    location: dict[str, Any] = {"record": _finding_row(finding), "objects": []}
    for key in ("obj1", "obj2"):
        object_id = raw.get(key)
        if not isinstance(object_id, str) or not object_id.strip():
            continue
        object_type = raw.get(key + "Type")
        target = _resolve_target(object_id.strip(), {"obj1Type": object_type}, designators)
        location["objects"].append({"id": object_id, "target": target,
                                        "type": object_type if isinstance(object_type, str) else ""})
    pos = raw.get("position")
    if isinstance(pos, dict) and _finite_number(pos.get("x")) and _finite_number(pos.get("y")):
        location["position"] = {"x": pos["x"], "y": pos["y"], "unit": "mil"}
    if isinstance(raw.get("layerIds"), list):
        location["layers"] = [v for v in raw["layerIds"] if isinstance(v, str) or type(v) is int]
    return location


def _schematic_location(raw: dict[str, Any], finding: Finding,
                        names: dict[str, Any], designators: dict[str, str]) -> dict[str, Any]:
    location: dict[str, Any] = {"record": _finding_row(finding), "primitives": []}
    primitives = raw.get("primitives")
    for item in primitives if isinstance(primitives, list) else []:
        if isinstance(item, str):
            location["primitives"].append({"id": item, "target": _sch_primitive_name(item, designators)})
        elif isinstance(item, dict):
            identifier = item.get("primitiveId")
            name = item.get("name")
            sheet = item.get("sheet")
            row = {k: v for k, v in (("id", identifier), ("name", name), ("sheet", sheet))
                   if isinstance(v, str) and v}
            if isinstance(identifier, str):
                row["target"] = _sch_primitive_name(identifier, designators)
            if isinstance(sheet, str) and isinstance(names.get(sheet), str) and names[sheet]:
                row["sheet_name"] = names[sheet]
            if row:
                location["primitives"].append(row)
    if isinstance(raw.get("net"), str) and raw["net"]:
        location["net"] = raw["net"]
    return location


def _count(value: object) -> int | None:
    """计数允许整数形式的浮点数，不截断小数，也不把布尔值当作数字。"""
    if isinstance(value, bool):
        return None
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    return value if isinstance(value, int) and value >= 0 else None


def _violation_to_finding(
    raw: object,
    caveats: list[str],
    designators: dict[str, str] | None = None,
) -> Finding | None:
    """一条 `IPCB_DrcViolation` -> Finding。

    项名怎么定，取决于 `ruleName` 有没有信息量 —— 这一点在真实数据上才看得出来：
    未布线板的 DRC 会把 14 条未连接都报成 `ruleName="Common"`、
    `errorType="No Connection"`。此时 `ruleName` 是个类别桶，真正说明问题的是
    `errorType`。反过来，丝印/间距那类规则是 `ruleName` 具体、`errorType` 笼统。

    所以项名取 `ruleName + errorType` 的组合：
    - 两者都有且不同 → `COMMON__NO_CONNECTION`，桶名与具体错因都在
    - 只有其一 → 就用那一个
    - 都没有 → `UNKNOWN_RULE`

    这样五个视角看到的项名既不会把 14 条不同位置的未连接压成同一个桶，也不会
    把同一类问题拆成 14 个名字。

    目标（target）必须是**材料里存在的项名**，否则视角无法把判词关联到器件。
    真实数据里 `obj1` 常是 `<器件id><局部id>` 这样的复合 eprj3 id
    （如 `af904f310668056ee15`），不是位号。给了 `designators`（器件 id -> 位号）
    就折成位号；折不出来就退回 `<obj1Type>:<obj1 前 8 位>`，让人至少能定位。
    """
    if not isinstance(raw, dict):
        caveats.append(f"违规项不是对象：{type(raw).__name__}")
        return None

    rule = str(raw.get("ruleName", "") or "").strip()
    error_type = str(raw.get("errorType", "") or "").strip()

    # errorType 有时只是严重度（"ERROR"），有时才是真错因（"No Connection"）。
    # 只是严重度就不要拼进项名，否则同一个规则会随严重度分叉成两个项。
    if rule and _is_informative(error_type) and rule.upper() != error_type.upper():
        item_name = f"{rule}__{error_type}"
    else:
        item_name = rule or error_type or "UNKNOWN_RULE"

    if not rule and not error_type:
        caveats.append("有条违规既无 ruleName 也无 errorType")

    raw_target = str(raw.get("obj1", "") or "").strip()
    target = _resolve_target(raw_target, raw, designators or {})

    explanation = str(raw.get("explanation", "") or "").strip()
    # `explanation` 有时只是 ruleName 的复读（真实数据里就是 "Common"），
    # 这种没有信息量的内容不要塞进 message 冒充说明。
    if explanation and explanation.upper() == rule.upper():
        explanation = ""

    # 把位置与第二对象并进 message，不另开字段：Finding 是给视角读的，
    # 视角只认 rule / target / severity / message 四样。
    extras: list[str] = []
    if explanation:
        extras.append(explanation)
    obj2 = str(raw.get("obj2", "") or "").strip()
    if obj2:
        extras.append(f"与 {obj2}")
    position = raw.get("position")
    if isinstance(position, dict):
        x, y = position.get("x"), position.get("y")
        if _finite_number(x) and _finite_number(y):
            extras.append(f"@({x:.1f},{y:.1f})mil")

    return Finding(
        rule=safe_item_name(item_name).upper(),
        target=safe_item_name(target),
        severity=_severity(raw),
        message="；".join(extras),
    )


def _resolve_target(raw_target: str, raw: dict[str, Any], designators: dict[str, str]) -> str:
    """把 eprj3 里的复合图元 id 折成材料里能对上的项名。

    真实数据里 `obj1` 的形状是 `<器件 id><局部 id>`（两段直接拼接，无分隔符），
    如 `af904f310668056ee15` = 器件 `af904f310668056e` + 局部 `e15`。
    器件 id 是 16 位小写十六进制，所以按 16 位前缀去查位号。

    折不出来时**原样返回 obj1**：它本身就是材料里可能存在的项名（有些规则的
    obj1 直接写位号）。只有当 obj1 明显是 16 位十六进制 id 时才退回
    `<obj1Type>:<前 8 位>`，那时原值对人没有意义。
    """
    if not raw_target:
        return ""

    # 1. 整串就是器件 id
    hit = designators.get(raw_target)
    if hit:
        return hit

    # 2. 16 位器件 id 前缀
    if len(raw_target) > 16:
        hit = designators.get(raw_target[:16])
        if hit:
            return hit

    # 3. 不像 id 就原样留着：它可能就是位号或网络名，正好对上材料项名
    if not _looks_like_uuid(raw_target):
        return raw_target

    # 4. 确实是 id 且折不出位号：用类型 + 前缀保住可定位性
    obj_type = str(raw.get("obj1Type", "") or "").strip()
    short = raw_target[:8]
    return f"{obj_type}:{short}" if obj_type else short


def _looks_like_uuid(value: str) -> bool:
    """像不像 eprj3 图元 id：纯十六进制且不短于 8 位。"""
    text = (value or "").strip()
    if len(text) < 8:
        return False
    return all(ch in "0123456789abcdefABCDEF" for ch in text)


def _severity(raw: dict[str, Any]) -> str:
    """引擎不给 severity，但 errorType 里有信息。

    只做字面区分：error / warning / info，认不出就是 VIOLATION。
    """
    error_type = str(raw.get("errorType", "") or "").upper()
    for level in ("ERROR", "WARNING", "WARN", "INFO"):
        if level in error_type:
            return "WARNING" if level == "WARN" else level
    return "VIOLATION"


# errorType 里这些值只表示严重度，不表示错因，拼进项名只会制造假分叉。
_SEVERITY_ONLY = {
    "ERROR", "WARNING", "WARN", "INFO", "FATAL", "CRITICAL", "NOTICE",
    "DRC ERROR", "DRC WARNING", "VIOLATION",
}


def _is_informative(error_type: str) -> bool:
    """errorType 是不是在说「什么错」，而不是「多严重」。"""
    text = (error_type or "").strip().upper()
    if not text:
        return False
    if text in _SEVERITY_ONLY:
        return False
    return True


def load_result(path: str | Path, designators: dict[str, str] | None = None) -> DrcReport:
    """从磁盘读一份 DRC 结果 JSON。
    支持两种形态：直接是 `IPCB_DrcResult`，或包里套一层 `{"ok":true,"value":{...}}`
    （CLI 的返回信封）。后一种在实际调用里更常见。
    """
    target = Path(path)
    if not target.is_file():
        raise DrcError(f"DRC 结果文件不存在：{target}")

    try:
        payload = read_json(target)
    except json.JSONDecodeError as exc:
        raise DrcError(f"DRC 结果不是合法 JSON：{exc}") from exc

    return parse_result(unwrap(payload), designators)


def load_any_result(
    path: str | Path,
    designators: dict[str, str] | None = None,
) -> DrcReport:
    """读一份 DRC 结果，自动分辨是 PCB 侧还是原理图侧。

    两侧的返回结构完全不同（见本文件末尾的说明），所以必须分流。判据是
    「有没有 sheets 字段」：只有原理图侧逐页检查才会带它。PCB 侧有 `state`。

    分辨不出来就报错，不猜——猜错会把一整层判词读成空，而空看起来像「没问题」。
    """
    target = Path(path)
    if not target.is_file():
        raise DrcError(f"DRC 结果文件不存在：{target}")

    try:
        payload = read_json(target)
    except json.JSONDecodeError as exc:
        raise DrcError(f"DRC 结果不是合法 JSON：{exc}") from exc

    body = unwrap(payload)

    # 原理图侧：collect_sch_drc.js 的输出带 sheets / allPassed / sheetCount
    if "sheets" in body or "allPassed" in body:
        return parse_sch_result(body, designators)

    # PCB 侧：IPCB_DrcResult 带 state
    if "state" in body or "violations" in body:
        return parse_result(body, designators)

    raise DrcError(
        "认不出这份 DRC 结果的来源（既没有 state 也没有 sheets）。"
        f"顶层字段：{sorted(body)[:8]}"
    )


def unwrap(payload: Any) -> dict[str, Any]:
    """剥掉返回信封，直到露出 `IPCB_DrcResult` 本体。

    实际会套两层：

        {"ok":true, "value": {"ok":true, "source":"checkDetailed",
                              "complete":true, "pcb":{...},
                              "value": <IPCB_DrcResult>}}

    外层是 CLI 的 `invoke` 信封，内层是采集脚本自己的返回。只剥一层的话，
    拿到的是脚本的包装对象，字段全对不上——结果会被误判成「未检查、零违规」，
    这是最危险的一种错。所以这里循环剥到没有信封为止，并在每层检查 `ok`。
    """
    current: Any = payload
    depth = 0

    while isinstance(current, dict) and "ok" in current:
        if depth > 8:
            raise DrcError("返回信封嵌套过深，疑似循环结构")
        if not current.get("ok"):
            error = current.get("error") or current.get("reason") or current.get("detail")
            if error is None:
                error = current.get("logs") or "未知原因"
            raise DrcError(f"引擎返回失败：{error}")
        if "value" not in current:
            # ok:true 但没有 value，说明这层只是状态包，不是我们找的本体。
            break
        inner = current.get("value")
        if not isinstance(inner, dict):
            raise DrcError(f"信封里 value 不是对象：{type(inner).__name__}")
        current = inner
        depth += 1

    if not isinstance(current, dict):
        raise DrcError("DRC 结果顶层不是对象")
    return current


def findings_of(reports: Iterable[DrcReport]) -> list[Finding]:
    """合并多份报告里的判词，保持稳定顺序便于重放。"""
    out: list[Finding] = []
    for report in reports:
        out.extend(report.findings)
    return sorted(out, key=lambda f: (f.rule, f.target, f.message))


# ---------- 原理图侧 DRC ----------
#
# `sch_Drc` 与 `pcb_Drc` 是两套规则、两套返回结构：
#   PCB : {state, totalCount, failedItems, violations[], checkedAt}
#   SCH : 直接是 ISCH_DrcError[]，每条 {type, rule, primitives[], net?}
#
# 所以不能共用 parse_result。混用一个解析器会把原理图的违规读成「未检查」，
# 那是最危险的静默失败——看起来没问题是「根本没读进来」。

# 原理图规则 key 到人话的映射。
#
# `rule` 是规则 key（`CHECKFLOATPIN` / `IRRREFDES` / `IN-IN`），不是可读名称。
# 这里只加中文说明，**保留原 key 作为项名主体**——项名要能对上引擎输出，
# 翻译过的名字在合并时对不上任何东西。
SCH_RULE_NAMES: dict[str, str] = {
    "ATTRMATCHCODE": "器件属性与供应商编号不匹配",
    "CHECKFLOATPIN": "元件存在悬空引脚",
    "IRRREFDES": "位号格式非法",
    "AUTOREFDES": "未分配位号",
    "REPEATREFDES": "位号重复",
    "IN-IN": "输入引脚互相连接",
    "OUT-OUT": "输出引脚互相连接",
    "IN-OUT": "输入与输出引脚冲突",
}

_SCH_LEVEL = {"fatalError": "FATAL", "error": "ERROR", "warn": "WARNING"}


def parse_sch_result(
    payload: dict[str, Any],
    designators: dict[str, str] | None = None,
) -> DrcReport:
    """把 `collect_sch_drc.js` 的返回折成 DrcReport。

    failed_items 只统计检查失败的页数。有违规的页面仍可完成检查。

    `designators` 用来把 `primitives` 里的图元 id 折成位号。
    """
    if not isinstance(payload, dict):
        raise DrcError(f"原理图 DRC 返回不是对象：{type(payload).__name__}")
    report = DrcReport(state=STATE_PASSED, source="schematic", source_sha256=_payload_digest(payload))

    errors = payload.get("errors")
    if isinstance(errors, list):
        report.caveats.extend(str(e) for e in errors if e)

    sheets = payload.get("sheets")
    if not isinstance(sheets, list) or not sheets:
        # 没有页信息就不能声称「检查过了」——那是编造结论
        report.state = STATE_NOT_CHECKED
        report.caveats.append("返回里没有 sheets 字段，无法确认检查覆盖了哪些页")
        return report

    sheet_count = _count(payload.get("sheetCount"))
    incomplete = sheet_count != len(sheets) or bool(report.caveats)
    if sheet_count is None:
        report.caveats.append("sheetCount 缺失或无效，无法确认原理图覆盖范围")
    elif len(sheets) < sheet_count:
        report.caveats.append(f"只检查了 {len(sheets)} / {sheet_count} 页原理图，未覆盖全部页面")
    elif incomplete:
        report.caveats.append(f"检查记录 {len(sheets)} / {sheet_count} 页，无法确认覆盖全部页面")

    # 注意：`passed:false` 不能当成「这一页有问题」。引擎每页返回整张原理图的违规，
    # 所以**任何一页有违规，所有页的布尔门禁都是 false**（实测 1 条悬空引脚
    # 让 3 页全部 passed:false）。这里只统计「检查本身失败」的页数，
    # 有问题的页数从去重后的违规的 `sheet` 字段反推。
    broken_sheets = 0
    seen_pages: set[str] = set()
    for sheet in sheets:
        uuid = sheet.get("uuid") if isinstance(sheet, dict) else None
        if not isinstance(uuid, str) or not uuid.strip() or uuid in seen_pages:
            incomplete = True
            report.caveats.append("原理图页 uuid 缺失或重复，无法确认覆盖全部页面")
            continue
        seen_pages.add(uuid)
        if sheet.get("error"):
            broken_sheets += 1
            report.caveats.append(
                f"原理图页 {sheet.get('name') or sheet.get('uuid')} 检查失败：{sheet['error']}"
            )

    raw_violations = payload.get("violations")
    if not isinstance(raw_violations, list):
        incomplete = True
        report.caveats.append("返回里没有 violations 数组，无法判断有没有违规")
        raw_violations = []

    # 采集脚本按页追加原始记录。核对须在跨页去重前进行。
    page_counts = [
        _count(page.get("violations")) if "violations" in page else None
        for page in sheets if isinstance(page, dict)
    ]
    if any(isinstance(page, dict) and "violations" in page
           and _count(page["violations"]) is None for page in sheets):
        incomplete = True
        report.caveats.append("原理图页违规计数无效")
    declared = sum(n for n in page_counts if n is not None)
    if declared > len(raw_violations) or (
        None not in page_counts and declared != len(raw_violations)
    ):
        incomplete = True
        report.caveats.append(
            f"各页声明违规共 {declared} 条，去重前明细为 {len(raw_violations)} 条"
        )

    # 去重：`sch_Drc.check` 虽然只针对当前页，但返回的违规列表是**整个原理图**的。
    # 逐页跑就会把同一条违规报 N 次（实测：1 条悬空引脚 × 3 页 = 3 条）。
    # 判据用 `primitives[].sheet + primitiveId` 而不是「页 uuid」，因为同一条违规
    # 在不同页的返回里 `sheet` 都指向它真正所在的页。
    seen: set[tuple[str, str, str]] = set()
    deduped: list[dict[str, Any]] = []
    duplicates = 0
    for raw in raw_violations:
        if not isinstance(raw, dict) or not raw:
            incomplete = True
            report.caveats.append("原理图违规明细为空或不是对象，已跳过")
            continue
        key = _sch_violation_key(raw)
        if key in seen:
            duplicates += 1
            continue
        seen.add(key)
        deduped.append(raw)

    if duplicates:
        report.caveats.append(
            f"逐页检查产生 {duplicates} 条重复计数，已去重（引擎每页返回整张原理图的违规）"
        )

    names = {page["uuid"]: page.get("name", "") for page in sheets
             if isinstance(page, dict) and isinstance(page.get("uuid"), str)}
    for raw in deduped:
        finding = _sch_violation_to_finding(raw, report.caveats, designators or {})
        if finding is not None:
            report.findings.append(finding)
            report.locations.append(_schematic_location(raw, finding, names, designators or {}))

    report.total_count = len(deduped)
    report.failed_items = broken_sheets

    if incomplete or broken_sheets:
        report.state = STATE_INCOMPLETE
    elif report.total_count > 0 or payload.get("allPassed") is False:
        report.state = STATE_FAILED

    all_passed = payload.get("allPassed")
    if all_passed is True and report.total_count > 0:
        # 门禁说通过但详细模式报了违规，两者矛盾。信详细模式（它带条目），
        # 但必须记下矛盾，否则读的人会以为一切正常。
        report.caveats.append(
            f"门禁返回通过，但详细模式报了 {report.total_count} 条违规；以详细模式为准"
        )
    if all_passed is False and report.total_count == 0:
        # 只有 warning 时会出现这种情况：strict 模式下 warning 也算不通过
        report.caveats.append(
            "门禁返回不通过，但详细模式零违规——可能是仅有 warning 且未被详细模式收录"
        )

    return report


def _sch_violation_key(raw: dict[str, Any]) -> tuple[str, str, str]:
    """一条原理图违规的身份。用于跨页去重。

    组成：规则 key + 涉及图元的 sheet 与 primitiveId。不用「页 uuid」——
    同一条违规在每一页的返回里都带着它真正所在的 sheet，用那个才稳定。
    """
    rule = str(raw.get("rule", "") or "")
    primitives = raw.get("primitives")
    parts: list[str] = []
    if isinstance(primitives, list):
        for item in primitives:
            if isinstance(item, dict):
                parts.append(
                    f"{item.get('sheet', '')}:{item.get('primitiveId', '')}:{item.get('name', '')}"
                )
            elif isinstance(item, str):
                parts.append(item)
    net = str(raw.get("net", "") or "")
    return (rule, "|".join(sorted(parts)), net)


def _sch_violation_to_finding(
    raw: object,
    caveats: list[str],
    designators: dict[str, str],
) -> Finding | None:
    """一条 `ISCH_DrcError` -> Finding。"""
    if not isinstance(raw, dict):
        caveats.append(f"原理图违规项不是对象：{type(raw).__name__}")
        return None

    rule_key = str(raw.get("rule", "") or "").strip() or "UNKNOWN"
    level = _SCH_LEVEL.get(str(raw.get("type", "")).strip(), "ERROR")

    # 项名主体保留原规则 key；加 SCH_ 前缀与 PCB 侧区分，免得同名规则
    # 在两个层面被合并成同一个东西。
    item_name = f"SCH_{rule_key}".upper()

    target, detail = _sch_target(raw, designators)

    extras: list[str] = []
    readable = SCH_RULE_NAMES.get(rule_key, "")
    if readable:
        extras.append(readable)
    if detail:
        extras.append(detail)
    net = str(raw.get("net", "") or "").strip()
    if net:
        extras.append(f"网络 {safe_item_name(net)}")

    return Finding(
        rule=safe_item_name(item_name),
        target=safe_item_name(target),
        severity=level,
        message="；".join(extras),
    )


def _sch_target(raw: dict[str, Any], designators: dict[str, str]) -> tuple[str, str]:
    """从 `primitives` 里找出这条违规该记在谁头上。

    返回 `(项名, 补充说明)`。

    实测的真实形状（造一条 CHECKFLOATPIN 才看得到）：

        {"type":"warn","rule":"CHECKFLOATPIN",
         "primitives":[{"primitiveId":"026609ef8516fca0-gge7",
                        "sheet":"ea6d0c40a1576515","name":"CN?.1"}]}

    也就是说 key 是 `primitiveId` / `name` / `sheet`，**没有** `designator` / `uuid`。
    早期按 `designator` / `uuid` 取值会全部落空，target 退回规则名——违规还在，
    但"这条是谁的"丢了，视角就没法把它关联到器件上。

    `primitiveId` 形如 `<图元id>-<局部id>`，按第一个连字符切开取前面当图元 id 去查位号。
    """
    primitives = raw.get("primitives")
    if not isinstance(primitives, list) or not primitives:
        return str(raw.get("rule", "") or "UNKNOWN"), ""

    names: list[str] = []
    for item in primitives:
        if isinstance(item, str):
            text = item.strip()
            if not text:
                continue
            if _looks_like_uuid(text):
                names.append(designators.get(text, f"ID_{text[:8]}"))
            else:
                names.append(text)
        elif isinstance(item, dict):
            for key in (
                "designator",
                "Designator",
                "refdes",
                "primitiveId",
                "primitive_id",
                "uuid",
                "id",
                "name",
            ):
                value = item.get(key)
                if not value:
                    continue
                text = str(value).strip()
                if not text:
                    continue
                names.append(_sch_primitive_name(text, designators))
                break

    unique = [n for n in dict.fromkeys(names) if n]
    if not unique:
        return str(raw.get("rule", "") or "UNKNOWN"), ""

    head = safe_item_name(unique[0])
    extra = f"涉及 {len(unique)} 个定位目标" if len(unique) > 1 else ""
    return head, extra


def _sch_primitive_name(text: str, designators: dict[str, str]) -> str:
    """把一个 primitives 里的标识折成可读项名。

    三种可能：
    - 纯位号（`R1`、`CN?.1`）→ 原样
    - 纯图元 id → 查位号表
    - `<图元id>-<局部id>` → 切出图元 id 再查表
    """
    raw = text.strip()
    if not raw:
        return ""

    # `<图元id>-<局部id>` 形态：切前缀查表
    if "-" in raw:
        head, _, tail = raw.partition("-")
        if _looks_like_uuid(head):
            hit = designators.get(head)
            if hit:
                return hit
            # 查不到位号时保留 tail：`026609ef8516fca0-gge7` 里的 `gge7` 是
            # 库里的唯一 id，比裸 hex 更有辨识度
            return f"ID_{head[:8]}_{tail}" if tail else f"ID_{head[:8]}"

    if _looks_like_uuid(raw):
        return designators.get(raw, f"ID_{raw[:8]}")

    return raw
