"""Standalone synthetic, non-engineering mesh preview for Linux Qt review."""
from .mesh_panel import MeshPanel

FACES = [
    (((0., 0., 0.), (1., 0., 0.), (0., 0., 1.)), (88, 98, 210, 255)),
    (((1.2, 0., 0.), (2., 0., 0.), (1.2, 0., .6)), (180, 60, 55, 255)),
]
OWNERS = ["left tile", "right tile"]

def create_panel():
    """Call on the Qt application thread after QApplication exists."""
    panel = MeshPanel()
    panel.setWindowTitle("通用三维预览示例")
    panel.resize(640, 480)
    panel.set_faces(FACES, OWNERS)
    return panel

def main():
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance() or QApplication([])
    panel = create_panel()
    try:
        panel.show()
        return app.exec()
    finally:
        panel.shutdown()

if __name__ == "__main__":
    raise SystemExit(main())
