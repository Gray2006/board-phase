"""Native window for BoardPhase, using an isolated local report viewer."""
import json
import sys
import sqlite3
from .project_memory import notes
from pathlib import Path

from PySide6.QtCore import Qt, QThread, QUrl, QStandardPaths, QTimer, QSettings, QFileSystemWatcher
from PySide6.QtGui import QDesktopServices, QIcon, QPixmap
from PySide6.QtWidgets import (
    QCheckBox, QDoubleSpinBox, QSpinBox, QInputDialog, QApplication, QMainWindow, QWidget, QLabel, QPushButton, QLineEdit,
    QVBoxLayout, QHBoxLayout, QPlainTextEdit, QComboBox, QDialog, QFormLayout,
    QDialogButtonBox, QFileDialog, QMessageBox, QSplitter, QProgressBar, QTabWidget, QSizePolicy, QScrollArea, QFrame, QGridLayout,
)
from PySide6.QtWebEngineWidgets import QWebEngineView
from PySide6.QtWebEngineCore import QWebEngineSettings

from . import __version__
from .onboarding import GUIDE_KEY
from .guide_panel import GuidePanel
from .schematic_panel import SchematicPanel
from .mesh_panel import MeshPanel
from .workspace_flow import next_step
from .workbench import inspect_board, evidence_for, ask, try_copy, pin_answer

DEMO = Path(__file__).with_name("demo.kicad_pcb")
BRAND_ICON = Path(__file__).with_name("assets") / "project-icon.png"

STYLE = """
QMainWindow,QDialog,QWidget {background:#f0f4f5;color:#173544;font:13px "Microsoft YaHei UI","Noto Sans CJK SC",sans-serif}
QWidget#top,QWidget#top QLabel{background:#0b2934;color:white}
QWidget#top QPushButton{background:#173f4b;color:#edf9f7;border:1px solid #37606a}
QWidget#top QPushButton:hover{background:#285462}
QWidget#top QPushButton:disabled{background:#183944;color:#789199}
QWidget#top QPushButton#primary{background:#0fa58f;color:white;border:0}
QLabel#mark{font-size:19px;font-weight:700}
QLabel#section{color:#116b61;font-weight:bold}
QLabel#caption{color:#506e77;font-size:12px}
QLabel#previewImage{background:#dce5e8;border:1px solid #c0d0d4;border-radius:10px}
QWidget#card{background:#ffffff;border-radius:12px}
QFrame#workflowCard{background:#e5f2ef;border:1px solid #bedbd5;border-radius:12px}
QFrame#workflowCard QLabel{background:transparent}
QLabel#workflowTitle{font-size:17px;font-weight:700;color:#086e62}
QFrame#panelCard{background:white;border:1px solid #d3e2e4;border-radius:10px}
QFrame#panelCard QLabel{background:transparent}
QLabel#statusChip{background:#dcece9;color:#14675e;border-radius:6px;padding:5px 8px;font-weight:700}
QLabel#statusChip[tone="error"]{background:#fbe8e2;color:#9c3828}
QLabel#statusChip[tone="warning"]{background:#fff0d9;color:#895900}
QLabel#statusChip[tone="neutral"]{background:#e3ebed;color:#506e77}
QTabWidget#sideTabs::pane{border:0;background:#f0f4f5}
QTabWidget#sideTabs QTabBar::tab{padding:8px 12px}
QScrollArea#reviewScroll{border:0;background:#f0f4f5}
QTabWidget::pane{border:1px solid #ccdcdf;border-radius:8px;background:#fff}
QTabBar::tab{background:#e5eef0;color:#506e77;padding:9px 18px;border-top-left-radius:7px;border-top-right-radius:7px;margin-right:3px}
QTabBar::tab:selected{background:#fff;color:#116b61;font-weight:700}
QPushButton,QComboBox,QLineEdit,QPlainTextEdit{background:#fff;border:1px solid #c9d8db;border-radius:6px;padding:8px}
QPushButton:hover{background:#deefef}
QPushButton#primary{background:#007b71;color:#fff;border:none;font-weight:bold;padding:10px 16px}
QPushButton#primary:hover{background:#0a9181}
QPushButton:disabled,QPushButton#primary:disabled{color:#839397;background:#e3ebed}
QProgressBar{max-height:3px;border:none}
QProgressBar::chunk{background:#1cc3a9}
QSplitter::handle{background:#d8e3e5;width:2px}
QFrame#guideHero{background:#0b2934;border-radius:12px}
QFrame#guideHero QLabel{background:transparent;color:#ecf7f5}
QLabel#guideKicker{color:#7be1cd;font-size:11px;letter-spacing:1px}
QLabel#guideHeroTitle{font-size:25px;font-weight:700}
QFrame#guideCard{background:#fff;border:1px solid #d3e2e4;border-radius:12px}
QFrame#guideCard QLabel{background:transparent}
QLabel#guideTitle{font-size:22px;font-weight:700}
QLabel#guideInstruction{padding:8px 4px;color:#284950}
QFrame#guideCard QLabel#guideNote{padding:9px;background:#e7f4f0;border-radius:8px;color:#34645b}
QListWidget#guideSteps{background:#e3edef;border:0;border-radius:10px;padding:7px;outline:none}
QListWidget#guideSteps::item{padding:10px 8px;border-radius:6px;color:#345963}
QListWidget#guideSteps::item:selected{background:#fff;color:#086e62;font-weight:700}
QProgressBar#guideProgress{max-height:5px;background:#dbe9e9;border-radius:2px}
"""
WELCOME = """<!doctype html><meta charset="utf-8"><style>
body{background:#f6fafb;font:15px/1.65 system-ui;color:#25454f;margin:32px}
header{background:#0b2934;color:#fff;border-radius:14px;padding:30px 34px}
h1{font-size:30px;margin:8px 0 12px}small{letter-spacing:2px;color:#76dfcb}
a{color:#007a71}p{margin:7px 0}main{display:grid;grid-template-columns:1fr 1fr;gap:13px;margin:18px 0}
article{background:#fff;border:1px solid #d6e7e8;border-radius:13px;padding:17px}
article b{display:block;color:#0f7466;margin:4px 0}em{font-style:normal;font-size:11px;color:#6b8b91;letter-spacing:1px}
aside{background:#e2f2ef;border-radius:12px;padding:16px;color:#315e58}
</style><header><small>BOARDPHASE　 /　 DESIGN STUDIO</small>
<h1>从设计需求到可复核工程</h1>
<p>在一个工作台里理解、检查、修改和预览电路板。</p></header>
<main><article><em>01 · DESIGN</em><b>从需求创建工程</b>教学原型、原理图与PCB，明确未支持的要求。</article>
<article><em>02 · REVIEW</em><b>打开工程查看问题</b>嘉立创或KiCad工程，分层检查和真实编辑器判词。</article>
<article><em>03 · CORRECT</em><b>修正与复检</b>自动或手动编辑副本，原板不被覆盖。</article>
<article><em>04 · PREVIEW</em><b>三维装配外观</b>KiCad原生渲染、模型覆盖提示和GLB导出。</article></main>
<aside>从左上角打开工程或体验示例。检查报告和3D视图相互独立，预览效果不等于实物验收。</aside>"""


def label(text, name=""):
    item=QLabel()
    item.setTextFormat(Qt.TextFormat.PlainText)
    item.setText(text)
    item.setObjectName(name)
    return item


def button(text, callback, primary=False):
    b=QPushButton(text)
    if primary:
        b.setObjectName("primary")
    b.clicked.connect(callback)
    return b


class Job(QThread):
    def __init__(self, fn):
        super().__init__()
        self.fn=fn
        self.value=self.error=None

    def run(self):
        try:
            self.value=self.fn()
        except Exception as exc:
            self.error=str(exc) or type(exc).__name__


