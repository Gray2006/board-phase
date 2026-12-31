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
import sys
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


def test_engine_run_rejects_empty_output():
    """编辑器没输出时不能当成空结果——那看起来像「一切正常」。"""
    engine = Engine(exe=sys.executable)
    with pytest.raises(EngineError, match="编辑器没有输出"):
        engine.run("-c", "print()", timeout=30)


# ---------- 重试判据：什么错值得再试一次 ----------

@pytest.mark.parametrize(
    "message",
    [
        "ENOENT: no such file or directory, open 'probe.js'",
        "cannot read .tmp/probe/ready.js",
        "INVALID_ARGS: --code-file",
        "会话不存在：abc123",
    ],
)
def test_transient_rejects_unfixable_errors(message: str):
    """等一会儿也不会变好的错，不许重试。

    早先不分青红皂白全部重试，一个被清理的探针目录能让每次采集白等 60 秒，
    最后还报「可能工程很大」——完全误导。
    """
    from boardphase.engine import _is_transient

    assert _is_transient(message) is False


@pytest.mark.parametrize(
    "message",
    [
        "命令空间还没挂上",
        "timeout waiting for command space",
        "编辑器没有输出",
    ],
)
def test_transient_allows_retryable_errors(message: str):
    from boardphase.engine import _is_transient

    assert _is_transient(message) is True


# ---------- 空壳检测：open 返回 ok 不等于工程加载了 ----------

def _engine_with_sessions(monkeypatch, sessions: list[dict]) -> Engine:
    engine = Engine(exe="lceda-pro")
    monkeypatch.setattr(engine, "sessions", lambda: sessions)
    return engine


def test_shell_check_detects_missing_project_name(monkeypatch, tmp_path: Path):
    """清单与文档目录错位时，编辑器开空壳却返回 ok。

    判据是窗口标题：正常是 `<工程名> | 嘉立创EDA`，空壳没有工程名。
    """
    project = tmp_path / "555呼吸灯.eprj3"
    project.write_text("{}", encoding="utf-8")
    engine = _engine_with_sessions(
        monkeypatch,
        [{"path": str(project.resolve()), "title": "嘉立创EDA(专业版) - V4.1.128"}],
    )
    # 标题永远不出工程名 → 等满 8 秒才判空壳。测试里把等待缩短
    monkeypatch.setattr("time.sleep", lambda _: None)
    assert "空壳" in engine.shell_check(project)


def test_shell_check_accepts_loaded_project(monkeypatch, tmp_path: Path):
    project = tmp_path / "eprj3-example.eprj3"
    project.write_text("{}", encoding="utf-8")
    engine = _engine_with_sessions(
        monkeypatch,
        [{"path": str(project.resolve()), "title": "eprj3-example | 嘉立创EDA(专业版)"}],
    )
    assert engine.shell_check(project) == ""


def test_shell_check_tolerates_race(monkeypatch, tmp_path: Path):
    """刚 open 完标题还是 `JLCEDA Pro`，不能立刻判空壳。

    真误伤过：正常工程被拦下来。所以检测要带等待，标题更新后才算数。
    """
    project = tmp_path / "board.eprj3"
    project.write_text("{}", encoding="utf-8")
    calls = {"n": 0}

    def sessions():
        calls["n"] += 1
        # 前两次还是初始标题，第三次才更新
        title = "JLCEDA Pro" if calls["n"] <= 2 else "board | 嘉立创EDA(专业版)"
        return [{"path": str(project.resolve()), "title": title}]

    engine = Engine(exe="lceda-pro")
    monkeypatch.setattr(engine, "sessions", sessions)
    monkeypatch.setattr("time.sleep", lambda _: None)
    assert engine.shell_check(project) == ""


def test_shell_check_silent_when_session_unknown(monkeypatch, tmp_path: Path):
    """查不到会话就不判——报「空壳」属于猜。"""
    project = tmp_path / "x.eprj3"
    project.write_text("{}", encoding="utf-8")
    engine = _engine_with_sessions(monkeypatch, [])
    monkeypatch.setattr("time.sleep", lambda _: None)
    assert engine.shell_check(project) == ""


def test_ready_session_not_rejected_for_generic_title(monkeypatch, tmp_path: Path):
    project = tmp_path / "board.eprj3"
    project.touch()
    engine = _engine_with_sessions(monkeypatch, [
        {"sessionId": "sid", "path": str(project), "title": "JLCEDA Pro - V4.1.140"},
    ])
    monkeypatch.setattr(engine, "wait_ready", lambda sid: sid == "sid")
    monkeypatch.setattr(engine, "shell_check", lambda _p: pytest.fail("title must not gate ready API"))
    assert engine.wait_project_ready("sid", project) is True


def test_ready_session_rejects_different_project(monkeypatch, tmp_path: Path):
    project = tmp_path / "board.eprj3"
    engine = _engine_with_sessions(monkeypatch, [
        {"sessionId": "sid", "path": str(tmp_path / "other.eprj3")},
    ])
    monkeypatch.setattr(engine, "wait_ready", lambda _: True)
    with pytest.raises(EngineError, match="路径"):
        engine.wait_project_ready("sid", project)


def test_loading_error_keeps_title_as_advisory(monkeypatch, tmp_path: Path):
    engine = Engine(exe="lceda-pro")
    def fail_probe(_):
        raise EngineError("actual readiness failed")
    monkeypatch.setattr(engine, "wait_ready", fail_probe)
    monkeypatch.setattr(engine, "shell_check", lambda _p: "疑似空壳")
    with pytest.raises(EngineError, match="(?s)actual readiness failed.*辅助线索"):
        engine.wait_project_ready("sid", tmp_path / "board.eprj3")


def test_installed_scripts_are_preferred(tmp_path, monkeypatch):
    from boardphase import engine as module

    package = tmp_path / "boardphase"
    installed = package / "scripts"
    adjacent = tmp_path / "scripts"
    for folder in (installed, adjacent):
        folder.mkdir(parents=True)
        for name in (*SCRIPTS.values(), "route_easyeda.js", "repair_easyeda_width.js"):
            (folder / name).write_text("test asset")
    monkeypatch.setattr(module, "__file__", str(package / "engine.py"))
    assert script_dir() == installed
    (installed / "collect_drc.js").unlink()
    with pytest.raises(EngineError, match="运行资源不完整"):
        script_dir()


def test_source_and_frozen_script_layout(tmp_path, monkeypatch):
    from boardphase import engine as module

    scripts = tmp_path / "scripts"
    scripts.mkdir()
    monkeypatch.setattr(module, "__file__", str(tmp_path / "boardphase" / "engine.py"))
    for name in (*SCRIPTS.values(), "route_easyeda.js", "repair_easyeda_width.js"):
        (scripts / name).write_text("test asset")
    assert script_dir() == scripts
    (scripts / "route_easyeda.js").unlink()
    with pytest.raises(EngineError, match="运行资源不完整"):
        script_dir()
