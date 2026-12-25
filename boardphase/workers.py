"""规则格子：不调模型的五个视角，用来把「机制」和「模型能力」分开测。

为什么要先有它
--------------
如果一上手就接真模型，跑砸了分不清是链路有问题还是模型没读懂。规则格子把
「格子怎么挑项、怎么报缺口」写死，于是任何分数变化只能来自合并规则本身。

它也是离线核验的基础：规则格子是纯函数，给定同一份材料必然给出同一份读法，
逐位重放才有意义。接真模型后，模型输出必须落盘才能重放——那是另一条路径。

边界
----
规则格子只认字面结构（谁和谁同名、谁只出现一次、谁连了几条），**不做任何电气
推断**。它说「VBAT 只在一个器件上出现」是字面事实；说「这块板缺去耦」才是推断，
那一步留给真模型。
"""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass
from typing import Iterable

from agh.hive import Frame, GestaltReading

# 材料行的固定形状（由 material.render 决定），这里只按它解析。
# `（无…）` 是渲染时给空段的占位行，不是数据，必须排除，否则会被当成器件名。
_PLACEHOLDER_PREFIX = "（无"
_DEVICE_LINE = re.compile(r"^- (\S+)(?:\s+\[(.*)\])?$")
_EDGE_LINE = re.compile(r"^- (\S+)\.(\S*) -> (\S+)$")
_NET_ONLY_LINE = re.compile(r"^- 网络 (\S+)$")
# 判词行的形状是：`- [SEVERITY] RULE TARGET — message`
# 其中 TARGET 与 `— message` 都可能缺。用非贪婪 + 可选组，让「有 target 无 message」
# 和「两者都有」都能落对位置——之前分组序号错位，把 RULE 当成了 target。
_FINDING_LINE = re.compile(
    r"^- \[([A-Z_]+)\]\s+(\S+)(?:\s+([^—\s]\S*))?(?:\s+—\s+(.*))?$"
)

# 去耦/旁路类器件的位号前缀与器件名关键词。这是行业惯例，不是本项目发明。
_DECOUPLING_PREFIX = ("C",)
_TERMINATION_PREFIX = ("R",)
_POWER_HINTS = ("VCC", "VDD", "VBAT", "VBUS", "VIN", "3V3", "5V", "1V8", "GND", "VSS")


@dataclass
class ParsedStackup:
    """从材料 L4 层里读回来的物理事实。

    规则格子是纯文本解析，拿不到 `Stackup` 对象，只能把渲染出来的行读回去。
    所以 L4 的渲染格式必须固定——`render()` 与这里是一对，改一处要改另一处。
    """

    board_class: str = "unknown"
    copper_layers: int = 0
    thickness_mm: float = 0.0
    computed_mm: float = 0.0
    materials: list[str] = None  # type: ignore[assignment]
    has_impedance_data: bool = False
    thickness_mismatch: bool = False
    present: bool = False
    """材料里到底有没有 L4 层。没有时说「这块板没有物理属性」是错的——
    事实是「这次没取到叠层」。两者对结论的影响完全不同。"""

    def __post_init__(self) -> None:
        if self.materials is None:
            self.materials = []


@dataclass
class ParsedMaterial:
    """把材料文本重新拆成结构。规则格子需要计数与邻接，纯文本不够用。"""

    devices: list[str]
    device_meta: dict[str, str]
    edges: list[tuple[str, str, str]] = None  # type: ignore[assignment]
    standalone_nets: list[str] = None  # type: ignore[assignment]
    findings: list[tuple[str, str, str, str]] = None  # type: ignore[assignment]
    """`(severity, rule, target, message)`。

    target 必须单独留着：图形背景视角靠它把判词关联到具体器件。早先把 target
    揉进 message，结果判词点到了 C1，视角却不知道是 C1——关联静默失效。
    """

    stackup: ParsedStackup = None  # type: ignore[assignment]

    def __post_init__(self) -> None:
        if self.edges is None:
            self.edges = []
        if self.standalone_nets is None:
            self.standalone_nets = []
        if self.findings is None:
            self.findings = []
        if self.stackup is None:
            self.stackup = ParsedStackup()

    @property
    def nets(self) -> list[str]:
        nets = {net for _, _, net in self.edges}
        nets |= set(self.standalone_nets)
        return sorted(nets)

    def devices_on(self, net: str) -> list[str]:
        return sorted({designator for designator, _, n in self.edges if n == net})


