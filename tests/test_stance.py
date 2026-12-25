"""冲突对立场的可读解释。

「冲突对」是这个项目的核心主张之一，但只报一个元件名等于没说——用户看见
`C1`，既不知道该去看它的什么，也没法判断这个冲突是不是真有意义。

必须说清「谁把它当前景、谁把它当背景」。
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from boardphase.diagnose import Diagnosis, _contested_stance


def _reading(frame: str, figure=(), ground=()):
    return SimpleNamespace(frame=frame, figure=list(figure), ground=list(ground))


def _report(*readings):
    return SimpleNamespace(rounds=[SimpleNamespace(readings=list(readings))])


# ---------- 立场提取 ----------

def test_extracts_both_sides():
    report = _report(
        _reading("proximity#r2", figure=["C1", "GND"]),
        _reading("figure-ground#r2", figure=["U1"], ground=["C1"]),
    )
    stance = _contested_stance(report, ["C1"])
    assert stance["C1"]["figure"] == ["proximity"]
    assert stance["C1"]["ground"] == ["figure-ground"]


def test_strips_round_suffix():
    """`#r2` 是内部编号，不该出现在给人看的输出里。"""
    report = _report(
        _reading("proximity#r2", figure=["C1"]),
        _reading("closure#r3", ground=["C1"]),
    )
    stance = _contested_stance(report, ["C1"])
    assert stance["C1"]["figure"] == ["proximity"]
    assert stance["C1"]["ground"] == ["closure"]


def test_ignores_self_contradicting_frame():
    """一个视角自己把某项同时列进 figure 和 ground 时，两边都不记。

    实测 figure-ground 视角对 555 板的 J1 就是这样。若照收，输出会变成
    「figure-ground 当前景，figure-ground 当背景」——一句自相矛盾的话。
    立场不清楚的视角不该拿来当证据。
    """
    report = _report(
        _reading("figure-ground#r2", figure=["J1", "U1"], ground=["J1", "C1"]),
        _reading("proximity#r2", figure=["J1", "C1"]),
    )
    stance = _contested_stance(_report_collapsed(report), ["J1", "C1"])
    # J1: figure-ground 自相矛盾被丢掉，只剩 proximity 当前景 → 没有分歧
    assert "J1" not in stance
    # C1: proximity 前景、figure-ground 背景 → 真分歧
    assert stance["C1"]["figure"] == ["proximity"]
    assert stance["C1"]["ground"] == ["figure-ground"]


def _report_collapsed(report):
    """把同一视角的两条读数合成一条，模拟真实 readings 的结构。"""
    return SimpleNamespace(
        rounds=[
            SimpleNamespace(
                readings=[
                    _reading("figure-ground#r2", figure=["J1", "U1"], ground=["J1", "C1"]),
                    _reading("proximity#r2", figure=["J1", "C1"]),
                ]
            )
        ]
    )


def test_drops_items_without_both_sides():
    """只有一边的项不算分歧，不能渲染成半句话。"""
    report = _report(
        _reading("proximity#r2", figure=["R1"]),
        _reading("closure#r2", figure=["R1"]),
    )
    assert _contested_stance(report, ["R1"]) == {}


def test_empty_inputs():
    assert _contested_stance(_report(), ["C1"]) == {}
    assert _contested_stance(SimpleNamespace(rounds=[]), ["C1"]) == {}


def test_only_last_round_counts():
    """用最后一轮，否则会得到「某一轮曾这么看」，与最终结论对不上。"""
    report = SimpleNamespace(
        rounds=[
            SimpleNamespace(readings=[_reading("proximity", figure=["C1"])]),
            SimpleNamespace(
                readings=[
                    _reading("proximity", figure=["C1"]),
                    _reading("closure", ground=["C1"]),
                ]
            ),
        ]
    )
    stance = _contested_stance(report, ["C1"])
    assert stance["C1"]["figure"] == ["proximity"]
    assert stance["C1"]["ground"] == ["closure"]


# ---------- 渲染 ----------

def test_render_names_both_sides():
    diagnosis = Diagnosis(
        project="x",
        counts={},
        contested=("C1",),
        contested_stance={"C1": {"figure": ["proximity"], "ground": ["figure-ground"]}},
    )
    rendering = diagnosis.render()
    assert "proximity 当前景" in rendering
    assert "figure-ground 当背景" in rendering


def test_render_silent_without_stance():
    """没有立场数据就只报名字，不编一句「多个视角看法不同」的空话。"""
    diagnosis = Diagnosis(project="x", counts={}, contested=("J1",))
    rendering = diagnosis.render()
    assert "J1" in rendering
    assert "当前景" not in rendering


def test_stance_suffix_empty_when_incomplete():
    diagnosis = Diagnosis(
        project="x", counts={}, contested=("C1",),
        contested_stance={"C1": {"figure": ["proximity"], "ground": []}},
    )
    assert diagnosis._stance_suffix("C1") == ""


def test_stance_suffix_for_unknown_item():
    diagnosis = Diagnosis(project="x", counts={})
    assert diagnosis._stance_suffix("不存在") == ""


# ---------- 未达门槛的缺口 ----------

def test_minority_gaps_keeps_losers():
    """落选的缺口要能端出来，附上谁提的。

    缺口按字符串严格相等计票。五个视角各说各话时，同一件事被两种措辞说出
    就拆成两票，谁都不够过半。`open_gaps` 于是恒为空——而这个「空」不是
    板上没缺口，是计票方式决定的。
    """
    from boardphase.diagnose import _minority_gaps

    report = _report(
        _reading("similarity#r2", figure=[], ground=[]),
        _reading("continuity#r2"),
    )
    # 手工塞 gaps
    report.rounds[-1].readings[0].gaps = ["1 个器件只接一个网络：U6"]
    report.rounds[-1].readings[1].gaps = ["12 个点对点网络：BOOT1"]

    result = _minority_gaps(report, open_gaps=[])
    assert len(result) == 2
    texts = {gap for gap, _ in result}
    assert "1 个器件只接一个网络：U6" in texts


def test_minority_gaps_excludes_accepted():
    """已经进 open_gaps 的不重复报。"""
    from boardphase.diagnose import _minority_gaps

    report = _report(_reading("closure#r2"))
    report.rounds[-1].readings[0].gaps = ["叠层矛盾"]

    assert _minority_gaps(report, open_gaps=["叠层矛盾"]) == ()


def test_minority_gaps_ranks_shared_first():
    """两个视角都提的排前面——那不是随口的观察。"""
    from boardphase.diagnose import _minority_gaps

    report = _report(_reading("a#r2"), _reading("b#r2"), _reading("c#r2"))
    readings = report.rounds[-1].readings
    readings[0].gaps = ["独有", "共识"]
    readings[1].gaps = ["共识"]
    readings[2].gaps = []

    result = _minority_gaps(report, open_gaps=[])
    assert result[0][0] == "共识"
    assert set(result[0][1]) == {"a", "b"}


def test_minority_gaps_empty_without_rounds():
    from boardphase.diagnose import _minority_gaps

    assert _minority_gaps(SimpleNamespace(rounds=[]), []) == ()


def test_render_explains_empty_open_gaps():
    """共缺口为空且有落选缺口时，要说明这个「无」是怎么来的。"""
    diagnosis = Diagnosis(
        project="x",
        counts={},
        open_gaps=(),
        minority_gaps=(("1 个器件只接一个网络：U6", ("similarity",)),),
    )
    rendering = diagnosis.render()
    assert "共缺口：无" in rendering
    assert "门槛" in rendering
    assert "U6" in rendering
    assert "未达门槛的缺口" in rendering
    assert "similarity" in rendering


def test_render_no_minority_section_when_gaps_exist():
    """有共缺口时不必再列落选的那些，免得把结论冲淡。"""
    diagnosis = Diagnosis(
        project="x",
        counts={},
        open_gaps=("真缺口",),
        minority_gaps=(("次要的", ("a",)),),
    )
    rendering = diagnosis.render()
    assert "未达门槛的缺口" not in rendering
