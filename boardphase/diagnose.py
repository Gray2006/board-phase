"""诊断：把工程 + 引擎判词变成一次可核验的多视角读法。

产物分两部分
------------
`Diagnosis`   给人看的结果：共缺口、冲突对、一致图形、线索
`Evidence`    给机器验的包：材料哈希、每格读法、合并结果、结论

为什么两样都留
--------------
只给结果，别人没法复核；只给证据，人读不懂。所以两个都给，且证据里必须含
材料原文——离线重放要能重现出同一份结果，靠的就是「材料 + 视角集 + 配置」
这三样确定的东西。
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable, Sequence

from agh.hive import Frame, GestaltMerge, GestaltReading, HiveChainReport, HiveConfig, run_hive_chain

from . import __version__
from .drc import DrcReport
from .eprj3 import Project
from .frames import BOARD_FRAMES
from .llm import BoardLlmWorker, LlmRecorder, LlmError
from .material import Finding, Material, Stackup, build_material
from .netlist import Netlist
from .workers import BoardRuleWorker


def _minority_gaps(
    report: HiveChainReport, open_gaps: Sequence[str]
) -> tuple[tuple[str, tuple[str, ...]], ...]:
    """收集没够到门槛的缺口，连同「谁提的」。

    `merge_readings` 里缺口按字符串严格相等计票，至少要 `gap_quorum`（默认
    过半）比例的格都报才进 `open_gaps`。五个视角各说各话时，同一件事被两种
    措辞说出就拆成两票，谁都不够——`open_gaps` 于是恒为空。

    这里把落选的捞出来，附上提它的视角。**不重新计票、不改门槛**，只是让
    「被规则丢掉了什么」可见。用户看到「continuity 说 13 个点对点网络」
    仍然可以自己判断要不要管，比看到一个空列表好。
    """
    if not report.rounds:
        return ()

    accepted = set(open_gaps)
    tally: dict[str, list[str]] = {}
    for reading in report.rounds[-1].readings:
        frame = str(reading.frame).split("#")[0]
        for gap in reading.gaps:
            if gap in accepted:
                continue
            tally.setdefault(gap, []).append(frame)

    # 被两个以上视角提到却没进 open_gaps 的排前面——那不是随口的观察
    ordered = sorted(tally.items(), key=lambda kv: (-len(kv[1]), kv[0]))
    return tuple((gap, tuple(frames)) for gap, frames in ordered)


def material_sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _contested_stance(
    report: HiveChainReport, contested: Sequence[str]
) -> dict[str, dict[str, list[str]]]:
    """查出每个冲突项上，各视角分别站在哪一边。

    这是「冲突对」这一整块的意义所在。合并层只告诉我们「C1 有分歧」，
    但用户要的是「谁把它当主角、谁把它当配角」——不知道这个，报一个元件名
    等于把一个待查项换了个位置放着，没有任何信息增量。

    取最后一轮的读数：那是视角们最终交出来的东西，也是合并结果的直接来源。
    用中间轮会得到「某一轮曾这么看」，与最终结论对不上。
    """
    if not contested or not report.rounds:
        return {}

    wanted = set(contested)
    # 一个视角可能自己就把某项**同时**列进 figure 和 ground。
    # 实测 figure-ground 视角对 J1 就是这样：`figure: [..., J1]` 与
    # `ground: [..., J1]` 并存。那不是「视角之间的分歧」，是这个视角自己的
    # 读数不一致，报成冲突会变成「figure-ground 当前景，figure-ground 当背景」
    # 这种自相矛盾的话。
    #
    # 所以按视角去重：一个视角对一项只能算一票，figure 与 ground 都占时
    # 两边都不记——它的立场不清楚，不清楚的东西不该拿来当证据。
    stance: dict[str, dict[str, list[str]]] = {
        item: {"figure": [], "ground": []} for item in contested
    }

    for reading in report.rounds[-1].readings:
        frame = str(reading.frame).split("#")[0]
        figure = set(reading.figure)
        ground = set(reading.ground)
        for item in reading.figure:
            if item in wanted and item not in ground:
                stance[item]["figure"].append(frame)
        for item in reading.ground:
            if item in wanted and item not in figure:
                stance[item]["ground"].append(frame)

    # 只有一边的项留着没用——那不是分歧，是某个视角单方面提了一嘴。
    # 返回前把这种项丢掉，免得渲染时说出「X 当前景， 当背景」这种半句话。
    return {
        item: sides
        for item, sides in stance.items()
        if sides["figure"] and sides["ground"]
    }


@dataclass
class Diagnosis:
    """一次诊断的人读结果。字段全部来自链条本身，不加解释性推断。"""

    project: str
    counts: dict[str, int]
    agreed_figure: tuple[str, ...] = ()
    contested: tuple[str, ...] = ()
    contested_stance: dict[str, dict[str, list[str]]] = field(default_factory=dict)
    """每个冲突项上，各视角分别把它当前景还是背景。

    形如 `{"C1": {"figure": ["proximity"], "ground": ["figure-ground"]}}`。

    为什么要它：只报「C1 有冲突」等于没说。用户看见一个元件名，既不知道
    该去看它的什么，也没法判断这个冲突是不是真有意义。必须说清「谁当前景、
    谁当背景」——那才是「立场相反」这四个字的内容。
    """
    open_gaps: tuple[str, ...] = ()
    supported: tuple[str, ...] = ()
    ambiguous: bool = False
    consensus: float = 0.0
    entropy: float = 0.0
    notes: tuple[str, ...] = ()
    rounds_used: int = 0
    converged: bool = False
    closed_reason: str = ""
    reads: int = 0
    failures: tuple[str, ...] = ()
    drc: dict[str, Any] | None = None
    """引擎 DRC 的搬运摘要。`complete=False` 时判词只能当线索。"""
    drc_complete: bool = True
    netlist: dict[str, Any] | None = None
    """引擎网表的搬运摘要。给了网表，连接关系才覆盖原理图与未布局器件。"""
    stackup: dict[str, Any] | None = None
    """引擎叠层摘要。L4 物理层：几层板、多厚、什么板材。"""
    hard_gaps: tuple[str, ...] = ()
    """物理前提层面的硬缺口。不受「过半视角」投票门槛限制。

    与 `open_gaps` 的区别：共缺口是「多数视角都看见的」，那是对的筛选方式；
    但叠层矛盾是所有视角共用的**前提**坏了，只有两个视角会去看它，
    永远够不到过半线。这种错必须自己带出口，不能靠票数。
    """
    minority_gaps: tuple[tuple[str, tuple[str, ...]], ...] = ()
    """没够到门槛、但确有视角提过的缺口。每项是 `(缺口原文, 提到它的视角)`。

    🔴 为什么需要这个通道：缺口按**字符串严格相等**计票。五个视角各说各的话，
    同一件事被两个人看见、用了两种措辞，就变成两票各一，谁都不够过半。

    实测三块板全中：每条缺口最多两个视角提，`open_gaps` 恒为空——
    「共缺口：无」成了三块板的一致结论。这个「无」不是板上没缺口，
    是计票方式决定的必然结果。这种「看起来像结论的空」比报错更危险。

    不改门槛（那是 AGH 的合并规则，动它就不可核验了），而是把落选的原样
    端出来让人自己看。**报出来不等于当结论**，所以这一节标题明写「未达门槛」。
    """
    worker: str = "rule"
    """这一份结果是谁读的：rule = 规则格子（纯函数），llm = 模型格子。"""
    llm_calls: int = 0
    """模型格子这一份结果用了几次调用。回放时等于原调用次数。"""
    llm_retries: int = 0
    """为了让调用成功而额外花的尝试次数。>0 说明这次跑的时候网络不顺。"""
    llm_failed: int = 0
    """重试耗尽后放弃的调用数。这些格没有读数，结论里少了它们的意见。"""

    def as_dict(self) -> dict[str, Any]:
        return {
            "project": self.project,
            "counts": self.counts,
            "agreed_figure": list(self.agreed_figure),
            "contested": list(self.contested),
            "open_gaps": list(self.open_gaps),
            "supported": list(self.supported),
            "ambiguous": self.ambiguous,
            "consensus": round(self.consensus, 6),
            "entropy": round(self.entropy, 6),
            "notes": list(self.notes),
            "rounds_used": self.rounds_used,
            "converged": self.converged,
            "closed_reason": self.closed_reason,
            "reads": self.reads,
            "failures": list(self.failures),
            "drc": self.drc,
            "drc_complete": self.drc_complete,
            "netlist": self.netlist,
            "worker": self.worker,
            "llm_calls": self.llm_calls,
            "llm_retries": self.llm_retries,
            "llm_failed": self.llm_failed,
        }

    def _stance_suffix(self, item: str) -> str:
        """把一个冲突项的立场分歧写成一句话。

        没有立场数据时返回空串——宁可少说，也不编一个「多个视角看法不同」
        这种听上去像结论的空话。
        """
        stance = self.contested_stance.get(item)
        if not stance:
            return ""
        figure = stance.get("figure") or []
        ground = stance.get("ground") or []
        if not figure or not ground:
            return ""
        return (
            f"：{'、'.join(figure)} 当前景，"
            f"{'、'.join(ground)} 当背景"
        )

    def render(self) -> str:
        """人读视图。故意简短：工程师要的是几组结论，不是又一份长报告。"""
        lines: list[str] = []
        lines.append(f"板相诊断 · {self.project}")
        c = self.counts
        lines.append(
            f"材料：{c.get('components', 0)} 器件 / {c.get('nets', 0)} 网络 / "
            f"{c.get('findings', 0)} 判词 / {c.get('documents', 0)} 文档"
        )
        lines.append(f"读数：{self.reads} 次，{self.rounds_used} 轮，终止原因 {self.closed_reason}")
        if self.worker == "llm":
            extra = ""
            if self.llm_retries:
                extra += f"，其中 {self.llm_retries} 次是重试"
            if self.llm_failed:
                extra += f"，{self.llm_failed} 格重试耗尽未出读数"
            lines.append(f"读法：模型格子（{self.llm_calls} 次调用{extra}）")
        else:
            lines.append("读法：规则格子（纯函数，零 token）")
        lines.append("")

        if self.open_gaps:
            lines.append(f"共缺口（过半视角都报）：{len(self.open_gaps)}")
            for gap in self.open_gaps:
                lines.append(f"  · {gap}")
        else:
            lines.append("共缺口：无")
            # 「无」有可能只是计票结果，不是板上真没缺口。
            # 把落选的原样端出来，让这个「无」不再是黑箱。
            if self.minority_gaps:
                lines.append(
                    f"  （门槛是「过半视角都报」。下面 {len(self.minority_gaps)} 条"
                    "都没够到，不等于板上没有，只是没有多视角共识）"
                )

        # 未达门槛的缺口：单列一节，标题里写明它们没通过门槛。
        # 位置放在共缺口之后、硬缺口之前——它是「差点成为共缺口」的东西，
        # 比冲突对更接近结论，但比共缺口弱。
        if not self.open_gaps and self.minority_gaps:
            lines.append("")
            lines.append(f"未达门槛的缺口（各有视角提过）：{len(self.minority_gaps)}")
            for gap, frames in self.minority_gaps:
                who = "、".join(frames)
                lines.append(f"  · {gap}  ← {who}")

        # 物理前提上的硬缺口单独报，不受「过半视角」门槛限制。
        #
        # 为什么单独列：共缺口的门槛是「过半格都报」，这是对的——单个视角看见的
        # 东西不该冒充共识。但叠层矛盾不属于「某个视角的见解」，它是所有视角
        # 共用的前提坏了。一块板只有五视角里的两格会去看叠层，2/5 永远够不到
        # 过半线，于是这种错会被静默丢掉。
        #
        # 实测：叠层板厚与逐层合计差 30%，五个视角里只有 closure 与 figure-ground
        # 看得见，合并结果一个字都不提。硬缺口必须自己带出口。
        if self.hard_gaps:
            lines.append("")
            lines.append(f"硬缺口（物理前提坏了，不投票数）：{len(self.hard_gaps)}")
            for gap in self.hard_gaps:
                lines.append(f"  · {gap}")

        if self.contested:
            lines.append("")
            lines.append(f"冲突对（视角之间立场相反）：{len(self.contested)}")
            for item in self.contested:
                # 光给元件名没用——「C1」三个字符看不出任何东西，用户不知道
                # 该去看 C1 的什么。必须说清**是哪个视角把它当前景、哪个当背景**，
                # 那才是「冲突」这两个字的内容。
                lines.append(f"  · {item}{self._stance_suffix(item)}")
            # 尾注只在真给出立场时才写。没有立场数据时这句话是空话——
            # 「有的当前景有的当背景」正是上面要说的内容，没拿到就别假装拿到了。
            if self.contested_stance:
                lines.append("  这些项有的格当前景、有的格当背景，值得人工看一眼")
        else:
            lines.append("")
            lines.append("冲突对：无")

        if self.agreed_figure:
            lines.append("")
            lines.append(f"一致图形（过半视角都上前景）：{', '.join(self.agreed_figure)}")

        if self.supported:
            lines.append("")
            lines.append(f"诊断线索（少数看见、无人反对）：{', '.join(self.supported)}")

        if self.ambiguous:
            lines.append("")
            lines.append(f"判为多义：consensus {self.consensus:.3f} / entropy {self.entropy:.3f}")

        if self.failures:
            lines.append("")
            lines.append(f"失败的格：{len(self.failures)}")
            for failure in self.failures:
                lines.append(f"  ! {failure}")

        if self.drc:
            lines.append("")
            lines.append(
                f"引擎判词：{self.drc.get('state', '?')}，"
                f"违规 {self.drc.get('totalCount', 0)} 条"
            )
            if not self.drc_complete:
                lines.append("  结果不完整，判词只作线索，不能当结论")

        if self.netlist:
            lines.append("")
            lines.append(
                f"连接来源：引擎网表（{self.netlist.get('source', '?')}），"
                f"{self.netlist.get('components', 0)} 器件 / {self.netlist.get('nets', 0)} 网络"
            )

        if self.stackup:
            lines.append("")
            unit_ok = self.stackup.get("unit_known", True)
            board_class = self.stackup.get("board_class", "unknown")
            thickness = self.stackup.get("total_thickness_mm")
            if unit_ok and thickness is not None:
                lines.append(
                    f"物理层：{board_class}，板厚 {thickness:g} mm，"
                    f"板材 {'、'.join(self.stackup.get('materials') or []) or '未标注'}"
                )
            else:
                # 单位认不出就不报厚度。报一个可能差 25 倍的数字比不报危险
                lines.append(f"物理层：{board_class}，厚度单位无法识别，未换算")

        return "\n".join(lines)


@dataclass
class Evidence:
    """可离线核验的证据包。

    `material` 存全文而不只是哈希：重放要能重现，就得有原始输入。材料是解析产物，
    不含密钥、不含路径以外的隐私，体积对单块板来说可接受。
    """

    project: str
    material: str
    material_sha256: str
    frames: list[dict[str, str]]
    config: dict[str, Any]
    readings: list[dict[str, Any]]
    merges: list[dict[str, Any]]
    diagnosis: Diagnosis
    tool_version: str = __version__
    notes: list[str] = field(default_factory=list)
    llm_calls: list[dict[str, Any]] = field(default_factory=list)
    """模型格子的每次调用。规则格子为空数组。

    落盘回答而不是「重跑模型」是 LLM 路径可核验的唯一做法：模型输出不确定，
    重跑必然不同。核验比对的是「落盘的提示词 + 回答能不能重放出同一份读数」。
    """
    llm_failures: list[str] = field(default_factory=list)
    """重试耗尽后放弃的调用。有内容说明这份结论少了那些格的意见。"""
    stackup: dict[str, Any] | None = None
    """读取时用的叠层摘要。放进来是为了让人能核对：这份结论是基于什么板型下的。

    同一块板，两层与四层的结论不该一样。证据包里不记板型，
    事后就没法判断「当时那个判断是在什么前提下做的」。
    """

    def as_dict(self) -> dict[str, Any]:
        return {
            "schema": "boardphase.evidence/1",
            "tool_version": self.tool_version,
            "project": self.project,
            "material_sha256": self.material_sha256,
            "frames": self.frames,
            "config": self.config,
            "readings": self.readings,
            "merges": self.merges,
            "diagnosis": self.diagnosis.as_dict(),
            "notes": self.notes,
            "llm_calls": self.llm_calls,
            "llm_failures": self.llm_failures,
            "stackup": self.stackup,
            "material": self.material,
        }

    def to_json(self) -> str:
        return json.dumps(self.as_dict(), ensure_ascii=False, indent=2, sort_keys=True)

    def write(self, path: str | Path) -> Path:
        target = Path(path)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(self.to_json(), encoding="utf-8")
        return target


def _reading_dict(reading: GestaltReading) -> dict[str, Any]:
    return reading.as_dict()


def _merge_dict(merge: GestaltMerge) -> dict[str, Any]:
    return {
        "n_cells": merge.n_cells,
        "agreed_figure": list(merge.agreed_figure),
        "contested": list(merge.contested),
        "open_gaps": list(merge.open_gaps),
        "supported": list(merge.supported),
        "ambiguous": merge.ambiguous,
        "consensus": round(merge.consensus, 6),
        "entropy": round(merge.entropy, 6),
        "notes": list(merge.notes),
    }


def _hard_gaps_from_stackup(stackup: Stackup | None) -> tuple[str, ...]:
    """叠层里的硬缺口。这些不投票数，直接进结论。

    只报**确定是错的**，不报「可能有问题」：
    - 板厚与逐层合计差超过 10% → 叠层数据自己矛盾
    - 没有介电常数 → 算不了阻抗（这是「缺信息」，不是「板坏了」，
      但一样要人说一句，不能默认它是好的）
    """
    if stackup is None:
        return ()

    gaps: list[str] = []
    if stackup.unit_known is False:
        gaps.append(
            f"叠层单位无法识别（原始单位 {stackup.unit or '空'}），"
            "厚度未换算，任何与板厚有关的判断都不能做"
        )
    if stackup.thickness_mismatch:
        gaps.append(
            f"叠层自相矛盾：板厚 {stackup.total_thickness_mm:g} mm，"
            f"逐层合计 {stackup.computed_thickness_mm:g} mm，"
            f"差 {abs(stackup.total_thickness_mm - stackup.computed_thickness_mm):g} mm"
        )
    if stackup.copper_count <= 0:
        gaps.append("叠层里一个铜层都没有，数据不完整")
    if not stackup.has_impedance_data:
        gaps.append("叠层缺介电常数，阻抗与损耗算不出来")
    return tuple(gaps)


def _stackup_summary(stackup: Stackup | None) -> dict[str, Any] | None:
    """叠层摘要。只放能直接读的数，不放逐层明细（那在材料全文里）。"""
    if stackup is None:
        return None
    return {
        "board_class": stackup.board_class,
        "copper_layers": stackup.copper_count,
        "total_thickness_mm": (
            stackup.total_thickness_mm if stackup.unit_known else None
        ),
        "computed_thickness_mm": (
            stackup.computed_thickness_mm if stackup.unit_known else None
        ),
        "unit": stackup.unit,
        "unit_known": stackup.unit_known,
        "materials": stackup.materials,
        "has_impedance_data": stackup.has_impedance_data,
        "thickness_mismatch": stackup.thickness_mismatch,
    }


def diagnose(
    project: Project,
    *,
    findings: Iterable[Finding] | None = None,
    drc: DrcReport | None = None,
    drcs: Iterable[DrcReport] | None = None,
    netlist: Netlist | None = None,
    stackup: Stackup | None = None,
    llm_complete: object | None = None,
    llm_model: str = "",
    llm_replay: Sequence[object] | None = None,
    frames: Sequence[Frame] = BOARD_FRAMES,
    max_rounds: int = 3,
) -> tuple[Diagnosis, Evidence]:
    """跑一次完整诊断，返回人读结果与证据包。

    材料构造失败（比如工程里没有位号）不在这里抛错——那时 `Material.warnings`
    会有内容，诊断照跑，只是结论更弱。调用方应把 warnings 一并展示。

    `drc` 是引擎搬运结果。给了就自动把它的判词并进材料 L2 层，不用调用方再手工
    转一遍 Finding——那一步很容易漏掉「结果不完整」这个前提。

    `netlist` 是引擎网表。给了就用它做连接关系，比 `PAD_NET` 反推可靠。

    `stackup` 是引擎叠层。给了就多一层 L4 物理事实（几层板、多厚、什么板材）。
    这一层决定了别的判据怎么读：两层的普通板与四层阻抗控制板，同一句
    「这条线太长」含义不同。

    读法二选一：
    - 都不给 → 规则格子。纯函数，可逐位重放，用来做基准与离线核验
    - 给 `llm_complete` → 模型格子，每次调用落盘
    - 给 `llm_replay` → 模型格子回放，**不调模型**，用于核验
    """
    combined: list[Finding] = list(findings or [])
    drc_summary: dict[str, Any] | None = None
    drc_complete = True

    # 可以同时给 PCB 侧与原理图侧两张判词。两侧规则不同、目标不同，都进 L2 层；
    # 项名前的 PCB_/SCH_ 前缀区分来源，免得同名规则被合并成同一个东西。
    drc_list = list(drcs) if drcs else ([drc] if drc is not None else [])
    if drc_list:
        for report in drc_list:
            combined.extend(report.findings)
        drc_complete = all(r.complete for r in drc_list)
        drc_summary = {
            "reports": [r.as_dict() for r in drc_list],
            "totalCount": sum(r.total_count for r in drc_list),
            "failedItems": sum(r.failed_items for r in drc_list),
            "complete": drc_complete,
            # 保留旧字段形状，读旧证据包的工具不至于崩
            "state": (
                "failed" if any(r.state == "failed" for r in drc_list)
                else "passed" if all(r.state == "passed" for r in drc_list)
                else drc_list[0].state
            ),
        }

    mat: Material = build_material(project, findings=combined, netlist=netlist)
    if stackup is not None:
        mat.stackup = stackup
    text = mat.as_text()

    recorder: LlmRecorder | None = None
    if llm_replay is not None or llm_complete is not None:
        from .llm import LlmCall, make_llm_arm

        replay_calls = None
        if llm_replay is not None:
            replay_calls = [
                c if isinstance(c, LlmCall) else LlmCall.from_dict(dict(c))  # type: ignore[arg-type]
                for c in llm_replay
            ]
        workers, recorder = make_llm_arm(
            llm_complete,  # type: ignore[arg-type]
            model=llm_model,
            replay=replay_calls,
        )
        worker_kind = "llm"
    else:
        workers = [BoardRuleWorker(name="rule")]
        worker_kind = "rule"

    report: HiveChainReport = run_hive_chain(
        text,
        workers,
        frames=list(frames),
        cfg=HiveConfig(max_rounds=max_rounds),
    )

    final = report.final
    stance = _contested_stance(report, final.contested)
    minority = _minority_gaps(report, final.open_gaps)
    diagnosis = Diagnosis(
        project=project.name,
        counts=mat.counts,
        agreed_figure=tuple(final.agreed_figure),
        contested=tuple(final.contested),
        contested_stance=stance,
        open_gaps=tuple(final.open_gaps),
        minority_gaps=minority,
        supported=tuple(final.supported),
        ambiguous=final.ambiguous,
        consensus=float(final.consensus),
        entropy=float(final.entropy),
        notes=tuple(final.notes),
        rounds_used=len(report.rounds),
        converged=report.converged,
        closed_reason=report.closed_reason,
        reads=report.reads,
        failures=tuple(report.failures),
        drc=drc_summary,
        drc_complete=drc_complete,
        netlist=netlist.as_dict() if netlist is not None else None,
        stackup=_stackup_summary(stackup),
        hard_gaps=_hard_gaps_from_stackup(stackup),
        worker=worker_kind,
        llm_calls=len(recorder.calls) if recorder is not None else 0,
        llm_retries=(
            sum(a - 1 for a in recorder.attempts) if recorder is not None else 0
        ),
        llm_failed=(
            sum(1 for c in recorder.calls if c.failed) if recorder is not None else 0
        ),
    )

    evidence = Evidence(
        project=project.name,
        material=text,
        material_sha256=material_sha256(text),
        frames=[
            {
                "name": f.name,
                "principle": f.principle,
                "mode": f.mode,
                "figure_hint": f.figure_hint,
                "ground_hint": f.ground_hint,
                "question": f.question,
            }
            for f in frames
        ],
        config={
            "max_rounds": max_rounds,
            "worker": worker_kind,
            "llm_model": llm_model if worker_kind == "llm" else "",
            "netlist_source": netlist.source if netlist is not None else "PAD_NET",
        },
        readings=[_reading_dict(r) for rnd in report.rounds for r in rnd.readings],
        merges=[_merge_dict(rnd.merge) for rnd in report.rounds],
        diagnosis=diagnosis,
        notes=list(mat.warnings),
        llm_calls=[c.as_dict() for c in recorder.calls] if recorder is not None else [],
        llm_failures=list(recorder.failures) if recorder is not None else [],
        stackup=_stackup_summary(stackup),
    )

    return diagnosis, evidence
