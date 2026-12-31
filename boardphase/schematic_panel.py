"""Local Qt SVG preview; vector zoom with scroll, no browser or network."""
from pathlib import Path
from PySide6.QtCore import Qt, QByteArray, QSize, QRectF
from PySide6.QtGui import QImage,QPainter,QColor,QPen
from PySide6.QtSvgWidgets import QSvgWidget
from PySide6.QtWidgets import (QWidget,QVBoxLayout,QHBoxLayout,QPushButton,QLabel,
                               QComboBox,QScrollArea)
from .preview3d import _digest
from .schematic_preview import sanitize_svg


def content_bounds(renderer):
    """Optional visual crop only; the full native sheet always remains available."""
    full=renderer.viewBoxF()
    if full.isEmpty():
        return full
    ratio=min(1200/full.width(),1200/full.height())
    width,height=max(1,round(full.width()*ratio)),max(1,round(full.height()*ratio))
    image=QImage(width,height,QImage.Format.Format_RGBA8888)
    image.fill(Qt.GlobalColor.white)
    painter=QPainter(image)
    try:
        renderer.render(painter,QRectF(0,0,width,height))
    finally:
        painter.end()
    raw=bytes(image.constBits())
    stride=image.bytesPerLine()
    background=raw[:4]
    if any(raw[y*stride+x*4:y*stride+x*4+4]!=background
           for x,y in ((width-1,0),(0,height-1),(width-1,height-1))):
        return full
    left,top,right,bottom=width,height,-1,-1
    blank=background*width
    for y in range(height):
        row=raw[y*stride:y*stride+width*4]
        if row==blank:
            continue
        xs=[x for x in range(width) if row[x*4:x*4+4]!=background]
        if xs:
            left,top,right,bottom=min(left,xs[0]),min(top,y),max(right,xs[-1]),max(bottom,y)
    if right<left or bottom<top:
        return full
    pad=max(16,round(max(right-left,bottom-top)*.12))
    left,top=max(0,left-pad),max(0,top-pad)
    right,bottom=min(width,right+pad+1),min(height,bottom+pad+1)
    return QRectF(full.x()+full.width()*left/width,full.y()+full.height()*top/height,
                  full.width()*(right-left)/width,full.height()*(bottom-top)/height)


class ProbeSvgWidget(QSvgWidget):
    def __init__(self):
        super().__init__()
        self.markers=[]

    def paintEvent(self,event):
        super().paintEvent(event)
        if not self.markers or not self.renderer().isValid():
            return
        view=self.renderer().viewBoxF()
        if view.isEmpty():
            return
        sx=self.width()/view.width();sy=self.height()/view.height()
        painter=QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        pen=QPen(QColor("#007f73"));pen.setWidthF(2)
        painter.setPen(pen);painter.setBrush(QColor(70,220,200,45))
        for marker in self.markers:
            x,y,w,h=marker["box_mm"]
            rect=QRectF((x-view.x())*sx,(y-view.y())*sy,w*sx,h*sy)
            painter.drawRoundedRect(rect,4,4)
        painter.end()


