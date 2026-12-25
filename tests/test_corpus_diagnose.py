"""题库级诊断：一批板一起跑，看的是工具的表现而不是单块板的结论。

这一层的价值在于回答问题「五视角合并在一批来源不同的板上稳不稳」。
单块板跑出漂亮结论可能只是巧合。

两个设计主张写在这里当回归：
1. **不需要工程**。材料快照就在题库里，原始工程删了也照样跑
2. **零冲突要区分**。干净板子零冲突是对的；没有判词的板子零冲突是必然结果，
   不是结论。混在一起说等于自欺
"""

from __future__ import annotations

import pytest

from boardphase.corpus import (
    BoardEntry,
    Corpus,
    BoardReading,
    CorpusDiagnosis,
    _count_findings,
    diagnose_corpus,
)

CLEAN_MATERIAL = """# 板相材料 · clean

## L1 结构层 · 器件
- U1 [NE555]
- C1 [100nF]
- R1 [10k]

## L1 结构层 · 连接
- U1.1 -> GND
- U1.2 -> VCC
- C1.1 -> GND
- C1.2 -> VCC
- R1.1 -> VCC
- R1.2 -> GND

## L2 约束层 · 引擎判词
- （无判词）
"""

WITH_FINDINGS = """# 板相材料 · judged

## L1 结构层 · 器件
- U1 [NE555]
- C1 [100nF]
- C2 [10uF]

## L1 结构层 · 连接
- U1.1 -> GND
- U1.2 -> VCC
- C1.1 -> GND
- C1.2 -> VCC
- C2.1 -> GND
- C2.2 -> VCC

## L2 约束层 · 引擎判词
- [error] PCB_Clearance C1 走线间距不足
- [error] PCB_Clearance C2 走线间距不足
- [warning] PCB_SilkToPasteMask C1 丝印压焊盘
"""


def _corpus(tmp_path, materials: dict[str, str]) -> Corpus:
    root = tmp_path / "corpus"
    root.mkdir(parents=True, exist_ok=True)
    entries = []
    for board_id, text in materials.items():
        entries.append(
            BoardEntry(
                id=board_id,
                name=board_id,
                project="x.eprj3",
                source="测试",
                license="MIT",
                labeled_by="测试",
            )
        )
        board_dir = root / board_id
        board_dir.mkdir()
        (board_dir / "material.md").write_text(text, encoding="utf-8")
    return Corpus(entries=entries, root=root)


# ---------- 判词计数 ----------

def test_count_findings():
    assert _count_findings(CLEAN_MATERIAL) == 0
    assert _count_findings(WITH_FINDINGS) == 3


def test_count_findings_ignores_normal_bullets():
    """器件行、连接行也是 `- ` 开头，别被数成判词。"""
    text = "## L1\n- U1 [x]\n- U1.1 -> GND\n- [error] PCB_X C1 msg\n"
    assert _count_findings(text) == 1


# ---------- 批量诊断 ----------

def test_diagnose_corpus_runs_all_boards(tmp_path):
    corpus = _corpus(
        tmp_path, {"a": CLEAN_MATERIAL, "b": WITH_FINDINGS, "c": CLEAN_MATERIAL}
    )
    result = diagnose_corpus(corpus)
    assert result.total == 3
    assert len(result.failed) == 0
    # 每块都要跑满五视角
    for board in result.boards:
        assert board.reads > 0
        assert board.rounds >= 1


def test_diagnose_corpus_survives_missing_material(tmp_path):
    """没有材料快照的板只标失败，不带走整批。"""
    corpus = _corpus(tmp_path, {"a": CLEAN_MATERIAL})
    # 加一块没有材料的
    corpus.entries.append(
        BoardEntry(id="empty", name="空", project="x", source="s", license="MIT",
                   labeled_by="x")
    )
    result = diagnose_corpus(corpus)
    assert result.total == 2
    assert len(result.failed) == 1
    assert result.failed[0].id == "empty"
    # 有材料的那块照常跑完
    assert result.boards[0].ok is True


def test_diagnose_corpus_does_not_need_project(tmp_path):
    """原始工程不存在也照样跑——这是题库保存材料全文的意义。"""
    corpus = _corpus(tmp_path, {"a": CLEAN_MATERIAL})
    assert not (tmp_path / "x.eprj3").exists()
    result = diagnose_corpus(corpus)
    assert result.boards[0].ok is True


# ---------- 汇总口径 ----------

def test_zero_contested_split_by_findings(tmp_path):
    """零冲突要分两种说：干净板，与「没判词所以必然零冲突」的板。

    混在一起说等于自欺——后者不是结论，是缺数据。
    """
    corpus = _corpus(tmp_path, {"clean": CLEAN_MATERIAL, "blind": CLEAN_MATERIAL})
    result = diagnose_corpus(corpus)
    assert result.without_contested
    rendering = result.render()
    assert "没有判词" in rendering


def test_with_findings_counted(tmp_path):
    corpus = _corpus(tmp_path, {"a": CLEAN_MATERIAL, "b": WITH_FINDINGS})
    result = diagnose_corpus(corpus)
    assert len(result.with_findings) == 1
    assert result.with_findings[0].id == "b"


def test_render_lists_failures(tmp_path):
    corpus = _corpus(tmp_path, {"a": CLEAN_MATERIAL})
    corpus.entries.append(
        BoardEntry(id="gone", name="丢", project="x", source="s", license="MIT",
                   labeled_by="x")
    )
    rendering = diagnose_corpus(corpus).render()
    assert "失败" in rendering
    assert "gone" in rendering
    assert "没有材料快照" in rendering


def test_empty_corpus(tmp_path):
    corpus = Corpus(entries=[], root=tmp_path)
    result = diagnose_corpus(corpus)
    assert result.total == 0
    assert result.failed == []
    assert "0 块" in result.render()


def test_board_reading_serializes():
    reading = BoardReading(id="x", ok=True, contested=2, findings=5)
    payload = reading.as_dict()
    assert payload["id"] == "x"
    assert payload["contested"] == 2
    assert payload["findings"] == 5