def parse(material: str) -> ParsedMaterial:
    """按固定行格式重解析。解析不了的行直接忽略——材料是我们自己渲染的。"""
    devices: list[str] = []
    meta: dict[str, str] = {}
    edges: list[tuple[str, str, str]] = []
    standalone: list[str] = []
    findings: list[tuple[str, str, str]] = []

    # L4 层的解析状态。材料是分节渲染的，进 L4 节就开始收，出节就停。
    stackup = ParsedStackup()
    in_stackup = False

    for raw in material.splitlines():
        line = raw.rstrip()

        # 节标题切换。L4 用单独一段收，别让它的数字混进器件行
        if line.startswith("## "):
            in_stackup = "L4" in line and "叠层" in line
            if in_stackup:
                stackup.present = True
            continue

        if in_stackup and line.startswith("- "):
            _absorb_stackup_line(stackup, line[2:].strip())
            continue

        if not line.startswith("- "):
            continue
        if line.startswith("- " + _PLACEHOLDER_PREFIX):
            continue

        m = _EDGE_LINE.match(line)
        if m:
            edges.append((m.group(1), m.group(2), m.group(3)))
            continue

        m = _NET_ONLY_LINE.match(line)
        if m:
            standalone.append(m.group(1))
            continue

        m = _FINDING_LINE.match(line)
        if m:
            findings.append((m.group(1), m.group(2), m.group(3) or "", m.group(4) or ""))
            continue

        m = _DEVICE_LINE.match(line)
        if m:
            name = m.group(1)
            # 计数段 `- components: 14` 与告警段也是 `- xxx` 形状，靠冒号排除。
            if name.endswith(":"):
                continue
            devices.append(name)
            meta[name] = m.group(2) or ""

    return ParsedMaterial(
        devices=devices,
        device_meta=meta,
        edges=edges,
        standalone_nets=standalone,
        findings=findings,
        stackup=stackup,
    )


def _absorb_stackup_line(stackup: ParsedStackup, text: str) -> None:
    """从 L4 层的一行里读事实。

    与 `material._render_stackup` 的格式严格对应。格式很直白：

        - 板类：two-layer（2 铜层）
        - 板厚：1.600 mm
        - 逐层合计：1.580 mm（与板厚不一致，叠层数据本身有矛盾）
        - 介质材料：FR4
        - 有介电常数：是
    """
    if text.startswith("板类："):
        rest = text[len("板类：") :]
        m = re.match(r"^([a-z\-]+)", rest)
        if m:
            stackup.board_class = m.group(1)
        m = re.search(r"(\d+)\s*铜层", rest)
        if m:
            stackup.copper_layers = int(m.group(1))
        return

    if text.startswith("板厚："):
        stackup.thickness_mm = _first_float(text)
        return

    if text.startswith("逐层合计："):
        stackup.computed_mm = _first_float(text)
        # 渲染时会在这行加上「与板厚不一致」的说明，直接当信号读
        if "不一致" in text:
            stackup.thickness_mismatch = True
        return

    if text.startswith("介质材料："):
        raw = text[len("介质材料：") :].strip()
        stackup.materials = [part for part in re.split(r"[、,]", raw) if part.strip()]
        return

    if text.startswith("有介电常数："):
        stackup.has_impedance_data = "是" in text
        return


def _first_float(text: str) -> float:
    m = re.search(r"(-?\d+(?:\.\d+)?)", text)
    return float(m.group(1)) if m else 0.0


def _prefix(designator: str) -> str:
    m = re.match(r"^([A-Za-z]+)", designator)
    return m.group(1).upper() if m else ""


