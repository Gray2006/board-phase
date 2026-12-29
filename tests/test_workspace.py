"""Desktop state tests use a private settings file and no running WebEngine."""
from pathlib import Path
from types import SimpleNamespace

import pytest

pytest.importorskip("PySide6.QtWebEngineWidgets")
from PySide6.QtCore import QSettings
from boardphase.desktop import DEMO, Window
from boardphase.tutorial import cached


def test_recent_projects(tmp_path):
    settings = QSettings(str(tmp_path / "test.ini"), QSettings.Format.IniFormat)
    ui = SimpleNamespace(settings=settings, root=tmp_path / "reviews")
    ui.recent_paths = lambda: Window.recent_paths(ui)
    for i in range(10):
        Window.remember(ui, tmp_path / f"{i}.kicad_pcb")
    last = tmp_path / "5.kicad_pcb"
    Window.remember(ui, last)
    Window.remember(ui, DEMO)
    Window.remember(ui, cached(ui.root))
    settings.sync()
    ui.settings = QSettings(settings.fileName(), QSettings.Format.IniFormat)
    paths = [Path(p) for p in ui.recent_paths()]
    assert paths[0] == last
    assert len(set(paths)) == len(paths) == 8
    assert DEMO not in paths and cached(ui.root) not in paths


def test_draft_isolation_and_send_completion():
    class Input:
        value = ""

        def text(self):
            return self.value

        def setText(self, text):
            self.value = text

        def clear(self):
            self.value = ""

    ui = SimpleNamespace(current=None, drafts={}, question=Input())

    def switch(path):
        Window.switch_draft(ui, path)
        ui.current = SimpleNamespace(source=path)

    switch("a")
    ui.question.setText("U1 的供电")
    switch("b")
    assert not ui.question.text()
    ui.question.setText("下一条")
    Window.clear_sent(ui, "上一条")
    assert ui.question.text() == "下一条"
    switch("a")
    assert ui.question.text() == "U1 的供电"
    Window.clear_sent(ui, "U1 的供电")
    switch("b")
    assert ui.question.text() == "下一条"
    switch("a")
    assert not ui.question.text()


def test_demo_prompts_have_grounded_replies(tmp_path):
    from boardphase.desktop import suggested_questions
    from boardphase.workbench import inspect_board, evidence_for, ask

    snap = inspect_board(DEMO, tmp_path)
    for question, net in zip(suggested_questions(snap), ("/IN1", "/OUT2", "/OUT3"), strict=True):
        assert net in ask(evidence_for(snap, question), "offline", "")
