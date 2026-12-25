"""L4 物理层：叠层数据的解析、渲染与硬缺口。

这一层是引擎才拿得到的事实（板厚、铜厚、板材、介电常数），磁盘上的工程文件
里没有换算好的值。三个真踩过的坑写在这里当回归：

1. 单位不固定。实测双面板返回 `unit:"mil"`，合计 62.994 —— 那是 1.6mm 标准板。
   按微米除以 1000 会得到 0.063mm，差 25 倍，而数字看着像真的
2. 返回结构嵌套三层，`stackup` 与 `layers` 同名共存。先看 `layers` 会把 260 个
   图层属性当成叠层，得到一块「260 层的板」
3. 叠层矛盾只有 2/5 个视角看得见，永远够不到共缺口的过半门槛，
   会被合并静默丢掉。硬缺口必须自己带出口
"""

from __future__ import annotations

import json

import pytest

from boardphase.eprj3 import open_project
from boardphase.material import (
    Material,
    Stackup,
    StackupLayer,
    parse_stackup,
    render,
)
from boardphase.workers import parse

FIXTURE = __import__("pathlib").Path(__file__).parent / "fixtures" / "eprj3-example"


def _layers():
    return (
        StackupLayer(name="Top Layer", kind="copper", thickness_mm=0.035),
        StackupLayer(
            name="Dielectric1",
            kind="dielectric",
            material="FR4",
            thickness_mm=1.51,
            permittivity=4.5,
        ),
        StackupLayer(name="Bottom Layer", kind="copper", thickness_mm=0.035),
    )


# ---------- 单位换算 ----------

def test_mil_unit_converted_not_assumed():
    """实测双面板是 mil：62.994 mil = 1.5999 mm，接近 1.6mm 标准板。

    如果按微米算会得到 0.063mm。差 25 倍，但数字看着像真的——
    这正是这类错误最危险的地方。
    """
    raw = {
        "layers": [
            {"name": "Top Layer", "kind": "copper", "thickness": 0.035},
            {"name": "Dielectric1", "kind": "dielectric", "thickness": 1.51,
             "material": "FR4", "permittivity": 4.5},
            {"name": "Bottom Layer", "kind": "copper", "thickness": 0.035},
        ],
        "totalThickness": 1.6,
        "unit": "mil",
    }
    stackup = parse_stackup(raw)
    assert stackup is not None
    assert stackup.unit == "mil"
    assert stackup.unit_known is True
    assert stackup.total_thickness_mm == pytest.approx(1.6)


def test_unknown_unit_flagged_not_guessed():
    """认不出单位就标记，不猜。猜错会让板厚差几个数量级。"""
    raw = {
        "layers": [{"name": "Top", "kind": "copper", "thickness": 35}],
        "totalThickness": 1600,
        "unit": "古中国尺",
    }
    stackup = parse_stackup(raw)
    assert stackup is not None
    assert stackup.unit_known is False


# ---------- 结构嵌套 ----------

def test_prefers_stackup_key_over_layers_key():
    """采集脚本的返回里同时有 stackup（9 层）与 layers（260 个图层属性）。

    先看 layers 会把图层清单当叠层，得到一块「260 层的板」——
    板类 unknown、板厚 0，整层物理事实是错的，但数字看着不像假的。
    """
    payload = {
        "ok": True,
        "value": {
            "ok": True,
            "value": {
                "stackup": {
                    "totalThickness": 1.6,
                    "computedThickness": 1.58,
                    "unit": "mil",
                    "copperLayerCount": 2,
                    "layers": [
                        {"name": "Top Layer", "kind": "copper", "thickness": 0.035},
                        {"name": "Dielectric1", "kind": "dielectric",
                         "thickness": 1.51, "material": "FR4", "permittivity": 4.5},
                        {"name": "Bottom Layer", "kind": "copper", "thickness": 0.035},
                    ],
                },
                "layers": [{"name": f"图层{i}", "type": "SIGNAL"} for i in range(260)],
            },
        },
    }
    stackup = parse_stackup(payload)
    assert stackup is not None
    assert len(stackup.layers) == 3, "不该把 260 个图层属性当成叠层"
    assert stackup.copper_count == 2
    assert stackup.board_class == "two-layer"


def test_parse_rejects_garbage():
    assert parse_stackup(None) is None
    assert parse_stackup({}) is None
    assert parse_stackup({"nothing": 1}) is None


# ---------- 板类与材料 ----------

@pytest.mark.parametrize(
    "copper,expected",
    [
        (0, "unknown"),
        (2, "two-layer"),
        (4, "four-layer"),
        (6, "multi-layer"),
        (8, "multi-layer"),
    ],
)
def test_board_class(copper: int, expected: str):
    layers = tuple(
        StackupLayer(name=f"C{i}", kind="copper", thickness_mm=0.035)
        for i in range(copper)
    )
    assert Stackup(layers=layers).board_class == expected


def test_thickness_mismatch_detected():
    assert Stackup(total_thickness_mm=1.6, computed_thickness_mm=1.58).thickness_mismatch is False
    assert Stackup(total_thickness_mm=1.6, computed_thickness_mm=1.0).thickness_mismatch is True


