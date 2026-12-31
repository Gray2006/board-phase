"""Read-only workbench navigation states, independent of UI and model calls."""
from dataclasses import dataclass


@dataclass(frozen=True)
class WorkflowStep:
    title:str
    text:str
    action:str
    button:str


def next_step(*,project=False,demo=False,checked=False,stale=False,manual=False,
              candidate=False,errors=0,locatable=False,located=False,manual_pending=False,kiCad=False):
    if not project:
        return WorkflowStep("01  ·  准备工程","选择现有工程，或从左上方创建教学设计。","open","打开工程")
    if demo:
        return WorkflowStep("01  ·  体验工作台","这是教学片段。要运行原生检查，请打开真实的本地项目。","open","打开工程")
    if candidate:
        return WorkflowStep("03  ·  候选对照","当前是候选视图，不是最终工程。回到原板继续检查。","original","返回原板")
    if stale:
        return WorkflowStep("04  ·  需要复检","当前工程或资产已变化，历史证据不能继续用于定位。","recheck" if manual else "check","复检副本" if manual else "重新检查")
    if manual_pending:
        return WorkflowStep("04  ·  副本待复检","在 KiCad 保存修改后的副本，再运行复检，原板继续保留。","recheck","复检修改副本")
    if not checked:
        return WorkflowStep("02  ·  开始检查","先用本机原生引擎生成问题报告，再决定是否改正。","recheck" if manual else "check","检查副本" if manual else "检查原板")
    if errors:
        if located and kiCad:
            return WorkflowStep("03  ·  问题已定位","可以打开独立副本进行修改，或选用下方其它修正方式。","edit","手动改正副本")
        if locatable:
            return WorkflowStep("03  ·  有问题待处理",f"发现 {errors} 项错误。先定位问题，再选择修正方式。","locate","定位首个可定位错误")
        return WorkflowStep("03  ·  有问题待处理",f"发现 {errors} 项错误。没有可唯一定位的对象，请阅读报告。","report","查看问题报告")
    if kiCad:
        return WorkflowStep("04  ·  检查外观","当前原生报告未列出错误；提示与设计意图仍需复核。","preview","查看 3D 外观")
    return WorkflowStep("04  ·  复核报告","当前原生报告未列出错误；提示仍需复核。","report","查看报告")
