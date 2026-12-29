"""Native window for BoardPhase, using an isolated local report viewer."""
import json
import re
import sys
import sqlite3
from .project_memory import notes
from pathlib import Path

from PySide6.QtCore import Qt, QThread, QUrl, QStandardPaths, QTimer, QSettings
from PySide6.QtGui import QDesktopServices, QIcon, QShortcut
from PySide6.QtWidgets import (
    QCheckBox, QDoubleSpinBox, QSpinBox, QInputDialog, QApplication, QMainWindow, QWidget, QLabel, QPushButton, QLineEdit,
    QMenu, QStackedWidget, QVBoxLayout, QHBoxLayout, QPlainTextEdit, QComboBox, QDialog, QFormLayout,
    QDialogButtonBox, QFileDialog, QMessageBox, QSplitter, QProgressBar,
)
from PySide6.QtWebEngineWidgets import QWebEngineView
from PySide6.QtWebEngineCore import QWebEngineSettings

from . import __version__, updates, tutorial
from .workbench import inspect_board, evidence_for, ask, try_copy, pin_answer

DEMO = Path(__file__).with_name("assets")/"lab"/"Circuit.kicad_pcb"
BRAND_ICON = Path(__file__).with_name("assets") / "project-icon.png"

STYLE = """
QMainWindow,QDialog,QWidget {background:#f2f5f6;color:#173544;font:14px "Microsoft YaHei UI","Noto Sans CJK SC",sans-serif}
QWidget#top,QWidget#top QLabel{background:#092f38;color:white}
QLabel#mark{font-size:19px;font-weight:700}
QLabel#section{color:#137268;font-weight:bold}
QPushButton,QComboBox,QLineEdit,QPlainTextEdit{background:#fff;border:1px solid #c9d8db;border-radius:6px;padding:8px}
QMenu{background:white;border:1px solid #c9d8db;padding:5px}
QMenu::item{padding:7px 15px}
QMenu::item:selected,QPushButton:checked{background:#d6f1ed;color:#075b54}
QPushButton:focus,QLineEdit:focus,QComboBox:focus{border:1px solid #00887b}
QStatusBar::item{border:none}
QPushButton:hover{background:#deefef}
QPushButton#primary{background:#007b71;color:#fff;border:none;font-weight:bold;padding:10px 16px}
QPushButton#primary:hover{background:#0a9181}
QPushButton:disabled,QPushButton#primary:disabled{color:#839397;background:#e3ebed}
QProgressBar{max-height:3px;border:none}
QProgressBar::chunk{background:#1cc3a9}
QSplitter::handle{background:#d8e3e5;width:2px}
"""
WELCOME = """<!doctype html><meta charset="utf-8"><style>
body{background:#fff;font:15px/1.7 system-ui;color:#375563;margin:5%}
header{background:linear-gradient(115deg,#082d37,#0c655e);color:#e4fffa;border-radius:16px;padding:28px}
h1{font-size:clamp(23px,3vw,34px);line-height:1.3;margin:10px 0}small{letter-spacing:2px;color:#91ecd9}
section{display:grid;grid-template-columns:repeat(auto-fit,minmax(145px,1fr));gap:12px;margin:20px 0}
article{border:1px solid #d5e6e5;border-radius:12px;padding:16px}
b{display:block;color:#07695e;margin-bottom:8px}footer{border-top:1px solid #dae7e8;padding-top:14px}
</style><header><small>BOARDPHASE　 /　 QUICK START</small>
<h1>跟着 Prompt Badge 读懂四层板</h1>点击右侧「开始新手教程」，在嘉立创 EDA 官方示例上练习切层、定位和审板。</header>
<section><article><b>01　看懂叠层</b>切换内层，观察地铜和过孔。</article>
<article><b>02　找到器件</b>定位 U5 和附近的去耦电容候选。</article>
<article><b>03　核对供电</b>找到 3V3 最窄线段，区分几何提示与原生违规。</article></section>
<footer>已有工程？直接拖入 .eprj3 或 .kicad_pcb 文件，保留目录内的关联文件。<br>
想从零开始？点击「自动设计」生成分压或 RC 实验板，需 KiCad 10。</footer>"""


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