def test_thickness_mismatch_needs_both_values():
    """缺一个值不算矛盾——那是「不知道」，不是「不一致」。"""
    assert Stackup(total_thickness_mm=1.6).thickness_mismatch is False
    assert Stackup(computed_thickness_mm=1.6).thickness_mismatch is False


def test_materials_and_impedance():
    stackup = Stackup(layers=_layers())
    assert stackup.materials == ["FR4"]
    assert stackup.has_impedance_data is True

    no_eps = Stackup(layers=(StackupLayer("D", "dielectric", "FR4", 1.5, 0.0),))
    assert no_eps.has_impedance_data is False


# ---------- 渲染与回读 ----------

def test_render_then_parse_roundtrip():
    """材料渲染与规则格子解析是一对，改一处必须改另一处。"""
    stackup = Stackup(
        total_thickness_mm=1.6,
        computed_thickness_mm=1.58,
        unit="mil",
        unit_known=True,
        layers=_layers(),
    )
    text = render(Material(name="t", stackup=stackup))
    assert "L4 物理层" in text

    parsed = parse(text)
    assert parsed.stackup.present is True
    assert parsed.stackup.board_class == "two-layer"
    assert parsed.stackup.copper_layers == 2
    assert parsed.stackup.thickness_mm == pytest.approx(1.6)
    assert parsed.stackup.materials == ["FR4"]
    assert parsed.stackup.has_impedance_data is True
    assert parsed.stackup.thickness_mismatch is False


def test_render_marks_mismatch_and_parse_reads_it():
    stackup = Stackup(
        total_thickness_mm=1.6, computed_thickness_mm=1.0, unit="mil", layers=_layers()
    )
    text = render(Material(name="t", stackup=stackup))
    assert "不一致" in text
    assert parse(text).stackup.thickness_mismatch is True


def test_render_without_stackup_has_no_l4():
    text = render(Material(name="t"))
    assert "L4" not in text
    assert parse(text).stackup.present is False


def test_unknown_unit_renders_no_thickness():
    """单位认不出就不报厚度。报可能差 25 倍的数比不报危险。"""
    stackup = Stackup(total_thickness_mm=1.6, unit="怪单位", unit_known=False, layers=_layers())
    text = render(Material(name="t", stackup=stackup))
    assert "单位无法识别" in text
    assert "1.600" not in text


# ---------- 硬缺口 ----------

def test_hard_gaps_empty_for_normal_stackup():
    stackup = Stackup(
        total_thickness_mm=1.6, computed_thickness_mm=1.58, unit="mil", layers=_layers()
    )
    from boardphase.diagnose import _hard_gaps_from_stackup

    assert _hard_gaps_from_stackup(stackup) == ()


def test_hard_gaps_reports_mismatch():
    from boardphase.diagnose import _hard_gaps_from_stackup

    stackup = Stackup(
        total_thickness_mm=1.6, computed_thickness_mm=1.0, unit="mil", layers=_layers()
    )
    gaps = _hard_gaps_from_stackup(stackup)
    assert any("自相矛盾" in gap for gap in gaps)


def test_hard_gaps_reports_unknown_unit():
    from boardphase.diagnose import _hard_gaps_from_stackup

    stackup = Stackup(total_thickness_mm=1.6, unit="?", unit_known=False, layers=_layers())
    gaps = _hard_gaps_from_stackup(stackup)
    assert any("单位无法识别" in gap for gap in gaps)


def test_hard_gaps_absent_without_stackup():
    from boardphase.diagnose import _hard_gaps_from_stackup

    assert _hard_gaps_from_stackup(None) == ()


def test_hard_gaps_appear_in_diagnosis():
    """叠层矛盾只有 2/5 视角看得见，够不到共缺口的过半门槛。

    如果它只走共缺口，会被合并静默丢掉——实测就是这样，一个字都不提。
    硬缺口必须自己带出口。
    """
    if not FIXTURE.is_dir():
        pytest.skip("缺少测试工程")
    from boardphase.diagnose import diagnose

    project = open_project(FIXTURE)
    stackup = Stackup(
        total_thickness_mm=1.6, computed_thickness_mm=1.0, unit="mil", layers=_layers()
    )
    diagnosis, evidence = diagnose(project, stackup=stackup)
    assert diagnosis.hard_gaps
    # 共缺口维持原判：它不该被硬缺口污染
    assert not any("自相矛盾" in gap for gap in diagnosis.open_gaps)
    assert "硬缺口" in diagnosis.render()
    assert evidence.stackup["board_class"] == "two-layer"


def test_normal_stackup_produces_no_hard_gaps():
    if not FIXTURE.is_dir():
        pytest.skip("缺少测试工程")
    from boardphase.diagnose import diagnose

    project = open_project(FIXTURE)
    stackup = Stackup(
        total_thickness_mm=1.6, computed_thickness_mm=1.58, unit="mil", layers=_layers()
    )
    diagnosis, _ = diagnose(project, stackup=stackup)
    assert diagnosis.hard_gaps == ()
    assert "硬缺口" not in diagnosis.render()
