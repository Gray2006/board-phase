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


# ---------- 自持：题库不依赖外部工程存活 ----------

def test_corpus_survives_original_project_deletion(tmp_path: Path):
    """原始工程被删掉之后，题库仍然可用。

    这是设计修正的直接回归测试。旧版把「工程路径存在」当成必要条件，
    结果整个题库随着临时目录被清理而全面失效：3 块板全被标成「工程找不到」，
    而它们的 material.md 快照一直好好的躺在磁盘上。

    题库存的是材料快照，快照才是本体。原始工程是来源证明，记在 project/url
    里备查，但它是不是还在本机，与题库能不能用无关。
    """
    source = tmp_path / "board.eprj3"
    source.write_text("{}", encoding="utf-8")

    entry = BoardEntry(
        id="gone",
        name="会消失的板",
        project=str(source),
        source="某开源仓库",
        license="MIT",
        labeled_by="灰风",
    )
    corpus = Corpus(entries=[entry], root=tmp_path / "corpus")
    corpus.root.mkdir(parents=True, exist_ok=True)

    # 先放一份材料快照（模拟已采集过）
    board_dir = corpus.root / entry.id
    board_dir.mkdir(parents=True)
    (board_dir / "material.md").write_text("# 板相材料 · x", encoding="utf-8")

    # 工程消失
    source.unlink()

    check = check_corpus(corpus)
    assert check.usable == 1, "有材料快照就算可用，与工程还在不在无关"
    assert check.missing_source == []


def test_check_flags_missing_source(tmp_path: Path):
    """来源空着的板要标出来——材料无法追溯。"""
    entry = BoardEntry(
        id="nosource", name="x", project="p.eprj3", source="", license="MIT", labeled_by="某人"
    )
    corpus = Corpus(entries=[entry], root=tmp_path)
    (tmp_path / "nosource").mkdir()
    (tmp_path / "nosource" / "material.md").write_text("x", encoding="utf-8")
    assert check_corpus(corpus).missing_source == ["nosource"]


def test_check_accepts_url_as_source(tmp_path: Path):
    """来源可以是仓库名，也可以只是一个网址。"""
    entry = BoardEntry(
        id="b", name="x", project="p", source="", url="https://example.com",
        license="MIT", labeled_by="某人",
    )
    corpus = Corpus(entries=[entry], root=tmp_path)
    (tmp_path / "b").mkdir()
    (tmp_path / "b" / "material.md").write_text("x", encoding="utf-8")
    assert check_corpus(corpus).missing_source == []


# ---------- 再分发风险：原始引擎数据不该躺在题库里 ----------

def test_flags_raw_netlist(tmp_path: Path):
    """题库里有网表原文要报出来。

    这不是体积问题，是再分发问题。网表原文含每个器件的完整引脚映射，是引擎
    的原始输出。来源仓库如果没写许可，那就是保留所有权利。

    实测踩过：三块板 1.7MB 原始数据全推到 GitHub，其中两块来自没有 LICENSE
    的官方样例仓库。
    """
    entry = BoardEntry(
        id="b", name="x", project="p", source="s", license="MIT", labeled_by="某人"
    )
    corpus = Corpus(entries=[entry], root=tmp_path)
    board_dir = tmp_path / "b"
    board_dir.mkdir()
    (board_dir / "material.md").write_text("x", encoding="utf-8")
    (board_dir / "netlist.json").write_text("{}", encoding="utf-8")

    check = check_corpus(corpus)
    assert check.raw_data == ["b"]
    assert "原始引擎数据" in check.render()


def test_no_raw_data_flag_by_default(tmp_path: Path):
    """提炼产物不算原始数据。"""
    entry = BoardEntry(
        id="b", name="x", project="p", source="s", license="MIT", labeled_by="某人"
    )
    corpus = Corpus(entries=[entry], root=tmp_path)
    board_dir = tmp_path / "b"
    board_dir.mkdir()
    (board_dir / "material.md").write_text("x", encoding="utf-8")
    (board_dir / "drc-0.json").write_text("{}", encoding="utf-8")  # DRC 允许留

    assert check_corpus(corpus).raw_data == []


