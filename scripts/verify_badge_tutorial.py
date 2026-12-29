"""Run the desktop guide against a local, pinned official Prompt Badge checkout."""
import argparse
import json
import shutil
import sys
import tempfile
from pathlib import Path

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication, QMessageBox

from boardphase import tutorial
from boardphase.desktop import STYLE, Window


def verify(project, root):
    dest = tutorial.cached(root).parent
    for name in tutorial.FILES:
        (dest / name).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(project / name, dest / name)
    tutorial.prepare(root)
    app = QApplication([])
    app.setStyleSheet(STYLE)
    window = Window(root)
    window.resize(1024, 720)
    window.show()
    results = []

    def inspect():
        if isinstance(app.activeModalWidget(), QMessageBox):
            print(app.activeModalWidget().text(), file=sys.stderr)
            app.exit(1)
        elif not window.current:
            QTimer.singleShot(100, inspect)
        else:
            window.web.page().runJavaScript("""
                typeof views === 'undefined' ? '' : JSON.stringify([
                  document.body.classList.contains('preview'),layer.value,lookup.value,
                  document.querySelectorAll('.picked').length,views[0].viewBox.baseVal.width,
                  window.scrollY])
            """, check)

    def check(value):
        if not value:
            QTimer.singleShot(100, inspect)
            return
        preview, layer, query, picked, width, scroll = json.loads(value)
        matches = [
            preview and width > 50 and not layer,
            preview and layer == "Inner1",
            preview and query == "U5" and picked > 0 and width <= 10,
            preview and not query and width == 6,
            not preview and scroll > 0,
        ]
        if not matches[len(results)]:
            QTimer.singleShot(100, inspect)
            return
        results.append(json.loads(value))
        window.next_step.click()
        if len(results) == len(matches):
            print(json.dumps(results))
            app.exit(0 if window.sidebar.currentIndex() == 0 else 2)
        else:
            QTimer.singleShot(100, inspect)

    QTimer.singleShot(0, window.begin.click)
    QTimer.singleShot(200, inspect)
    QTimer.singleShot(40000, lambda: app.exit(3))
    return app.exec()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("project", type=Path, help="board/rev3-4layer directory")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as temp:
        sys.exit(verify(args.project, Path(temp) / "reviews"))
