"""Offline software depth-buffered viewport; native image remains authoritative."""
from math import cos,sin,radians,sqrt
import numpy as np
from PySide6.QtCore import Qt,QThread,QTimer
from PySide6.QtGui import QPainter,QColor,QImage
from PySide6.QtWidgets import QWidget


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
    def __init__(self,scene,generation,args,renderer=None):
        super().__init__()
        self.scene=scene
        self.generation=generation
        self.args=args
        self.renderer=renderer if renderer is not None else rasterize
        self.frame=None
        self.error=None

    def run(self):
        try:
            self.frame=self.renderer(*self.args)
        except Exception as exc:
            self.error=type(exc).__name__


class MeshPanel(QWidget):
    def __init__(self, *, rust_preview=None):
        super().__init__()
        self._renderer=None
        if rust_preview is None:
            import os
            from .rust_view import BINARY
            rust_preview = os.getenv("BOARDPHASE_DISABLE_NATIVE") != "1" and BINARY.is_file()
        if rust_preview:
            from .rust_view import optional
            self._renderer=optional(rasterize)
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
        self._timer=QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self._launch_frame)
        self.setMinimumSize(300,220)
        self.setCursor(Qt.CursorShape.OpenHandCursor)

    def clear(self):
        self.faces=[]
        self.geometry=self.colors=self._base_colors=None
        self._owners=[]
        self.highlighted=set()
        self._scene+=1
        self._generation+=1
        self._display_generation=-1
        self._pending=False
        self._timer.stop()
        self._frame=None
        self._error=None
        self.last=None
        self.setCursor(Qt.CursorShape.OpenHandCursor)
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
        task=RenderJob(self._scene,self._generation,(self.geometry,self.colors,width,height,self.yaw,self.pitch,self.zoom),renderer=self._renderer)
        self._active=task
        task.finished.connect(self._frame_finished)
        task.start()

    def _frame_finished(self):
        task=self._active
        if task is None:
            return
        self._active=None
        if task.scene==self._scene and self.faces and not self._closing:
            if task.frame is not None:
                rgba=task.frame
                height,width=rgba.shape[:2]
                self._frame=QImage(rgba.data,width,height,rgba.strides[0],QImage.Format.Format_RGBA8888).copy()
                self._display_generation=task.generation
            elif task.generation==self._generation:
                self._error=task.error or "render"
            self.update()
        task.deleteLater()
        if self._pending and self.faces and not self._closing:
            self._timer.start(0)

    def shutdown(self):
        # Wait for the one bounded worker, not a queue of pointer events.
        self._closing=True
        self.clear()
        if self._active is not None:
            self._active.wait()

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
            if self._error:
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
