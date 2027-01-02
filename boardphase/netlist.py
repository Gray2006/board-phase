"""从引擎网表构造连接关系。比从 `PAD_NET` 反推可靠。

为什么换数据源
--------------
从 `PAD_NET` 反推有两个硬短板：

1. **原理图侧的网络看不到连接**。`PAD_NET` 是 PCB 侧的「焊盘 ↔ 网络」映射，
   原理图里的导线网络没有对应记录，于是「这个网络连了哪些器件」在原理图里读不出来。
2. **只覆盖已布局器件**。原理图里有、PCB 里还没摆的器件会整个丢掉。

引擎的网表是权威来源：它由原理图的连接关系生成，不受布局进度影响。

两种格式、各取所长
------------------
`JLCEDA`（JSON）：`components` 是对象，每项有 `props`（属性）与 `pins`（引脚，
含引脚号与所属网络）。器件清单最完整。

`Protel2`（文本）：按网络分组的经典格式，`( 网络名 引脚... )`。作为交叉校验——
如果两份对同一网络的引脚成员不一致，是值得复核的信息（也可能是格式差异或解析不足），
不能悄悄采信其中一份。

格式依据：`lceda-pro doc api --class-name SCH_Netlist --method-name getNetlist`
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import Any

from .eprj3 import safe_item_name
from .report import read_json


class NetlistError(RuntimeError):
    """网表不可用或格式不认识。"""


@dataclass(frozen=True)
class NetPin:
    """网表里的一个连接点：某器件某引脚接到某网络。"""

    designator: str
    pin: str
    net: str

    @property
    def item(self) -> str:
        return f"{self.designator}-{self.net}"


@dataclass(frozen=True)
class NetlistComponent:
    """网表里的一个器件。`props` 只保留可读字段，uuid 类的不留。"""

    designator: str
    device: str = ""
    footprint: str = ""
    pins: tuple[str, ...] = ()

    @property
    def item(self) -> str:
        return self.designator


@dataclass
class Netlist:
    """一份已解析的网表。"""

    components: list[NetlistComponent] = field(default_factory=list)
    pins: list[NetPin] = field(default_factory=list)
    nets: dict[str, list[str]] = field(default_factory=dict)
    """网络名 -> 该网络上的连接点（`C1.1` 形式）。"""
    source: str = ""
    caveats: list[str] = field(default_factory=list)

    @property
    def net_names(self) -> list[str]:
        return sorted(self.nets)

    def devices_on(self, net: str) -> list[str]:
        return sorted({p.split(".")[0] for p in self.nets.get(net, [])})

    def as_dict(self) -> dict[str, Any]:
        return {
            "source": self.source,
            "components": len(self.components),
            "nets": len(self.nets),
            "pins": len(self.pins),
            "caveats": self.caveats,
        }


# ---- Protel2 文本解析 ----

# Protel2 的网络段形如：
#   (
#   VCC
#   C1-1
#   R1-2
#   )
_PROTEL_NET_HEAD = re.compile(r"^\s*\(\s*$")
_PROTEL_NET_END = re.compile(r"^\s*\)\s*$")
# 实测的真实行形如：
#   `R1-2 CR0201-FW-4701GLF-2 Passive`
# 也就是「位号-引脚」后面还跟着「器件名-引脚」「引脚类型」两列。
# 只取第一列当连接点，后面的列是描述，不是额外连接——当成额外条目会重复计数。
_PROTEL_PIN = re.compile(r"^([A-Za-z]+[0-9]+)\s*-\s*([A-Za-z0-9][A-Za-z0-9_]*)(?=\s|$)")


def parse_protel2(text: str, caveats: list[str] | None = None, *, rust_preview=False) -> Netlist:
    """解析 Protel2 网表，只取网络段。

    Protel2 里器件属性段与网络段混在一起，靠括号区分：网络段是
    `(` + 网络名 + 若干 `位号-引脚` + `)`。器件属性段没有这层括号包裹，
    所以只要能在括号里认出「第一行是网络名、后面是引脚」就够了。
    """
    notes = caveats if caveats is not None else []
    netlist = Netlist(source="Protel2")

    if not isinstance(text, str) or not text.strip():
        raise NetlistError("Protel2 网表为空")

    lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    index = 0
    while index < len(lines):
        if not _PROTEL_NET_HEAD.match(lines[index]):
            index += 1
            continue

        block: list[str] = []
        index += 1
        while index < len(lines) and not _PROTEL_NET_END.match(lines[index]):
            stripped = lines[index].strip()
            if stripped:
                block.append(stripped)
            index += 1
        index += 1

        if not block:
            continue

        net_name = block[0]
        members: list[str] = []
        for entry in block[1:]:
            match = _PROTEL_PIN.match(entry)
            if match:
                members.append(f"{safe_item_name(match.group(1))}.{safe_item_name(match.group(2))}")
            else:
                # 括号里出现不是「位号-引脚」的东西：不猜它的语义，记一笔。
                notes.append(f"Protel2 网络 {net_name} 里有认不出的条目：{entry}")

        if not members:
            continue

        safe_net = safe_item_name(net_name)
        if not safe_net:
            continue
        netlist.nets.setdefault(safe_net, []).extend(members)

    if not netlist.nets:
        raise NetlistError("Protel2 网表里没有解析出任何网络")

    # 成员排序：网表是集合而不是序列，顺序不该随文件行序抖动，否则材料哈希不稳定。
    for net in netlist.nets:
        netlist.nets[net] = sorted(set(netlist.nets[net]))

    netlist.pins = _pins_from_nets(netlist.nets, rust_preview=rust_preview)
    netlist.components = _components_from_pins(netlist.pins)
    return netlist


def _canonical_pins(rows, rust_preview):
    if rust_preview and len(rows) <= 1048576:
        try:
            import bp_geometry
            if bp_geometry.API_VERSION != 1:
                raise ValueError("geometry API")
            ordered = bp_geometry.canonical_pins(rows)
            if len(ordered) > len(rows) or bool(rows) != bool(ordered):
                raise ValueError("invalid pin batch")
            return [NetPin(*row) for row in ordered]
        except (ImportError, OSError, TypeError, AttributeError, ValueError, RuntimeError, OverflowError):
            pass
    return [NetPin(*row) for row in sorted(set(rows))]


def _pins_from_nets(nets: dict[str, list[str]], *, rust_preview=False) -> list[NetPin]:
    out = []
    for net, members in nets.items():
        for member in members:
            designator, _, pin = member.partition(".")
            if not designator:
                continue
            out.append((designator, pin, net))
    return _canonical_pins(out, rust_preview)


def _components_from_pins(pins: list[NetPin]) -> list[NetlistComponent]:
    grouped: dict[str, list[str]] = {}
    for pin in pins:
        grouped.setdefault(pin.designator, []).append(pin.pin)
    return [
        NetlistComponent(designator=d, pins=tuple(sorted(set(ps))))
        for d, ps in sorted(grouped.items())
    ]


# ---- JLCEDA JSON 解析 ----


def parse_jlc_eda(payload: dict[str, Any], caveats: list[str] | None = None, *, rust_preview=False) -> Netlist:
    """解析 JLCEDA 网表 JSON。

    结构（实测）：
        {
          "version": "2.0.0",
          "components": {
            "gge1": {
              "props": {"Designator": "R1", "Device": "...", "Footprint": "..."},
              "pins": {"1": {"net": "VCC"}, ...}  或 list
            }, ...
          }
        }

    `pins` 的形状在不同版本里可能是对象或数组，两种都认。认不出就记 caveat，
    不假装读到了。
    """
    notes = caveats if caveats is not None else []
    netlist = Netlist(source="JLCEDA")

    if not isinstance(payload, dict):
        raise NetlistError(f"JLCEDA 网表不是对象：{type(payload).__name__}")

    components = payload.get("components")
    if not isinstance(components, dict):
        raise NetlistError("JLCEDA 网表里没有 components 对象")

    components_out: list[NetlistComponent] = []
    pins_out: list[tuple[str, str, str]] = []

    for key, raw in components.items():
        if not isinstance(raw, dict):
            continue

        props = raw.get("props") if isinstance(raw.get("props"), dict) else {}
        designator = str(props.get("Designator", "") or "").strip()
        if not designator or "?" in designator:
            # 未实例化或没有位号的条目引用不了，跳过但记一笔。
            # 必须写清是哪个 key 与哪个位号：静默丢器件是最难查的一类错。
            notes.append(
                f"JLCEDA 组件 {key} 无有效位号（{designator or '空'}），已跳过"
            )
            continue
        designator = safe_item_name(designator)

        # 实测：`Device` / `Footprint` 是库文档 uuid，可读名在 `DeviceName` /
        # `FootprintName`；`Manufacturer Part` 是最贴近实物料号的字段。
        device = _text_prop(
            props, ("DeviceName", "Manufacturer Part", "PARTTYPE", "PartType")
        )
        footprint = _text_prop(props, ("FootprintName", "Supplier Footprint", "FOOTPRINT"))
        components_out.append(
            NetlistComponent(
                designator=designator,
                device=device,
                footprint=footprint,
                # 真实网表的引脚在 `pinInfoMap`，不在 `pins`。
                pins=_pin_numbers(raw.get("pinInfoMap")),
            )
        )

        raw_pins = raw.get("pinInfoMap") or raw.get("pins")
        for pin_no, net_name in _iter_pins(raw_pins, notes, designator):
            net = safe_item_name(net_name)
            if not net:
                continue
            pins_out.append(
                (designator, safe_item_name(pin_no), net)
            )

    if not components_out:
        raise NetlistError("JLCEDA 网表里没有可用的器件")

    netlist.components = sorted(components_out, key=lambda c: c.designator)
    netlist.pins = _canonical_pins(pins_out, rust_preview)

    for pin in netlist.pins:
        netlist.nets.setdefault(pin.net, []).append(f"{pin.designator}.{pin.pin}")
    for net in netlist.nets:
        netlist.nets[net] = sorted(set(netlist.nets[net]))

    # notes 是调用方传进来的同一个列表，必须挂回结果上，否则警告随函数返回丢失，
    # 上层看到「零 caveat」却其实跳过了器件——静默失败。
    netlist.caveats = notes
    return netlist


def _text_prop(props: dict[str, Any], keys: tuple[str, ...]) -> str:
    for key in keys:
        value = props.get(key)
        if value is None:
            continue
        text = str(value).strip()
        if not text:
            continue
        # 库 uuid 不当名字用
        if _is_hex_id(text):
            continue
        return safe_item_name(text)
    return ""


def _pin_numbers(raw: Any) -> tuple[str, ...]:
    """从 `pinInfoMap` 里取引脚号。只取号，不取网络——网络由 `_iter_pins` 处理。"""
    if isinstance(raw, dict):
        out: list[str] = []
        for key, value in raw.items():
            number = key
            if isinstance(value, dict):
                number = value.get("number") or value.get("Pin Number") or key
            out.append(safe_item_name(str(number)))
        return tuple(sorted(set(x for x in out if x)))
    if isinstance(raw, list):
        out = []
        for item in raw:
            if isinstance(item, dict):
                number = item.get("number") or item.get("pinNumber") or item.get("name")
                if number is not None:
                    out.append(safe_item_name(str(number)))
        return tuple(sorted(set(x for x in out if x)))
    return ()


_HEX_ID = re.compile(r"^[0-9a-f]{16}$|^[0-9a-f]{32}$")


def _is_hex_id(text: str) -> bool:
    return bool(_HEX_ID.match((text or "").strip()))


def _iter_pins(
    raw: Any, notes: list[str], designator: str
) -> list[tuple[str, str]]:
    """把各种形状的 pins 折成 `[(引脚号, 网络名)]`。"""
    out: list[tuple[str, str]] = []

    if isinstance(raw, dict):
        for pin_no, value in raw.items():
            if isinstance(value, str):
                # {"1": "VCC"}
                out.append((str(pin_no), value))
            elif isinstance(value, dict):
                # 真实形状：{"1": {"name":"1","number":"1","net":"GND",...}}
                net = value.get("net") or value.get("netName") or value.get("Net")
                if net is not None:
                    number = value.get("number") or value.get("name") or pin_no
                    out.append((str(number), str(net)))
        return out

    if isinstance(raw, list):
        for item in raw:
            if not isinstance(item, dict):
                continue
            pin_no = (
                item.get("pinNumber")
                or item.get("number")
                or item.get("pin")
                or item.get("name")
            )
            net = item.get("net") or item.get("netName") or item.get("Net")
            if pin_no is None or net is None:
                continue
            out.append((str(pin_no), str(net)))
        return out

    if raw is not None:
        notes.append(f"JLCEDA 组件 {designator} 的 pins 形状无法识别：{type(raw).__name__}")
    return out


# ---- 合流 ----


def parse_collected(payload: dict[str, Any], *, rust_preview=False) -> Netlist:
    """解析 `collect_netlist.js` 的返回值。

    优先用 JLCEDA（器件属性完整），拿 Protel2 做交叉校验。两者对同一个网络的
    连接点集合不一致时记 caveat——可能是导出格式或解析差异，不该悄悄采信一份。
    """
    if not isinstance(payload, dict):
        raise NetlistError(f"网表返回不是对象：{type(payload).__name__}")

    raw = payload.get("netlist")
    if not isinstance(raw, dict):
        detail = payload.get("detail") or payload.get("reason") or "没有 netlist 字段"
        raise NetlistError(f"网表返回里没有数据：{detail}")

    caveats: list[str] = []
    errors = payload.get("errors")
    if isinstance(errors, list):
        caveats.extend(str(e) for e in errors if e)

    primary: Netlist | None = None
    jlc = raw.get("jlcEda")
    if isinstance(jlc, dict):
        try:
            primary = parse_jlc_eda(jlc, caveats, rust_preview=rust_preview)
        except NetlistError as exc:
            caveats.append(f"JLCEDA 网表解析失败：{exc}")

    secondary: Netlist | None = None
    protel = raw.get("protel2")
    if isinstance(protel, str) and protel.strip():
        try:
            secondary = parse_protel2(protel, caveats, rust_preview=rust_preview)
        except NetlistError as exc:
            caveats.append(f"Protel2 网表解析失败：{exc}")

    if primary is None and secondary is None:
        raise NetlistError("两种格式的网表都解析失败")

    result = primary or secondary
    assert result is not None
    result.caveats = caveats

    if primary is not None and secondary is not None:
        result.caveats.extend(_cross_check(primary, secondary))

    return result


def _cross_check(a: Netlist, b: Netlist) -> list[str]:
    """两份网表对比。比较网络名、成员数量和精确连接点集合。"""
    notes: list[str] = []

    only_a = sorted(set(a.nets) - set(b.nets))
    only_b = sorted(set(b.nets) - set(a.nets))
    if only_a:
        notes.append(f"只在 {a.source} 里的网络 {len(only_a)} 个：{only_a[:3]}")
    if only_b:
        notes.append(f"只在 {b.source} 里的网络 {len(only_b)} 个：{only_b[:3]}")

    mismatched: list[str] = []
    equal_count_different_members: list[str] = []
    for net in sorted(set(a.nets) & set(b.nets)):
        if len(a.nets[net]) != len(b.nets[net]):
            mismatched.append(net)
        elif set(a.nets[net]) != set(b.nets[net]):
            equal_count_different_members.append(net)
    if mismatched:
        notes.append(f"两份网表连接点数不一致的网络 {len(mismatched)} 个：{mismatched[:3]}")

    if equal_count_different_members:
        notes.append(f"两份网表连接点数相同但成员不一致的网络 {len(equal_count_different_members)} 个：{equal_count_different_members[:3]}")

    return notes


def load_netlist(path: str | Any, *, rust_preview=False) -> Netlist:
    """从磁盘读一份 `collect_netlist.js` 的输出，剥掉 CLI 信封。"""
    from pathlib import Path

    target = Path(path)
    if not target.is_file():
        raise NetlistError(f"网表文件不存在：{target}")

    try:
        payload = read_json(target)
    except json.JSONDecodeError as exc:
        raise NetlistError(f"网表文件不是合法 JSON：{exc}") from exc

    return parse_collected(_unwrap(payload), rust_preview=rust_preview)


def _unwrap(payload: Any) -> dict[str, Any]:
    """剥 CLI 信封，露出采集脚本自己的返回对象。

    实测结构（两层，且内层**没有** `value` 字段）：

        {"ok":true, "value": {"ok":true, "netlist":{...}, "errors":[], "sheet":{...}}}

    所以不能只看 `value` 是否存在来判断剥完没有——内层是本体，判断依据是
    「有没有 netlist 字段」。剥到那一层就停。
    """
    current: Any = payload
    depth = 0

    while isinstance(current, dict) and "netlist" not in current:
        if depth > 8:
            raise NetlistError("返回信封嵌套过深")
        if "ok" in current and not current.get("ok"):
            reason = current.get("reason") or current.get("detail") or current.get("error")
            raise NetlistError(f"网表采集失败：{reason or '未知原因'}")
        if "value" not in current or not isinstance(current["value"], dict):
            raise NetlistError("网表采集返回里没有 netlist 数据")
        current = current["value"]
        depth += 1

    if not isinstance(current, dict):
        raise NetlistError("网表数据不是对象")
    return current
