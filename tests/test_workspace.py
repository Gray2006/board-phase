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