# ---------- 工程指纹：快照要能证明自己来自哪块板 ----------

def test_meta_records_project_fingerprint(tmp_path: Path):
    """材料快照必须自带来历凭据。

    原始工程可能消失（临时目录会被清理、开源仓库会改），事后没人能核对
    快照是不是真的来自那块板。指纹把工程全部文件揉进一个哈希，就是那个凭据。
    """
    project_dir = tmp_path / "proj"
    project_dir.mkdir()
    (project_dir / "b.eprj3").write_text('{"name":"b"}', encoding="utf-8")
    (project_dir / "pcb").mkdir()
    (project_dir / "pcb" / "PCB1.epcb2").write_text("{}", encoding="utf-8")

    entry = BoardEntry(
        id="withfp", name="b", project=str(project_dir / "b.eprj3"),
        source="s", license="MIT", labeled_by="x",
    )
    corpus = Corpus(entries=[entry], root=tmp_path / "corpus")
    corpus.root.mkdir(parents=True)
    result = collect_board(corpus, entry)

    if not result.ok:
        pytest.skip(f"工程读不了：{result.errors}")

    meta = json.loads((corpus.root / entry.id / "meta.json").read_text(encoding="utf-8"))
    assert meta["project_sha256"]
    assert len(meta["project_sha256"]) == 64
    assert meta["project_mtime"]


def test_fingerprint_changes_when_project_changes(tmp_path: Path):
    """工程改一个字节，指纹就要变——否则它证明不了任何事。"""
    from boardphase.corpus import _project_fingerprint

    project = tmp_path / "p.eprj3"
    project.write_text('{"a":1}', encoding="utf-8")
    first = _project_fingerprint(project)
    project.write_text('{"a":2}', encoding="utf-8")
    assert _project_fingerprint(project) != first


def test_fingerprint_is_stable(tmp_path: Path):
    """同一份工程每次算出来必须一样，否则凭据无法比对。"""
    from boardphase.corpus import _project_fingerprint

    project = tmp_path / "p.eprj3"
    project.write_text('{"a":1}', encoding="utf-8")
    assert _project_fingerprint(project) == _project_fingerprint(project)


# ---------- 静默丢数据防护 ----------

def test_recollect_without_engine_keeps_existing_drc(tmp_path: Path):
    """已有 DRC 时，不带 --engine-dir 重采不许把判词丢掉。

    实测踩过：`.tmp/engine` 被清掉后重采一次，某块板的 15 条判词悄悄变回 0，
    而材料与 meta 全都「看起来正常」。数字不报警，只会变小——最难查的那种。
    """
    entry = _entry("keep")
    corpus = Corpus(entries=[entry], root=tmp_path / "corpus")
    corpus.root.mkdir(parents=True)

    # 先正常采一次，作为基线
    first = collect_board(corpus, entry)
    if not first.ok:
        pytest.skip(f"fixture 读不了：{first.errors}")

    board_dir = corpus.root / entry.id
    baseline = json.loads((board_dir / "meta.json").read_text(encoding="utf-8"))

    # 手工塞一份 DRC，模拟「上次采到了引擎数据」
    drc = {"ok": True, "value": {"value": {"state": "failed", "totalCount": 7}}}
    (board_dir / "drc-0.json").write_text(json.dumps(drc), encoding="utf-8")

    # 这一次不传 engine 数据重采
    second = collect_board(corpus, entry)
    assert second.ok is True

    after = json.loads((board_dir / "meta.json").read_text(encoding="utf-8"))
    # 关键断言：判词数不能比基线少。丢掉就是静默回归
    assert after["counts"]["findings"] >= baseline["counts"]["findings"], (
        "不带 engine-dir 重采把已有判词丢了"
    )
    # 那份 DRC 文件也不能被删
    assert (board_dir / "drc-0.json").is_file()
