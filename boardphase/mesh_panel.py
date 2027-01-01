"""Offline software depth-buffered viewport; native image remains authoritative."""
from math import cos,sin,radians,sqrt
from dataclasses import dataclass
import os
import numpy as np
from PySide6.QtCore import Qt,QThread,QTimer
from PySide6.QtGui import QPainter,QColor,QImage,QAction
from PySide6.QtWidgets import QWidget
from .rust_visual_backend import opted_in, auto_opted_in, render_visual
from .render_feedback import Feedback, Disposition, classify_frame, opted_into_feedback, PreviewState, preview_status


def rasterize(faces,colors,width,height,yaw,pitch,zoom):
    """Local orthographic mesh view; z-buffer avoids painter-order occlusion."""
    cy,sy=cos(radians(yaw)),sin(radians(yaw))
    cp,sp=cos(radians(pitch)),sin(radians(pitch))
    rotation=np.array([[cy,0,-sy],[-sy*sp,cp,-cy*sp],[sy*cp,sp,cy*cp]])
    pts=faces@rotation.T
    normals=np.cross(pts[:,1]-pts[:,0],pts[:,2]-pts[:,0])
    lengths=np.linalg.norm(normals,axis=1)
    shade=.55+.45*np.abs(normals@np.array([.25,.35,.90]))/np.maximum(lengths,1e-12)
    rgb=np.clip(np.rint(colors[:,:3]*shade[:,None]),0,255).astype(np.uint8)
    scale=min(width,height)*.42*zoom
    pts[:,:,:2]*=scale
    pts[:,:,0]+=width/2
    pts[:,:,1]=height/2-pts[:,:,1]
    canvas=np.empty((height,width,4),dtype=np.uint8)
    canvas[:]=[220,229,232,255]
    depth=np.full((height,width),-np.inf,dtype=np.float64)
    # First paint opaque surfaces, then simple blended surfaces back-to-front.
    alpha=colors[:,3]
    opaque=np.flatnonzero(alpha==255)
    blended=np.flatnonzero(alpha<255)
    blended=blended[np.argsort(pts[blended,:,2].mean(axis=1))]
    # Pixel centers, not enclosing integer boxes: triangles containing no
    # pixel centers cannot contribute. Vectorize this exact rejection test.
    minimum=pts[:,:,:2].min(axis=1)
    maximum=pts[:,:,:2].max(axis=1)
    margin=np.maximum(1e-8,(maximum-minimum)*2e-8)
    edge_min=np.ceil(minimum-.5-margin)
    edge_max=np.floor(maximum-.5+margin)
    lo=np.maximum(edge_min,[0,0]).astype(np.int64)
    hi=np.minimum(edge_max,[width-1,height-1]).astype(np.int64)
    a,b,c=pts[:,0],pts[:,1],pts[:,2]
    denominators=(b[:,1]-c[:,1])*(a[:,0]-c[:,0])+(c[:,0]-b[:,0])*(a[:,1]-c[:,1])
    valid=(lengths>=1e-12)&(np.abs(denominators)>=1e-9)&(lo<=hi).all(axis=1)
    order=np.concatenate((opaque,blended))
    for i in order[valid[order]]:
        a,b,c=pts[i]
        xmin,ymin=lo[i];xmax,ymax=hi[i]
        den=denominators[i]
        x=np.arange(xmin,xmax+1)[None,:]+.5
        y=np.arange(ymin,ymax+1)[:,None]+.5
        u=((b[1]-c[1])*(x-c[0])+(c[0]-b[0])*(y-c[1]))/den
        v=((c[1]-a[1])*(x-c[0])+(a[0]-c[0])*(y-c[1]))/den
        w=1-u-v
        z=u*a[2]+v*b[2]+w*c[2]
        region=depth[ymin:ymax+1,xmin:xmax+1]
        mask=(u>=-1e-8)&(v>=-1e-8)&(w>=-1e-8)&(z>=region)
        if not mask.any():
            continue
        pixels=canvas[ymin:ymax+1,xmin:xmax+1,:3]
        if alpha[i]==255:
            pixels[mask]=rgb[i]
            region[mask]=z[mask]
        else:
            f=alpha[i]/255.
            pixels[mask]=np.rint(pixels[mask]*(1-f)+rgb[i]*f).astype(np.uint8)
    return canvas


