"""工程布局自检：清单与 pcb/、sch/ 是否在同一层。

这个坑值得一整份测试。症状误导性极强：编辑器返回 `ok:true`，采集脚本干等
60 秒，报「可能工程很大」——而真实原因是目录错位。

真实现场：555 呼吸灯工程的清单在 `out/`，文档在 `out/源文件/pcb` 与
`out/源文件/sch`。
"""

from __future__ import annotations

import pytest

from boardphase.layout import DOC_DIRS, check_layout, stage_fixed_copy


def _make_project(root, *, manifest_in_root=True, doc_subdir=None):
    """造一个工程。`doc_subdir` 为 None 表示布局正常。"""
    root.mkdir(parents=True, exist_ok=True)
    manifest = root / "board.eprj3"
    manifest.write_text('{"name":"board"}', encoding="utf-8")

    doc_parent = root if doc_subdir is None else root / doc_subdir
    for name in DOC_DIRS:
        (doc_parent / name).mkdir(parents=True, exist_ok=True)
        (doc_parent / name / f"{name}1.bin").write_text("x", encoding="utf-8")
    return manifest


# ---------- 正常布局 ----------

def test_ok_when_docs_sit_beside_manifest(tmp_path):
    manifest = _make_project(tmp_path / "proj")
    check = check_layout(manifest)
    assert check.ok is True
    assert check.missing == []
    assert "布局正常" in check.render()


def test_accepts_directory_path(tmp_path):
    manifest = _make_project(tmp_path / "proj")
    assert check_layout(tmp_path / "proj").ok is True


# ---------- 错位 ----------

def test_detects_docs_nested_one_level(tmp_path):
    """清单在 out/，文档在 out/源文件/ —— 555 工程的真实现场。"""
    manifest = _make_project(tmp_path / "out", doc_subdir="源文件")
    check = check_layout(manifest)
    assert check.ok is False
    assert set(check.missing) == set(DOC_DIRS)
    assert set(check.found_elsewhere) == set(DOC_DIRS)
    for name, path in check.found_elsewhere.items():
        assert path.name == name
        assert path.parent.name == "源文件"


def test_render_explains_why_and_how(tmp_path):
    """报错要能自己解释，别让用户猜。"""
    manifest = _make_project(tmp_path / "out", doc_subdir="源文件")
    rendering = check_layout(manifest).render()
    assert "布局不对" in rendering
    assert "目录约定" in rendering
    assert "改法" in rendering
    assert "空壳" in rendering


def test_detects_partial_misplacement(tmp_path):
    """有 pcb 没 sch 也算错位，缺的那个去子目录找。"""
    root = tmp_path / "proj"
    manifest = _make_project(root)
    (root / "sch").rename(root / "源文件_sch")
    (root / "源文件").mkdir(exist_ok=True)
    (root / "源文件_sch").rename(root / "源文件" / "sch")
    check = check_layout(manifest)
    assert check.ok is False
    assert check.missing == ["sch"]
    assert "sch" in check.found_elsewhere


# ---------- 不误判 ----------

def test_no_docs_at_all_is_not_misplacement(tmp_path):
    """一个文档目录都没有时不当错位——可能是另一种工程，不该硬判。"""
    root = tmp_path / "proj"
    root.mkdir()
    (root / "board.eprj3").write_text("{}", encoding="utf-8")
    assert check_layout(root / "board.eprj3").ok is True


# ---------- 副本拼装 ----------

def test_stage_fixed_copy_rebuilds_correct_layout(tmp_path):
    """错位工程拼出来的副本，布局必须是对的。"""
    manifest = _make_project(tmp_path / "out", doc_subdir="源文件")
    target = tmp_path / "staged"
    staged_manifest = stage_fixed_copy(manifest, target)

    assert staged_manifest.is_file()
    assert staged_manifest.name == "board.eprj3"
    for name in DOC_DIRS:
        assert (target / name).is_dir(), f"{name}/ 没拼出来"
    # 副本本身的布局检查要通过
    assert check_layout(staged_manifest).ok is True


def test_stage_keeps_original_untouched(tmp_path):
    """副本是复制，原工程一个字节都不许动。

    工程目录是用户的东西，挪它可能破坏版本管理或引用。
    """
    manifest = _make_project(tmp_path / "out", doc_subdir="源文件")
    before = manifest.read_bytes()
    before_dirs = sorted(p.name for p in manifest.parent.iterdir())

    stage_fixed_copy(manifest, tmp_path / "staged")

    assert manifest.read_bytes() == before
    assert sorted(p.name for p in manifest.parent.iterdir()) == before_dirs
    # 源文件/ 还在原地，没被搬走
    assert (manifest.parent / "源文件").is_dir()


def test_stage_copies_ok_layout_wholesale(tmp_path):
    """布局本来就对时，整份复制即可。"""
    manifest = _make_project(tmp_path / "proj")
    target = tmp_path / "staged"
    staged_manifest = stage_fixed_copy(manifest, target)
    assert staged_manifest.is_file()
    assert check_layout(staged_manifest).ok is True


def test_stage_overwrites_stale_target(tmp_path):
    """上一次残留的副本不能混进来。"""
    manifest = _make_project(tmp_path / "proj")
    target = tmp_path / "staged"
    target.mkdir()
    (target / "垃圾.txt").write_text("旧", encoding="utf-8")
    stage_fixed_copy(manifest, target)
    assert not (target / "垃圾.txt").exists()


def test_stage_brings_sibling_files(tmp_path):
    """清单旁边的说明文件一并带上——工程完整性不只是 pcb/ 与 sch/。"""
    manifest = _make_project(tmp_path / "out", doc_subdir="源文件")
    (manifest.parent / "README.md").write_text("说明", encoding="utf-8")
    target = tmp_path / "staged"
    stage_fixed_copy(manifest, target)
    assert (target / "README.md").is_file()
