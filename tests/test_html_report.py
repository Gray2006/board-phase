import json
from pathlib import Path

import pytest

from boardphase import __version__
from boardphase.cli import main
from boardphase.diagnose import diagnose
from boardphase.eprj3 import open_project
from boardphase.html_report import render_html

PROJECT = Path(__file__).parent / "fixtures" / "eprj3-example"


def test_offline_html_and_json(tmp_path, capsys):
    html = tmp_path / "nested" / "board.html"
    out = tmp_path / "result.json"
    assert main(["diagnose", "--project", str(PROJECT), "--json", "--html", str(html),
                 "--out", str(out)]) == 0
    result = json.loads(capsys.readouterr().out)
    page = html.read_text(encoding="utf-8")
    evidence = json.loads(out.read_text(encoding="utf-8"))
    assert result == evidence["diagnosis"]
    assert evidence["material_sha256"] in page
    assert __version__ in page and "未提供 DRC" in page
    assert page.count("<meter ") == 2 * len(evidence["readings"]) == 10
    assert "<script" not in page and "https://" not in page


@pytest.mark.parametrize("details,code,status", [
    ([{}], 5, "DRC 不完整"),
    ([{"ruleName": "Clearance"}], 0, "DRC 数据完整"),
])
def test_report_keeps_drc_status(tmp_path, details, code, status):
    drc = tmp_path / "drc.json"
    drc.write_text(json.dumps(dict(state="failed", totalCount=1, failedItems=0,
                                   violations=details)), encoding="utf-8")
    html = tmp_path / "report.html"
    assert main(["diagnose", "--project", str(PROJECT), "--html", str(html),
                 "--out", str(tmp_path / "out.json"), "--drc", str(drc)]) == code
    assert status in html.read_text(encoding="utf-8")


def test_escapes_readings_and_conflict(tmp_path):
    d, evidence = diagnose(open_project(PROJECT))
    evidence.readings[0]["summary"] = "<script>alert(1)</script>"
    d.contested = ("R&1",)
    d.contested_stance = {"R&1": {"figure": ["a"], "ground": ["b"]}}
    page = render_html(evidence)
    assert "<script>" not in page and "&lt;script&gt;" in page
    assert "R&amp;1 ｜ 前景 a ｜ 背景 b" in page


def test_output_collision(tmp_path):
    path = tmp_path / "same.html"
    assert main(["diagnose", "--project", str(PROJECT), "--html", str(path),
                 "--out", str(path)]) == 4
    assert not path.exists()


def test_llm_same_frame_overlap_is_visible():
    d, evidence = diagnose(open_project(PROJECT))
    d.worker = "llm"
    reading = evidence.readings[0]
    reading["figure"] = ["C1", "<unsafe>"]
    reading["ground"] = ["C1", "<unsafe>"]
    page = render_html(evidence)
    assert "同一视角前景与背景重叠" in page
    assert "C1" in page and "&lt;unsafe&gt;" in page
    assert "<unsafe>" not in page
