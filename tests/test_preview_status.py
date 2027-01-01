import os, time, threading
import numpy as np
import pytest
from boardphase.render_feedback import PreviewState as S, preview_status

@pytest.mark.parametrize("args, expected, displayed",[
 ({'closing':True},S.CLOSED,None),
 ({'has_faces':False},S.EMPTY,None),
 ({},S.CURRENT,42),
 ({'displayed_generation':41},S.PENDING_PREVIOUS,41),
 ({'has_frame':False},S.PENDING,None),
 ({'error':'unknown'},S.FAILED,None),
 ({'displayed_generation':40,'error':'failed'},S.FAILED_PREVIOUS,40),
 ({'has_frame':False,'error':'failed'},S.FAILED,None),
 ({'displayed_generation':43},S.PENDING,None),
 ({'displayed_generation':-1},S.PENDING,None)])
def test_status(args,expected,displayed):
    data=dict(closing=False,has_faces=True,generation=42,displayed_generation=42,has_frame=True,error=None)
    data.update(args)
    result=preview_status(**data)
    assert result.state is expected
    assert result.displayed_generation==displayed
    assert result.message_zh and result.desired_generation==42
    assert not hasattr(result,'frame')  # no raw visual state
    if expected is S.PENDING_PREVIOUS or expected is S.FAILED_PREVIOUS:
        assert "上一帧" in result.message_zh

def wait(app,predicate):
    until=time.monotonic()+15
    while time.monotonic()<until and not predicate():
        app.processEvents();time.sleep(.005)
    assert predicate()

def test_real_mesh_panel_feedback_status(monkeypatch):
    from PySide6.QtWidgets import QApplication
    from boardphase import mesh_panel as mp
    monkeypatch.setenv('QT_QPA_PLATFORM','offscreen')
    monkeypatch.setenv('BOARDPHASE_EXPERIMENTAL_RENDER_FEEDBACK','1')
    monkeypatch.setenv('BOARDPHASE_EXPERIMENTAL_RASTER','0')
    app=QApplication.instance() or QApplication([])
    m=mp.MeshPanel(); m.resize(400,300)
    real=mp.rasterize
    event=threading.Event(); release=threading.Event(); fail=[False]
    def raster(*a):
        if fail[0]:
            event.set()
            assert release.wait(15)
            raise ValueError()
        return real(*a)
    monkeypatch.setattr(mp,'rasterize',raster)
    try:
        assert m.preview_status().state is S.EMPTY
        m.set_faces([(((0.,0.,0.),(1.,0.,0.),(0.,0.,1.)),(255,0,0,255))])
        assert m.preview_status().state is S.PENDING
        wait(app,lambda:m.preview_status().state is S.CURRENT)
        old=m.preview_status().displayed_generation
        fail[0]=True
        m.yaw=81.;m._request_frame()
        wait(app,event.is_set)
        assert m.preview_status().state is S.PENDING_PREVIOUS
        assert m.preview_status().displayed_generation==old
        release.set()
        wait(app,lambda:m.preview_status().state is S.FAILED_PREVIOUS)
        assert m.preview_status().displayed_generation==old
        fail[0]=False;m.yaw=90.;m._request_frame()
        wait(app,lambda:m.preview_status().state is S.CURRENT)
        assert m.preview_status().displayed_generation>old
        m.clear();assert m.preview_status().state is S.EMPTY
    finally:
        release.set();m.shutdown();m.close();app.processEvents()
    assert m.preview_status().state is S.CLOSED

def test_default_visual_feedback_remains_disabled(monkeypatch):
    from PySide6.QtWidgets import QApplication
    from boardphase.mesh_panel import MeshPanel
    monkeypatch.setenv('QT_QPA_PLATFORM','offscreen')
    monkeypatch.delenv('BOARDPHASE_EXPERIMENTAL_RENDER_FEEDBACK',raising=False)
    app=QApplication.instance() or QApplication([])
    panel=MeshPanel()
    try: assert panel.frame_feedback()==() and panel._feedback is None
    finally: panel.shutdown();panel.close();app.processEvents()
