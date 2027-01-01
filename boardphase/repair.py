"""Constrained, copy-only native KiCad repair transaction.

An unlocked, named-net straight trace/arc with an explicit native minimum-width
violation or a standalone silkscreen text with an exact native UUID may be tentatively changed. No inference of circuit
intent is made. Native DRC/ERC and immutable source checks decide acceptance.
"""
from __future__ import annotations

import json
import re
import shutil
from collections import Counter
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

from .kicad import KiCadError, _manifest, collect, recheck, verify, write_json_new

SCHEMA = "boardphase.kicad-repair/1"
_TOKEN = re.compile(r'\s+|\(|\)|"(?:\\.|[^"\\])*"|[^\s()"]+')
_WIDTH = re.compile(r"\bmin width (\d+(?:\.\d+)?) mm; actual (\d+(?:\.\d+)?) mm\)?$")
_NUMBER = re.compile(r"\d+(?:\.\d+)?")
_MAX_WIDTH = Decimal("1.0")


@dataclass(frozen=True, slots=True)
class Atom:
    value: str
    start: int
    end: int


def _atoms(text: str, *, root_kind: str = "kicad_pcb") -> list:
    """Lossless token spans: edit a specific numeric atom, not an arbitrary regex."""
    stack: list[list] = []
    root = None
    cursor = int(text.startswith("\ufeff"))
    for m in _TOKEN.finditer(text, cursor):
        if m.start() != cursor:
            raise KiCadError("PCB 记录语法无法完整识别")
        cursor = m.end()
        value = m.group()
        if value.isspace():
            continue
        if value == "(":
            stack.append([])
        elif value == ")":
            if not stack:
                raise KiCadError("PCB 括号不匹配")
            row = stack.pop()
            if stack:
                stack[-1].append(row)
            elif root is None:
                root = row
            else:
                raise KiCadError("PCB 存在多个顶层记录")
        elif stack:
            if value.startswith('"'):
                value = re.sub(r'\\(["\\])', r'\1', value[1:-1])
            stack[-1].append(Atom(value, m.start(), m.end()))
        else:
            raise KiCadError("PCB 顶层记录异常")
    if cursor != len(text) or stack or not root or _kind(root) != root_kind:
        raise KiCadError("PCB 文件结构不完整")
    return root


def _kind(row: list) -> str:
    return row[0].value if row and isinstance(row[0], Atom) else ""


def _scalar(fields: dict, key: str) -> Atom | None:
    row = fields.get(key)
    return row[0] if isinstance(row, list) and len(row) == 1 and isinstance(row[0], Atom) else None


def _unique_target(root, target):
    """Reject UUID collisions even across different object types."""
    pending = [root]
    seen = 0
    while pending:
        row = pending.pop()
        if _kind(row) in ("uuid", "tstamp") and len(row) > 1 and isinstance(row[1], Atom):
            if row[1].value.lower() == target.lower():
                seen += 1
        pending.extend(x for x in row if isinstance(x, list))
    if not target.strip() or seen != 1:
        raise KiCadError("目标 UUID 无法唯一定位")


def _route(text: str, uuid: str) -> tuple[Atom, Decimal]:
    found = []
    root = _atoms(text)
    _unique_target(root, uuid)
    for row in root[1:]:
        if not isinstance(row, list) or _kind(row) not in ("segment", "arc"):
            continue
        fields: dict = {}
        duplicates = False
        for child in row[1:]:
            if isinstance(child, Atom) and child.value == "locked":
                # Older syntaxes use a standalone lock flag.
                fields["locked"] = []
            if isinstance(child, list) and _kind(child):
                k = _kind(child)
                duplicates |= k in fields
                fields[k] = child[1:]
        identifier = _scalar(fields, "uuid")
        if identifier is None or identifier.value.lower() != uuid.lower():
            continue
        lock = _scalar(fields, "locked")
        if duplicates or ("locked" in fields and (lock is None or lock.value != "no")):
            raise KiCadError("目标走线记录重复或已锁定")
        net = _scalar(fields, "net")
        width = _scalar(fields, "width")
        if not net or not net.value or not width or not _NUMBER.fullmatch(text[width.start:width.end]):
            raise KiCadError("目标走线缺少明确网络或线宽")
        found.append((width, Decimal(width.value)))
    if len(found) != 1:
        raise KiCadError("无法将引擎 UUID 唯一对应到直线或圆弧")
    return found[0]