def _clean(items: Iterable[str]) -> tuple[str, ...]:
    """去掉空串与重复，保序。

    空串必须清掉：合并层按字符串相等比对，一个空项会被当成真实项参与「过半报」
    的计数，凭空污染结论。不带字母前缀的位号（如纯数字编号）在这里就会产出空串。
    """
    seen: set[str] = set()
    out: list[str] = []
    for item in items:
        text = (item or "").strip()
        if not text or text in seen:
            continue
        seen.add(text)
        out.append(text)
    return tuple(out)


def _is_power_net(net: str) -> bool:
    upper = net.upper()
    return any(hint in upper for hint in _POWER_HINTS)


def _degenerate(material: str, frame: Frame, reason: str) -> GestaltReading:
    """材料读不出结构时，如实报「没看见」，而不是给一个看起来正常的空结果。"""
    return GestaltReading(
        cell="rule",
        frame=frame.name,
        principle=frame.principle,
        figure=(),
        ground=(),
        gaps=(reason,),
        closure=0.0,
        features=(),
        summary=reason,
    )


def read_proximity(material: str, frame: Frame) -> GestaltReading:
    """邻近：谁和谁挤在一起。

    字面判据：一个网络上挂的器件越多，那一片越密。挑挂载数最高的几个网络，
    把它们与器件列为前景；只挂一个器件的网络列背景（孤立）。
    """
    parsed = parse(material)
    if not parsed.edges:
        return _degenerate(material, frame, "材料里没有连接关系")

    fanout = Counter(net for _, _, net in parsed.edges)
    dense = [net for net, _ in fanout.most_common(6)]

    figure: list[str] = []
    for net in dense:
        figure.append(net)
        figure.extend(parsed.devices_on(net)[:4])

    isolated = sorted(net for net, count in fanout.items() if count == 1)
    gaps: list[str] = []
    if isolated:
        gaps.append(f"只挂 single 器件的网络 {len(isolated)} 个：{isolated[0]}")

    return GestaltReading(
        cell="rule",
        frame=frame.name,
        principle=frame.principle,
        figure=_clean(figure)[:8],
        ground=_clean(isolated)[:6],
        gaps=_clean(gaps),
        closure=round(1.0 - min(1.0, len(isolated) / max(1, len(fanout))), 4),
        features=_clean(f"{net}-{fanout[net]}" for net in dense[:4]),
        summary=f"{len(fanout)} 个网络，{len(isolated)} 个只挂单器件",
    )


def read_similarity(material: str, frame: Frame) -> GestaltReading:
    """相似：同类器件是否被一致对待。

    字面判据：按位号前缀分组，看某组里有多少器件「只出现在单个网络」——
    这类器件没有伙伴，可能是漏配。把它报成缺口，不断言它一定错。
    """
    parsed = parse(material)
    if not parsed.devices:
        return _degenerate(material, frame, "材料里没有器件")

    prefixes = Counter(_prefix(d) for d in parsed.devices)
    # 每类器件用了几个网络
    nets_per_device: dict[str, set[str]] = {}
    for designator, _, net in parsed.edges:
        nets_per_device.setdefault(designator, set()).add(net)

    lonely: list[str] = []
    for designator in parsed.devices:
        used = nets_per_device.get(designator, set())
        if len(used) <= 1:
            lonely.append(designator)

    figure = tuple(sorted((p for p in prefixes if p), key=lambda p: -prefixes[p])[:5])
    gaps: list[str] = []
    if lonely:
        gaps.append(f"{len(lonely)} 个器件只接一个网络：{lonely[0]}")

    return GestaltReading(
        cell="rule",
        frame=frame.name,
        principle=frame.principle,
        figure=_clean(figure),
        ground=_clean(lonely)[:6],
        gaps=_clean(gaps),
        closure=round(1.0 - len(lonely) / max(1, len(parsed.devices)), 4),
        features=_clean(f"{p}-{prefixes[p]}" for p in figure[:4]),
        summary=f"{len(parsed.devices)} 个器件，{len(prefixes)} 类前缀，{len(lonely)} 个只接一个网络",
    )