class Window(QMainWindow):
    def __init__(self, root=None, *, preview=False, rust_preview=None):
        super().__init__()
        self.setWindowTitle("板相 · BoardPhase "+__version__+(" · 设计工作台预览" if preview else ""))
        self.setWindowIcon(QIcon(str(BRAND_ICON)))
        self.resize(1360,860)
        self.setMinimumSize(990,650)
        self.setAcceptDrops(True)
        self.root=root or Path(QStandardPaths.writableLocation(QStandardPaths.AppLocalDataLocation))/"reviews"
        self.settings=QSettings("BoardPhase", "Design Studio Preview" if preview else "Desktop")
        if preview:
            self.settings.setFallbacksEnabled(False)
        self.key=""
        self.current=self.job=None
        self.manual_path=None
        self.manual_pending=False
        self.preview_folder=None
        self.preview_pixmap=None
        self.preview_receipt=None
        self.active_probe=None
        self.pending_probe_3d=None
        self.probe_ready=False
        self.snapshots=[]
        self.manual_stale=False
        self.manual_watch=QFileSystemWatcher(self)
        self.manual_watch.fileChanged.connect(self._manual_changed)
        self.manual_watch.directoryChanged.connect(self._manual_changed)
        self.manual_debounce=QTimer(self)
        self.manual_debounce.setSingleShot(True)
        self.manual_debounce.timeout.connect(self._refresh_manual_version)
        central=QWidget()
        self.setCentralWidget(central)
        layout=QVBoxLayout(central)
        layout.setContentsMargins(0,0,0,0)
        top=QWidget()
        top.setObjectName("top")
        bar=QHBoxLayout(top)
        bar.setContentsMargins(20,12,20,12)
        brand = QLabel()
        brand.setPixmap(self.windowIcon().pixmap(32,32))
        brand.setToolTip("板相 · BoardPhase")
        bar.addWidget(brand)
        bar.addWidget(label("板相  /  BoardPhase","mark"))
        self.open=button("打开工程",self.choose,True)
        self.sample=button("体验示例",lambda: self.load(DEMO))
        self.create=button("创建设计",self.prototype)
        self.manual=button("查手册",self.research)
        self.audit=button("检查原板",self.check)
        self.repair=button("修正候选",self.preview)
        self.configure=button("模型与引擎",self.config)
        self.results=button("报告目录",self.folder)
        bar.addStretch()
        for item in (self.open,self.create,self.sample,self.results,self.configure):
            bar.addWidget(item)
        layout.addWidget(top)
        self.progress=QProgressBar()
        self.progress.setRange(0,0)
        self.progress.setTextVisible(False)
        layout.addWidget(self.progress)
        strip=QHBoxLayout()
        strip.setContentsMargins(20,2,20,2)
        self.title=label("未打开工程","section")
        self.title.setMaximumWidth(290)
        strip.addWidget(self.title)
        self.info=label("本地只读模式")
        self.info.setSizePolicy(QSizePolicy.Policy.Ignored,QSizePolicy.Policy.Preferred)
        strip.addWidget(self.info,1)
        self.state_chip=label("尚未打开","statusChip")
        strip.addWidget(self.state_chip)
        self.views=QComboBox()
        self.views.setMinimumContentsLength(8)
        self.views.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.views.setMaximumWidth(185)
        self.views.currentIndexChanged.connect(self.view)
        self.router=button("自动布线",self.autoroute)
        self.router.setToolTip("在副本上补齐未连接的焊盘对")
        self.memory=button("工程记忆", self.edit_notes)
        strip.addWidget(self.views)
        self.restore=button("返回原板",lambda: self.views.setCurrentIndex(0))
        strip.addWidget(self.restore)
        layout.addLayout(strip)
        self.view_version=label("尚未选择工程","caption")
        self.view_version.setContentsMargins(20,0,20,3)
        layout.addWidget(self.view_version)
        split=QSplitter(Qt.Orientation.Horizontal)
        layout.addWidget(split,1)
        self.web=QWebEngineView()
        self.web.setAcceptDrops(False)
        self.web.setContextMenuPolicy(Qt.ContextMenuPolicy.NoContextMenu)
        for attr in ("LocalContentCanAccessRemoteUrls","LocalContentCanAccessFileUrls","JavascriptCanOpenWindows"):
            self.web.settings().setAttribute(getattr(QWebEngineSettings.WebAttribute,attr),False)
        self.web.setHtml(WELCOME)
        self.web.loadFinished.connect(self._probe_page_loaded)
        self.tabs=QTabWidget()
        self.tabs.addTab(self.web,"PCB · 问题报告")
        preview_page=QWidget()
        preview_layout=QVBoxLayout(preview_page)
        preview_layout.setContentsMargins(14,14,14,14)
        title_row=QHBoxLayout()
        title_row.addWidget(label("三维装配外观","section"))
        title_row.addStretch()
        self.camera=QComboBox()
        for name,value in (("正面俯视","top"),("立体斜视","isometric"),("底面视图","bottom")):
            self.camera.addItem(name,value)
        title_row.addWidget(self.camera)
        self.render_preview=button("生成原生3D",self.show_3d,True)
        title_row.addWidget(self.render_preview)
        self.reset_camera=button("视角复位",self.reset_preview_view)
        title_row.addWidget(self.reset_camera)
        preview_layout.addLayout(title_row)
        self.preview_status=label("打开 KiCad 工程后生成，不使用想象图。","caption")
        self.preview_status.setWordWrap(True)
        preview_layout.addWidget(self.preview_status)
        self.preview_image=label("尚未生成三维外观","previewImage")
        self.preview_image.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.preview_image.setMinimumSize(300,220)
        self.preview_image.setSizePolicy(QSizePolicy.Policy.Ignored,QSizePolicy.Policy.Expanding)
        preview_layout.addWidget(self.preview_image,1)
        self._rust_geometry=bool(rust_preview)
        self.mesh_panel=MeshPanel(rust_preview=rust_preview)
        preview_layout.addWidget(self.mesh_panel,1)
        self.mesh_panel.hide()
        self.preview_note=label("原生图像与GLB分别验收。未通过或缺失器件模型时明确提示。","caption")
        self.preview_note.setWordWrap(True)
        preview_layout.addWidget(self.preview_note)
        preview_actions=QHBoxLayout()
        self.rotate_mesh=button("内置旋转",self.show_mesh)
        self.native_image=button("原生图像",self.show_native_image)
        preview_actions.addWidget(self.rotate_mesh)
        preview_actions.addWidget(self.native_image)
        self.open_mesh=button("外部 GLB 查看",self.open_preview_mesh)
        self.open_preview_dir=button("查看预览文件",self.open_preview_files)
        preview_actions.addWidget(self.open_mesh)
        preview_actions.addWidget(self.open_preview_dir)
        preview_actions.addStretch()
        preview_layout.addLayout(preview_actions)
        self.tabs.addTab(preview_page,"3D 实体外观")
        self.schematic=SchematicPanel(self.show_schematic)
        self.schematic_index=self.tabs.addTab(self.schematic,"原理图")
        self.guide=GuidePanel(self.guide_action,self.guide_exit)
        self.guide_index=self.tabs.addTab(self.guide,"新手引导")
        if not self.settings.value(GUIDE_KEY,False,type=bool):
            self.tabs.setCurrentIndex(self.guide_index)
        self.tabs.currentChanged.connect(self._guide_tab_changed)
        split.addWidget(self.tabs)
        self.side_tabs=QTabWidget()
        self.side_tabs.setObjectName("sideTabs")
        self.side_tabs.setMinimumWidth(270)
        review_scroll=QScrollArea()
        review_scroll.setObjectName("reviewScroll")
        review_scroll.setWidgetResizable(True)
        review_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        side=QWidget()
        panel=QVBoxLayout(side)
        panel.setContentsMargins(10,10,10,10)
        panel.setSpacing(9)
        def card(name):
            frame=QFrame()
            frame.setObjectName(name)
            box=QVBoxLayout(frame)
            box.setContentsMargins(12,10,12,10)
            box.setSpacing(7)
            panel.addWidget(frame)
            return box
        flow=card("workflowCard")
        self.workflow_title=label("","workflowTitle")
        flow.addWidget(self.workflow_title)
        self.workflow_note=label("","caption")
        self.workflow_note.setWordWrap(True)
        flow.addWidget(self.workflow_note)
        self.workflow_button=button("打开工程",self._advance_workflow,True)
        flow.addWidget(self.workflow_button)
        inspect=card("panelCard")
        inspect.addWidget(label("原生检查与定位","section"))
        inspect.addWidget(self.audit)
        self.probe_list=QComboBox()
        self.probe_list.setSizePolicy(QSizePolicy.Policy.Ignored,QSizePolicy.Policy.Fixed)
        self.probe_list.currentIndexChanged.connect(self._probe_selection_changed)
        inspect.addWidget(self.probe_list)
        probe_actions=QHBoxLayout()
        self.locate_issue=button("定位问题",self.locate_native_issue)
        self.link_schematic=button("关联原理图",self.open_linked_schematic)
        probe_actions.addWidget(self.locate_issue)
        probe_actions.addWidget(self.link_schematic)
        inspect.addLayout(probe_actions)
        self.link_3d=button("关联 3D（有模型时）",self.open_linked_3d)
        inspect.addWidget(self.link_3d)
        self.probe_note=label("检查原板后选择具体问题。","caption")
        self.probe_note.setWordWrap(True)
        inspect.addWidget(self.probe_note)
        fix=card("panelCard")
        fix.addWidget(label("修改与复检","section"))
        safe=label("所有修改在独立副本中进行，原始文件保留。","caption")
        safe.setWordWrap(True)
        fix.addWidget(safe)
        self.manual_edit=button("手动改正副本",self.edit_copy)
        self.recheck_edit=button("复检修改副本",self.check_edit)
        grid=QGridLayout()
        grid.addWidget(self.manual_edit,0,0)
        grid.addWidget(self.recheck_edit,0,1)
        grid.addWidget(self.repair,1,0)
        grid.addWidget(self.router,1,1)
        fix.addLayout(grid)
        panel.addStretch()
        review_scroll.setWidget(side)
        self.review_index=self.side_tabs.addTab(review_scroll,"检查与改正")

        collaboration=QWidget()
        panel2=QVBoxLayout(collaboration)
        panel2.setContentsMargins(12,10,12,10)
        self.mode=label("","section")
        panel2.addWidget(self.mode)
        actions=QHBoxLayout()
        actions.addWidget(self.manual)
        actions.addWidget(self.memory)
        panel2.addLayout(actions)
        self.history=QPlainTextEdit()
        self.history.setReadOnly(True)
        self.history.setPlaceholderText("打开工程后，可以询问原板上的器件、供电、回流与检查结果。")
        panel2.addWidget(self.history,1)
        self.quick_questions=QComboBox()
        self.quick_questions.addItem("选择一个常用问题…","")
        for q in ("哪些电源线最窄？","哪些回流区域需要复核？","有哪些去耦电容候选？"):
            self.quick_questions.addItem(q,q)
        self.quick_questions.activated.connect(lambda i:self.question.setText(self.quick_questions.itemData(i) or ""))
        panel2.addWidget(self.quick_questions)
        self.question=QLineEdit()
        self.question.setPlaceholderText("例如 U1 接到了哪些网络？")
        self.question.setMaxLength(1200)
        self.question.returnPressed.connect(self.submit)
        panel2.addWidget(self.question)
        self.send=button("询问原板",self.submit,True)
        panel2.addWidget(self.send)
        self.collab_index=self.side_tabs.addTab(collaboration,"工程协作")
        self.side_tabs.setCurrentIndex(self.review_index)
        self.split=split
        split.setChildrenCollapsible(False)
        split.addWidget(self.side_tabs)
        split.setStretchFactor(0,4)
        split.setStretchFactor(1,1)
        split.setSizes([995,365])
        self.statusBar().showMessage("就绪 · 默认离线，不上传工程")
        self.enabled()

    def enabled(self):
        ready=self.job is None
        self.progress.setVisible(not ready)
        for widget in (self.open,self.sample,self.create,self.configure):
            widget.setEnabled(ready)
        for widget in (self.manual,self.audit,self.results,self.send,self.views,self.memory):
            widget.setEnabled(ready and self.current is not None)
        self.audit.setEnabled(ready and self.current is not None and self.current.source!=DEMO)
        self.router.setEnabled(bool(ready and self.current and self.current.source != DEMO
                                    and self.current.board.engine in ("kicad","easyeda")))
        self.restore.setEnabled(ready and len(self.snapshots)>1)
        self.repair.setEnabled(bool(ready and self.current and self.current.facts["issues"] is not None))
        selected=self._selected()
        native_3d=bool(ready and selected and (selected.candidate or selected.source).suffix==".kicad_pcb" and selected.source!=DEMO and not self.manual_stale)
        self.render_preview.setEnabled(native_3d)
        self.probe_list.setEnabled(bool(ready and not self.manual_stale and self.probe_list.count()>1))
        self.locate_issue.setEnabled(bool(ready and self.probe_ready and not self.manual_stale and self.probe_list.currentData()))
        self.link_schematic.setEnabled(bool(ready and not self.manual_stale and self.active_probe and self.active_probe["root_schematic"]))
        self.link_3d.setEnabled(bool(native_3d and self.active_probe and self.active_probe["symbols"]))
        self.schematic.generate.setEnabled(bool(ready and selected and not selected.candidate
            and selected.board.engine=="kicad" and not self.manual_stale
            and selected.source.with_suffix(".kicad_sch").name in selected.manifest))
        self.camera.setEnabled(native_3d)
        self.reset_camera.setEnabled(native_3d)
        full_mesh=bool(self.preview_folder and (self.preview_folder/"board.glb").is_file())
        body_mesh=bool(self.preview_folder and (self.preview_folder/"board-body.glb").is_file())
        self.open_mesh.setText("外部 GLB 查看" if not body_mesh else "旋转板体（无器件）")
        self.rotate_mesh.setText("内置旋转" if not body_mesh else "内置旋转板体（无器件）")
        self.rotate_mesh.setEnabled(bool(ready and not self.manual_stale and (full_mesh or body_mesh)))
        self.native_image.setEnabled(bool(ready and self.mesh_panel.faces))
        self.open_mesh.setEnabled(bool(ready and (full_mesh or body_mesh)))
        self.open_preview_dir.setEnabled(bool(ready and self.preview_folder))
        self.manual_edit.setEnabled(bool(ready and self.current and self.current.source!=DEMO and self.current.board.engine=="kicad"))
        self.recheck_edit.setEnabled(bool(ready and self.manual_path and self.manual_path.is_file()))
        self.guide.set_actions_enabled(ready)
        self.mode.setText("工程协作 · "+self.settings.value("provider","offline"))
        self.quick_questions.setEnabled(bool(ready and self.current))
        self._refresh_workflow(ready,selected)

    def _refresh_workflow(self,ready,selected):
        findings=selected.board.findings if selected and not selected.candidate else []
        errors=sum(f.get("severity")=="error" and not f.get("excluded") for f in findings)
        warnings=sum(f.get("severity")=="warning" and not f.get("excluded") for f in findings)
        checked=bool(selected and selected.facts["issues"] is not None)
        locatable=any(self.probe_list.itemText(i).startswith("错误") for i in range(self.probe_list.count()))
        self.flow=next_step(project=selected is not None,demo=bool(selected and selected.source==DEMO),
            checked=checked,stale=self.manual_stale,manual=bool(selected and selected.source==self.manual_path),
            candidate=bool(selected and selected.candidate),errors=errors,locatable=locatable,
            located=bool(self.active_probe),manual_pending=bool(self.manual_pending and self.manual_path and self.manual_path.is_file()),
            kiCad=bool(selected and selected.board.engine=="kicad"))
        self.workflow_title.setText(self.flow.title)
        self.workflow_note.setText(self.flow.text)
        self.workflow_button.setText(self.flow.button)
        self.workflow_button.setEnabled(bool(ready and (self.flow.action!="locate" or self.probe_ready)))
        state=("历史报告" if self.manual_stale else "候选对照" if selected and selected.candidate else
            f"错误 {errors} · 提示 {warnings}" if checked else "待检查" if selected else "尚未打开")
        self.state_chip.setText(state)
        if selected:
            role="候选对照" if selected.candidate else "手动副本" if selected.source==self.manual_path else "原板"
            summary=f'{role} · {len(selected.board.order)} 层 · {selected.facts["counts"].get("component",0)} 器件'
            self.info.setText(summary)
            self.info.setToolTip(summary)
        else:
            self.info.setText("本地只读模式")
            self.info.setToolTip("")
        tone="warning" if self.manual_stale else ("neutral" if not checked or (selected and selected.candidate)
              else "error" if errors else "warning" if warnings else "ok")
        if self.state_chip.property("tone")!=tone:
            self.state_chip.setProperty("tone",tone)
            self.state_chip.style().unpolish(self.state_chip)
            self.state_chip.style().polish(self.state_chip)

    def _advance_workflow(self):
        if self.job:
            return
        action=self.flow.action
        if action=="open":self.choose()
        elif action=="check":self.check()
        elif action=="recheck":self.check_edit()
        elif action=="edit":self.edit_copy()
        elif action=="original":self.views.setCurrentIndex(0)
        elif action=="preview":self.tabs.setCurrentIndex(1)
        elif action=="report":self.tabs.setCurrentIndex(0)
        elif action=="locate":
            for i in range(self.probe_list.count()):
                if self.probe_list.itemText(i).startswith("错误"):
                    self.probe_list.setCurrentIndex(i)
                    self.locate_native_issue()
                    break

    def _guide_tab_changed(self,index):
        if index != self.guide_index and not self.settings.value(GUIDE_KEY,False,type=bool):
            self.settings.setValue(GUIDE_KEY,True)
            self.settings.sync()

    def guide_exit(self):
        self.tabs.setCurrentIndex(0)

    def guide_action(self, action):
        # The guide never starts a task unless the user presses its action.
        if self.job:
            return
        if action == "preview":
            self.tabs.setCurrentIndex(1)
            return
        self.guide_exit()
        if action=="report":self.side_tabs.setCurrentIndex(self.review_index)
        if action=="demo":
            self.load(DEMO)
        elif action=="open":
            self.choose()
        elif action=="design":
            self.prototype()

    def start(self, text, action, done):
        if self.job:
            return
        self.job=Job(action)
        self.done=done
        self.job.finished.connect(self.finish)
        self.enabled()
        self.statusBar().showMessage(text)
        self.job.start()

    def finish(self):
        task=self.job
        self.job=None
        self.statusBar().showMessage("操作完成")
        if task.error:
            self.statusBar().showMessage("操作失败，当前视图保留")
            QMessageBox.warning(self,"操作未完成",task.error[:900])
        else:
            self.done(task.value)
        task.deleteLater()
        self.enabled()

    def closeEvent(self,event):
        if self.job:
            self.statusBar().showMessage("任务执行中，请等待副本校验完成后再关闭。")
            event.ignore()
        else:
            self.mesh_panel.shutdown()
            event.accept()

    def dragEnterEvent(self,event):
        urls=event.mimeData().urls()
        if not self.job and len(urls)==1 and urls[0].isLocalFile():
            event.acceptProposedAction()

    def dropEvent(self,event):
        urls=event.mimeData().urls()
        if not self.job and len(urls)==1 and urls[0].isLocalFile():
            self.load(urls[0].toLocalFile())
            event.acceptProposedAction()

    def choose(self):
        path,_=QFileDialog.getOpenFileName(self,"选择工程","","PCB (*.eprj3 *.kicad_pcb)")
        if path:
            self.load(path)

    def prototype(self):
        from .design_studio import create_teaching_project
        from uuid import uuid4
        goal,ok=QInputDialog.getText(self,"从需求创建设计","当前仅支持分压、RC低通、RC高通教学原型。\n需 KiCad 10，未支持的附加约束不会被忽略。",text="设计一块分压教学板")
        if not ok:
            return
        target=self.root.parent/"prototypes"/uuid4().hex
        engine=self.settings.value("kicad","") or "kicad-cli"
        def build():
            result=create_teaching_project(goal,target,engine)
            path=target/result["project"]
            return inspect_board(path,self.root,rust_preview=self._rust_geometry,intent=goal,native=True,engine=engine), target/"preview", result
        def done(payload):
            snap,folder,result=payload
            self.loaded(snap)
            self._show_preview((folder,json.loads((folder/"preview.json").read_text(encoding="utf-8"))))
        self.start("生成原理图、PCB、原生检查与3D预览…",build,done)

    def edit_notes(self):
        snap = self.current
        body, ok = QInputDialog.getMultiLineText(
            self, "工程记忆 · 仅保存在本机",
            "记录需求、预算、选型依据、否决方案和待办。按文件路径恢复，换板需复核。\n"
            "清空并保存可删除。请勿填写密钥。提问时会加入模型上下文。", snap.facts.get("notes", ""))
        if ok:
            try:
                snap.check()
                snap.facts["notes"] = notes(self.root, snap.source, body)
            except (OSError, ValueError, sqlite3.Error) as exc:
                QMessageBox.warning(self, "记忆未保存", str(exc))
                return
            self.history.appendPlainText("工程记忆已更新。" if body.strip() else "工程记忆已清除。")

    def research(self):
        intent,ok=QInputDialog.getText(self,"查手册","复核目标（需安装 pdftotext）",text="供电、接口与去耦")
        if not ok or not intent.strip():
            return
        if not self.confirm("访问厂商网站","按登记型号或受支持的 TI、ST 系列请求厂商 PDF，固定版本会在本机缓存，厂商可看到所查型号。不会上传工程。刷新报告将清空对话和候选视图。"):
            return
        self.load(self.current.source,self.current.facts["issues"] is not None,intent,True)

    def load(self,path,native=False,intent="",fetch=False):
        key="kicad" if Path(path).suffix==".kicad_pcb" else "easyeda"
        engine=self.settings.value(key,"") or None
        self.start("原生检查中…" if native else "读取工程…",
                   lambda:inspect_board(path,self.root,rust_preview=self._rust_geometry,intent=intent,native=native,engine=engine,fetch=fetch),self.loaded)

    def loaded(self,snap):
        self.turns=[]
        if not self.current or self.current.source != snap.source:
            self.manual_path=None
            self.manual_pending=False
        self.current=snap
        self.side_tabs.setCurrentIndex(self.review_index)
        self._clear_preview()
        self.tabs.setCurrentIndex(0)
        self.title.setText("教学片段 · 仅演示" if snap.source==DEMO else snap.source.name)
        self.title.setToolTip(str(snap.source))
        f=snap.facts
        status="未运行原生检查" if f["issues"] is None else f'PCB 提示 {len(f["issues"])}'
        self.info.setText(f'原板 · {len(snap.board.order)} 层  ·  {f["counts"].get("component",0)} 器件  ·  {status}')
        self.history.setPlainText(f"已读取 {snap.source.name}\n{status}。\n\n几何提示需结合原理图和设计目标复核。")
        try:
            f["notes"] = notes(self.root, snap.source)
        except (OSError, ValueError, sqlite3.Error) as exc:
            self.history.appendPlainText("工程记忆不可用 · " + str(exc))
        if f.get("notes"):
            self.history.appendPlainText("已恢复工程记忆，点击「工程记忆」复核或编辑。")
        graph = f["research"]["circuit"]
        self.history.appendPlainText(graph["summary"])
        for question in graph["questions"][:3]:
            self.history.appendPlainText("请确认 · " + question)
        if f.get("intent"):
            self.history.appendPlainText(f["intent"]+" · "+str(snap.source.parent)+"\n匹配手册 "+str(len(f["research"]["chips"]))+" 份")
        self.snapshots=[snap]
        self.views.clear()
        self.views.addItem("原板报告")
        self.enabled()

    def _selected(self):
        index=self.views.currentIndex()
        return self.snapshots[index] if 0<=index<len(self.snapshots) else None

    def _clear_preview(self):
        self.preview_folder=None
        self.preview_pixmap=None
        self.preview_receipt=None
        self._clear_native_probe()
        self.mesh_panel.clear()
        self.mesh_panel.hide()
        self.preview_image.show()
        self.schematic.clear()
        self.preview_image.clear()
        self.preview_image.setText("尚未生成当前视图的三维外观")
        self.preview_status.setText("选择观察方向，再生成原生3D。")
        self.preview_note.setText("原生图像和GLB分别验收，不代表实物或制造检查。")

    def view(self,index):
        if 0<=index<len(self.snapshots):
            self.probe_ready=False
            self._clear_preview()
            self.web.setUrl(QUrl.fromLocalFile(str(self.snapshots[index].report)))
            self._populate_probe_list()
            self._watch_selected_manual()
        self.enabled()

    def _watch_selected_manual(self):
        paths=self.manual_watch.files()+self.manual_watch.directories()
        if paths:
            self.manual_watch.removePaths(paths)
        self.manual_debounce.stop()
        self.manual_stale=False
        self._refresh_manual_version()

    def _manual_changed(self,_path):
        # KiCad may save by replacing the file, so also watch its directory.
        self.manual_debounce.start(180)

    def _refresh_manual_version(self):
        snap=self._selected()
        if not snap:
            self.view_version.setText("尚未选择工程")
            return
        path=snap.candidate or snap.source
        digest=snap.manifest.get(snap.source.name, "")
        version=(" · PCB "+digest[:12]) if digest and not snap.candidate else ""
        if not snap.candidate:
            issues=snap.facts.get("issues")
            version += " · 未原生检查" if issues is None else f" · PCB提示 {len(issues)} 条"
        if snap.candidate or snap.board.engine!="kicad" or path==DEMO:
            self.manual_stale=False
            self.view_version.setText("当前报告："+self.views.currentText()+" · "+path.name+version)
            return
        watches={path.parent,path}
        for name in snap.manifest:
            design_file=path.parent/name
            watches.update((design_file,design_file.parent))
        assets=snap.facts.get("preview_model_assets") or {}
        for name in assets.get("files",{}):
            asset=path.parent/name
            watches.update((asset,asset.parent))
        for watch in watches:
            if watch.exists() and str(watch) not in self.manual_watch.files()+self.manual_watch.directories():
                self.manual_watch.addPath(str(watch))
        try:
            snap.check()
            snap.check_preview_assets()
        except (OSError, ValueError):
            self.manual_stale=True
            self._clear_preview()
            self.preview_status.setText("工程或3D资产已变化，先重新导入或复检，再生成当前版本的3D。")
            self.schematic.status.setText("历史报告 · 工程已变化，请重新导入或复检。")
            self.probe_note.setText("历史问题定位已失效，请重新导入或复检。")
            self.view_version.setText("历史报告 · 工程或3D资产已变化，请重新导入或复检 · "+path.name+version)
        else:
            self.manual_stale=False
            self.view_version.setText("当前报告："+self.views.currentText()+" · "+path.name+version)
        self.enabled()

    def _clear_native_probe(self):
        had_probe=self.active_probe is not None
        self.active_probe=None
        self.pending_probe_3d=None
        if hasattr(self,"mesh_panel") and had_probe and self.mesh_panel.faces:
            self.mesh_panel.highlight_refs([])
            self.preview_status.setText("当前导出网格 · 已清除旧关联标记")
        if hasattr(self,"schematic"):
            self.schematic.clear_probe()
        if hasattr(self,"probe_note"):
            self.probe_note.setText("选择当前原生检查项。")
        if hasattr(self,"web"):
            self.web.page().runJavaScript("if(typeof bpClearNativeProbe==='function')bpClearNativeProbe()")

    def _probe_selection_changed(self,_index):
        self._clear_native_probe()
        self.enabled()

    def _populate_probe_list(self):
        self.probe_list.blockSignals(True)
        self.probe_list.clear()
        self.probe_list.addItem("选择原生检查项",None)
        snap=self._selected()
        if snap and not snap.candidate and snap.board.engine=="kicad" and snap.board.finding_scope=="native_evidence_matches_current_project_files":
            for f in sorted(snap.board.findings,key=lambda f:(f.get("severity")!="error",f["id"])):
                raw=snap.board.raw_issues[int(f["id"].split(":")[1])-1]
                if f.get("excluded") or not f["resolved_objects"] or raw.get("side")!="drc" or not raw.get("identity"):
                    continue
                name={"unconnected_items":"连接缺失","track_dangling":"悬空走线","clearance":"间距提示",
                      "track_width":"线宽提示","lib_footprint_issues":"封装库提示"}.get(f["rule"],f["rule"])
                self.probe_list.addItem(("错误" if f.get("severity")=="error" else "提示")+" · "+name,f["id"])
                self.probe_list.setItemData(self.probe_list.count()-1,f["rule"]+" · "+f["message"],Qt.ItemDataRole.ToolTipRole)
        self.probe_list.blockSignals(False)

    def _probe_page_loaded(self,ok):
        if not hasattr(self,"probe_list"):
            return
        snap=self._selected()
        self.probe_ready=bool(ok and snap and self.web.url().toLocalFile()==str(snap.report))
        self.enabled()

    def locate_native_issue(self):
        from .cross_probe import resolve_native_issue
        snap=self._selected();ident=self.probe_list.currentData()
        if not snap or not ident or self.manual_stale or not self.probe_ready:
            return
        self._clear_native_probe()
        try:
            probe=resolve_native_issue(snap,ident)
        except (OSError,ValueError) as exc:
            self.probe_note.setText(str(exc))
            self.enabled()
            return
        self.tabs.setCurrentIndex(0)
        def located(ok):
            if not ok or self.manual_stale or self._selected() is not snap or self.probe_list.currentData()!=ident:
                return
            self.active_probe=probe
            names="、".join((e["reference"] or e["kind"])+(f' 脚{e["pin"]}' if e["pin"] else "") for e in probe["endpoints"])
            refs="、".join(s["reference"] for s in probe["symbols"])
            message=f'原生对象：{names}'
            if probe["unresolved_count"]:
                message+=f'；{probe["unresolved_count"]} 个对象未唯一定位。'
            message+=f'；原理图源身份：{refs}（待确认原生页）' if refs else "；仅在 PCB 定位。"
            if refs and probe["schematic_unmapped_count"]:
                message+="；部分对象未映射。"
            self.probe_note.setText(message)
            self.enabled()
        self.web.page().runJavaScript("typeof bpLocateNative==='function' && bpLocateNative("+json.dumps(probe,ensure_ascii=True)+")",0,located)

    def open_linked_schematic(self):
        snap=self._selected();probe=self.active_probe
        if not snap or not probe or not probe["root_schematic"] or self.manual_stale:
            return
        try:
            snap.check()
        except (OSError,ValueError):
            self._refresh_manual_version()
            return
        if self.schematic.receipt:
            self._open_probed_sheet()
        else:
            self.show_schematic()

    def _open_probed_sheet(self):
        probe=self.active_probe;receipt=self.schematic.receipt
        if not probe or not receipt or receipt["pcb_sha256"]!=probe["pcb_sha256"]:
            return
        mapped=self.schematic.mark_probe(probe)
        if not mapped:
            self.probe_note.setText("无法验证原理图页身份；保留 PCB 定位。")
            return
        names="、".join((e["reference"] or e["kind"])+(f' 脚{e["pin"]}' if e["pin"] else "") for e in probe["endpoints"])
        self.probe_note.setText(f'原生对象：{names}；原理图已核对 {mapped}/{len(probe["symbols"])} 个符号 · {self.schematic.linked_page_count} 页。')
        self.tabs.setCurrentIndex(self.schematic_index)

    def resizeEvent(self,event):
        super().resizeEvent(event)
        if getattr(self,"preview_pixmap",None):
            self._scale_preview()

    def _scale_preview(self):
        if self.preview_pixmap:
            self.preview_image.setPixmap(self.preview_pixmap.scaled(
                self.preview_image.size(),Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation))

    def reset_preview_view(self):
        if self.mesh_panel.faces and not self.mesh_panel.isHidden():
            self.mesh_panel.reset()
            return
        self.camera.setCurrentIndex(0)
        if self.preview_folder:
            self.show_3d()

    def show_schematic(self):
        from .schematic_preview import export_schematic
        from uuid import uuid4
        snap=self._selected()
        if not snap or self.manual_stale:
            return
        folder=self.root/"schematic"/uuid4().hex
        engine=self.settings.value("kicad","") or "kicad-cli"
        def build():
            return folder,export_schematic(snap,folder,engine)
        def done(payload):
            self._refresh_manual_version()
            if not self.manual_stale and self._selected() is snap:
                self.schematic.accept(*payload)
                self.tabs.setCurrentIndex(self.schematic_index)
                if self.active_probe and self.active_probe["root_schematic"]:
                    self._open_probed_sheet()
        self.start("生成本地原生原理图…",build,done)

    def open_linked_3d(self):
        snap=self._selected();probe=self.active_probe
        if not snap or not probe or not probe["symbols"] or self.manual_stale:
            return
        self.tabs.setCurrentIndex(1)
        if self.preview_receipt and self.preview_receipt["pcb_sha256"]==probe["pcb_sha256"]:
            self.show_mesh()
        else:
            self.pending_probe_3d=probe
            self.show_3d()

    def show_3d(self):
        from .preview3d import export_preview
        from uuid import uuid4
        snap=self._selected()
        if not snap:
            return
        path=snap.candidate or snap.source
        folder=self.root/"preview3d"/uuid4().hex
        engine=self.settings.value("kicad","") or "kicad-cli"
        view=self.camera.currentData()
        def build():
            snap.check()
            snap.check_preview_assets()
            result=export_preview(path,folder,engine,view=view)
            snap.check()
            snap.check_preview_assets()
            return folder,result
        self.start("本地原生3D渲染…",build,self._show_preview)

    def _show_preview(self,payload):
        self._refresh_manual_version()
        if self.manual_stale:
            return
        folder,result=payload
        pixmap=QPixmap(str(folder/"board.png"))
        if pixmap.isNull():
            QMessageBox.warning(self,"预览","无法读取原生预览图。")
            return
        self.preview_folder=folder
        self.preview_receipt=result
        self.mesh_panel.clear()
        self.mesh_panel.hide()
        self.preview_image.show()
        self.preview_pixmap=pixmap
        self.tabs.setCurrentIndex(1)
        self._scale_preview()
        self.preview_status.setText("原生 KiCad "+result["engine_version"]+" · "+
            self.camera.currentText()+" · "+("图像与GLB已导出" if result["status"]=="native_geometry_exported" else "图像成功，装配GLB导出未完成" + ("；板体可旋转（无器件）" if result.get("board_body_glb_status")=="native_board_body_only" else "")))
        named=result.get("named_component_meshes")
        self.preview_note.setText(f'封装 {result["footprints"]} · 有模型引用 {result["footprints_with_model_reference"]} · '
            + ("GLB 具名网格 "+str(len(named)) if named is not None else "GLB器件覆盖未核实")
            + " · 不代表制造验证或完整装配。")
        self.enabled()
        pending=self.pending_probe_3d
        self.pending_probe_3d=None
        if pending is not None and pending is self.active_probe:
            self.show_mesh()

    def show_mesh(self):
        from .mesh_view import triangles
        from .preview3d import _digest
        snap=self._selected()
        folder,receipt=self.preview_folder,self.preview_receipt
        if not snap or not folder or not receipt or self.manual_stale:
            return
        name="board.glb" if "board.glb" in receipt["outputs"] else "board-body.glb"
        probe=self.active_probe
        refs=(receipt.get("named_component_meshes") or []) if name=="board.glb" else []
        if name not in receipt["outputs"]:
            return
        def build():
            snap.check()
            snap.check_preview_assets()
            source=snap.candidate or snap.source
            if _digest(source)!=receipt["pcb_sha256"]:
                raise ValueError("PCB 与原生预览版本不一致，请重新生成")
            faces=triangles(folder/name,receipt["outputs"][name]["sha256"],references=refs,rust_geometry=self._rust_geometry)
            if _digest(source)!=receipt["pcb_sha256"]:
                raise ValueError("PCB 已变化，请重新生成")
            snap.check()
            snap.check_preview_assets()
            return faces
        def done(faces):
            self._refresh_manual_version()
            if self.manual_stale or self.preview_folder!=folder or snap is not self._selected():
                return
            try:
                self.mesh_panel.set_faces([(p,c) for p,c,_ in faces],[ref for _,_,ref in faces])
            except ValueError as exc:
                QMessageBox.warning(self,"网格预览",str(exc))
                return
            self.preview_image.hide()
            self.mesh_panel.show()
            status=("板体（无器件）" if name=="board-body.glb" else "装配导出网格")+f" · {len(faces)} 三角面 · 拖动旋转 / 滚轮缩放 · 近似材质显示"
            if probe is not None and probe is self.active_probe and probe["pcb_sha256"]==receipt["pcb_sha256"]:
                targets={s["reference"] for s in probe["symbols"]}
                shown=self.mesh_panel.highlight_refs(targets)
                missing=sorted(targets-set(shown))
                status+=" · 关联具名网格："+("、".join(shown) if shown else "无")
                if missing:status+="；未核实模型："+ "、".join(missing)
            self.preview_status.setText(status)
            self.enabled()
        self.start("加载本地 GLB 网格…",build,done)

    def show_native_image(self):
        self.mesh_panel.hide()
        self.preview_image.show()
        self._scale_preview()
        if self.preview_receipt:
            self.preview_status.setText("原生 KiCad "+self.preview_receipt["engine_version"]+" · 原生图像；旋转视图仅供几何预览。")

    def open_preview_files(self):
        if self.preview_folder:
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.preview_folder)))

    def open_preview_mesh(self):
        if not self.preview_folder:
            return
        mesh=self.preview_folder/"board.glb"
        if not mesh.is_file():
            mesh=self.preview_folder/"board-body.glb"
        if mesh.is_file() and not QDesktopServices.openUrl(QUrl.fromLocalFile(str(mesh))):
            QMessageBox.information(self,"GLB","请在报告目录中使用兼容的3D查看器打开GLB。")

    def edit_copy(self):
        from .workbench import manual_edit_copy
        snap=self.current
        if self.manual_path and self.manual_path.is_file():
            self._open_manual(self.manual_path)
            return
        if self.confirm("手动改正","创建原工程的独立可编辑副本，在本机 KiCad 打开。修改后保存副本，再点击复检，原板不会被覆盖。"):
            self.start("复制工程…",lambda:manual_edit_copy(snap,self.root),self._open_manual)

    def _open_manual(self,path):
        self.manual_path=path
        self.manual_pending=True
        self.history.appendPlainText("手动编辑副本 · "+str(path))
        try:
            receipt=json.loads((path.parent.parent/"manual-model-assets.json").read_text(encoding="utf-8"))
            self.history.appendPlainText(f'创建副本时保留本地模型 {len(receipt["files"])} 份 · 未解析引用 {receipt["unresolved_references"]} 项。')
        except (OSError, ValueError, TypeError, KeyError):
            self.history.appendPlainText("副本初始3D资产回执不可用，复检时重新核对。")
        if not QDesktopServices.openUrl(QUrl.fromLocalFile(str(path))):
            QMessageBox.information(self,"手动编辑","请在 KiCad 中打开报告中的副本路径。")
        self.enabled()

    def check_edit(self):
        path=self.manual_path
        if not path:
            return
        engine=self.settings.value("kicad","") or "kicad-cli"
        def done(snap):
            self.manual_pending=False
            self.snapshots.append(snap)
            self.views.addItem("手动改正副本 · "+str(len(self.snapshots)-1))
            self.views.setCurrentIndex(len(self.snapshots)-1)
            self.tabs.setCurrentIndex(0)
            self.history.appendPlainText(f'手动副本原生检查 · PCB提示 {len(snap.facts["issues"])} 项。原板报告仍保留。')
        self.start("独立副本原生复检…",lambda:inspect_board(path,self.root,rust_preview=self._rust_geometry,native=True,engine=engine),done)

    def folder(self):
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.snapshots[self.views.currentIndex()].report.parent)))

    def check(self):
        self.load(self.current.source,True,self.current.facts["intent"])

    def autoroute(self):
        from .workbench import route_copy
        snap = self.current
        dialog = QDialog(self)
        eda = snap.board.engine == "easyeda"
        dialog.setWindowTitle("自动布线 · " + ("嘉立创实验版" if eda else "KiCad 10"))
        form = QFormLayout(dialog)
        form.addRow(label("仅补连原板焊盘对。在新副本上逐条复检，新增违规自动回滚。"))
        nets = QComboBox()
        from collections import Counter
        pads = Counter(r["net"] for r in snap.board.records if r["kind"]=="pad" and r["net"])
        used = {r["net"] for r in snap.board.records if r["kind"] in ("trace","via","zone")}
        if eda:
            form.addRow(label("实验功能，仅支持双焊盘网络，内层仅限无覆铜信号层，需本地原生编辑器。"))
        else:
            nets.addItem("全部未连接网络", None)
        for net in sorted(pads):
            if not eda or (pads[net]==2 and net not in used):
                nets.addItem(net, net)
        if not nets.count():
            QMessageBox.information(self,"自动布线","没有可补线的双焊盘网络。")
            return
        form.addRow("网络", nets)
        layers = QLineEdit(",".join((snap.board.order[0],snap.board.order[-1])) if eda else "F.Cu,B.Cu")
        form.addRow("允许走线的铜层", layers)
        form.addRow(label("可选层 · " + ", ".join(snap.board.order)))
        width, gap = QDoubleSpinBox(), QDoubleSpinBox()
        for field, title in ((width,"线宽 mm"), (gap,"间距 mm")):
            field.setRange(0.05, 2)
            field.setSingleStep(0.05)
            field.setValue(0.2)
            form.addRow(title, field)
        vias = QCheckBox("允许通孔换层（直径 0.6 mm，孔径 12 mil）" if eda else "允许通孔换层（直径 0.6 mm，孔径 0.3 mm）")
        vias.setChecked(True)
        form.addRow(vias)
        if not eda:
            budget = QSpinBox()
            budget.setRange(1,64)
            budget.setValue(16)
            form.addRow("最多尝试焊盘对",budget)
            form.addRow(label("内层须显式指定。差分、等长、阻抗及回流需另行复核。"))
        form.addRow(button("生成布线副本", dialog.accept, True))
        if not dialog.exec():
            return
        settings = dict(selected=[nets.currentData()] if nets.currentData() else [],
                        width=width.value(), gap=gap.value())
        settings.update(layers=[v.strip() for v in layers.text().replace("，",",").split(",")],
                        vias=vias.isChecked(), budget=1 if eda else budget.value())
        engine = self.settings.value(snap.board.engine,"") or None
        self.start("自动布线并运行原生 DRC…",
                   lambda: route_copy(snap, self.root, engine, **settings), self.routed)

    def routed(self, payload):
        result, folder, candidate = payload
        self.history.appendPlainText(
            f'自动布线 · 未连接 {result["before"]} → {result["remaining"]}，'
            f'接受 {result["accepted"]}，回滚 {result["rolled_back"]}，'
            f'其他 DRC 观察 {result["violations"]}。\n报告 · {folder}')
        if candidate:
            self.snapshots.append(candidate)
            self.views.addItem(f'布线对照 · {len(self.snapshots)-1}')
            self.views.setCurrentIndex(len(self.snapshots)-1)
            self.history.appendPlainText(f"可编辑副本 · {candidate.candidate}\n请人工复核，问答仍针对原板。")
        else:
            self.views.setCurrentIndex(0)
            self.history.appendPlainText("未生成可接受的新增走线，请查看 routing.json 和 before.json。")

    def preview(self):
        s=self.current
        engine=self.settings.value(s.board.engine,"") or None
        if s.board.engine=="kicad":
            from .repair import plans, change_size
            try:
                available=plans(json.loads((s.report.parent/"native.json").read_text(encoding="utf-8")))
            except (ValueError, OSError, TypeError, KeyError):
                QMessageBox.warning(self,"预览","无法核验证据，请重新执行原生检查。")
                return
            detail="\n".join(f'{r["rule"]} · {r["uuid"]} · '+(
                f'{r["reported_actual_mm"]} → {r["min_width_mm"]} mm' if r["kind"]=="minimum_width"
                else f'丝印偏移 {r["dx_mm"]}, {r["dy_mm"]} mm')
                for r in (available[:1] + available[-1:] + [min(available, key=change_size)] if available else []))
        else:
            detail="仅尝试未锁定顶层直线的最小线宽调整。具体对象由编辑器复检后确定。"
        if not detail:
            QMessageBox.information(self,"预览","当前没有受支持的试修项。")
            return
        if self.confirm("仅在独立副本上试修",s.source.name+"\n"+detail+
                        "\n正序、逆序、最小改动优先各一次。新增违规会自动回滚。候选保存在报告目录，原板始终不变。"):
            self.start("在三个副本上试修并重新打开复检…",lambda:try_copy(s,self.root,engine),self.repaired)

    def confirm(self,title,text):
        box=QMessageBox(self)
        box.setWindowTitle(title)
        box.setTextFormat(Qt.TextFormat.PlainText)
        box.setText(text)
        box.setStandardButtons(QMessageBox.StandardButton.Yes|QMessageBox.StandardButton.Cancel)
        box.setDefaultButton(QMessageBox.StandardButton.Cancel)
        return box.exec()==QMessageBox.StandardButton.Yes

    def repaired(self,result):
        summary,candidates=result
        self.snapshots=[self.current]
        self.views.clear()
        self.views.addItem("原板报告")
        for r in summary["trials"]:
            self.history.appendPlainText(f'{r["strategy"]} · {r["baseline"]} → {r["remaining"]} 条提示，回滚 {r["rollbacks"]} 次')
            if r.get("same_as"):
                self.history.appendPlainText("文件与 " + r["same_as"] + " 相同")
        for c in candidates:
            self.snapshots.append(c)
            self.views.addItem("对照 · "+c.report.parent.name)
        self.views.setCurrentIndex(1 if candidates else 0)
        self.history.appendPlainText("候选需人工确认。返回原板仅切换视图。" if candidates else "没有可推荐的候选。")

    def config(self):
        dialog=QDialog(self)
        dialog.setWindowTitle("模型与原生引擎")
        dialog.setMinimumWidth(500)
        form=QFormLayout(dialog)
        providers=QComboBox()
        providers.addItems(["offline","ollama","deepseek","openai","qwen"])
        if not getattr(sys,"frozen",False):
            providers.addItem("gguf")
        providers.setCurrentText(self.settings.value("provider","offline"))
        form.addRow("服务",providers)
        model=QLineEdit(self.settings.value("model",""))
        model.setPlaceholderText("留空使用服务预设")
        model_group=QHBoxLayout()
        model_group.addWidget(model)
        def pick_model():
            filename,_=QFileDialog.getOpenFileName(dialog,"本地 GGUF 模型","","GGUF (*.gguf)")
            if filename:
                providers.setCurrentText("gguf")
                model.setText(filename)
        if providers.findText("gguf")>=0:
            model_group.addWidget(button("选择 GGUF",pick_model))
        form.addRow("模型名",model_group)
        secret=QLineEdit(self.key)
        secret.setEchoMode(QLineEdit.EchoMode.Password)
        secret.setPlaceholderText("只在本次会话使用，留空读取环境变量")
        form.addRow("API 密钥",secret)
        providers.currentTextChanged.connect(lambda _: (secret.clear(),model.clear()))
        fields={}
        for name,caption in (("easyeda","嘉立创 EDA Pro"),("kicad","KiCad CLI")):
            line=QLineEdit(self.settings.value(name,""))
            line.setPlaceholderText("留空自动查找")
            fields[name]=line
            group=QHBoxLayout()
            group.addWidget(line)
            def browse(checked=False,target=line):
                value,_=QFileDialog.getOpenFileName(dialog,"选择原生程序")
                if value:
                    target.setText(value)
            group.addWidget(button("浏览",browse))
            form.addRow(caption,group)
        form.addRow(label("offline 为本地数据查询。云端逐次预览，回答只作参考。"))
        controls=QDialogButtonBox(QDialogButtonBox.StandardButton.Save|QDialogButtonBox.StandardButton.Cancel)
        controls.accepted.connect(dialog.accept)
        controls.rejected.connect(dialog.reject)
        form.addRow(controls)
        if dialog.exec():
            for name,field in fields.items():
                self.settings.setValue(name,field.text().strip())
            self.settings.setValue("provider",providers.currentText())
            self.settings.setValue("model",model.text().strip())
            self.key=secret.text()
            self.enabled()

    def submit(self):
        q=self.question.text().strip()
        if not q or not self.current or self.job:
            return
        try:
            data=evidence_for(self.current,q,self.turns)
        except (OSError,ValueError) as exc:
            QMessageBox.warning(self,"请刷新工程",str(exc))
            return
        provider=self.settings.value("provider","offline")
        model=self.settings.value("model","")
        if not pin_answer(data) and provider not in ("offline","ollama","gguf"):
            dialog=QDialog(self)
            dialog.setWindowTitle("确认发送到 "+provider)
            layout=QVBoxLayout(dialog)
            layout.addWidget(label("以下内容将离开本机，服务可能计费。"))
            preview=QPlainTextEdit(json.dumps(data,ensure_ascii=False,indent=2))
            preview.setReadOnly(True)
            layout.addWidget(preview)
            layout.addWidget(button("确认发送",dialog.accept))
            layout.addWidget(button("取消",dialog.reject))
            dialog.resize(560,480)
            if not dialog.exec():
                return
        self.question.clear()
        self.history.appendPlainText("\n你　"+q)
        def answered(reply):
            self.history.appendPlainText("板相　"+reply)
            self.turns=(self.turns+[dict(question=q,answer=reply[:500])])[-3:]
        self.start("查询中…",lambda:ask(data,provider,model,self.key,approved=True),
                   answered)