def _plan_row(row: dict) -> dict | None:
    if row["side"] != "drc" or row["rule"] != "track_width" or row["excluded"]:
        return None
    if not row.get("identity") or len(row["objects"]) != 1:
        return None
    m = _WIDTH.search(row["message"])
    if not m:
        return None
    try:
        target, actual = Decimal(m[1]), Decimal(m[2])
    except InvalidOperation:
        return None
    if not Decimal("0") <= actual < target <= _MAX_WIDTH:
        return None
    return {"kind": "minimum_width", "identity": row["identity"], "uuid": row["objects"][0]["uuid"],
            "min_width_mm": str(target), "reported_actual_mm": m[2],
            "rule": row["rule"], "basis": row["message"]}


def plans(evidence: dict) -> list[dict]:
    verify(evidence)
    result = []
    seen = set()
    for row in evidence["result"]["issues"]:
        candidate = _plan_row(row)
        if candidate:
            key = (candidate["identity"], candidate["uuid"], "minimum_width")
            if key not in seen:
                seen.add(key)
                result.append(candidate)
        # Standalone gr_text only; patch_text independently checks the actual
        # UUID, layer, lock and record type. Never hide or delete markings.
        if row["side"] == "drc" and not row["excluded"] and row.get("identity") and row["rule"] in {
            "silk_edge_clearance", "silk_over_copper", "silk_overlap", "silk_over_silk"
        }:
            for obj in row["objects"]:
                if "text" not in obj["description"].lower():
                    continue
                for dx, dy in ((1,0),(-1,0),(0,1),(0,-1),(2,0),(-2,0),(0,2),(0,-2)):
                    key = (row["identity"], obj["uuid"], dx, dy)
                    if key in seen:
                        continue
                    seen.add(key)
                    result.append({"kind":"move_silk_text", "identity":row["identity"],
                                   "uuid":obj["uuid"],"dx_mm":dx,"dy_mm":dy,"rule":row["rule"],
                                   "basis":row["message"]})
    return result


def _inside_convex_outline(root: list, point: tuple[float, float]) -> bool:
    """A conservative center-point test for one convex line/arc outline.

    Arc chords form an inner polygon when all arc midpoints bulge outward.
    Unsupported shapes, holes, cutouts, concavity or disconnected contours
    refuse automatic text movement. DRC additionally checks actual text extents.
    """
    edges = []
    def fields(row):
        return {_kind(c):c[1:] for c in row[1:] if isinstance(c,list) and _kind(c)}
    def xy(f,k):
        v=f.get(k)
        if not isinstance(v,list) or len(v)!=2 or not all(isinstance(z,Atom) for z in v):
            raise KiCadError("边界坐标不完整")
        return tuple(float(z.value) for z in v)
    def cross(a,b,c):
        return (b[0]-a[0])*(c[1]-a[1])-(b[1]-a[1])*(c[0]-a[0])
    for row in root[1:]:
        if not isinstance(row,list):
            continue
        f=fields(row); layer=_scalar(f,"layer")
        if _kind(row)=="footprint":
            for child in row[1:]:
                if isinstance(child,list):
                    l=_scalar(fields(child),"layer")
                    if l and l.value=="Edge.Cuts":
                        return False
        if not layer or layer.value!="Edge.Cuts":
            continue
        if _kind(row) in ("gr_line","gr_arc"):
            edges.append((xy(f,"start"),xy(f,"end"),xy(f,"mid") if _kind(row)=="gr_arc" else None))
        elif _kind(row)=="gr_rect":
            a,b=xy(f,"start"),xy(f,"end")
            v=[a,(a[0],b[1]),b,(b[0],a[1])]
            edges.extend((v[i],v[(i+1)%4],None) for i in range(4))
        else:
            return False
    if len(edges)<3:
        return False
    pending=edges[1:]; chain=[edges[0]]
    while pending:
        end=chain[-1][1]
        hits=[(i,e) for i,e in enumerate(pending) if end in e[:2]]
        if len(hits)!=1:
            return False
        i,e=hits[0];pending.pop(i)
        chain.append(e if e[0]==end else (e[1],e[0],e[2]))
    if chain[-1][1]!=chain[0][0] or len({e[0] for e in chain})!=len(chain):
        return False
    v=[e[0] for e in chain]
    signs=[cross(v[i-1],v[i],v[(i+1)%len(v)]) for i in range(len(v))]
    if all(x>=-1e-9 for x in signs) and any(x>1e-9 for x in signs):
        orient=1
    elif all(x<=1e-9 for x in signs) and any(x<-1e-9 for x in signs):
        orient=-1
    else:
        return False
    for a,b,mid in chain:
        if mid is not None and orient*cross(a,b,mid)>1e-9:
            return False  # inward bulge; chord is not conservative
        if orient*cross(a,b,point)<=1e-9:
            return False
    return True


