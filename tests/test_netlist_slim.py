"""网表瘦身：只留连接关系，砍掉器件属性。

实测 295 器件板的网表 1464KB，其中每个器件的 `props`（3D 模型路径、供应商、
封装名等）占 42%。那些是**器件库的元数据**，不是「这块板怎么连的」。

题库要的是位号、引脚、网络。3D 模型路径对诊断没有贡献，却能让一块板的快照
从几百 KB 涨到一兆多。三块板 1.7MB，三十块就要 17MB。
"""

from __future__ import annotations

import json

from boardphase.corpus import _slim_netlist


def _payload(components: dict) -> dict:
    return {
        "ok": True,
        "value": {
            "netlist": {
                "jlcEda": {
                    "components": components,
                    "someOtherKey": "保留",
                }
            },
            "sheet": "P1",
        },
    }


def _component(designator: str = "U1") -> dict:
    return {
        "pinInfoMap": {"1": {"name": "VCC", "net": "3V3", "number": "1"}},
        "altLibs": {"devices": [], "footprints": []},
        "props": {
            "3D Model": "/very/long/path/to/model.step",
            "Supplier": "立创商城",
            "Footprint": "SOP-8",
        },
    }


def test_drops_props():
    slim = _slim_netlist(_payload({"a": _component()}))
    component = slim["value"]["netlist"]["jlcEda"]["components"]["a"]
    assert "props" not in component


def test_keeps_connection_data():
    """引脚与网络是本体，一条都不能少。"""
    slim = _slim_netlist(_payload({"a": _component()}))
    component = slim["value"]["netlist"]["jlcEda"]["components"]["a"]
    assert component["pinInfoMap"]["1"]["net"] == "3V3"
    assert "altLibs" in component


def test_preserves_component_count():
    source = {f"c{i}": _component() for i in range(50)}
    slim = _slim_netlist(_payload(source))
    assert len(slim["value"]["netlist"]["jlcEda"]["components"]) == 50


def test_preserves_unrelated_keys():
    """只动 components，别把网表里别的东西也削了。"""
    slim = _slim_netlist(_payload({"a": _component()}))
    assert slim["value"]["netlist"]["jlcEda"]["someOtherKey"] == "保留"
    assert slim["value"]["sheet"] == "P1"
    assert slim["ok"] is True


def test_survives_unknown_structure():
    """结构认不出时原样返回，不猜、不炸。

    引擎换个版本就可能改结构。这时宁可存原样的胖网表，也不要为了瘦身
    把数据削没了——瘦身是优化，正确性是前提。
    """
    weird = {"ok": True, "value": {"完全不同的结构": [1, 2, 3]}}
    assert _slim_netlist(weird) == weird


def test_survives_missing_value():
    assert _slim_netlist({"ok": True}) == {"ok": True}


def test_handles_non_dict_component():
    slim = _slim_netlist(_payload({"a": "不是字典", "b": _component()}))
    components = slim["value"]["netlist"]["jlcEda"]["components"]
    assert components["a"] == "不是字典"
    assert "props" not in components["b"]


def test_does_not_mutate_input():
    """原对象不能被改——调用方可能还要用。"""
    source = _payload({"a": _component()})
    snapshot = json.dumps(source, sort_keys=True)
    _slim_netlist(source)
    assert json.dumps(source, sort_keys=True) == snapshot


def test_actually_shrinks():
    """瘦身得真的变小，否则这个函数没意义。"""
    source = _payload({f"c{i}": _component() for i in range(20)})
    before = len(json.dumps(source))
    after = len(json.dumps(_slim_netlist(source)))
    assert after < before * 0.8