def suggested_questions(snap):
    if snap.source==DEMO:
        return ["R1 的 1 脚接到哪个网络？","C1 接到了哪些网络？","TP8 接到了哪个网络？"]
    ref=next((r["component_ref"] for r in snap.board.records
              if r["kind"]=="component" and r.get("component_ref") and re.fullmatch(r"[A-Za-z]{1,5}[0-9]{1,6}",r["component_ref"])),None)
    questions=[]
    if snap.facts["rails"]:
        questions.append("哪些电源线最窄？")
    if len(snap.board.order)>2:
        questions.append("哪些回流区域需要复核？")
    if snap.facts["layout"]:
        questions.append("有哪些去耦电容候选？")
    if ref:
        questions.append(f"{ref} 接到了哪些网络？")
    return (questions+["这块板有几层？","有 DRC 违规吗？","有哪些工程记忆？"])[:3]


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
    def __init__(self, root=None):
        super().__init__()
        self.setWindowTitle("板相 · BoardPhase "+__version__)
        self.setWindowIcon(QIcon(str(BRAND_ICON)))
        self.resize(1360,860)
        self.setMinimumSize(990,650)
        self.setAcceptDrops(True)
        self.root=root or Path(QStandardPaths.writableLocation(QStandardPaths.AppLocalDataLocation))/"reviews"
        self.settings=QSettings("BoardPhase","Desktop")
        self.key=""
        self.current=self.job=None
        self.drafts={}
        self.snapshots=[]
        central=QWidget()
        self.setCentralWidget(central)
        layout=QVBoxLayout(central)
        layout.setContentsMargins(0,0,0,0)
        layout.setSpacing(4)
        top=QWidget()
        self.top=top
        top.setObjectName("top")
        bar=QHBoxLayout(top)
        bar.setContentsMargins(20,12,20,12)
        brand = QLabel()
        brand.setPixmap(self.windowIcon().pixmap(32,32))
        brand.setToolTip("板相 · BoardPhase")
        bar.addWidget(brand)
        bar.addWidget(label("板相  /  BoardPhase","mark"))
        self.open=button("打开工程",self.choose,True)
        self.open.setShortcut("Ctrl+O")
        self.open.setToolTip("打开 PCB 工程 · Ctrl+O")
        self.recent=QPushButton("最近工程")
        self.recent_menu=QMenu(self.recent)
        self.recent_menu.aboutToShow.connect(self.populate_recent)
        self.recent.setMenu(self.recent_menu)
        self.tour=button("新手教程",self.start_tour)
        self.sample=button("离线实验板",lambda: self.load(DEMO))
        self.create=button("自动设计",self.prototype)
        self.manual=button("查手册",self.research)
        self.audit=button("原生审板",self.check)
        self.repair=button("预览试修",self.preview)
        self.configure=button("模型与引擎",self.config)
        self.results=button("报告目录",self.folder)
        bar.addStretch()
        for item in (self.open,self.recent,self.tour,self.sample,self.create,self.configure):
            bar.addWidget(item)
        layout.addWidget(top)
        self.progress=QProgressBar()
        self.progress.setRange(0,0)
        self.progress.setTextVisible(False)
        layout.addWidget(self.progress)
        self.project_strip=QWidget()
        strip=QHBoxLayout(self.project_strip)
        strip.setContentsMargins(20,2,20,2)
        self.title=label("未打开工程","section")
        self.title.setMaximumWidth(255)
        strip.addWidget(self.title)
        self.info=label("本地只读模式")
        strip.addWidget(self.info,1)
        self.views=QComboBox()
        self.views.setMaximumWidth(195)
        self.views.currentIndexChanged.connect(self.view)
        self.router=button("自动布线",self.autoroute)
        self.router.setToolTip("在副本上补齐未连接的焊盘对")
        self.tools=QWidget()
        tools=QHBoxLayout(self.tools)
        tools.setContentsMargins(16,0,16,6)
        for item in (self.audit,self.manual,self.repair,self.router):
            tools.addWidget(item)
        tools.addStretch()
        self.memory=button("工程记忆", self.edit_notes)
        tools.addWidget(self.memory)
        tools.addWidget(self.results)

        strip.addWidget(self.views)
        self.restore=button("返回原板",lambda: self.views.setCurrentIndex(0))
        strip.addWidget(self.restore)
        layout.addWidget(self.project_strip)
        layout.addWidget(self.tools)
        split=QSplitter(Qt.Orientation.Horizontal)
        self.split=split
        layout.addWidget(split,1)
        self.web=QWebEngineView()
        self.web.setAcceptDrops(False)
        self.web.setContextMenuPolicy(Qt.ContextMenuPolicy.NoContextMenu)
        for attr in ("LocalContentCanAccessRemoteUrls","LocalContentCanAccessFileUrls","JavascriptCanOpenWindows"):
            self.web.settings().setAttribute(getattr(QWebEngineSettings.WebAttribute,attr),False)
        self.web.setHtml(WELCOME)
        split.addWidget(self.web)
        side=QWidget()
        panel=QVBoxLayout(side)
        panel.setContentsMargins(16,16,16,16)
        self.mode=label("","section")
        panel.addWidget(self.mode)
        self.cgk = button("CGK · 本地学习", self.cgk_dialog)
        panel.addWidget(self.cgk)
        self.history=QPlainTextEdit()
        self.history.setReadOnly(True)
        self.history.setPlaceholderText("打开工程后，可以询问原板上的器件、供电、回流与检查结果。")
        panel.addWidget(self.history,1)
        self.suggestions=[]
        for _ in range(3):
            item=QPushButton()
            item.clicked.connect(lambda checked=False,b=item:self.question.setText(b.text()))
            self.suggestions.append(item)
            panel.addWidget(item)
        self.question=QLineEdit()
        self.question.setPlaceholderText("例如 U1 接到了哪些网络？")
        self.question.setMaxLength(1200)
        self.question.returnPressed.connect(self.submit)
        panel.addWidget(self.question)
        self.send=button("询问原板",self.submit,True)
        panel.addWidget(self.send)
        self.sidebar=QStackedWidget()
        self.sidebar.setMinimumWidth(270)
        self.sidebar.addWidget(side)
        home=QWidget()
        start=QVBoxLayout(home)
        start.setContentsMargins(20,24,20,20)
        start.addWidget(label("第一次使用","section"))
        note=label("约 3 分钟 · 5 步\n初次从 GitHub 下载并校验官方四层工程，之后可离线学习。无需模型或编辑器，不上传工程。")
        note.setWordWrap(True)
        start.addWidget(note)
        self.begin=button("开始新手教程",self.start_tour,True)
        start.addWidget(self.begin)
        start.addWidget(button("查看官方工程来源 ↗",lambda:QDesktopServices.openUrl(QUrl(tutorial.SOURCE))))
        start.addStretch()
        offline=label("没有网络？点击顶部「离线实验板」，体验三路电路预览和器件搜索。")
        offline.setWordWrap(True)
        start.addWidget(offline)
        self.sidebar.addWidget(home)
        self.sidebar.setCurrentWidget(home)
        self.guide=QWidget()
        guide=QVBoxLayout(self.guide)
        guide.setContentsMargins(18,20,18,18)
        guide.addWidget(label("PROMPT BADGE   /   新手教程","section"))
        self.step_title=label("")
        self.step_title.setStyleSheet("font-size:17px;font-weight:bold")
        guide.addWidget(self.step_title)
        self.step_bar=QProgressBar()
        self.step_bar.setRange(0,len(tutorial.STEPS))
        self.step_bar.setTextVisible(False)
        guide.addWidget(self.step_bar)
        self.tip=label("")
        self.tip.setWordWrap(True)
        guide.addWidget(self.tip)
        guide.addWidget(button("重新演示这一步",lambda:self.step(self.index)))
        guide.addStretch()
        nav=QHBoxLayout()
        self.back=button("上一步",lambda:self.step(self.index-1))
        self.next_step=button("下一步",lambda:self.step(self.index+1),True)
        nav.addWidget(self.back)
        nav.addWidget(self.next_step)
        guide.addLayout(nav)
        guide.addWidget(button("退出教程，保留板子",self.end_tour))
        self.sidebar.addWidget(self.guide)
        self.web.loadFinished.connect(lambda ok:self.focus_tour() if ok else None)
        split.addWidget(self.sidebar)
        split.setCollapsible(1,False)
        split.setChildrenCollapsible(False)
        split.setStretchFactor(0,1)
        split.setStretchFactor(1,0)
        width=self.settings.value("layout/panel",340,type=int)
        split.setSizes([self.width()-width,width] if 270<=width<=800 else [1020,340])
        split.splitterMoved.connect(self.save_panel_width)
        self.focus_button=button("专注看板",self.focus_board)
        self.focus_button.setToolTip("隐藏工具栏和侧栏 · F11 进入或退出，Esc 返回")
        self.focus_button.setCheckable(True)
        self.focus_button.setShortcut("F11")
        self.statusBar().addPermanentWidget(self.focus_button)
        self.escape=QShortcut("Esc",self)
        self.escape.activated.connect(self.exit_focus)
        self.find=QShortcut("Ctrl+F",self)
        self.find.activated.connect(self.find_object)
        self.preview_button=button("板子预览",self.toggle_board)
        self.preview_button.setCheckable(True)
        self.design_folder=button("设计目录",self.open_design)
        self.statusBar().addPermanentWidget(self.design_folder)
        self.statusBar().addPermanentWidget(self.preview_button)
        self.update_button=button("检查更新",self.check_update)
        self.update_button.setToolTip("联网查看 GitHub 最新正式版，不上传工程")
        self.statusBar().addPermanentWidget(self.update_button)
        self.statusBar().showMessage("就绪 · 默认离线，不上传工程")
        self.enabled()

    def enabled(self):
        ready=self.job is None
        self.design_folder.setVisible(bool(self.current and self.current.source.parent.parent==self.root.parent/"prototypes"))
        guiding=self.sidebar.currentWidget() is self.guide
        focused=self.focus_button.isChecked()
        self.focus_button.setVisible(self.current is not None and not guiding)
        self.focus_button.setEnabled(ready)
        self.project_strip.setVisible(self.current is not None and not focused)
        self.top.setVisible(not focused)
        self.sidebar.setVisible(not focused)
        self.tools.setVisible(self.current is not None and not guiding and not focused)
        for w in (self.views,self.restore):
            w.setVisible(len(self.snapshots)>1 and not guiding)
        self.guide.setEnabled(ready)
        self.preview_button.setVisible(not focused and not guiding and self.current is not None)
        self.preview_button.setEnabled(ready and self.current is not None)
        self.update_button.setEnabled(ready)
        self.progress.setVisible(not ready)
        for widget in (self.open,self.recent,self.sample,self.create,self.configure,self.tour,self.begin):
            widget.setEnabled(ready)
        for widget in (self.manual,self.audit,self.results,self.send,self.views,self.memory):
            widget.setEnabled(ready and self.current is not None)
        self.cgk.setEnabled(bool(ready and self.current and self.current.board.engine=="easyeda"))
        self.audit.setEnabled(ready and self.current is not None and self.current.source!=DEMO)
        self.router.setEnabled(bool(ready and self.current and self.current.source != DEMO
                                    and self.current.board.engine in ("kicad","easyeda")))
        self.restore.setEnabled(ready and len(self.snapshots)>1)
        self.repair.setEnabled(bool(ready and self.current and self.current.facts["issues"] is not None))
        self.mode.setText("原板问答   /   "+self.settings.value("provider","offline"))

    def save_panel_width(self):
        if self.sidebar.isVisible():
            self.settings.setValue("layout/panel",self.split.sizes()[1])

    def recent_paths(self):
        paths=self.settings.value("projects/recent",[],type=list)
        return [p for p in paths if isinstance(p,str) and Path(p).suffix in (".eprj3",".kicad_pcb")][:8]

    def remember(self,source):
        if source in (DEMO,tutorial.cached(self.root)):
            return
        paths=[str(source)]+[p for p in self.recent_paths() if p!=str(source)]
        self.settings.setValue("projects/recent",paths[:8])

    def populate_recent(self):
        menu=self.recent_menu
        menu.clear()
        paths=self.recent_paths()
        if not paths:
            menu.addAction("打开工程后会显示在这里").setEnabled(False)
            return
        for path in paths:
            item=Path(path)
            text=f"{item.name}   ·   {item.parent.name}"
            text=menu.fontMetrics().elidedText(text,Qt.TextElideMode.ElideMiddle,450)
            action=menu.addAction(text.replace("&","&&"))
            action.setStatusTip(path)
            action.triggered.connect(lambda checked=False,p=path:self.load(p))
        menu.addSeparator()
        menu.addAction("清空记录（保留工程文件）").triggered.connect(
            lambda:self.settings.remove("projects/recent"))

    def find_object(self):
        if self.current and not self.job:
            self.web.setFocus()
            self.web.page().runJavaScript("document.getElementById('lookup')?.select()")

    def exit_focus(self):
        if self.focus_button.isChecked():
            self.focus_button.setChecked(False)
            self.focus_board(False)

    def focus_board(self,active):
        if active:
            self.previous_preview=self.preview_button.isChecked()
        self.preview_button.setChecked(True if active else self.previous_preview)
        self.focus_button.setText("退出专注" if active else "专注看板")
        self.focus_button.setShortcut("F11")
        self.enabled()
        self.toggle_board()

    def start_tour(self):
        if not tutorial.cached(self.root).exists():
            if QMessageBox.question(self,"下载官方示例","从 GitHub 下载嘉立创 EDA 官方 Prompt Badge 示例？仅保存校验通过的四层工程，之后可离线打开。") != QMessageBox.StandardButton.Yes:
                return
        def ready(snap):
            self.loaded(snap)
            self.sidebar.setCurrentWidget(self.guide)
            self.step(0)
        self.start("准备 Prompt Badge · 校验文件并读取四层板…",
                   lambda:inspect_board(tutorial.prepare(self.root),self.root),ready)

    def end_tour(self):
        self.sidebar.setCurrentIndex(0)
        self.enabled()

    def step(self,index):
        if index==len(tutorial.STEPS):
            self.end_tour()
            self.history.appendPlainText("已完成 Prompt Badge 教程。可以选择下方问题继续审板，或打开自己的工程。")
            return
        self.index=index
        title,body,action=tutorial.STEPS[index]
        self.step_title.setText(f"{index+1} / {len(tutorial.STEPS)}   {title}")
        self.tip.setText(body)
        self.step_bar.setValue(index+1)
        self.back.setEnabled(index>0)
        self.next_step.setText("完成教程" if index==len(tutorial.STEPS)-1 else "下一步")
        self.preview_button.setChecked(action!="report")
        self.view(0)
        if self.web.url().toLocalFile()==str(self.current.report):
            self.focus_tour()

    def focus_tour(self):
        if self.sidebar.currentWidget() is not self.guide:
            return
        action=tutorial.STEPS[self.index][2]
        self.web.page().runJavaScript("""
        (action=>{
          const reset=document.getElementById('reset')
          if(!reset)return
          reset.click()
          if(action==='Inner1'){layer.value='Inner1';filter()}
          if(action==='U5'){lookup.value='U5';lookup.dispatchEvent(new KeyboardEvent('keydown',{key:'Enter'}))}
          if(action==='3V3')Array.from(document.querySelectorAll('button[data-box]')).find(b=>b.textContent==='3V3')?.click()
          if(action==='report')document.querySelector('main ~ h2')?.scrollIntoView()
          else window.scrollTo(0,0)
        })("""+json.dumps(action)+")")

    def check_update(self):
        def query():
            try:
                return updates.check_update()
            except RuntimeError as error:
                return str(error)

        self.start("正在检查 GitHub 正式版…",query,self.show_update)

    def show_update(self,result):
        title="检查更新"
        current=f"当前版本 v{__version__}"
        if isinstance(result,str):
            self.statusBar().showMessage("检查更新失败")
            message=f"{current}\n{result}"
            url=updates.RELEASES
        else:
            tag,newer=result
            if not newer:
                QMessageBox.information(self,title,f"{current} · 最新正式版 {tag}\n无需更新。")
                return
            message=f"发现新版本 {tag} · {current}\n可在发布页查看更新说明并下载安装包。"
            url=f"{updates.RELEASES}/tag/{tag}"
        box=QMessageBox(self)
        box.setWindowTitle(title)
        box.setText(message)
        visit=box.addButton("打开发布页",QMessageBox.ButtonRole.AcceptRole)
        box.setDefaultButton(box.addButton("关闭",QMessageBox.ButtonRole.RejectRole))
        box.exec()
        if box.clickedButton() is visit and not QDesktopServices.openUrl(QUrl(url)):
            QMessageBox.warning(self,title,"无法打开浏览器，请复制此地址访问：\n"+url)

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
        task,done=self.job,self.done
        self.job=self.done=None
        self.statusBar().showMessage("操作完成")
        if task.error:
            self.statusBar().showMessage("操作失败，当前视图保留")
            QMessageBox.warning(self,"操作未完成",task.error[:900])
        else:
            done(task.value)
        task.deleteLater()
        self.enabled()

    def closeEvent(self,event):
        if self.job:
            self.statusBar().showMessage("任务执行中，请等待完成后再关闭。")
            event.ignore()
        else:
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
        from .synthesis import generate
        from uuid import uuid4
        dialog=QDialog(self)
        dialog.setWindowTitle("自动设计 · KiCad 10")
        form=QFormLayout(dialog)
        goal_box=QComboBox()
        goal_box.addItems(["三路实验板","分压","RC 低通","RC 高通"])
        form.addRow("电路",goal_box)
        value=QDoubleSpinBox()
        form.addRow("设计目标",value)
        hint=label("")
        form.addRow(hint)
        def change(index):
            value.setEnabled(index!=0)
            value.setDecimals(3 if index==1 else 2)
            value.setRange(*[(0,0),(.01,.99),(10,10000),(10,10000)][index])
            value.setSuffix([""," V/V"," Hz"," Hz"][index])
            value.setSpecialValueText("固定三路" if index==0 else "")
            value.setValue([0,.5,1000,1000][index])
            hint.setText(["分压、低通、高通各一路，三个地独立。","输入空载输出 / 输入比，下臂固定 10 kΩ。",
                          "输入截止频率，固定 100 nF，自动计算电阻。"][min(index,2)])
        goal_box.currentIndexChanged.connect(change)
        change(0)
        form.addRow(label("生成可编辑原理图、PCB 和 BOM。理想计算值需核对选型及负载。"))
        buttons=QDialogButtonBox(QDialogButtonBox.StandardButton.Ok|QDialogButtonBox.StandardButton.Cancel)
        buttons.button(QDialogButtonBox.StandardButton.Ok).setText("生成并预览")
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        form.addRow(buttons)
        if not dialog.exec():
            return
        goal=goal_box.currentText()
        parameter=value.value() if goal_box.currentIndex() else None
        target=self.root.parent/"prototypes"/uuid4().hex
        engine=self.settings.value("kicad","") or "kicad-cli"
        def build():
            path=generate(goal,target,engine,target=parameter)
            return inspect_board(path,self.root,intent=goal,native=True,engine=engine)
        self.start("生成原理图和布线，检查 ERC、DRC 与一致性…",build,self.loaded)

    def cgk_dialog(self):
        from .cgk_local import recall, journal_path, forget
        snap = self.current
        try:
            rows = recall(self.root,snap)
            path = journal_path(self.root,snap)
        except (OSError,ValueError,sqlite3.Error) as exc:
            QMessageBox.warning(self,"CGK",str(exc))
            return
        try:
            from agh_cgk import __version__ as version
            from agh_cgk.loop import LearningLoop
        except ImportError:
            version = None
        dialog = QDialog(self)
        dialog.setWindowTitle("AGH-CGK · 原板本地学习")
        dialog.resize(640,420)
        layout = QVBoxLayout(dialog)
        layout.addWidget(label("CGK "+(version or "未安装或不兼容")+" · 当前工程版本 "+str(len(rows))+" 条"))
        layout.addWidget(label("仅记录 PCB 与原理图网表一致的连接，每次最多 3 条。不上传、不训练模型。"))
        display = QPlainTextEdit("\n\n".join(r["claim"] for r in rows) or "暂无回执。请先运行原生检查。")
        display.setReadOnly(True)
        layout.addWidget(display)
        auto = QCheckBox("本工程路径每次原生检查后自动学习（含后续版本）")
        key = "cgk/"+path.name.split("-")[0]
        auto.setChecked(self.settings.value(key,False,type=bool))
        auto.toggled.connect(lambda value:self.settings.setValue(key,value))
        layout.addWidget(auto)
        run = button("从本次原生检查学习",dialog.accept,True)
        run.setEnabled(bool(version and snap.facts["issues"] is not None))
        layout.addWidget(run)
        def clear():
            if self.confirm("清除 CGK 回执","仅删除当前工程版本的本地学习回执？"):
                try:
                    forget(self.root,snap)
                    auto.setChecked(False)
                    dialog.reject()
                except (OSError,ValueError,sqlite3.Error) as exc:
                    QMessageBox.warning(self,"CGK",str(exc))
        layout.addWidget(button("清除本版回执并关闭自动学习",clear))
        if dialog.exec():
            self.learn_local(snap)

    def learn_local(self,snap):
        from .cgk_local import feedback
        self.start("CGK 正在核验原板与原理图网表…",
                   lambda:feedback(self.root,snap),self.history.appendPlainText)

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
        def review():
            snap=inspect_board(path,self.root,intent=intent,native=native,engine=engine,fetch=fetch)
            if native:
                from .engineering import desktop_review
                return desktop_review(snap,self.root)
            return snap
        self.start("原生检查与工程规划中…" if native else "读取工程…",review,self.loaded)

    def switch_draft(self,source):
        # Unsent text stays in memory and belongs only to its source board.
        if self.current:
            old=self.current.source
            self.drafts.pop(old,None)
            text=self.question.text()
            if text:
                self.drafts[old]=text
        self.question.setText(self.drafts.pop(source,""))
        while len(self.drafts)>8:
            del self.drafts[next(iter(self.drafts))]

    def loaded(self,snap):
        self.switch_draft(snap.source)
        self.exit_focus()
        self.remember(snap.source)
        self.sidebar.setCurrentIndex(0)
        self.turns=[]
        self.current=snap
        for item,text in zip(self.suggestions,suggested_questions(snap)):
            item.setText(text)
        self.question.setPlaceholderText("输入问题，或选择上方示例")
        self.title.setText("三路实验板 · 24 × 30 mm" if snap.source==DEMO else snap.source.name)
        self.title.setText(self.title.fontMetrics().elidedText(self.title.text(),Qt.TextElideMode.ElideMiddle,250))
        self.title.setToolTip(str(snap.source))
        f=snap.facts
        status="未运行原生检查" if f["issues"] is None else f'PCB 提示 {len(f["issues"])}'
        self.info.setText(f'{len(snap.board.order)} 层  ·  {f["counts"].get("component",0)} 器件  ·  {status}')
        self.history.setPlainText(f"已读取 {snap.source.name}\n{status}。\n\n几何提示需结合原理图和设计目标复核。")
        try:
            f["notes"] = notes(self.root, snap.source)
        except (OSError, ValueError, sqlite3.Error) as exc:
            self.history.appendPlainText("工程记忆不可用 · " + str(exc))
        if f.get("notes"):
            self.history.appendPlainText("已恢复工程记忆，点击「工程记忆」复核或编辑。")
        if f.get("plan_summary"):
            self.history.appendPlainText(f["plan_summary"])
        graph = f["research"]["circuit"]
        self.history.appendPlainText(graph["summary"])
        for question in graph["questions"][:3]:
            self.history.appendPlainText("请确认 · " + question)
        if f.get("intent"):
            self.history.appendPlainText(f["intent"]+" · "+str(snap.source.parent)+"\n匹配手册 "+str(len(f["research"]["chips"]))+" 份")
        if snap.source==DEMO:
            self.history.setPlainText("三路独立实验电路 · 从上到下\n01  分压  10 kΩ / 10 kΩ\n02  RC 低通  10 kΩ / 100 nF\n03  RC 高通  100 nF / 10 kΩ\n\n每路从左到右为输入、输出和地测试点，三路地互不连接。\n点击「自动设计」可生成自己的可编辑副本。")
        self.preview_button.setChecked(snap.source==DEMO or snap.source.parent.parent==self.root.parent/"prototypes")
        self.snapshots=[snap]
        self.views.clear()
        self.views.addItem("原板报告")
        self.enabled()
        if snap.board.engine=="easyeda":
            from .cgk_local import journal_path, recall
            try:
                key = "cgk/"+journal_path(self.root,snap).name.split("-")[0]
                count = len(recall(self.root,snap))
                if count:
                    self.history.appendPlainText(f"CGK · 当前版本有 {count} 条本地回执，输入 CGK 查询。")
                if f["issues"] is not None and self.settings.value(key,False,type=bool):
                    self.learn_local(snap)
            except (OSError,ValueError,sqlite3.Error) as exc:
                self.history.appendPlainText("CGK 记忆不可用 · "+str(exc))

    def open_design(self):
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.current.source.parent)))

    def toggle_board(self):
        self.view(self.views.currentIndex())

    def view(self,index):
        if 0<=index<len(self.snapshots):
            url=QUrl.fromLocalFile(str(self.snapshots[index].report))
            preview=self.preview_button.isChecked()
            self.preview_button.setText("返回报告" if preview else "板子预览")
            if preview:
                url.setFragment("preview")
            self.web.setUrl(url)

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
            learn = QCheckBox("CGK 本机复用布线经验（单个双焊盘网络）")
            form.addRow(learn)
            parameter = QComboBox()
            parameter.addItem("线宽", "fallback_width")
            parameter.addItem("搜索间距", "fallback_gap")
            parameter.setEnabled(False)
            learn.toggled.connect(parameter.setEnabled)
            form.addRow("重试参数",parameter)
            backup = QDoubleSpinBox()
            backup.setRange(0.05,2)
            backup.setValue(0.4)
            backup.setEnabled(False)
            learn.toggled.connect(backup.setEnabled)
            form.addRow("允许的备用值 mm",backup)
            form.addRow(label("开启后最多两轮。复用需 CGK 和匹配的 .kicad_pro、.kicad_dru。"))
            compare = QCheckBox("多网受阻时优先重试失败网络（最多两轮，每轮独立预算）")
            form.addRow(compare)
            nets.currentIndexChanged.connect(lambda _:compare.setEnabled(nets.currentData() is None))
            learn.toggled.connect(lambda checked:compare.setDisabled(checked or nets.currentData() is not None))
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
        if not eda and not settings["selected"] and compare.isChecked():
            settings["compare_orders"]=True
        if not eda and learn.isChecked():
            if not settings["selected"]:
                QMessageBox.warning(self,"请选择网络","经验试布需选择单个双焊盘网络。")
                return
            settings[parameter.currentData()]=backup.value()
        engine = self.settings.value(snap.board.engine,"") or None
        self.start("自动布线并运行原生 DRC…",
                   lambda: route_copy(snap, self.root, engine, **settings), self.routed)

    def routed(self, payload):
        result, folder, candidate = payload
        self.history.appendPlainText(
            f'自动布线 · 未连接 {result["before"]} → {result["remaining"]}，'
            f'接受 {result["accepted"]}，回滚 {result["rolled_back"]}，'
            f'其他 DRC 观察 {result["violations"]}。\n报告 · {folder}')
        if "ordering" in result:
            order=result["ordering"]
            self.history.appendPlainText("顺序对照 · "+str(order["metrics"])+" · 选择 "+order["chosen"])
        if "decision" in result:
            decision=result["decision"]
            param=decision["profile"]["parameter"]
            label_text="间距" if param=="gap" else "线宽"
            widths=" → ".join(str(r[param]) for r in decision["runs"])
            self.history.appendPlainText(("复用已核验经验" if decision["origin"] else "按首选顺序试布")+f" · {label_text} {widths} mm")
            if decision.get("learned"):
                self.history.appendPlainText(f"CGK 已记录{label_text}回滚与成功对照。")
            if decision.get("error"):
                self.history.appendPlainText("未写入 CGK · "+decision["error"])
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
        snap,turns=self.current,tuple(self.turns)
        if q.upper()=="CGK" or q.upper().startswith("CGK "):
            from .cgk_local import recall
            def recalled(rows):
                term=q[3:].strip().casefold()
                hits=[r["claim"] for r in rows if term in r["claim"].casefold()]
                self.history.appendPlainText("CGK 本机回执 · 仅证明记录一致\n"+("\n".join(hits) or "未找到匹配回执"))
                self.clear_sent(q)
            self.start("读取本机回执…",lambda:recall(self.root,snap),recalled)
            return
        self.start("核对工程文件与问题证据…",
                   lambda:evidence_for(snap,q,turns),self.ask_verified)

    def clear_sent(self,q):
        if self.question.text().strip()==q:
            self.question.clear()

    def ask_verified(self,data):
        q=data["question"]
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
        def answered(reply):
            self.clear_sent(q)
            self.history.appendPlainText("\n你　"+q+"\n板相　"+reply)
            self.turns=(self.turns+[dict(question=q,answer=reply[:500])])[-3:]
        key=self.key
        self.start("查询中…",lambda:ask(data,provider,model,key,approved=True),
                   answered)


