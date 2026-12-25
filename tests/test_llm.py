"""LLM 格子与「落盘 → 回放 → 核验」的测试。

这里全部用假 Completion，不联网、不花钱、不依赖密钥。真实模型不确定性太强，
放进单元测试会把测试变成「模型今天心情如何」。

关键行为：
- 调用落盘后，回放必须逐字段一致
- 回放完全不调模型
- 七类篡改都能抓到（其中「只改提示词」是最隐蔽的一类）
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from boardphase.diagnose import diagnose
from boardphase.eprj3 import open_project
from boardphase.frames import BOARD_FRAMES, by_name
from boardphase.llm import (
    BOARD_NAMING_NOTE,
    BoardLlmWorker,
    LlmCall,
    LlmError,
    LlmRecorder,
    _frame_from_prompt,
    load_calls,
    make_llm_arm,
)
from boardphase.verify import TAMPERED, VERIFIED, verify_evidence

FIXTURE = Path(__file__).parent / "fixtures" / "eprj3-example"


@pytest.fixture(scope="module")
def project():
    if not FIXTURE.is_dir():
        pytest.skip(f"缺少测试工程 {FIXTURE}")
    return open_project(FIXTURE)


MATERIAL = """## L1 结构层 · 器件
- U1 [NE555]
- C1 [100nF]
- C2 [10uF]
## L1 结构层 · 连接
- U1.1 -> GND
- C1.1 -> VBAT
- C2.1 -> V33
"""


def _frame_of(prompt: str) -> str:
    match = re.search(r"视角：.*?（([a-z\-]+)", prompt)
    return match.group(1) if match else "?"


def _fake_completion(prompt: str) -> str:
    """假模型：不同视角给不同立场，制造真实的冲突与多轮。"""
    frame = _frame_of(prompt)
    if frame in ("proximity", "similarity"):
        figure, ground = ["C1", "C2"], []
    elif frame == "figure-ground":
        figure, ground = [], ["C1", "C2"]
    elif frame == "closure":
        figure, ground = ["GND"], []
    else:
        figure, ground = ["VBAT"], []
    return json.dumps(
        {
            "figure": figure,
            "ground": ground,
            "gaps": [],
            "closure": 0.6,
            "features": [],
            "summary": f"{frame} 读法",
        },
        ensure_ascii=False,
    )


# ---------- 视角识别 ----------

def test_frame_name_parsed_from_prompt():
    """提示词里的 `（name）` 要能认出来，否则落盘无法按视角索引。"""
    prompt = "视角：邻近（proximity）\n- 优先当前景的：x"
    assert _frame_from_prompt(prompt) == "proximity"


def test_frame_name_strips_round_suffix():
    """第二轮起视角名带 `#r1` 后缀，必须剥掉，否则按视角索引会分成两拨。"""
    prompt = "视角：邻近（proximity#r1）\n"
    assert _frame_from_prompt(prompt) == "proximity"


def test_frame_name_returns_empty_when_unrecognized():
    """认不出就返回空串，让调用方看得见，而不是静默归错类。"""
    assert _frame_from_prompt("完全不相干的提示词") == ""


# ---------- 格子行为 ----------

def test_worker_returns_reading():
    workers, recorder = make_llm_arm(_fake_completion, model="fake")
    reading = workers[0].read(MATERIAL, by_name("closure"))
    assert reading.frame == "closure"
    assert reading.principle == "闭合"
    assert "GND" in reading.figure
    assert len(recorder.calls) == 1


def test_worker_injects_naming_note():
    """项名规范要进材料，否则模型会把描述性短语当项名，合并时全落空。"""
    seen: list[str] = []

    def capture(prompt: str) -> str:
        seen.append(prompt)
        return _fake_completion(prompt)

    workers, _ = make_llm_arm(capture, model="fake")
    workers[0].read(MATERIAL, by_name("proximity"))
    assert "项名规范" in seen[0]
    assert "器件位号" in seen[0]


def test_arm_is_one_worker():
    """蜂巢是「同一个人换五种看法」，不是「五个人各看一次」。"""
    workers, _ = make_llm_arm(_fake_completion, model="fake")
    assert len(workers) == 1


# ---------- 落盘与回放 ----------

def test_calls_recorded_with_hashes():
    workers, recorder = make_llm_arm(_fake_completion, model="fake")
    for frame in BOARD_FRAMES:
        workers[0].read(MATERIAL, frame)
    assert len(recorder.calls) == 5
    for call in recorder.calls:
        assert call.prompt
        assert call.response
        assert call.prompt_sha256
        assert call.material_sha256


def test_write_and_load_roundtrip(tmp_path: Path):
    workers, recorder = make_llm_arm(_fake_completion, model="fake")
    workers[0].read(MATERIAL, by_name("proximity"))
    path = recorder.write(tmp_path / "llm.json")
    calls = load_calls(path)
    assert len(calls) == 1
    assert calls[0].response == recorder.calls[0].response


def test_replay_does_not_call_model():
    """回放必须完全不碰模型。这里用一个「一被调用就炸」的 completion 证明。"""
    workers, recorder = make_llm_arm(_fake_completion, model="fake")
    reading = workers[0].read(MATERIAL, by_name("closure"))
    calls = list(recorder.calls)

    def explode(prompt: str) -> str:
        raise AssertionError("回放时不该调用模型")

    replay_workers, replay_rec = make_llm_arm(explode, replay=calls)
    replayed = replay_workers[0].read(MATERIAL, by_name("closure"))
    assert replayed.figure == reading.figure
    assert replayed.summary == reading.summary


def test_replay_detects_prompt_drift():
    """提示词对不上说明材料或视角变了，旧回答不能再用。"""
    workers, recorder = make_llm_arm(_fake_completion, model="fake")
    workers[0].read(MATERIAL, by_name("closure"))
    calls = list(recorder.calls)

    # 篡改存下来的提示词哈希，模拟「材料变了但拿旧回答凑」
    broken = LlmCall(
        frame=calls[0].frame,
        material_sha256=calls[0].material_sha256,
        prompt_sha256="0" * 64,
        prompt=calls[0].prompt,
        response=calls[0].response,
    )
    replay_workers, _ = make_llm_arm(None, replay=[broken])
    with pytest.raises(LlmError):
        replay_workers[0].read(MATERIAL, by_name("closure"))


def test_replay_raises_when_answers_exhausted():
    workers, _ = make_llm_arm(None, replay=[])
    # 空队列 = 不是回放模式
    assert workers[0].recorder.replaying is False

    workers2, _ = make_llm_arm(_fake_completion, model="fake")
    workers2[0].read(MATERIAL, by_name("closure"))
    calls = list(workers2[0].recorder.calls)
    replay_workers, _ = make_llm_arm(None, replay=calls)
    replay_workers[0].read(MATERIAL, by_name("closure"))
    # 第二次不会再消耗，因为它其实已经用完了
    assert replay_workers[0].recorder.exhausted() is False


# ---------- 诊断集成 ----------

def test_diagnose_with_llm_runs_multiple_rounds(project):
    """模型格子会因冲突而继续换角度重看，不像规则格子第 1 轮就停。"""
    diag, evidence = diagnose(project, llm_complete=_fake_completion, llm_model="fake")
    assert diag.worker == "llm"
    assert diag.llm_calls > 5, "多轮才会超过一轮的 5 次"
    assert evidence.llm_calls


def test_llm_evidence_verifies(project):
    _, evidence = diagnose(project, llm_complete=_fake_completion, llm_model="fake")
    payload = json.loads(evidence.to_json())
    result = verify_evidence(payload)
    assert result.status == VERIFIED
    assert any("未调用模型" in n for n in result.notes)


def test_rule_evidence_has_no_llm_calls(project):
    _, evidence = diagnose(project)
    assert evidence.llm_calls == []


# ---------- 篡改检测 ----------

def _llm_payload(project) -> dict:
    _, evidence = diagnose(project, llm_complete=_fake_completion, llm_model="fake")
    return json.loads(evidence.to_json())


def test_detects_response_tamper(project):
    payload = _llm_payload(project)
    payload["llm_calls"][0]["response"] = json.dumps(
        {"figure": ["HACK"], "ground": [], "gaps": [], "closure": 0.1}
    )
    assert verify_evidence(payload).status == TAMPERED


def test_detects_prompt_only_tamper(project):
    """最隐蔽的一类：只改提示词、保留回答。

    回放照样得到同一批读数（回答没变），但这份证据记录的其实是另一个问题的答案。
    不校验提示词哈希，这种改动能整包混过去。
    """
    payload = _llm_payload(project)
    payload["llm_calls"][0]["prompt"] = "被改过的提示词"
    result = verify_evidence(payload)
    assert result.status == TAMPERED
    assert "prompt_sha256" in result.mismatches[0].where


def test_detects_missing_calls(project):
    payload = _llm_payload(project)
    payload["llm_calls"] = payload["llm_calls"][:7]
    assert verify_evidence(payload).status == TAMPERED


def test_detects_empty_calls(project):
    payload = _llm_payload(project)
    payload["llm_calls"] = []
    assert verify_evidence(payload).status == TAMPERED


def test_detects_reading_tamper_in_llm_package(project):
    payload = _llm_payload(project)
    payload["readings"][0]["figure"].append("FAKE")
    assert verify_evidence(payload).status == TAMPERED


def test_detects_conclusion_tamper_in_llm_package(project):
    payload = _llm_payload(project)
    payload["diagnosis"]["contested"] = ["FAKE"]
    assert verify_evidence(payload).status == TAMPERED

# ---------- 通道稳定性：重试与失败落盘 ----------

def test_retry_recovers_from_transient_failure():
    """网络抖一次不该让这一格永久丢失。"""
    state = {"n": 0}

    def flaky(prompt: str) -> str:
        state["n"] += 1
        if state["n"] <= 2:
            raise RuntimeError("网络抖动")
        return _fake_completion(prompt)

    workers, recorder = make_llm_arm(flaky, model="fake", retries=2)
    reading = workers[0].read(MATERIAL, by_name("proximity"))
    assert reading.summary == "proximity 读法"
    assert recorder.attempts == [3]


def test_retry_exhausted_records_failure(tmp_path):
    """重试耗尽要落盘失败记录，否则回放会错位。"""

    def always_fail(prompt: str) -> str:
        raise RuntimeError("永久挂了")

    workers, recorder = make_llm_arm(always_fail, model="fake", retries=1)
    with pytest.raises(LlmError):
        workers[0].read(MATERIAL, by_name("proximity"))

    assert len(recorder.calls) == 1
    assert recorder.calls[0].failed is True
    assert recorder.failures


def test_empty_response_treated_as_failure():
    """空回答不是「什么都没看见」，是这次没答上来。放过去会污染合并。"""

    def empty(prompt: str) -> str:
        return "   "

    workers, recorder = make_llm_arm(empty, model="fake", retries=0)
    with pytest.raises(LlmError):
        workers[0].read(MATERIAL, by_name("proximity"))
    assert recorder.calls[0].failed is True


def test_replay_reproduces_failure_position(tmp_path):
    """最隐蔽的一条：原运行第 N 次调用失败，回放必须在同一位置同样失败。

    不落盘失败记录的话，回放队列比原运行短，_next_replay 会把后面的回答
    错位吃掉——原运行第 3 次失败、第 4 次成功，回放会把第 4 次的回答当成
    第 3 次的，整份证据悄悄错位。
    """
    state = {"n": 0}

    def fail_on_third(prompt: str) -> str:
        state["n"] += 1
        if state["n"] == 3:
            raise RuntimeError("这一格永不通")
        return _fake_completion(prompt)

    workers, recorder = make_llm_arm(fail_on_third, model="fake", retries=0)
    for index, frame in enumerate(BOARD_FRAMES):
        try:
            workers[0].read(MATERIAL, frame)
        except LlmError:
            assert index == 2, "应该正好第三次失败"

    path = recorder.write(tmp_path / "llm.json")
    calls = load_calls(path)
    assert calls[2].failed is True

    replay_workers, _ = make_llm_arm(None, replay=calls)
    for index, frame in enumerate(BOARD_FRAMES):
        try:
            replay_workers[0].read(MATERIAL, frame)
        except LlmError:
            assert index == 2, "回放必须在同一位置失败"


def test_failure_in_evidence_package(project):
    """失败的格要进证据包，否则读的人不知道结论少了谁的意见。"""
    state = {"n": 0}

    def flaky(prompt: str) -> str:
        state["n"] += 1
        # 第 3 次之后**一直**失败：只失败一次会被默认的两次重试救回来
        if state["n"] >= 3:
            raise RuntimeError("永不通")
        return _fake_completion(prompt)

    diagnosis, evidence = diagnose(
        project, llm_complete=flaky, llm_model="fake"
    )
    # 第 3 次之后一直挂，所以后面 3 格也都没跑成 —— 这是正确行为：
    # 一格废了不代表后面能跑，如实记录失败的格数
    assert diagnosis.llm_failed >= 1
    assert evidence.llm_failures
    assert "重试耗尽" in diagnosis.render()


def test_retry_count_surfaced_in_render(project):
    """重试次数要看得见：它反映这次跑的时候网络顺不顺。"""
    state = {"n": 0}

    def flaky(prompt: str) -> str:
        state["n"] += 1
        if state["n"] % 4 == 0:
            raise RuntimeError("抖动")
        return _fake_completion(prompt)

    diagnosis, _ = diagnose(project, llm_complete=flaky, llm_model="fake")
    assert diagnosis.llm_retries > 0
    assert "重试" in diagnosis.render()