def read_continuity(material: str, frame: Frame) -> GestaltReading:
    """连续：从源到负载是否完整。

    字面判据：一个网络若两端都只挂一个器件，就是「点对点」，没有扇出也没有源；
    若某网络挂了器件但一个电源类网络都没出现，那这条链路缺源。都是字面事实。
    """
    parsed = parse(material)
    if not parsed.edges:
        return _degenerate(material, frame, "材料里没有连接关系")

    fanout = Counter(net for _, _, net in parsed.edges)
    power_nets = [net for net in fanout if _is_power_net(net)]

    point_to_point = sorted(net for net, count in fanout.items() if count == 2)
    figure = tuple(power_nets[:5]) or tuple(net for net, _ in fanout.most_common(5))

    gaps: list[str] = []
    if not power_nets:
        gaps.append("没有任何电源/地类网络")
    if point_to_point:
        gaps.append(f"{len(point_to_point)} 个点对点网络：{point_to_point[0]}")

    return GestaltReading(
        cell="rule",
        frame=frame.name,
        principle=frame.principle,
        figure=_clean(figure),
        ground=_clean(point_to_point)[:6],
        gaps=_clean(gaps),
        closure=round(len(power_nets) / max(1, len(fanout)), 4),
        features=_clean(f"power-{net}" for net in power_nets[:4]),
        summary=f"{len(fanout)} 个网络，{len(power_nets)} 个电源类，{len(point_to_point)} 个点对点",
    )


def read_closure(material: str, frame: Frame) -> GestaltReading:
    """闭合：电源树与地回流是否闭合。

    字面判据：只出现在一个器件上的网络是「悬空」——它没有回到任何地方。
    这是最硬的一条字面判据，五个视角里它最不容易误报。
    """
    parsed = parse(material)
    nets = parsed.nets
    if not nets:
        return _degenerate(material, frame, "材料里没有网络")

    on_devices = Counter(net for _, _, net in parsed.edges)
    dangling = sorted(net for net in nets if on_devices.get(net, 0) <= 1 and not _is_power_net(net))
    power_nets = [net for net in nets if _is_power_net(net)]

    gaps: list[str] = []
    if dangling:
        gaps.append(f"{len(dangling)} 个网络只挂一端：{dangling[0]}")

    # L4 物理层给「闭合」加一条不看连接的判据：叠层自身闭不闭合。
    # 板厚与逐层合计对不上，说明这叠层数据本身有缺口——那比任何一条悬空网络
    # 都靠前，因为它是所有连接关系的物理前提。
    stackup = parsed.stackup
    if stackup.present:
        if stackup.thickness_mismatch:
            gaps.insert(
                0,
                f"叠层不闭合：板厚 {stackup.thickness_mm:g} mm 与逐层合计 "
                f"{stackup.computed_mm:g} mm 对不上",
            )
        if not stackup.has_impedance_data:
            gaps.append("叠层缺介电常数，算不了阻抗")

    return GestaltReading(
        cell="rule",
        frame=frame.name,
        principle=frame.principle,
        figure=_clean(power_nets)[:6],
        ground=_clean(dangling)[:6],
        gaps=_clean(gaps),
        # 叠层矛盾把闭合度压一档：它是物理前提层面的缺口，不该与悬空网络同权
        closure=round(
            max(
                0.0,
                (1.0 - len(dangling) / max(1, len(nets)))
                - (0.25 if stackup.thickness_mismatch else 0.0),
            ),
            4,
        ),
        features=_clean(
            [f"dangling-{net}" for net in dangling[:4]]
            + (
                [f"stackup-{'mismatch' if stackup.thickness_mismatch else 'ok'}"]
                if stackup.present
                else []
            )
        ),
        summary=(
            f"{len(nets)} 个网络，{len(power_nets)} 个电源类，{len(dangling)} 个悬空"
            + (
                f"；叠层 {stackup.board_class} {stackup.thickness_mm:g}mm"
                if stackup.present
                else ""
            )
        ),
    )