def patch_text(original: bytes, plan: dict) -> bytes:
    text = original.decode("utf-8")
    records = []
    root = _atoms(text)
    _unique_target(root, plan["uuid"])
    for row in root[1:]:
        if not isinstance(row, list) or _kind(row) != "gr_text":
            continue
        fields = {}
        duplicate = False
        for child in row[2:]:
            if isinstance(child, Atom) and child.value == "locked":
                fields["locked"] = []
            elif isinstance(child, list) and _kind(child):
                k = _kind(child)
                duplicate |= k in fields
                fields[k] = child[1:]
        identifier = _scalar(fields, "uuid")
        if not identifier or identifier.value.lower() != plan["uuid"].lower():
            continue
        layer = _scalar(fields, "layer")
        lock = _scalar(fields, "locked")
        if duplicate or not layer or layer.value not in ("F.SilkS", "B.SilkS") or (
            "locked" in fields and (lock is None or lock.value != "no")
        ):
            raise KiCadError("仅允许移动未锁定的独立丝印文字")
        at = fields.get("at")
        if not isinstance(at, list) or len(at) not in (2,3) or not all(isinstance(x, Atom) for x in at):
            raise KiCadError("文字坐标记录无效")
        if any(not re.fullmatch(r"-?\d+(?:\.\d+)?", text[v.start:v.end]) for v in at[:2]):
            raise KiCadError("文字坐标不是明确的数字")
        records.append(at)
    if len(records) != 1:
        raise KiCadError("引擎对象不是唯一的独立板级文字")
    dx, dy = plan["dx_mm"], plan["dy_mm"]
    if (type(dx) is not int or type(dy) is not int or (dx,dy) not in
        ((1,0),(-1,0),(0,1),(0,-1),(2,0),(-2,0),(0,2),(0,-2))):
        raise KiCadError("文字移动超出有限候选范围")
    at = records[0]
    if not _inside_convex_outline(root,(float(at[0].value)+dx,float(at[1].value)+dy)):
        raise KiCadError("文字中心不能确认位于单一凸形板框内部，拒绝试修")
    # Edit from right to left so spans remain valid. Angle, layer and text
    # content stay byte-identical.
    for atom, offset in reversed(list(zip(at[:2], (dx,dy)))):
        if offset:
            text = text[:atom.start] + format(Decimal(atom.value)+offset, "f") + text[atom.end:]
    return text.encode("utf-8")


def _plan_key(plan: dict) -> tuple:
    return (plan["identity"], plan["uuid"], plan["kind"], plan.get("dx_mm"), plan.get("dy_mm"))


def patch_width(original: bytes, plan: dict) -> bytes:
    text = original.decode("utf-8")
    atom, actual = _route(text, plan["uuid"])
    reported = Decimal(plan["reported_actual_mm"])
    required = Decimal(plan["min_width_mm"])
    # KiCad's DRC text rounds actual widths. Refuse anything outside that
    # rounding interval or a value not currently below the rule minimum.
    tolerance = Decimal(1).scaleb(reported.as_tuple().exponent) / 2
    if abs(actual - reported) > tolerance or not Decimal(0) <= actual < required <= _MAX_WIDTH:
        raise KiCadError("当前线宽与引擎报告不符或超过自动试修上限")
    return (text[:atom.start] + format(required, "f") + text[atom.end:]).encode("utf-8")


def _counter(rows: list[dict]) -> Counter:
    return Counter(json.dumps(row, sort_keys=True, ensure_ascii=False) for row in rows)


