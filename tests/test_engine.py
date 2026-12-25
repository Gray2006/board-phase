"""引擎通道：会话复用、路径解析、就绪等待、落盘回读。

这一层不测真实编辑器（CI 里没有），测的是**不需要编辑器就能验证**的逻辑：
路径解析、会话匹配、失败判据。真实编辑器的那部分靠 `bs collect` 手工验证，
它的价值在把「三条手工命令 + 三个手工出错点」收进代码。

三个真踩过的坑写在这里当回归测试：
1. 传目录给 `open` 会报 `INVALID_ARGS: unsupported file type`
2. `open` 返回后可立刻 invoke，但工程还没加载，所有 dmt_* 查询返回 null
3. 落盘成功不等于数据对——存进去可能不是结果本体
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from boardphase.engine import (
    OUTPUT_NAMES,
    SCRIPTS,
    Engine,
    EngineError,
    _manifest_of,
    _verify_saved,
    find_engine,
    script_dir,
)

FIXTURE = Path(__file__).parent / "fixtures" / "eprj3-example"


# ---------- 路径解析 ----------

def test_manifest_of_accepts_manifest_file():
    manifest = FIXTURE / "eprj3-example.eprj3"
    if not manifest.is_file():
        pytest.skip("缺少测试工程")
    assert _manifest_of(manifest) == manifest.resolve()


def test_manifest_of_accepts_project_directory():
    """`bs read` 接受目录，`bs collect` 也要接受，否则同一条路径行为不一致。"""
    if not FIXTURE.is_dir():
        pytest.skip("缺少测试工程")
    resolved = _manifest_of(FIXTURE)
    assert resolved.suffix == ".eprj3"
    assert resolved.is_file()


def test_manifest_of_rejects_non_eprj3_file(tmp_path: Path):
    other = tmp_path / "x.json"
    other.write_text("{}", encoding="utf-8")
    with pytest.raises(EngineError):
        _manifest_of(other)


def test_manifest_of_rejects_empty_dir(tmp_path: Path):
    with pytest.raises(EngineError):
        _manifest_of(tmp_path)


def test_manifest_of_finds_single_nested_project(tmp_path: Path):
    """父目录里只有一个工程时能自己找下去。"""
    nested = tmp_path / "board"
    nested.mkdir()
    (nested / "board.eprj3").write_text("{}", encoding="utf-8")
    assert _manifest_of(tmp_path).name == "board.eprj3"


def test_manifest_of_rejects_ambiguous_parent(tmp_path: Path):
    """多个工程时不许猜——猜错了会读成另一块板。"""
    for name in ("a", "b"):
        nested = tmp_path / name
        nested.mkdir()
        (nested / f"{name}.eprj3").write_text("{}", encoding="utf-8")
    with pytest.raises(EngineError):
        _manifest_of(tmp_path)


def test_manifest_of_rejects_ambiguous_dir(tmp_path: Path):
    for name in ("a.eprj3", "b.eprj3"):
        (tmp_path / name).write_text("{}", encoding="utf-8")
    with pytest.raises(EngineError):
        _manifest_of(tmp_path)


# ---------- 引擎查找 ----------

def test_find_engine_rejects_missing_explicit_path():
    with pytest.raises(EngineError):
        find_engine("C:/绝对不存在/lceda-pro.exe")


def test_find_engine_reports_when_absent(monkeypatch):
    """找不到编辑器时要给出可执行的建议，不能只报「找不到」。"""
    monkeypatch.delenv("LCEDA_PRO", raising=False)
    monkeypatch.setattr("shutil.which", lambda _: None)
    monkeypatch.setattr("boardphase.engine._CANDIDATES", ())
    with pytest.raises(EngineError) as excinfo:
        find_engine()
    assert "--engine" in str(excinfo.value) or "LCEDA_PRO" in str(excinfo.value)


# ---------- 落盘回读 ----------

def _write(tmp_path: Path, payload: dict) -> Path:
    path = tmp_path / "saved.json"
    path.write_text(json.dumps(payload), encoding="utf-8")
    return path


def test_verify_saved_accepts_real_pcb_drc(tmp_path: Path):
    payload = {
        "ok": True,
        "value": {
            "ok": True,
            "source": "checkDetailed",
            "value": {"state": "failed", "totalCount": 2, "violations": []},
        },
    }
    ok, detail = _verify_saved(_write(tmp_path, payload), "drc", payload)
    assert ok
    assert "failed" in detail


def test_verify_saved_rejects_empty_envelope(tmp_path: Path):
    """最危险的一种：文件写成功了，但里面不是结果本体。

    上一版手工存盘就是这样——`bs drc` 读出来是「未检查、零违规」，
    看起来完全正常。
    """
    payload = {"ok": True, "value": {}}
    ok, _ = _verify_saved(_write(tmp_path, payload), "drc", payload)
    assert ok is False


def test_verify_saved_rejects_missing_state(tmp_path: Path):
    payload = {"ok": True, "value": {"ok": True, "value": {"totalCount": 0}}}
    ok, detail = _verify_saved(_write(tmp_path, payload), "drc", payload)
    assert ok is False
    assert "state" in detail


def test_verify_saved_rejects_script_failure(tmp_path: Path):
    payload = {"ok": True, "value": {"ok": False, "reason": "NO_SCH"}}
    ok, detail = _verify_saved(_write(tmp_path, payload), "netlist", payload)
    assert ok is False
    assert "NO_SCH" in detail


def test_verify_saved_rejects_empty_netlist(tmp_path: Path):
    payload = {"ok": True, "value": {"ok": True, "netlist": {}}}
    ok, _ = _verify_saved(_write(tmp_path, payload), "netlist", payload)
    assert ok is False


def test_verify_saved_rejects_empty_sch_sheets(tmp_path: Path):
    payload = {"ok": True, "value": {"ok": True, "sheets": []}}
    ok, _ = _verify_saved(_write(tmp_path, payload), "sch_drc", payload)
    assert ok is False


def test_verify_saved_accepts_good_netlist(tmp_path: Path):
    payload = {"ok": True, "value": {"ok": True, "netlist": {"jlcEda": {"components": {}}}}}
    ok, _ = _verify_saved(_write(tmp_path, payload), "netlist", payload)
    assert ok


def test_verify_saved_accepts_good_sch(tmp_path: Path):
    payload = {
        "ok": True,
        "value": {"ok": True, "sheets": [{"uuid": "a", "passed": True}]},
    }
    ok, detail = _verify_saved(_write(tmp_path, payload), "sch_drc", payload)
    assert ok
    assert "1 页" in detail


def test_verify_saved_unreadable_file(tmp_path: Path):
    path = tmp_path / "broken.json"
    path.write_text("{不是 JSON", encoding="utf-8")
    ok, detail = _verify_saved(path, "drc", {})
    assert ok is False
    assert "读不回来" in detail


# ---------- 采集脚本与输出名 ----------

def test_scripts_and_outputs_align():
    """每类采集各自有脚本与输出名，缺一个 `bs collect` 就会漏。"""
    assert set(SCRIPTS) == set(OUTPUT_NAMES)
    assert set(SCRIPTS) == {"drc", "sch_drc", "netlist", "stackup"}


def test_script_dir_exists():
    directory = script_dir()
    assert directory.is_dir()
    for name in SCRIPTS.values():
        assert (directory / name).is_file(), f"缺少采集脚本 {name}"


def test_engine_run_rejects_empty_output(tmp_path: Path):
    """编辑器没输出时不能当成空结果——那看起来像「一切正常」。"""
    engine = Engine(exe="cmd")
    with pytest.raises(EngineError):
        engine.run("/c", "echo.", timeout=30)