class RenderJob(QThread):
    def __init__(self,scene,generation,args,experimental=False,auto_routing=False,scene_hint=None):
        super().__init__()
        self.scene=scene
        self.generation=generation
        self.args=args
        self.experimental=experimental
        self.auto_routing=auto_routing
        self.scene_hint=scene_hint
        self.backend_status=None
        self.frame=None
        self.error=None

    def run(self):
        try:
            self.frame,self.backend_status=render_visual(rasterize,self.args,experimental=self.experimental,auto_routing=self.auto_routing,scene_hint=self.scene_hint)
        except Exception as exc:
            self.error=type(exc).__name__


@dataclass(frozen=True)
class ReviewedView:
    yaw: float
    pitch: float
    zoom: float
    selected: frozenset


class MeshPanel(QWidget):
    def __init__(self):
        super().__init__()
        self.faces=[]
        self.geometry=None
        self.colors=None
        self._base_colors=None
        self._owners=[]
        self.highlighted=set()
        self.yaw=20.
        self.pitch=58.
        self.zoom=1.
        self.last=None
        self._scene=0
        self._generation=0
        self._display_generation=-1
        self._active=None
        self._pending=False
        self._frame=None
        self._error=None
        self._closing=False
        self._auto_raster=auto_opted_in()
        self._experimental_raster=opted_in() or self._auto_raster
        self._backend_status=None
        self._raster_failure=None
        self._scene_hint=None
        self._view_review=os.environ.get("BOARDPHASE_EXPERIMENTAL_VIEW_REVIEW")=="1"
        self._reviewed_view=None
        self._feedback=Feedback() if opted_into_feedback() or self._view_review else None
        self._timer=QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self._launch_frame)
        self.setMinimumSize(300,220)
        self.setCursor(Qt.CursorShape.OpenHandCursor)
        if self._view_review:
            self.setAccessibleName("三维预览")
            self._save_view=QAction("保存当前视角",self)
            self._restore_view=QAction("恢复已保存视角",self)
            self._retry_view=QAction("重试预览",self)
            self._save_view.triggered.connect(self.mark_reviewed_view)
            self._restore_view.triggered.connect(self.restore_reviewed_view)
            self._retry_view.triggered.connect(self.retry_preview)
            for action in (self._save_view,self._restore_view,self._retry_view):
                self.addAction(action)
            self.setContextMenuPolicy(Qt.ContextMenuPolicy.ActionsContextMenu)
            self._sync_review_ui()

    def _sync_review_ui(self):
        if not self._view_review:
            return
        status=self.preview_status()
        self._save_view.setEnabled(status.state is PreviewState.CURRENT)
        self._restore_view.setEnabled(self._reviewed_view is not None and
                                     bool(self.faces) and not self._closing)
        self._retry_view.setEnabled(status.state in (PreviewState.FAILED,PreviewState.FAILED_PREVIOUS))
        self.setAccessibleDescription(status.message_zh + ("；已有保存视角" if self._restore_view.isEnabled() else ""))

    def mark_reviewed_view(self):
        """Save only a currently displayed view; memory is local to this scene."""
        if not self._view_review or self.preview_status().state is not PreviewState.CURRENT:
            return False
        self._reviewed_view=ReviewedView(self.yaw,self.pitch,self.zoom,frozenset(self.highlighted))
        self._sync_review_ui()
        return True

    def restore_reviewed_view(self):
        """Restore the explicit saved view without accepting an obsolete frame."""
        if not self._view_review or self._reviewed_view is None or not self.faces or self._closing:
            return False
        view=self._reviewed_view
        self.yaw,self.pitch,self.zoom=view.yaw,view.pitch,view.zoom
        if self.highlighted!=view.selected:
            self.highlight_refs(view.selected)
        else:
            self._request_frame()
        return True

    def retry_preview(self):
        if not self._view_review or self.preview_status().state not in (PreviewState.FAILED,PreviewState.FAILED_PREVIOUS):
            return False
        self._request_frame()
        return True

    def clear(self):
        self._reviewed_view=None
        self.faces=[]
        self.geometry=self.colors=self._base_colors=None
        self._scene_hint=None
        self._owners=[]
        self.highlighted=set()
        self._scene+=1
        self._generation+=1
        self._display_generation=-1
        self._pending=False
        self._timer.stop()
        self._frame=None
        self._error=None
        self._backend_status=None
        self.setToolTip(self._raster_failure or "")
        self.last=None
        self.setCursor(Qt.CursorShape.OpenHandCursor)
        self._sync_review_ui()
        self.update()

    def set_faces(self,faces,owners=None):
        geometry=np.array([points for points,_ in faces],dtype=np.float64)
        colors=np.array([color for _,color in faces],dtype=np.uint8)
        lo=geometry.min(axis=(0,1));hi=geometry.max(axis=(0,1))
        center=(lo+hi)/2
        radius=np.linalg.norm(hi-lo)/2
        if not np.isfinite(radius) or radius<=0:
            raise ValueError("网格没有有效尺寸")
        if owners is not None and len(owners)!=len(faces):
            raise ValueError("组件网格身份数量不一致")
        self.clear()
        self.faces=faces
        self.geometry=(geometry-center)/radius
        self.colors=colors
        if self._auto_raster:
            # Pose-independent hint computed once; it only declines to original Python.
            normals=np.cross(self.geometry[:,1]-self.geometry[:,0],self.geometry[:,2]-self.geometry[:,0])
            self._scene_hint=int(np.count_nonzero(np.any(normals!=0,axis=1)))
        self._base_colors=colors.copy()
        self._owners=list(owners) if owners is not None else [None]*len(faces)
        self.reset()

    def highlight_refs(self,references):
        names=set(references)&set(self._owners)
        names.discard(None)
        if names==self.highlighted or self._base_colors is None:
            return sorted(names)
        self.colors=self._base_colors.copy()
        for i,owner in enumerate(self._owners):
            if owner in names:
                self.colors[i,:3]=[45,225,199]
        self.highlighted=names
        # Old highlighted colors must not reappear from an in-flight worker.
        self._scene+=1
        self._frame=None
        self._display_generation=-1
        self._request_frame()
        return sorted(names)

    def reset(self):
        self.yaw=20.;self.pitch=58.;self.zoom=1.
        self._request_frame()

    def _request_frame(self):
        if not self.faces or self._closing:
            return
        self._generation+=1
        self._error=None
        self._pending=True
        self._timer.start(24)
        self._sync_review_ui()
        self.update()

    def _launch_frame(self):
        if self._active is not None or not self._pending or not self.faces or self._closing:
            return
        self._pending=False
        # Interaction uses a smaller pixel target, not a reduced triangle count.
        # Release schedules a full-resolution final frame.
        limit=448 if self.last is not None else 896
        ratio=min(1.,limit/max(self.width(),self.height(),1))
        width,height=max(1,round(self.width()*ratio)),max(1,round(self.height()*ratio))
        task=RenderJob(self._scene,self._generation,(self.geometry,self.colors,width,height,self.yaw,self.pitch,self.zoom),experimental=self._experimental_raster and self._raster_failure is None,auto_routing=self._auto_raster,scene_hint=self._scene_hint)
        self._active=task
        task.finished.connect(self._frame_finished)
        task.start()

    def _frame_finished(self):
        task=self._active
        if task is None:
            return
        self._active=None
        if self._feedback is not None:
            self._finish_reviewed_frame(task)
        elif task.scene==self._scene and self.faces and not self._closing:
            if task.frame is not None:
                rgba=task.frame
                height,width=rgba.shape[:2]
                self._frame=QImage(rgba.data,width,height,rgba.strides[0],QImage.Format.Format_RGBA8888).copy()
                self._display_generation=task.generation
                self._backend_status=task.backend_status
                if task.backend_status in {"python:fallback:missing","python:fallback:incomplete",
                                           "python:fallback:process","python:fallback:timeout","python:fallback:integrity"}:
                    self._raster_failure=task.backend_status
                self.setToolTip(self._raster_failure or (task.backend_status if self._experimental_raster else ""))
            elif task.generation==self._generation:
                self._error=task.error or "render"
            self.update()
        task.deleteLater()
        if self._pending and self.faces and not self._closing:
            self._timer.start(0)

    def _finish_reviewed_frame(self,task):
        width,height=task.args[2:4]
        decision=classify_frame(scene=task.scene,generation=task.generation,current_scene=self._scene,
            current_generation=self._generation,closing=self._closing,has_faces=bool(self.faces),
            frame=task.frame,width=width,height=height)
        self._feedback.record(task.scene,task.generation,self._generation,decision,task.backend_status)
        if decision in (Disposition.CLOSED,Disposition.OBSOLETE_SCENE):
            return
        # Same-scene actual transport failure is independent of whether pose was superseded.
        if task.backend_status in {"python:fallback:missing","python:fallback:incomplete",
                                    "python:fallback:process","python:fallback:timeout","python:fallback:integrity"}:
            self._raster_failure=task.backend_status
            self.setToolTip(self._raster_failure)
        if decision is Disposition.ACCEPTED:
            rgba=task.frame
            self._frame=QImage(rgba.data,width,height,rgba.strides[0],QImage.Format.Format_RGBA8888).copy()
            self._display_generation=task.generation
            self._backend_status=task.backend_status
            self.setToolTip(self._raster_failure or (task.backend_status if self._experimental_raster else ""))
        elif decision is Disposition.INVALID:
            self._error="invalid_frame"
        elif decision is Disposition.FAILED:
            self._error=task.error or "render"
        # Superseded frame: retain last valid image, pending scheduler renders latest pose.
        self._sync_review_ui()
        self.update()

    def frame_feedback(self):
        return () if self._feedback is None else self._feedback.snapshot()

    def preview_status(self):
        """Owner-thread display status for UI or read-only integrations."""
        return preview_status(closing=self._closing, has_faces=bool(self.faces),
            generation=self._generation, displayed_generation=self._display_generation,
            has_frame=self._frame is not None, error=self._error)

    def shutdown(self):
        # Wait for the one bounded worker, not a queue of pointer events.
        self._closing=True
        self.clear()
        if self._active is not None:
            self._active.wait()
        if self._feedback is not None:
            self._feedback.clear()
            self._feedback=None

    def resizeEvent(self,event):
        super().resizeEvent(event)
        self._request_frame()

    def paintEvent(self,event):
        painter=QPainter(self)
        try:
            painter.fillRect(self.rect(),QColor("#dce5e8"))
            if not self.faces:
                return
            if self._frame is not None:
                painter.drawImage(self.rect(),self._frame)
            if self._feedback is not None:
                status=self.preview_status()
                if status.state in (PreviewState.FAILED, PreviewState.FAILED_PREVIOUS):
                    painter.setPen(QColor("#a13421"))
                    painter.drawText(12,22,status.message_zh)
                elif status.state in (PreviewState.PENDING, PreviewState.PENDING_PREVIOUS):
                    painter.setPen(QColor("#345963"))
                    painter.drawText(12,22,status.message_zh)
            elif self._error:
                painter.setPen(QColor("#a13421"))
                painter.drawText(12,22,"内置预览未完成，请切换原生图像或外部查看器。")
            elif self._display_generation!=self._generation:
                painter.setPen(QColor("#345963"))
                painter.drawText(12,22,"正在更新视角…")
        finally:
            painter.end()

    def mousePressEvent(self,event):
        if event.button()==Qt.MouseButton.LeftButton and self.faces:
            self.last=event.position()
            self.setCursor(Qt.CursorShape.ClosedHandCursor)
            event.accept()

    def mouseMoveEvent(self,event):
        if self.last is not None:
            delta=event.position()-self.last
            self.last=event.position()
            self.yaw=(self.yaw+delta.x()*.5)%360
            self.pitch=max(-89,min(89,self.pitch+delta.y()*.5))
            self._request_frame()
            event.accept()

    def mouseReleaseEvent(self,event):
        self.last=None
        self.setCursor(Qt.CursorShape.OpenHandCursor)
        self._request_frame()

    def wheelEvent(self,event):
        if self.faces:
            self.zoom=max(.3,min(8.,self.zoom*(1.15**(event.angleDelta().y()/120))))
            self._request_frame()
            event.accept()