def main(argv=None):
    app=QApplication([sys.argv[0]])
    app.setApplicationName("BoardPhase")
    app.setWindowIcon(QIcon(str(BRAND_ICON)))
    app.setStyleSheet(STYLE)
    window=Window()
    window.show()
    args=sys.argv[1:] if argv is None else argv
    if args==["--self-test"]:
        # Check the shipped icon can be decoded in the installed application.
        if app.windowIcon().isNull() or window.windowIcon().isNull():
            return 6
        if any(window.windowIcon().pixmap(size, size).isNull() for size in (16, 32, 48, 256)):
            return 6
        # Test the installed WebEngine process, Python resources and report JS together.
        if getattr(sys,"frozen",False):
            from agh_cgk.loop import CGKContext
            from .cgk_bridge import build_cgk_read_tools
            if "boardphase_topology" not in build_cgk_read_tools(None, CGKContext()):
                return 4
        from .engine import script_dir
        from agh.providers_multi import PRESETS
        if not (script_dir()/"repair_easyeda_width.js").is_file() or "ollama" not in PRESETS:
            return 2
        def loaded(ok):
            if window.current and window.web.url().isLocalFile():
                if not ok:
                    app.exit(3)
                    return
                window.web.page().runJavaScript(
                    "lookup.value='R1';lookup.dispatchEvent(new KeyboardEvent('keydown',{key:'Enter'}));"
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
