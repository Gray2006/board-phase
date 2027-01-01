"""Installed generic viewport smoke/rollback, no domain input or infrastructure."""
import argparse
import hashlib
import json
import os
from pathlib import Path
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication
from boardphase.mesh_panel import MeshPanel
from boardphase.render_feedback import PreviewState
from boardphase.visual_demo import create_panel
from boardphase.visual_native_package import resolve_native


def decorative_tiles():
    faces = []
    for i in range(32):
        for j in range(32):
            x, z = i/31, j/31
            col = ((i*17)%256, (j*19)%256,108,255)
            faces.append((((x,0.,z),(x+.025,0.,z),(x,0.,z+.025)),col))
            faces.append((((x+.025,0.,z+.025),(x,0.,z+.025),(x+.025,0.,z)),col))
    return faces


def snapshot(app, panel):
    result = {}
    timer = QTimer(panel)
    timer.setInterval(10)

    def observe():
        status = panel.preview_status()
        if status.state is PreviewState.CURRENT:
            frame = panel._frame
            result.update({
                "state": status.state.value,
                "backend": panel._backend_status,
                "sha256": hashlib.sha256(frame.constBits()).hexdigest(),
                "width": frame.width(), "height": frame.height(),
                "saved": panel.mark_reviewed_view(),
            })
            timer.stop()
            app.quit()

    watchdog = QTimer(panel)
    watchdog.setSingleShot(True)
    watchdog.timeout.connect(app.quit)
    try:
        panel.show()
        timer.timeout.connect(observe)
        timer.start()
        watchdog.start(30000)
        app.exec()
        assert result, f"preview did not render: {panel.preview_status()}"
        assert result["saved"] is True
        return result
    finally:
        timer.stop()
        watchdog.stop()
        panel.shutdown()
        panel.close()
        app.processEvents()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("mode", choices=["present", "removed"])
    parser.add_argument("output", type=Path)
    parser.add_argument("--reference", type=Path)
    args = parser.parse_args()
    assert "site-packages" in str(Path(__import__("boardphase.mesh_panel",fromlist=[""]).__file__).resolve())
    os.environ["BOARDPHASE_EXPERIMENTAL_VIEW_REVIEW"] = "1"
    os.environ["BOARDPHASE_EXPERIMENTAL_RASTER"] = "0"
    app = QApplication([])
    app.setQuitOnLastWindowClosed(False)
    resolved = resolve_native()
    assert resolved.status == ("ready" if args.mode == "present" else "missing")
    demo = snapshot(app, create_panel())
    assert demo["backend"] == "python:default"

    def render(mode):
        os.environ["BOARDPHASE_EXPERIMENTAL_RASTER"] = mode
        panel = MeshPanel()
        panel.resize(640,480)
        panel.set_faces(decorative_tiles())
        return snapshot(app, panel)

    default = render("0")
    explicit = render("1")
    auto = render("auto")
    assert default["backend"] == "python:default"
    expected = ("rust:BPR1","rust:BPR1:auto") if args.mode == "present" else ("python:fallback:missing","python:fallback:missing")
    assert (explicit["backend"], auto["backend"]) == expected
    assert default["sha256"] == explicit["sha256"] == auto["sha256"]
    assert (default["width"], default["height"]) == (explicit["width"], explicit["height"]) == (auto["width"], auto["height"])
    receipt = {"mode":args.mode, "resolution":resolved.status, "demo":demo,
               "default":default, "explicit":explicit, "auto":auto}
    if args.mode == "removed":
        assert args.reference is not None
        before = json.loads(args.reference.read_text(encoding="utf-8"))
        assert before["mode"] == "present"
        assert before["default"] == default
        assert before["demo"] == demo
    args.output.write_text(json.dumps(receipt, indent=2, sort_keys=True)+"\n", encoding="utf-8")
    print(json.dumps(receipt, sort_keys=True))

if __name__ == "__main__":
    main()
