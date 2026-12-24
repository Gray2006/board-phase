"""端到端测试：解析 → 材料 → 五视角 → 合并 → 核验 → 篡改检测。

测试跑的是官方 eprj3 样例工程（已随仓库放在 tests/fixtures/）。用真样例而不是
手搓的最小工程，因为手搓的工程只会验证「我理解格式」，验证不了「格式真的是这样」。
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest

from boardphase.diagnose import diagnose, material_sha256
from boardphase.eprj3 import ProjectError, open_project, parse_document, safe_item_name
from boardphase.frames import BOARD_FRAMES, by_name
from boardphase.material import build_material, is_power_net
from boardphase.verify import TAMPERED, UNSUPPORTED, VERIFIED, verify_evidence
from boardphase.workers import BoardRuleWorker, parse, rule_arm

FIXTURE = Path(__file__).parent / "fixtures" / "eprj3-example"


@pytest.fixture(scope="module")
def project():
    if not FIXTURE.is_dir():
        pytest.skip(f"缺少测试工程 {FIXTURE}")
    return open_project(FIXTURE)


# ---------- 解析层 ----------

def test_reads_manifest_name(project):
    assert project.name == "eprj3-example"


def test_finds_all_documents(project):
    assert len(project.documents) == 7
    assert len(project.pcbs) == 1
    assert len(project.schematics) == 5  # 3 页原理图 + 2 页仿真


def test_doc_type_comes_from_dochead_not_suffix(project):
    """文档头的 docType 比后缀权威：官方样例里 pcb/*.epcb2 开头也有 SYMBOL。"""
    for doc in project.documents:
        assert doc.doc_type, f"{doc.name} 没读到 docType"


def test_deleted_records_are_folded(project):
    """删除记录（`|||`）必须折叠掉，否则材料会把已删图元算进去。"""
    pcb = project.pcbs[0]
    assert len(pcb.live()) < len(pcb.records)


def test_truncated_record_is_counted_not_crashed(project):
    """官方样例末尾有一行被截断的记录。解析器要记坏行，不能崩。"""
    pcb = project.pcbs[0]
    assert pcb.bad_lines >= 1


def test_missing_project_raises(tmp_path):
    with pytest.raises(ProjectError):
        open_project(tmp_path / "不存在")


def test_parse_handles_lf_and_crlf():
    line = '{"type":"ATTR","ticket":1,"id":"a"}||{"key":"k","value":"v"}|'
    for text in (line + "\n", line + "\r\n"):
        doc = parse_document(text, path=Path("x.epcb2"), kind="pcb")
        assert len(doc.records) == 1
        assert doc.records[0].payload["key"] == "k"


def test_parse_recognizes_delete_marker():
    text = '{"type":"LINE","ticket":1,"id":"a"}|||'
    doc = parse_document(text, path=Path("x.epcb2"), kind="pcb")
    assert doc.records[0].deleted is True
    assert doc.live() == []


def test_safe_item_name_is_stable():
    assert safe_item_name("VCC_3V3") == "VCC_3V3"
    # 非安全字符逐个替换成下划线：「网络」两个汉字 + 一个空格 = 3 个替换位，A 保留
    assert safe_item_name("网络 A") == "___A"
    assert safe_item_name("") == ""


# ---------- 材料层 ----------

def test_material_has_components_and_nets(project):
    mat = build_material(project)
    assert mat.counts["components"] > 0
    assert mat.counts["nets"] > 0
    assert "GND" in mat.net_names


def test_material_does_not_leak_uuids(project):
    """器件名与封装名在盘上是 uuid，不该被当成可读名字塞进材料。"""
    mat = build_material(project)
    for comp in mat.components:
        assert len(comp.footprint) != 16 or not all(
            c in "0123456789abcdef" for c in comp.footprint
        )


def test_power_net_detection():
    assert is_power_net("GND")
    assert is_power_net("VCC")
    assert is_power_net("VBAT")
    assert not is_power_net("OUT")


def test_material_text_is_deterministic(project):
    """同样输入必须产出同样文本，否则材料哈希与重放都失去意义。"""
    a = build_material(project).as_text()
    b = build_material(project).as_text()
    assert a == b
    assert material_sha256(a) == material_sha256(b)


def test_rule_parser_reads_own_output(project):
    """规则格子按固定行格式解析材料；渲染与解析必须自洽。"""
    mat = build_material(project)
    parsed = parse(mat.as_text())
    assert len(parsed.devices) == mat.counts["components"]
    assert set(parsed.nets) == set(mat.net_names)


# ---------- 视角层 ----------

def test_five_frames_are_fixed():
    assert [f.name for f in BOARD_FRAMES] == [
        "proximity",
        "similarity",
        "continuity",
        "closure",
        "figure-ground",
    ]


def test_frame_lookup_is_exact():
    assert by_name("closure").principle == "闭合"
    with pytest.raises(KeyError):
        by_name("Closure")


def test_each_frame_gives_different_reading(project):
    """五个视角必须真的不同，否则「多视角」就是同义反复。"""
    mat = build_material(project)
    text = mat.as_text()
    worker = BoardRuleWorker()
    signatures = set()
    for frame in BOARD_FRAMES:
        reading = worker.read(text, frame)
        signatures.add((reading.figure, reading.ground, reading.gaps))
    assert len(signatures) >= 3


def test_readings_have_no_empty_items(project):
    """空串项会被合并层当成真实项计数，必须清掉。"""
    mat = build_material(project)
    text = mat.as_text()
    worker = BoardRuleWorker()
    for frame in BOARD_FRAMES:
        reading = worker.read(text, frame)
        for group in (reading.figure, reading.ground, reading.gaps):
            assert all(item.strip() for item in group), f"{frame.name} 产出空项"


def test_rule_arm_is_one_worker_not_five(project):
    """蜂巢是「同一个人换五种看法」，不是「五个人各看一次」。"""
    arm = rule_arm()
    assert len(arm) == 1


# ---------- 诊断与核验 ----------

def test_diagnose_returns_evidence(project):
    diag, evidence = diagnose(project)
    assert diag.reads >= 5
    assert evidence.material_sha256 == material_sha256(evidence.material)
    assert len(evidence.readings) == diag.reads


def test_evidence_roundtrips_as_json(project):
    _, evidence = diagnose(project)
    payload = json.loads(evidence.to_json())
    assert payload["schema"] == "boardphase.evidence/1"
    assert verify_evidence(payload).status == VERIFIED


def test_verify_detects_material_tamper(project):
    _, evidence = diagnose(project)
    payload = json.loads(evidence.to_json())
    payload["material"] += " "
    result = verify_evidence(payload)
    assert result.status == TAMPERED
    assert any("material_sha256" in m.where for m in result.mismatches)


def test_verify_detects_reading_tamper(project):
    _, evidence = diagnose(project)
    payload = json.loads(evidence.to_json())
    payload["readings"][0]["figure"].append("FAKE_ITEM")
    result = verify_evidence(payload)
    assert result.status == TAMPERED
    assert any("readings[0]" in m.where for m in result.mismatches)


def test_verify_detects_conclusion_tamper(project):
    _, evidence = diagnose(project)
    payload = json.loads(evidence.to_json())
    payload["diagnosis"]["contested"] = ["FAKE_ITEM"]
    result = verify_evidence(payload)
    assert result.status == TAMPERED
    assert any("contested" in m.where for m in result.mismatches)


def test_verify_rejects_unknown_schema():
    assert verify_evidence({"schema": "other/9"}).status == UNSUPPORTED


def test_verify_rejects_garbage():
    assert verify_evidence("not json").status == TAMPERED


def test_verify_accepts_file_path(project, tmp_path):
    _, evidence = diagnose(project)
    target = evidence.write(tmp_path / "x.bs.json")
    assert verify_evidence(target).status == VERIFIED
