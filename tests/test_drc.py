"""DRC 搬运与「结果不完整」语义的测试。

夹具按官方 `IPCB_DrcResult` / `IPCB_DrcViolation` 的字段名手写，字段清单来自
`lceda-pro doc api --class-name IPCB_DrcResult`。用真实字段名而不是自造名字，
是因为这一层最容易出的错就是「字段对不上，然后静默返回零违规」。
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from boardphase.drc import (
    STATE_FAILED,
    STATE_INCOMPLETE,
    STATE_NOT_CHECKED,
    STATE_PASSED,
    DrcError,
    findings_of,
    load_result,
    parse_result,
    unwrap,
)

# 一条真实形状的违规项，字段完全对齐 IPCB_DrcViolation
VIOLATION = {
    "ruleName": "MFG_SILKSCREEN_OVERLAP",
    "errorType": "ERROR",
    "layerIds": [3],
    "position": {"x": 1234.5, "y": 678.9},
    "obj1": "C2",
    "obj1Type": "COMPONENT",
    "obj2": "U1",
    "obj2Type": "COMPONENT",
    "explanation": "丝印与器件重叠",
    "minDistance": 0,
    "clearance": 5,
    "globalIndex": "abc123",
}


def test_parses_real_violation_shape():
    report = parse_result(
        {"state": STATE_FAILED, "totalCount": 1, "failedItems": 0, "violations": [VIOLATION]}
    )
    assert len(report.findings) == 1
    finding = report.findings[0]
    assert finding.rule == "MFG_SILKSCREEN_OVERLAP"
    assert finding.target == "C2"
    assert finding.severity == "ERROR"
    assert "丝印与器件重叠" in finding.message
    # 第二对象与位置都要留在 message 里，否则视角看不到「和谁撞了」
    assert "U1" in finding.message
    assert "1234.5" in finding.message


def test_passed_with_no_violations_is_complete():
    report = parse_result(
        {"state": STATE_PASSED, "totalCount": 0, "failedItems": 0, "violations": []}
    )
    assert report.complete is True


def test_incomplete_result_is_not_complete():
    """引擎有规则检查失败时，结果不能当通过——这是这个模块存在的首要理由。"""
    report = parse_result(
        {"state": STATE_INCOMPLETE, "totalCount": 3, "failedItems": 2, "violations": []}
    )
    assert report.complete is False
    assert any("不完整" in c for c in report.caveats)


def test_failed_items_makes_result_incomplete_even_if_state_says_failed():
    """state 说 failed 但 failedItems>0，仍属不完整：没查完就没资格下结论。"""
    report = parse_result(
        {"state": STATE_FAILED, "totalCount": 1, "failedItems": 1, "violations": [VIOLATION]}
    )
    assert report.complete is False


def test_not_checked_is_not_complete():
    report = parse_result({"state": STATE_NOT_CHECKED, "totalCount": 0, "failedItems": 0})
    assert report.complete is False
    assert report.checked is False


def test_missing_violations_field_is_caveated_not_zero():
    """缺字段 != 零违规。把缺字段当零违规是最危险的一类静默错误。"""
    report = parse_result({"state": STATE_PASSED, "totalCount": 0, "failedItems": 0})
    assert any("violations" in c for c in report.caveats)


def test_passed_state_with_violations_prefers_details():
    report = parse_result(
        {"state": STATE_PASSED, "totalCount": 1, "failedItems": 0, "violations": [VIOLATION]}
    )
    assert len(report.findings) == 1
    assert any("以违规明细为准" in c for c in report.caveats)


def test_missing_rule_name_falls_back_to_error_type():
    raw = dict(VIOLATION)
    raw.pop("ruleName")
    report = parse_result(
        {"state": STATE_FAILED, "totalCount": 1, "failedItems": 0, "violations": [raw]}
    )
    assert report.findings[0].rule == "ERROR"


def test_real_unrouted_board_buckets_keep_error_type():
    """真实数据：未布线板把 14 条未连接都报成 ruleName=Common / errorType=No Connection。

    只取 ruleName 会把它们压成一个 `COMMON` 桶，视角就分不清是哪类问题。
    项名必须同时带上 errorType。
    """
    raw = dict(VIOLATION, ruleName="Common", errorType="No Connection")
    report = parse_result(
        {"state": STATE_FAILED, "totalCount": 1, "failedItems": 0, "violations": [raw]}
    )
    assert report.findings[0].rule == "COMMON__NO_CONNECTION"


def test_rule_and_error_type_identical_not_duplicated():
    """ruleName 与 errorType 同名时不要拼成 `X__X`。"""
    raw = dict(VIOLATION, ruleName="Clearance", errorType="Clearance")
    report = parse_result(
        {"state": STATE_FAILED, "totalCount": 1, "failedItems": 0, "violations": [raw]}
    )
    assert report.findings[0].rule == "CLEARANCE"


def test_severity_from_error_type():
    assert parse_result(
        {"state": STATE_FAILED, "totalCount": 0, "failedItems": 0,
         "violations": [dict(VIOLATION, errorType="WARNING")]}
    ).findings[0].severity == "WARNING"


def test_unwrap_strips_cli_envelope():
    inner = {"state": STATE_PASSED, "totalCount": 0, "failedItems": 0, "violations": []}
    assert unwrap({"ok": True, "value": inner}) is inner


def test_unwrap_rejects_failed_envelope():
    """ok:false 时 value 不可信，绝不能当成零违规。"""
    with pytest.raises(DrcError):
        unwrap({"ok": False, "error": {"message": "INCOMPLETE_RESULT"}})


def test_load_result_from_file(tmp_path: Path):
    path = tmp_path / "drc.json"
    path.write_text(
        json.dumps(
            {
                "ok": True,
                "value": {
                    "state": STATE_FAILED,
                    "totalCount": 1,
                    "failedItems": 0,
                    "violations": [VIOLATION],
                },
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    report = load_result(path)
    assert report.complete is True
    assert len(report.findings) == 1


def test_load_result_missing_file_raises(tmp_path):
    with pytest.raises(DrcError):
        load_result(tmp_path / "不存在.json")


def test_findings_of_is_deterministic():
    a = parse_result(
        {"state": STATE_FAILED, "totalCount": 1, "failedItems": 0, "violations": [VIOLATION]}
    )
    b = parse_result(
        {"state": STATE_FAILED, "totalCount": 1, "failedItems": 0, "violations": [VIOLATION]}
    )
    assert findings_of([a, b]) == findings_of([b, a])


def test_non_object_payload_raises():
    with pytest.raises(DrcError):
        parse_result("not a dict")  # type: ignore[arg-type]


# ---------- 真实数据路径：图元 id 折位号 ----------

# 真实 DRC 里的一条未连接：obj1 是「器件 id + 局部 id」的复合串
REAL_UNROUTED = {
    "ruleName": "Common",
    "errorType": "No Connection",
    "layerIds": [1],
    "position": {"x": 288.8892, "y": 173.7168},
    "obj1": "c42686f7d377f1cce13",
    "obj1Type": "SMD Pad",
    "explanation": "Common",
    "globalIndex": "err1",
}

DESIGNATORS = {"c42686f7d377f1cc": "R2"}


def test_folds_composite_id_to_designator():
    """obj1 是 `<器件id><局部id>`，必须折成位号才能和材料项名对上。"""
    report = parse_result(
        {"state": STATE_FAILED, "totalCount": 1, "failedItems": 0,
         "violations": [REAL_UNROUTED]},
        DESIGNATORS,
    )
    assert report.findings[0].target == "R2"


def test_explanation_repeating_rule_is_dropped():
    """真实数据里 explanation 常是 ruleName 的复读（"Common"），不该冒充说明。"""
    report = parse_result(
        {"state": STATE_FAILED, "totalCount": 1, "failedItems": 0,
         "violations": [REAL_UNROUTED]},
        DESIGNATORS,
    )
    assert "Common" not in report.findings[0].message
    # 位置仍要保留，它是唯一还能定位的信息
    assert "288.9" in report.findings[0].message


def test_unresolvable_uuid_keeps_type_and_prefix():
    """折不出位号的真 id 不能变成空 target，否则视角彻底看不见这条判词。"""
    report = parse_result(
        {"state": STATE_FAILED, "totalCount": 1, "failedItems": 0,
         "violations": [REAL_UNROUTED]},
        {},  # 空表：折不出
    )
    target = report.findings[0].target
    # safe_item_name 会把冒号折成下划线——项名只能留安全字符，否则合并时对不上
    assert target.startswith("SMD_Pad_")
    assert target != "SMD_Pad_", "前缀后面必须带点东西才能定位"


def test_plain_designator_target_kept_as_is():
    """obj1 本来就是位号时原样保留，不要加类型前缀。"""
    raw = dict(REAL_UNROUTED, obj1="C3")
    report = parse_result(
        {"state": STATE_FAILED, "totalCount": 1, "failedItems": 0, "violations": [raw]},
        DESIGNATORS,
    )
    assert report.findings[0].target == "C3"


def test_double_envelope_unwrapped():
    """CLI 信封套脚本信封，两层都要剥到 IPCB_DrcResult 本体。"""
    inner_result = {
        "state": STATE_FAILED, "totalCount": 1, "failedItems": 0,
        "violations": [REAL_UNROUTED],
    }
    payload = {
        "ok": True,
        "value": {
            "ok": True,
            "source": "checkDetailed",
            "complete": True,
            "pcb": {"uuid": "x"},
            "value": inner_result,
        },
    }
    assert unwrap(payload) == inner_result
