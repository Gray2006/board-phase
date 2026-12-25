"""题库：清单读写、采集、体检。

两条关键行为：
1. **网络数不能用 `len(material.nets)`**——那是连接点列表，693 个焊盘连接会被
   报成 693 个网络，虚高十倍
2. **体检要如实报差距**。「3/30 块」不能渲染成「基本就绪」，`ready` 必须是
   三条都满足才为 True
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from boardphase.corpus import (
    TARGET_SIZE,
    BoardEntry,
    Corpus,
    CorpusError,
    check_corpus,
    collect_board,
    load_corpus,
    save_corpus,
)

FIXTURE = Path(__file__).parent / "fixtures" / "eprj3-example"


def _entry(board_id: str = "b1", **kw) -> BoardEntry:
    base = dict(
        id=board_id,
        name=kw.pop("name", board_id),
        project=kw.pop("project", str(FIXTURE)),
        source="测试",
        license="MIT",
        labeled_by="灰风",
    )
    base.update(kw)
    return BoardEntry(**base)  # type: ignore[arg-type]


# ---------- 清单读写 ----------

def test_save_and_load_roundtrip(tmp_path: Path):
    corpus = Corpus(entries=[_entry()], root=tmp_path)
    path = save_corpus(corpus, tmp_path / "corpus.json")
    loaded = load_corpus(path)
    assert loaded.size == 1
    assert loaded.entries[0].id == "b1"
    assert loaded.entries[0].license == "MIT"


def test_load_rejects_missing_file(tmp_path: Path):
    with pytest.raises(CorpusError):
        load_corpus(tmp_path / "没有.json")


def test_load_rejects_entry_without_id(tmp_path: Path):
    path = tmp_path / "corpus.json"
    path.write_text(json.dumps({"entries": [{"name": "无 id"}]}), encoding="utf-8")
    with pytest.raises(CorpusError):
        load_corpus(path)


def test_load_rejects_bad_json(tmp_path: Path):
    path = tmp_path / "corpus.json"
    path.write_text("{不是 JSON", encoding="utf-8")
    with pytest.raises(CorpusError):
        load_corpus(path)


# ---------- 采集 ----------

def test_collect_writes_material_and_meta(tmp_path: Path):
    corpus = Corpus(entries=[_entry()], root=tmp_path)
    result = collect_board(corpus, corpus.entries[0])
    assert result.ok
    assert (tmp_path / "b1" / "material.md").is_file()
    assert (tmp_path / "b1" / "meta.json").is_file()


def test_collect_net_count_is_deduped(tmp_path: Path):
    """网络数必须是去重后的网络名个数，不是连接点个数。

    夹具里有 2 个网络（GND/VCC）但 4 个以上连接点。用 len(material.nets) 会把
    连接点当网络数，数字虚高。
    """
    corpus = Corpus(entries=[_entry()], root=tmp_path)
    result = collect_board(corpus, corpus.entries[0])
    meta = json.loads((tmp_path / "b1" / "meta.json").read_text(encoding="utf-8"))
    assert meta["counts"]["nets"] == 2
    assert meta["counts"]["connections"] > 2


def test_collect_missing_project_is_not_fatal(tmp_path: Path):
    """一块坏板不该让整批采集中断。"""
    bad = _entry("bad", project=str(tmp_path / "不存在.eprj3"))
    corpus = Corpus(entries=[bad], root=tmp_path)
    result = collect_board(corpus, bad)
    assert result.ok is False
    assert result.errors


def test_collect_records_material_hash(tmp_path: Path):
    corpus = Corpus(entries=[_entry()], root=tmp_path)
    collect_board(corpus, corpus.entries[0])
    meta = json.loads((tmp_path / "b1" / "meta.json").read_text(encoding="utf-8"))
    assert len(meta["material_sha256"]) == 64


# ---------- 体检 ----------

def test_check_reports_short_of_target(tmp_path: Path):
    corpus = Corpus(entries=[_entry()], root=tmp_path)
    check = check_corpus(corpus)
    assert check.total == 1
    assert check.short_of_target == TARGET_SIZE - 1
    assert check.ready is False
    assert "还差" in check.render()


def test_check_flags_missing_license(tmp_path: Path):
    corpus = Corpus(entries=[_entry(license="")], root=tmp_path)
    check = check_corpus(corpus)
    assert check.missing_license == ["b1"]
    assert check.ready is False


def test_check_flags_unlabeled(tmp_path: Path):
    corpus = Corpus(entries=[_entry(labeled_by="")], root=tmp_path)
    check = check_corpus(corpus)
    assert check.unlabeled == ["b1"]


def test_check_flags_duplicate_ids(tmp_path: Path):
    corpus = Corpus(entries=[_entry(), _entry()], root=tmp_path)
    check = check_corpus(corpus)
    assert any("id 重复" in p for p in check.problems)


def test_check_not_ready_at_3_boards(tmp_path: Path):
    """三块板齐了也不许说「在一批真实工程上验证过」——差 27 块就是差 27 块。"""
    entries = [_entry(f"b{i}") for i in range(3)]
    corpus = Corpus(entries=entries, root=tmp_path)
    check = check_corpus(corpus)
    assert check.total == 3
    assert check.ready is False
    assert "还不能对外这么说" in check.render()


def test_check_ready_only_when_all_conditions_met(tmp_path: Path):
    entries = [_entry(f"b{i}") for i in range(TARGET_SIZE)]
    corpus = Corpus(entries=entries, root=tmp_path)
    # 采集一下，否则 not_collected 不影响 ready（ready 只看三条），但仍要能通过
    for entry in entries:
        collect_board(corpus, entry)
    check = check_corpus(corpus)
    assert check.total == TARGET_SIZE
    assert not check.missing_license
    assert not check.unlabeled
    assert check.ready is True
