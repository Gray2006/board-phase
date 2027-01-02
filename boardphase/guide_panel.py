"""Native, non-modal beginner tour embedded in the workbench."""
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QWidget, QLabel, QPushButton, QListWidget, QHBoxLayout,
    QVBoxLayout, QProgressBar, QFrame, QSizePolicy,
)

from .onboarding import STEPS


def text(value="", name=""):
    item=QLabel()
    item.setTextFormat(Qt.TextFormat.PlainText)
    item.setObjectName(name)
    item.setText(value)
    item.setWordWrap(True)
    return item


class GuidePanel(QWidget):
    def __init__(self, on_action, on_exit):
        super().__init__()
        self.on_action=on_action
        self.on_exit=on_exit
        self.setObjectName("guidePanel")
        outer=QVBoxLayout(self)
        outer.setContentsMargins(18,18,18,18)
        outer.setSpacing(14)
        heading=QFrame()
        heading.setObjectName("guideHero")
        hero=QVBoxLayout(heading)
        hero.setContentsMargins(20,14,20,14)
        hero.addWidget(text("BOARDPHASE  /  GET STARTED","guideKicker"))
        hero.addWidget(text("从零开始，认识板相工作台","guideHeroTitle"))
        hero.addWidget(text("不用先学会画板，按步骤了解怎样使用软件。","guideHeroText"))
        outer.addWidget(heading)
        body=QHBoxLayout()
        body.setSpacing(14)
        self.steps=QListWidget()
        self.steps.setObjectName("guideSteps")
        self.steps.setMaximumWidth(232)
        for index,step in enumerate(STEPS,1):
            self.steps.addItem(f"{index:02d}   {step.title}")
        body.addWidget(self.steps)
        card=QFrame()
        card.setObjectName("guideCard")
        card_layout=QVBoxLayout(card)
        card_layout.setContentsMargins(22,18,22,18)
        self.progress_label=text("","section")
        card_layout.addWidget(self.progress_label)
        self.progress=QProgressBar()
        self.progress.setObjectName("guideProgress")
        self.progress.setRange(0,len(STEPS))
        self.progress.setTextVisible(False)
        card_layout.addWidget(self.progress)
        self.heading=text("","guideTitle")
        card_layout.addWidget(self.heading)
        self.subtitle=text("","caption")
        card_layout.addWidget(self.subtitle)
        self.instructions=[]
        for _ in range(3):
            row=text("","guideInstruction")
            row.setSizePolicy(QSizePolicy.Policy.Preferred,QSizePolicy.Policy.Minimum)
            card_layout.addWidget(row)
            self.instructions.append(row)
        self.note=text("","guideNote")
        card_layout.addWidget(self.note)
        card_layout.addStretch(1)
        self.action=QPushButton()
        self.action.setObjectName("primary")
        self.action.clicked.connect(self._action)
        card_layout.addWidget(self.action)
        body.addWidget(card,1)
        outer.addLayout(body,1)
        footer=QHBoxLayout()
        self.previous=QPushButton("上一步")
        self.previous.clicked.connect(lambda:self.steps.setCurrentRow(self.steps.currentRow()-1))
        self.next=QPushButton("下一步")
        self.next.clicked.connect(self._next)
        self.skip=QPushButton("先进入工作台")
        self.skip.clicked.connect(on_exit)
        footer.addWidget(self.skip)
        footer.addStretch()
        footer.addWidget(self.previous)
        footer.addWidget(self.next)
        outer.addLayout(footer)
        self.steps.currentRowChanged.connect(self._show)
        self.steps.setCurrentRow(0)

    def _show(self,index):
        if not 0<=index<len(STEPS):
            return
        step=STEPS[index]
        self.progress_label.setText(f"第 {index+1} / {len(STEPS)} 步")
        self.progress.setValue(index+1)
        self.heading.setText(step.title)
        self.subtitle.setText(step.subtitle)
        for i,(widget,value) in enumerate(zip(self.instructions,step.instructions),1):
            widget.setText(f"{i}.  {value}")
        self.note.setText("使用提示  ·  "+step.note)
        self.action.setText(step.action_label)
        self.previous.setEnabled(index>0)
        self.next.setText("完成引导" if index==len(STEPS)-1 else "下一步")

    def _action(self):
        index=self.steps.currentRow()
        if 0<=index<len(STEPS):
            self.on_action(STEPS[index].action)

    def _next(self):
        index=self.steps.currentRow()
        if index==len(STEPS)-1:
            self.on_exit()
        else:
            self.steps.setCurrentRow(index+1)

    def set_actions_enabled(self, enabled):
        self.action.setEnabled(enabled)
