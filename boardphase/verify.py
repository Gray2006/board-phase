"""离线核验：不连网、不装 EDA，重放一次诊断并判断证据包有没有被动过。

它验什么、不验什么
------------------
验的是「这份证据包描述的判定过程，能不能被独立复现」。做法是：从包里取出材料
与视角集，本地重跑一遍规则格子，把得到的读数与包里存的读数逐位比较。

**不验**「结论对不对」——闪不闪、该不该报警，那是工程师的判断。工具只负责说明
「这份记录确实是按这套规则算出来的，没被改过」。

篡改检测
--------
包内任何字段被改动，都会落在三处之一：
1. 材料被改 → 材料哈希对不上（先发现）
2. 读数被改 → 重放出的读数与包内读数逐位不等
3. 结论被改 → 从重放出的读数重新合并，与包内结论不等

所以定位能具体到「第几条读数、哪个字段」，而不是笼统说「签名无效」。
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from agh.hive import Frame, GestaltReading, HiveConfig, merge_readings, run_hive_chain

from .frames import BOARD_FRAMES
from .workers import BoardRuleWorker


VERIFIED = "VERIFIED"
TAMPERED = "TAMPERED"
UNSUPPORTED = "UNSUPPORTED"


@dataclass
class Mismatch:
    """一处具体的不一致。带位置，能直接指给人看。"""

    where: str
    """material / readings[i].figure / diagnosis.contested …"""
    expected: Any
    actual: Any

    def as_dict(self) -> dict[str, Any]:
        return {"where": self.where, "expected": self.expected, "actual": self.actual}

    def render(self) -> str:
        return f"  {self.where}\n    期望 {self.expected!r}\n    实际 {self.actual!r}"


@dataclass
class VerifyResult:
    status: str
    mismatches: list[Mismatch] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    sha256_ok: bool = False
    readings_replayed: int = 0

    @property
    def ok(self) -> bool:
        return self.status == VERIFIED

    def render(self) -> str:
        lines: list[str] = [f"核验结论：{self.status}"]
        lines.append(f"  材料哈希一致：{'是' if self.sha256_ok else '否'}")
        lines.append(f"  重放读数：{self.readings_replayed} 条")
        if self.mismatches:
            lines.append(f"  不一致：{len(self.mismatches)} 处")
            for mismatch in self.mismatches:
                lines.append(mismatch.render())
        for note in self.notes:
            lines.append(f"  说明：{note}")
        return "\n".join(lines)

    def as_dict(self) -> dict[str, Any]:
        return {
            "status": self.status,
            "sha256_ok": self.sha256_ok,
            "readings_replayed": self.readings_replayed,
            "mismatches": [m.as_dict() for m in self.mismatches],
            "notes": self.notes,
        }


def _sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def verify_evidence(payload: dict[str, Any] | str | Path) -> VerifyResult:
    """核验一个证据包。传 dict、JSON 字符串或文件路径都行。"""
    if isinstance(payload, Path):
        payload = payload.read_text(encoding="utf-8-sig")
    if isinstance(payload, str):
        try:
            payload = json.loads(payload)
        except json.JSONDecodeError as exc:
            return VerifyResult(status=TAMPERED, notes=[f"不是合法 JSON：{exc}"])

    if not isinstance(payload, dict):
        return VerifyResult(status=TAMPERED, notes=["证据包顶层不是对象"])

    schema = payload.get("schema")
    if schema != "boardphase.evidence/1":
        return VerifyResult(
            status=UNSUPPORTED,
            notes=[f"不认识的证据格式 {schema!r}，本工具只验 boardphase.evidence/1"],
        )

    result = VerifyResult(status=VERIFIED)
    material = payload.get("material")
    if not isinstance(material, str):
        result.mismatches.append(Mismatch("material", "字符串", type(material).__name__))
        result.status = TAMPERED
        return result

    stored_hash = str(payload.get("material_sha256", ""))
    actual_hash = _sha256(material)
    result.sha256_ok = stored_hash == actual_hash
    if not result.sha256_ok:
        result.mismatches.append(Mismatch("material_sha256", stored_hash, actual_hash))
        result.status = TAMPERED
        # 材料都改了，后面的重放没有意义，直接返回。
        return result

    config = payload.get("config") or {}
    max_rounds = int(config.get("max_rounds", 3))
    frames = _frames_from(payload, result)
    if frames is None:
        result.status = TAMPERED
        return result

    worker_kind = str(config.get("worker", "rule"))

    if worker_kind == "llm":
        # 模型格子：不重跑模型，用落盘回答回放。模型输出不确定，重跑必然不同，
        # 那样核验永远红——比对「落盘内容能否重放出同一份读数」才有意义。
        return _verify_llm(payload, material, frames, max_rounds, result)

    report = run_hive_chain(
        material,
        [BoardRuleWorker(name="rule")],
        frames=frames,
        cfg=HiveConfig(max_rounds=max_rounds),
    )

    replay_readings = [_normalize(r.as_dict()) for rnd in report.rounds for r in rnd.readings]
    stored_readings = payload.get("readings")
    result.readings_replayed = len(replay_readings)

    if not isinstance(stored_readings, list):
        result.mismatches.append(Mismatch("readings", "数组", type(stored_readings).__name__))
        result.status = TAMPERED
        return result

    if len(stored_readings) != len(replay_readings):
        result.mismatches.append(
            Mismatch("readings.length", len(replay_readings), len(stored_readings))
        )
        result.status = TAMPERED

    for index, expected in enumerate(replay_readings):
        if index >= len(stored_readings):
            break
        actual = stored_readings[index]
        diff = _diff_reading(expected, actual, index)
        if diff is not None:
            result.mismatches.append(diff)
            result.status = TAMPERED

    # 结论层：从重放出的读数重新合并，比对包内结论。
    final = report.final
    diagnosis = payload.get("diagnosis") or {}
    for key, replayed in (
        ("agreed_figure", list(final.agreed_figure)),
        ("contested", list(final.contested)),
        ("open_gaps", list(final.open_gaps)),
        ("supported", list(final.supported)),
    ):
        stored = diagnosis.get(key)
        if stored is not None and list(stored) != replayed:
            result.mismatches.append(
                Mismatch(f"diagnosis.{key}", sorted(replayed), sorted(stored))
            )
            result.status = TAMPERED

    if result.status == VERIFIED:
        result.notes.append("材料、逐格读数、合并结论三层都一致")
    return result


def _frames_from(payload: dict[str, Any], result: VerifyResult) -> list[Frame] | None:
    """从证据包里还原视角集。

    包里存视角是为了让「当时用的是哪五个视角」也被固定住：换了视角集，
    重放结果必然不同，这本身就是一种篡改。视角必须能在当前代码里找到同名项，
    找不到就说明包比代码新或旧，不能验，报 UNSUPPORTED 而不是假装通过。
    """
    stored = payload.get("frames")
    if not isinstance(stored, list) or not stored:
        result.mismatches.append(Mismatch("frames", "非空数组", stored))
        return None

    known = {f.name: f for f in BOARD_FRAMES}
    frames: list[Frame] = []
    for index, entry in enumerate(stored):
        if not isinstance(entry, dict):
            result.mismatches.append(Mismatch(f"frames[{index}]", "对象", type(entry).__name__))
            return None
        name = str(entry.get("name", ""))
        frame = known.get(name)
        if frame is None:
            result.status = UNSUPPORTED
            result.notes.append(f"视角 {name!r} 不在当前代码里，无法重放")
            return None
        frames.append(frame)
    return frames


def _verify_llm(
    payload: dict[str, Any],
    material: str,
    frames: list[Frame],
    max_rounds: int,
    result: VerifyResult,
) -> VerifyResult:
    """核验模型格子的证据包：用落盘回答回放，比对读数与结论。

    这里**不调模型**。验的是「这份记录里的提示词与回答，能不能重放出包内那批读数」。
    有人改了回答 → 重放出的读数变了 → 抓得到。有人改了读数 → 同样抓得到。

    包里的 `llm_calls` 若缺失，说明这不是一份合法的 LLM 证据包，直接判篡改。
    """
    from .llm import LlmCall, LlmError, make_llm_arm

    raw_calls = payload.get("llm_calls")
    if not isinstance(raw_calls, list) or not raw_calls:
        result.mismatches.append(Mismatch("llm_calls", "非空数组", type(raw_calls).__name__))
        result.status = TAMPERED
        return result

    try:
        calls = [LlmCall.from_dict(c) for c in raw_calls if isinstance(c, dict)]
    except (TypeError, ValueError) as exc:
        result.mismatches.append(Mismatch("llm_calls", "可解析", str(exc)))
        result.status = TAMPERED
        return result

    if len(calls) != len(raw_calls):
        result.mismatches.append(Mismatch("llm_calls", len(raw_calls), len(calls)))
        result.status = TAMPERED

    # 先校验每次调用的提示词哈希。这是回放拦不住的一类篡改：
    # 只改提示词、保留回答，回放照样得到同一批读数（因为回答没变），但这份证据
    # 记录的其实是「另一个问题」的答案。不校验提示词，这种改动能整包混过去。
    for index, call in enumerate(calls):
        actual = _sha256(call.prompt)
        if call.prompt_sha256 != actual:
            result.mismatches.append(
                Mismatch(f"llm_calls[{index}].prompt_sha256", actual, call.prompt_sha256)
            )
            result.status = TAMPERED

    if result.status == TAMPERED:
        return result

    workers, recorder = make_llm_arm(None, replay=calls)
    try:
        report = run_hive_chain(
            material,
            workers,
            frames=frames,
            cfg=HiveConfig(max_rounds=max_rounds),
        )
    except LlmError as exc:
        # 回放错位（提示词对不上）或回答不够用，都说明包内记录不足以重现结果。
        result.mismatches.append(Mismatch("llm_calls.replay", "可重放", str(exc)))
        result.status = TAMPERED
        return result

    replay_readings = [_normalize(r.as_dict()) for rnd in report.rounds for r in rnd.readings]
    stored_readings = payload.get("readings")
    result.readings_replayed = len(replay_readings)

    if not isinstance(stored_readings, list):
        result.mismatches.append(Mismatch("readings", "数组", type(stored_readings).__name__))
        result.status = TAMPERED
        return result

    if len(stored_readings) != len(replay_readings):
        result.mismatches.append(
            Mismatch("readings.length", len(replay_readings), len(stored_readings))
        )
        result.status = TAMPERED

    for index, expected in enumerate(replay_readings):
        if index >= len(stored_readings):
            break
        diff = _diff_reading(expected, stored_readings[index], index)
        if diff is not None:
            result.mismatches.append(diff)
            result.status = TAMPERED

    final = report.final
    diagnosis = payload.get("diagnosis") or {}
    for key, replayed in (
        ("agreed_figure", list(final.agreed_figure)),
        ("contested", list(final.contested)),
        ("open_gaps", list(final.open_gaps)),
        ("supported", list(final.supported)),
    ):
        stored = diagnosis.get(key)
        if stored is not None and list(stored) != replayed:
            result.mismatches.append(
                Mismatch(f"diagnosis.{key}", sorted(replayed), sorted(stored))
            )
            result.status = TAMPERED

    if result.status == VERIFIED:
        result.notes.append(
            f"用落盘的 {len(calls)} 次模型回答回放，未调用模型；"
            "材料、逐格读数、合并结论三层都一致"
        )
    return result


def _normalize(value: dict[str, Any]) -> dict[str, Any]:
    """把读数折成可比较的形态。

    `as_dict` 已经把元组转成列表并做了 round，这里只补 `frame` 的轮次后缀：
    链条每轮会改名成 `proximity#r1`，重放时同样会加，但为了比对稳定统一去掉。
    """
    out = dict(value)
    frame = str(out.get("frame", ""))
    if "#r" in frame:
        out["frame"] = frame.split("#r", 1)[0]
    return out


_FLOAT_TOLERANCE = 1e-6


def _diff_reading(expected: dict[str, Any], actual: Any, index: int) -> Mismatch | None:
    if not isinstance(actual, dict):
        return Mismatch(f"readings[{index}]", "对象", type(actual).__name__)
    actual_n = _normalize(actual)

    for key in ("cell", "frame", "principle", "figure", "ground", "gaps", "features", "summary"):
        want = expected.get(key, [] if key in ("figure", "ground", "gaps", "features") else "")
        got = actual_n.get(key, [] if key in ("figure", "ground", "gaps", "features") else "")
        if list(want) != list(got) if isinstance(want, (list, tuple)) else want != got:
            return Mismatch(f"readings[{index}].{key}", want, got)

    want_closure = float(expected.get("closure", 0.0))
    got_closure = float(actual_n.get("closure", 0.0))
    if abs(want_closure - got_closure) > _FLOAT_TOLERANCE:
        return Mismatch(f"readings[{index}].closure", want_closure, got_closure)

    return None
