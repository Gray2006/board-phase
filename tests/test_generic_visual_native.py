"""New independent benign geometry: tiled art swatch only."""
import hashlib
import time
import pytest
from PySide6.QtWidgets import QApplication
from boardphase.mesh_panel import MeshPanel
from boardphase.render_feedback import PreviewState as S
from boardphase.visual_demo import create_panel

def wait(app,panel):
    deadline=time.monotonic()+30
    while time.monotonic()<deadline:
        app.processEvents()
        if panel.preview_status().state is S.CURRENT:
            return
        time.sleep(.01)
    raise AssertionError(panel.preview_status())

def tiles():
    faces=[]
    for i in range(32):
        for j in range(32):
            x=i/31;z=j/31
            color=((i*17)%256,(j*19)%256,108,255)
            faces.append((((x,0.,z),(x+.025,0.,z),(x,0.,z+.025)),color))
            faces.append((((x+.025,0.,z+.025),(x,0.,z+.025),(x+.025,0.,z)),color))
    return faces

def test_demo_entry(monkeypatch):
    monkeypatch.setenv("QT_QPA_PLATFORM","offscreen")
    monkeypatch.setenv("BOARDPHASE_EXPERIMENTAL_VIEW_REVIEW","1")
    monkeypatch.delenv("BOARDPHASE_EXPERIMENTAL_RASTER",raising=False)
    app=QApplication.instance() or QApplication([])
    m=create_panel()
    try:
        wait(app,m)
        assert m.mark_reviewed_view()
        assert m._backend_status=="python:default"
    finally:
        m.shutdown();m.close();app.processEvents()

@pytest.mark.parametrize("mode,status", [("1","rust:BPR1"),("auto","rust:BPR1:auto")])
def test_installed_native_actual_qimage(monkeypatch,mode,status):
    monkeypatch.setenv("QT_QPA_PLATFORM","offscreen")
    monkeypatch.setenv("BOARDPHASE_EXPERIMENTAL_VIEW_REVIEW","1")
    app=QApplication.instance() or QApplication([])
    faces=tiles()
    def render(value):
        monkeypatch.setenv("BOARDPHASE_EXPERIMENTAL_RASTER",value)
        m=MeshPanel();m.resize(640,480)
        try:
            m.set_faces(faces)
            wait(app,m)
            pixel=hashlib.sha256(m._frame.constBits()).hexdigest()
            assert m.mark_reviewed_view()
            return m._backend_status,pixel
        finally:
            m.shutdown();m.close();app.processEvents()
    py,reference=render("0")
    backend,actual=render(mode)
    assert py=="python:default"
    assert backend==status
    assert actual==reference
    print(mode,backend,actual)
