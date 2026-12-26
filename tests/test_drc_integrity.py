"""DRC 完整性与命令行退出码。"""

import json

import pytest

from boardphase.cli import main
from boardphase.drc import parse_result, parse_sch_result


@pytest.mark.parametrize("bad", [True, -1, 0.5, None, "0", float("inf"), float("nan")])
@pytest.mark.parametrize("key", ["failedItems", "totalCount"])
def test_invalid_counts(key, bad):
    payload = dict(state="passed", totalCount=0, failedItems=0, violations=[])
    payload[key] = bad
    report = parse_result(payload)
    assert not report.complete
    assert any(key in msg for msg in report.caveats)


@pytest.mark.parametrize("change", [
    {"sheetCount": 2}, {"sheetCount": "1"}, {"sheetCount": 0},
    {"sheetCount": 2, "sheets": [{"uuid": "a"}, {"uuid": "a"}]},
    {"sheets": [None]}, {"violations": None}, {"violations": [None]},
    {"errors": ["详细模式返回布尔"]},
])
def test_invalid_sheet_data(change):
    payload = dict(sheets=[{"uuid": "a"}], sheetCount=1, violations=[])
    report = parse_sch_result({**payload, **change})
    assert not report.complete
    assert report.caveats


@pytest.mark.parametrize("payload,code", [
    (dict(sheets=[{"uuid": "a"}], sheetCount=1, violations=[]), 0),
    (dict(sheets=[{"uuid": "a"}], sheetCount=2, violations=[]), 5),
    (dict(state="passed", totalCount=0, failedItems=0), 5),
    (dict(state="failed", totalCount=1, failedItems=0, violations=[]), 5),
    (dict(state="passed", totalCount=0, failedItems=0, violations=[]), 0),
])
def test_drc_json_exit(tmp_path, capsys, payload, code):
    path = tmp_path / "result.json"
    path.write_text(json.dumps({"ok": True, "value": payload}), encoding="utf-8")
    assert main(["drc", str(path), "--json"]) == code
    assert json.loads(capsys.readouterr().out)["complete"] is (code == 0)


@pytest.mark.parametrize("payload", [
    dict(state="failed", totalCount=1, failedItems=0, violations=[{}]),
    dict(sheets=[{"uuid": "a", "violations": 1}], sheetCount=1,
         allPassed=False, violations=[]),
    dict(sheets=[{"uuid": "a", "violations": False}], sheetCount=1, violations=[]),
])
def test_missing_details_exit(tmp_path, capsys, payload):
    path = tmp_path / "broken.json"
    path.write_text(json.dumps(payload), encoding="utf-8")
    assert main(["drc", str(path), "--json"]) == 5
    result = json.loads(capsys.readouterr().out)
    assert not result["complete"]
    assert result["caveats"]


def test_count_before_cross_page_deduplication():
    item = {"rule": "pin", "primitives": [{"sheet": "a", "primitiveId": "R1"}]}
    report = parse_sch_result(dict(
        sheets=[{"uuid": name, "violations": 1} for name in ("a", "b")],
        sheetCount=2, violations=[item, item], allPassed=False,
    ))
    assert report.complete
    assert report.total_count == 1
