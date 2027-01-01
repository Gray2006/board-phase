import threading
import time
import numpy as np
import pytest
from PySide6.QtWidgets import QApplication
from boardphase import mesh_panel as mp
from boardphase.render_feedback import PreviewState as S

def wait(app,predicate):
    deadline=time.monotonic()+20
    while time.monotonic()<deadline and not predicate():
        app.processEvents();time.sleep(.005)
    assert predicate()

# Two ordinary triangles of different sizes and colors; no engineering inputs.
FACES=[
    (((0.,0.,0.),(1.,0.,0.),(0.,0.,1.)),(88,98,210,255)),
    (((1.2,0.,0.),(2.,0.,0.),(1.2,0.,.6)),(180,60,55,255)),
]
OWNERS=["left tile","right tile"]

@pytest.fixture
def panel(monkeypatch):
    monkeypatch.setenv("QT_QPA_PLATFORM","offscreen")
    monkeypatch.setenv("BOARDPHASE_EXPERIMENTAL_VIEW_REVIEW","1")
    monkeypatch.setenv("BOARDPHASE_EXPERIMENTAL_RASTER","0")
    monkeypatch.delenv("BOARDPHASE_EXPERIMENTAL_RENDER_FEEDBACK",raising=False)
    app=QApplication.instance() or QApplication([])
    m=mp.MeshPanel()
    m.resize(400,300)
    try:
        yield app,m
    finally:
        m.shutdown();m.close();app.processEvents()

def test_saved_view_and_selection_restore(panel):
    app,m=panel
    assert len(m.actions())==3
    assert not any(a.isEnabled() for a in m.actions())
    m.set_faces(FACES,OWNERS)
    assert not m.mark_reviewed_view()
    wait(app,lambda:m.preview_status().state is S.CURRENT)
    m.highlight_refs([OWNERS[0]])
    wait(app,lambda:m.preview_status().state is S.CURRENT)
    pixels=m._frame.copy()
    m._save_view.trigger()
    assert m._restore_view.isEnabled()
    m.yaw=95.;m.zoom=2.0;m.highlight_refs([OWNERS[1]])
    wait(app,lambda:m.preview_status().state is S.CURRENT)
    assert m._frame!=pixels
    m._restore_view.trigger()
    assert m.preview_status().state is S.PENDING
    assert not m._save_view.isEnabled()
    assert m.highlighted=={OWNERS[0]}
    wait(app,lambda:m.preview_status().state is S.CURRENT)
    assert m.yaw==20. and m.zoom==1.
    assert m._frame==pixels
    assert m.accessibleDescription().startswith("当前预览已更新")
    assert "已有保存视角" in m.accessibleDescription()

def test_clear_and_new_scene_invalidate_saved_view(panel):
    app,m=panel
    m.set_faces(FACES,OWNERS)
    wait(app,lambda:m.preview_status().state is S.CURRENT)
    assert m.mark_reviewed_view()
    m.set_faces(FACES[::-1],OWNERS[::-1])
    assert not m.restore_reviewed_view()
    assert not m._restore_view.isEnabled()
    wait(app,lambda:m.preview_status().state is S.CURRENT)
    m.mark_reviewed_view()
    m.clear()
    assert not m.restore_reviewed_view()
    assert m.accessibleDescription()=="尚未载入预览"
    m.shutdown()
    assert m.accessibleDescription()=="预览已关闭"
    assert not m.retry_preview()

def test_failed_update_retry_does_not_replace_review(panel,monkeypatch):
    app,m=panel
    m.set_faces(FACES,OWNERS)
    wait(app,lambda:m.preview_status().state is S.CURRENT)
    assert m.mark_reviewed_view()
    old=m._reviewed_view
    original=mp.rasterize
    fail=[True]
    def raster(*a):
        if fail[0]:
            raise RuntimeError()
        return original(*a)
    monkeypatch.setattr(mp,'rasterize',raster)
    m.yaw=68.;m._request_frame()
    wait(app,lambda:m.preview_status().state is S.FAILED_PREVIOUS)
    assert "上一帧" in m.accessibleDescription()
    assert m._retry_view.isEnabled() and not m._save_view.isEnabled()
    assert not m.mark_reviewed_view() and m._reviewed_view==old
    fail[0]=False
    m._retry_view.trigger()
    wait(app,lambda:m.preview_status().state is S.CURRENT)
    assert not m.retry_preview()
    assert m.restore_reviewed_view()
    wait(app,lambda:m.preview_status().state is S.CURRENT)
    assert m.yaw==20

def test_inflight_different_selection_cannot_overwrite_restored_view(panel,monkeypatch):
    app,m=panel
    m.set_faces(FACES,OWNERS)
    wait(app,lambda:m.preview_status().state is S.CURRENT)
    m.highlight_refs([OWNERS[0]])
    wait(app,lambda:m.preview_status().state is S.CURRENT)
    m.mark_reviewed_view()
    old=m._frame.copy()
    entered=threading.Event();release=threading.Event()
    original=mp.rasterize
    def raster(*args):
        entered.set()
        assert release.wait(20)
        return original(*args)
    monkeypatch.setattr(mp,'rasterize',raster)
    try:
        m.highlight_refs([OWNERS[1]])
        wait(app,entered.is_set)
        assert m.restore_reviewed_view()
        assert m._frame is None
    finally:
        release.set()
    wait(app,lambda:m.preview_status().state is S.CURRENT)
    assert m._frame==old and m.highlighted=={OWNERS[0]}
    assert any(r.disposition.value=="obsolete_scene" for r in m.frame_feedback())

def test_default_has_no_review_ui(monkeypatch):
    monkeypatch.setenv("QT_QPA_PLATFORM","offscreen")
    monkeypatch.delenv("BOARDPHASE_EXPERIMENTAL_VIEW_REVIEW",raising=False)
    monkeypatch.delenv("BOARDPHASE_EXPERIMENTAL_RENDER_FEEDBACK",raising=False)
    app=QApplication.instance() or QApplication([])
    m=mp.MeshPanel()
    try:
        assert len(m.actions())==0 and not m.mark_reviewed_view()
        assert not m.restore_reviewed_view() and not m.retry_preview()
    finally:
        m.shutdown();m.close();app.processEvents()
