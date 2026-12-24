"""五个板级视角：把格式塔组织原则翻译成「在电路板上怎么看」。

为什么用这五条、且写死
----------------------
五条取自格式塔组织原则（邻近 / 相似 / 连续 / 闭合 / 图形-背景），是事先声明的
固定视角集，不针对任何特定板型设计。这一点很重要：如果视角是看着某块板挑出来的，
那「多视角有效」就退化成「这五个视角恰好对这块板有效」。

`mode` 沿用 AGH 的取值，因为规则格子按 `mode` 分派计算策略；`principle` 是给人看的
中文名。换原则文本而不换 `mode` 就等于没换——这一点 AGH 的消融实验已经证明过。
"""

from __future__ import annotations

from agh.hive import Frame

# 板级五视角。顺序固定，因为合并结果要能逐位重放。
BOARD_FRAMES: tuple[Frame, ...] = (
    Frame(
        name="proximity",
        principle="邻近",
        figure_hint="物理或电气上挤在一起的器件与网络：共享回流、热耦合、串扰、同网络密集扇出",
        ground_hint="孤立的、只有单一连接的、远离主群的器件",
        question="哪些器件或网络在空间与电气上紧紧挨着，构成一组？",
        mode="proximity",
    ),
    Frame(
        name="similarity",
        principle="相似",
        figure_hint="同类器件是否被一致对待：去耦电容是否处处到位、端接是否成对、同族器件数量是否失衡",
        ground_hint="孤例，没有同类的器件",
        question="哪些器件属于同一个家族，以至于可以只看代表？哪些该有同伴却没有？",
        mode="similarity",
    ),
    Frame(
        name="continuity",
        principle="连续",
        figure_hint="从源到负载的完整链路：电源树、信号链、中间是否有断点或不合理跳转",
        ground_hint="链路上无关的分支",
        question="信号与电源从源到负载是否完整，哪里断了或绕了？",
        mode="continuity",
    ),
    Frame(
        name="closure",
        principle="闭合",
        figure_hint="电源树与地回流是否闭合：悬空网络、单点接地、只出现在一端的网络",
        ground_hint="已经两侧都接上的网络",
        question="哪些连接该闭合却没闭合，形成悬空？",
        mode="closure",
    ),
    Frame(
        name="figure-ground",
        principle="图形背景",
        figure_hint="这块板的主体功能及其支撑：主体是什么、外围是否拖后腿",
        ground_hint="辅助、测试、装饰性器件",
        question="这块板的主体是什么，外围有没有反过来压过主体？",
        mode="figure-ground",
    ),
)


def frames() -> tuple[Frame, ...]:
    """返回板级五视角。调用方不应修改返回值。"""
    return BOARD_FRAMES


def by_name(name: str) -> Frame:
    """按名字取视角。名字必须精确，不做模糊匹配——重放要能逐位对上。"""
    for frame in BOARD_FRAMES:
        if frame.name == name:
            return frame
    known = ", ".join(f.name for f in BOARD_FRAMES)
    raise KeyError(f"未知视角 {name!r}，可用：{known}")