def read_figure_ground(material: str, frame: Frame) -> GestaltReading:
    """图形背景：主体是什么，外围有没有拖后腿。

    字面判据：接网络最多的器件是主体；只接一个网络且带判词的器件是外围在拖后腿
    ——判词说明引擎已经对它报了问题。这条把 L2 层真正用起来了。
    """
    parsed = parse(material)
    if not parsed.devices:
        return _degenerate(material, frame, "材料里没有器件")

    nets_per_device: dict[str, set[str]] = {}
    for designator, _, net in parsed.edges:
        nets_per_device.setdefault(designator, set()).add(net)

    ranked = sorted(parsed.devices, key=lambda d: (-len(nets_per_device.get(d, set())), d))
    figure = tuple(ranked[:5])

    # 判词里点到的器件，就是引擎已经在喊的外围。
    # 解析判词行的目标字段用的是与 material.Finding.blamed_designator 相同的规则：
    # 以字母开头、字母后跟数字的那一段。两处必须一致，否则视角看到的关联会与材料对不上。
    known = set(parsed.devices)
    blamed: list[str] = []
    for _severity, _rule, target, _msg in parsed.findings:
        match = re.match(r"^([A-Za-z]+[0-9]+)", target)
        if match and match.group(1).upper() in known:
            blamed.append(match.group(1).upper())

    gaps: list[str] = []
    if blamed:
        gaps.append(f"{len(set(blamed))} 个器件被判词点到：{sorted(set(blamed))[0]}")

    # L4 物理层改变「主体是谁」的读法。
    # 两层板没有内层，所有回流必须走唯一的地平面——这时候「主体」不只是接了
    # 最多网络的器件，还包含那块唯一的参考面。四层板有内层与参考面，同一句
    # 「回流路径不明确」含义完全不同。这就是叠层真正影响结论的地方。
    stackup = parsed.stackup
    physical_notes: list[str] = []
    if stackup.present:
        if stackup.board_class == "two-layer":
            physical_notes.append("两层板：回流只能走单面地")
            if len(figure) > 5:
                figure = figure[:5]
        elif stackup.board_class == "four-layer":
            physical_notes.append("四层板：有内层参考面")
        elif stackup.board_class == "multi-layer":
            physical_notes.append(f"{stackup.copper_layers} 层板：参考面充足")
        if stackup.present and not stackup.materials:
            gaps.append("叠层未标板材，阻抗与损耗无从判断")

    return GestaltReading(
        cell="rule",
        frame=frame.name,
        principle=frame.principle,
        figure=_clean(figure)[:6],
        ground=_clean(sorted(set(blamed)))[:6],
        gaps=_clean(gaps),
        closure=round(1.0 - len(set(blamed)) / max(1, len(parsed.devices)), 4),
        features=_clean(
            [f"{d}-{len(nets_per_device.get(d, set()))}" for d in figure[:4]]
            + (
                [f"board-{stackup.board_class}"] if stackup.present else []
            )
        ),
        summary=(
            f"{len(parsed.devices)} 个器件，{len(set(blamed))} 个被判词点到"
            + ("；" + "；".join(physical_notes) if physical_notes else "")
        ),
    )


READERS = {
    "proximity": read_proximity,
    "similarity": read_similarity,
    "continuity": read_continuity,
    "closure": read_closure,
    "figure-ground": read_figure_ground,
}


@dataclass(frozen=True)
class BoardRuleWorker:
    """一个规则格子。按 `frame.mode` 分派到对应读法。

    注意：**一个 worker 就是「一个人」**。AGH 的蜂巢是「同一个人换五种看法」，
    不是「五个人各看一次」。所以正确的用法是

        run_hive_chain(material, [BoardRuleWorker()], frames=BOARD_FRAMES)

    传 5 个 worker 会得到 25 个读数——那是 5 个人 × 5 种看法的交叉积，
    与「变的是视角、不是人」这条前提冲突，多视角的归因立刻失效。
    """

    name: str = "rule"

    def read(self, material: str, frame: Frame) -> GestaltReading:
        reader = READERS.get(frame.mode)
        if reader is None:
            known = ", ".join(sorted(READERS))
            raise KeyError(f"未知视角模式 {frame.mode!r}，可用：{known}")
        return reader(material, frame)


def rule_arm(name: str = "rule") -> list[BoardRuleWorker]:
    """蜂巢臂：**一个**规则 worker，交给链条去换五个视角。

    这正是 AGH `hive_arm` 的形态（`workers=[worker]` + 五个 frames）。
    """
    return [BoardRuleWorker(name=name)]