def main(argv=None, *, preview=False):
    app=QApplication([sys.argv[0]])
    app.setApplicationName("BoardPhase Design Studio Preview" if preview else "BoardPhase")
    app.setWindowIcon(QIcon(str(BRAND_ICON)))
    app.setStyleSheet(STYLE)
    args=list(sys.argv[1:] if argv is None else argv)
    rust_preview=True if args[:1]==["--rust-preview"] else None
    if rust_preview:
        args.pop(0)
    window=Window(preview=preview, rust_preview=rust_preview)
    window.show()
    if args==["--self-test-preview"]:
        if not preview or window.settings.fallbacksEnabled():
            return 10
        # Check identity and paths without touching existing production data.
        if (window.settings.fileName()==QSettings("BoardPhase","Desktop").fileName()
                or window.root.parent.name!="BoardPhase Design Studio Preview"):
            return 10
    if args in (["--self-test"],["--self-test-preview"]):
        # Check the shipped icon can be decoded in the installed application.
        if app.windowIcon().isNull() or window.windowIcon().isNull():
            return 6
        if any(window.windowIcon().pixmap(size, size).isNull() for size in (16, 32, 48, 256)):
            return 6
        # Test packaged assets and the new independent views before loading the
        # existing local WebEngine demo. External EDA tools are not required.
        from .engine import EngineError, script_dir
        from agh.providers_multi import PRESETS
        from PySide6.QtCore import QByteArray
        from .mesh_panel import rasterize
        import numpy as np
        try:
            script_dir()
        except EngineError:
            return 2
        if "ollama" not in PRESETS or not DEMO.is_file():
            return 2
        if (window.tabs.count()!=4 or window.side_tabs.count()!=2
                or window.guide.steps.count()!=7):
            return 7
        window.tabs.setCurrentIndex(window.schematic_index)
        svg=window.schematic.svg
        svg.load(QByteArray(b'<svg xmlns="http://www.w3.org/2000/svg" width="10" height="10" viewBox="0 0 10 10"><rect width="10" height="10" fill="#008080"/></svg>'))
        if not svg.renderer().isValid():
            return 8
        faces=np.array([[[-1.,-1.,0.],[1.,-1.,0.],[0.,1.,0.]]])
        colors=np.array([[10,140,120,255]],dtype=np.uint8)
        pixel=rasterize(faces,colors,32,32,0.,0.,1.)
        if pixel.shape!=(32,32,4) or np.array_equal(pixel[16,16], [220,229,232,255]):
            return 9
        window.tabs.setCurrentIndex(0)
        def loaded(ok):
            if window.current and window.web.url().isLocalFile():
                if not ok:
                    app.exit(3)
                    return
                window.web.page().runJavaScript(
                    "lookup.value='U1';lookup.dispatchEvent(new KeyboardEvent('keydown',{key:'Enter'}));"
                    "document.querySelectorAll('svg .picked').length>0 && document.querySelectorAll('option').length===3",
                    lambda result: app.exit(0 if result else 4))
        window.web.loadFinished.connect(loaded)
        QTimer.singleShot(0,lambda: window.load(DEMO))
        QTimer.singleShot(60000,lambda: app.exit(5))
    elif args:
        window.load(args[0])
    return app.exec()


if __name__=="__main__":
    sys.exit(main())