class SchematicPanel(QWidget):
    def __init__(self, generate):
        super().__init__()
        self.folder=None
        self.receipt=None
        self.zoom=1.0
        self._probe_pages={}
        self._probe_total=0
        layout=QVBoxLayout(self)
        layout.setContentsMargins(14,14,14,14)
        row=QHBoxLayout()
        title=QLabel("原理图 · KiCad 原生视图")
        title.setObjectName("section")
        row.addWidget(title)
        row.addStretch()
        self.pages=QComboBox()
        row.addWidget(self.pages)
        self.minus=QPushButton("缩小")
        self.plus=QPushButton("放大")
        self.reset=QPushButton("适应窗口")
        self.content=QPushButton("适应内容")
        self.full=QPushButton("整页")
        for control,func in ((self.minus,lambda:self._zoom(.8)),(self.plus,lambda:self._zoom(1.25)),(self.reset,self._fit),(self.content,self._content),(self.full,self._full)):
            row.addWidget(control)
            control.clicked.connect(func)
        self.generate=QPushButton("生成原生原理图")
        self.generate.setObjectName("primary")
        self.generate.clicked.connect(generate)
        row.addWidget(self.generate)
        layout.addLayout(row)
        self.status=QLabel()
        self.status.setWordWrap(True)
        self.status.setTextFormat(Qt.TextFormat.PlainText)
        self.status.setObjectName("caption")
        layout.addWidget(self.status)
        self.scroll=QScrollArea()
        self.scroll.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.scroll.setWidgetResizable(False)
        self.svg=ProbeSvgWidget()
        self.scroll.setWidget(self.svg)
        layout.addWidget(self.scroll,1)
        note=QLabel("原理图、PCB 报告和 3D 使用当前工程版本。默认聚焦画面内容，可切换整页；图像不等于 ERC 或制造验证。")
        note.setWordWrap(True)
        note.setObjectName("caption")
        layout.addWidget(note)
        self.pages.currentIndexChanged.connect(self._page)
        self.clear()

    def clear(self):
        self.folder=self.receipt=None
        self.pages.clear()
        self.clear_probe()
        self.svg.load(QByteArray())
        self.svg.hide()
        for w in (self.pages,self.minus,self.plus,self.reset,self.content,self.full):
            w.setEnabled(False)
        self.status.setText("选择含同名原理图的 KiCad 工程后生成；不会凭 PCB 猜测原理图。")

    def accept(self,folder,receipt):
        self.clear()
        self.folder,self.receipt=Path(folder),receipt
        self.pages.blockSignals(True)
        try:
            for page in receipt["pages"]:
                self.pages.addItem(self._page_label(page),page)
        finally:
            self.pages.blockSignals(False)
        self.pages.setEnabled(True)
        self._page(self.pages.currentIndex())

    def _page(self,index):
        self.svg.markers=[]
        self.svg.update()
        if index<0 or not self.folder:
            return
        data=self.pages.itemData(index)
        try:
            target=self.folder/data["name"]
            if _digest(target)!=data["sha256"]:
                raise ValueError("导出文件已变化")
            self.svg.load(QByteArray(sanitize_svg(target.read_bytes())))
            if not self.svg.renderer().isValid():
                raise ValueError("无法解析原生 SVG")
        except (OSError,ValueError,TypeError,KeyError):
            self.clear()
            self.status.setText("原理图预览未通过校验，请重新生成。")
            return
        self.full_box=self.svg.renderer().viewBoxF()
        self.content_box=content_bounds(self.svg.renderer())
        self.svg.show()
        for w in (self.minus,self.plus,self.reset,self.content,self.full):
            w.setEnabled(True)
        self.status.setText(f'KiCad {self.receipt["engine_version"]} · {index+1}/{len(self.receipt["pages"])} 页 · PCB {self.receipt["pcb_sha256"][:12]}')
        self._content()
        self._apply_probe()

    def _page_label(self,page):
        number=page.get("page_number")
        return f'{number} · {page["name"]}' if number else page["name"]

    def clear_probe(self):
        self._probe_pages={}
        self._probe_total=0
        self.svg.markers=[]
        self.svg.update()
        if self.receipt:
            for i,page in enumerate(self.receipt["pages"]):
                self.pages.setItemText(i,self._page_label(page))
            if self.status.text().startswith("对应原理图页"):
                self.status.setText(f'KiCad {self.receipt["engine_version"]} · 当前原理图页 · PCB {self.receipt["pcb_sha256"][:12]}')

    @property
    def linked_page_count(self):
        return len(self._probe_pages)

    def mark_probe(self,probe):
        from .schematic_identity import probe_page_symbols
        self.clear_probe()
        if not self.receipt or not self.folder:
            return 0
        try:
            self._probe_pages=probe_page_symbols(self.receipt,probe)
        except (ValueError,TypeError,KeyError):
            return 0
        if not self._probe_pages:
            return 0
        self._probe_total=len(probe["symbols"])
        for i in self._probe_pages:
            page=self.receipt["pages"][i]
            self.pages.setItemText(i,"● "+self._page_label(page))
        first=next(iter(self._probe_pages))
        if self.pages.currentIndex()!=first:
            self.pages.setCurrentIndex(first)
        else:
            self._apply_probe()
        return sum(map(len,self._probe_pages.values()))

    def _apply_probe(self):
        from .schematic_markers import reference_markers
        if not self.receipt or not self.folder:
            return
        index=self.pages.currentIndex()
        symbols=self._probe_pages.get(index,[])
        if not symbols:
            return
        page=self.pages.currentData()
        try:
            target=self.folder/page["name"]
            if _digest(target)!=page["sha256"]:
                raise ValueError("导出文件已变化")
            markers=reference_markers(target.read_bytes(),symbols)
        except (OSError,ValueError,TypeError,KeyError):
            self.clear_probe()
            self.status.setText("原理图定位已失效，请重新生成。")
            return
        self.svg.markers=markers
        self.svg.update()
        refs="、".join(s["reference"] for s in symbols)
        suffix=(" · 已标记位号 "+ "、".join(m["reference"] for m in markers)+"（非引脚标记）") if markers else "（仅页定位）"
        if markers and len(markers)<len(symbols):
            suffix+="；部分位号坐标未验证"
        mapped=sum(map(len,self._probe_pages.values()))
        if len(self._probe_pages)>1:
            suffix+=f'；关联 {len(self._probe_pages)} 页，列表 ● 可切换'
        if mapped<self._probe_total:
            suffix+=f'；{self._probe_total-mapped} 个关联身份未获原生页确认'
        self.status.setText("对应原理图页 · "+page["name"]+" · 已核对符号身份 "+refs+suffix)

    def _content(self):
        if self.receipt:
            self.svg.renderer().setViewBox(self.content_box)
            self._fit()

    def _full(self):
        if self.receipt:
            self.svg.renderer().setViewBox(self.full_box)
            self._fit()

    def _fit(self):
        self.zoom=1.0
        self._resize_svg()

    def _zoom(self,factor):
        self.zoom=max(.5,min(6.,self.zoom*factor))
        self._resize_svg()

    def _resize_svg(self):
        if not self.receipt or not self.svg.renderer().isValid():
            return
        size=self.svg.renderer().viewBoxF().size()
        if size.isEmpty():
            return
        viewport=self.scroll.viewport().size()
        scale=min(max(100,viewport.width()-16)/size.width(),max(100,viewport.height()-16)/size.height())*self.zoom
        self.svg.resize(QSize(max(1,round(size.width()*scale)),max(1,round(size.height()*scale))))

    def resizeEvent(self,event):
        super().resizeEvent(event)
        if hasattr(self,"svg"):
            self._resize_svg()
