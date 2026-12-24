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
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable

from .material import Finding, safe_item_name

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

    @property
    def complete(self) -> bool:
        """结果是否完整。incomplete 或 failedItems>0 都不完整。"""
        if self.state == STATE_INCOMPLETE:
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

    report = DrcReport()

    state = payload.get("state")
    if isinstance(state, str) and state:
        report.state = state
    else:
        report.caveats.append("结果里没有 state 字段，按未检查处理")

    report.total_count = _as_int(payload.get("totalCount"), report.caveats, "totalCount")
    report.failed_items = _as_int(payload.get("failedItems"), report.caveats, "failedItems")

    raw_checked = payload.get("checkedAt")
    if isinstance(raw_checked, (int, float)):
        report.checked_at = int(raw_checked)

    raw_groups = payload.get("groups")
    if isinstance(raw_groups, list):
        report.groups = [g for g in raw_groups if isinstance(g, dict)]

    violations = payload.get("violations")
    if isinstance(violations, list):
        report.findings = [
            _violation_to_finding(v, report.caveats, designators) for v in violations
        ]
        report.findings = [f for f in report.findings if f is not None]  # type: ignore[misc]
    elif violations is None:
        report.caveats.append("结果里没有 violations 字段，无法判断有没有违规")
    else:
        report.caveats.append(f"violations 字段类型异常：{type(violations).__name__}")

    if report.state == STATE_INCOMPLETE:
        report.caveats.append("引擎报 in_complete：有规则检查失败，本次结果不完整")
    if report.state == STATE_CHECKING:
        report.caveats.append("引擎报 checking：检查仍在进行，结果会变")
    if report.state == STATE_PASSED and report.findings:
        report.caveats.append(
            f"状态为 passed 但带了 {len(report.findings)} 条违规，以违规明细为准"
        )

    return report


def _as_int(value: object, caveats: list[str], name: str) -> int:
    if isinstance(value, bool):  # bool 是 int 子类，先挡住
        caveats.append(f"{name} 是布尔值，非计数")
        return 0
    if isinstance(value, (int, float)):
        return int(value)
    if value is None:
        caveats.append(f"结果里没有 {name} 字段")
        return 0
    caveats.append(f"{name} 类型异常：{type(value).__name__}")
    return 0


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
        if isinstance(x, (int, float)) and isinstance(y, (int, float)):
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
        payload = json.loads(target.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise DrcError(f"DRC 结果不是合法 JSON：{exc}") from exc

    return parse_result(unwrap(payload), designators)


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