def _guard(before: dict, after: dict, target: str | None = None) -> tuple[bool, str, dict]:
    delta = recheck(before, after)
    # No new/excluded/worsened observation, even existing issues may not change
    # their severity, measured description or object coordinates. Conservative
    # refusal is preferable to accepting a disguised regression.
    if delta["untracked"]["before"] or delta["untracked"]["after"]:
        return False, "存在无法稳定跟踪的引擎观察", delta
    if delta["new_observations"]:
        return False, "新增引擎观察", delta
    if not delta["netlist_unchanged"] or any(delta["route_record_changes"].values()):
        return False, "网表或走线网络记录出现变化", delta
    old = _counter(before["result"]["issues"])
    if _counter(delta["persisted_observations"]) - old:
        return False, "原有观察的明细发生变化，拒绝自动确认", delta
    if target is None:
        if delta["cleared_observations"]:
            return False, "基线副本观察不一致", delta
    elif (not any(r["identity"] == target for r in delta["cleared_observations"])
          or any(r["identity"] == target for r in after["result"]["issues"])):
        return False, "目标判词仍存在或无法证明消失", delta
    return True, "真实引擎复检通过本次候选门禁", delta


def _copy_project(source: Path, dest: Path, manifest: dict[str, str]) -> Path:
    for name in sorted(manifest):
        original = source.parent / name
        if not original.resolve().is_relative_to(source.parent) or original.is_symlink():
            raise KiCadError("工程文件引用外部路径或符号链接，拒绝自动试修")
        output = dest / name
        output.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(original, output)
    return dest / source.name


def repair(board: Path, out: Path, engine: str = "kicad-cli", max_attempts: int = 16, *, priority: dict | None = None, reverse=False, minimal=False) -> dict:
    """Run read-only checks, then modify only a newly-created disposable copy."""
    board = board.resolve()
    out = out.resolve()
    if out.is_relative_to(board.parent):
        raise KiCadError("试修输出目录必须位于工程目录外，避免覆盖或递归采集原工程")
    if type(max_attempts) is not int or not 1 <= max_attempts <= 32:
        raise KiCadError("max-attempts 必须在 1 到 32 之间")
    out.mkdir(parents=True, exist_ok=False)
    try:
        return _transaction(board, out, engine, max_attempts, priority, reverse, minimal)
    except (OSError, ValueError, TypeError, KeyError) as exc:
        for name in ("working", "candidate"):
            path = out / name
            if path.is_dir():
                shutil.rmtree(path)
        write_json_new(out / "failed.json", {"status":"discarded", "reason":str(exc),
                                             "original_not_written":True})
        raise


def priority_context(plan: dict) -> str:
    """Exact bounded action magnitude, not a learned electrical rule."""
    if plan["kind"]=="minimum_width":
        target=Decimal(str(plan["min_width_mm"]))
        if not target.is_finite() or not Decimal("0")<target<=_MAX_WIDTH:
            raise KiCadError("无效的线宽排序上下文")
        return "width_target_mm="+format(target.normalize(),"f")
    if plan["kind"]=="move_silk_text":
        x,y=plan["dx_mm"],plan["dy_mm"]
        if type(x) is not int or type(y) is not int or (x,y) not in ((1,0),(-1,0),(0,1),(0,-1),(2,0),(-2,0),(0,2),(0,-2)):
            raise KiCadError("无效的丝印排序上下文")
        return f"silk_offset_mm={x},{y}"
    raise KiCadError("未知排序上下文")


def _priority_weight(plan: dict, version: str, priority: dict | None) -> int:
    if not priority:
        return 0
    base=(version,plan["rule"],plan["kind"])
    # Backward compatibility for direct callers using three-field priorities.
    # The journal-backed Agent supplies ONLY exact context keys.
    try:
        context_key=(*base,priority_context(plan))
        weight=priority.get(context_key,priority.get(base,0))
    except (KeyError,KiCadError,InvalidOperation,TypeError,ValueError):
        weight=priority.get(base,0)
    return weight if type(weight) is int and weight in (-1,0,1) else 0


def order_plans(pending: list[dict], version: str, priority: dict | None) -> list[dict]:
    """Reorder only already-permitted proposals; history cannot create a plan."""
    if not priority:
        return list(pending)
    return sorted(pending,key=lambda plan:_priority_weight(plan,version,priority))

def change_size(plan):
    """Prefer the smallest displacement or width increase, in mm."""
    if plan["kind"] == "minimum_width":
        return Decimal(plan["min_width_mm"]) - Decimal(plan["reported_actual_mm"])
    return Decimal(abs(plan["dx_mm"]) + abs(plan["dy_mm"]))


def _transaction(board: Path, out: Path, engine: str, max_attempts: int, priority: dict | None = None, reverse=False, minimal=False) -> dict:
    source_manifest = _manifest(board)
    before = collect(board, engine)
    if before["project_files"] != source_manifest:
        raise KiCadError("原工程检查期间发生变化")
    write_json_new(out / "source-check.json", before)
    draft = _copy_project(board, out / "working", source_manifest)
    current = collect(draft, engine)
    if current["project_files"] != source_manifest:
        raise KiCadError("副本内容与原工程不一致")
    ok, reason, delta = _guard(before, current)
    write_json_new(out / "copy-baseline-diff.json", delta)
    if not ok:
        raise KiCadError(f"副本基线无法验证：{reason}")
    write_json_new(out / "initial.json", current)
    attempted: set[tuple] = set()
    attempts = []
    for i in range(max_attempts):
        pending = [p for p in plans(current) if _plan_key(p) not in attempted]
        if not pending:
            break
        # Optional evidence-derived ORDERING only.
        ordered = order_plans(pending, current["engine_version"], priority)
        plan = min(ordered, key=change_size) if minimal else ordered[-1 if reverse else 0]
        attempted.add(_plan_key(plan))
        original = draft.read_bytes()
        attempt = {"plan": plan, "status": "skipped", "before_sha256": current["sha256"],
                   "ordering":{"context":priority_context(plan),
                               "history_weight":_priority_weight(plan,current["engine_version"],priority),
                               "baseline_index":pending.index(plan),"eligible_count":len(pending),
                               "scope":"recorded_order_only_not_acceptance_evidence"}}
        attempts.append(attempt)
        try:
            modified = patch_width(original, plan) if plan["kind"] == "minimum_width" else patch_text(original, plan)
        except (ValueError, UnicodeError, InvalidOperation) as exc:
            attempt["reason"] = str(exc)
            continue
        draft.write_bytes(modified)
        try:
            after = collect(draft, engine)
            if draft.read_bytes() != modified:
                raise KiCadError("引擎检查期间副本文件发生额外变化")
            baseline_files = {k:v for k,v in current["project_files"].items() if k != draft.name}
            if baseline_files != {k:v for k,v in after["project_files"].items() if k != draft.name}:
                raise KiCadError("除目标 PCB 外工程文件发生变化")
            ok, reason, delta = _guard(current, after, plan["identity"])
            write_json_new(out / f"attempt-{i:02d}-check.json", after)
            write_json_new(out / f"attempt-{i:02d}-diff.json", delta)
        except (ValueError, OSError, TypeError, KeyError) as exc:
            ok, reason = False, str(exc)
        if ok:
            attempt["status"] = "accepted_candidate"
            attempt["reason"] = reason
            attempt["after_sha256"] = after["sha256"]
            current = after
            continue
        # The original design is untouched; the tentative candidate must be
        # rolled back and independently rechecked before another attempt.
        draft.write_bytes(original)
        rollback = collect(draft, engine)
        rollback_ok, rollback_reason, rollback_delta = _guard(current, rollback)
        write_json_new(out / f"attempt-{i:02d}-rollback.json", rollback)
        write_json_new(out / f"attempt-{i:02d}-rollback-diff.json", rollback_delta)
        if not rollback_ok or rollback["project_files"] != current["project_files"]:
            raise KiCadError(f"回滚未核验：{rollback_reason}")
        attempt.update(status="rolled_back", reason=reason, rollback_sha256=rollback["sha256"])
        current = rollback
    if _manifest(board) != source_manifest:
        raise KiCadError("原工程检查结果已失效：原工程发生变化")
    # Candidate evidence is the result of the final actual engine check.
    write_json_new(out / "final.json", current)
    candidate = out / "candidate"
    draft.parent.rename(candidate)
    report = {"schema": SCHEMA, "candidate": str(Path("candidate") / board.name), "attempts": attempts,
              "accepted_count": sum(a["status"] == "accepted_candidate" for a in attempts),
              "rolled_back_count": sum(a["status"] == "rolled_back" for a in attempts),
              "source_unchanged": True, "history_priority_ordering": bool(priority),
              "remaining_engine_observations": len(current["result"]["issues"]),
              "remaining_eligible": len(plans(current)),
              "before_sha256": before["sha256"], "final_sha256": current["sha256"],
              "limits": ["仅明确线宽违规或独立板级丝印文字位置试修；拒绝改网、改走线路径、器件、文字内容、规则或原工程。",
                         "通过复检只代表记录的引擎观察未恶化，不代表原理图设计意图、阻抗、仿真或制造安全已验证。",
                         "结果为待工程师确认的副本，绝不自动覆盖或投产原设计。"]}
    write_json_new(out / "repair.json", report)
    return report
