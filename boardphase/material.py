"""材料构造：把工程折成五个视角能读的一份文本。

为什么要折成文本
----------------
AGH 蜂巢协议是 `read(material: str, frame: Frame) -> GestaltReading`。材料是一段
文本，视角是这段文本上的一个读法。格子之间互相看不见，唯一共享的就是材料本身，
所以材料必须自洽、完整、项名统一。

三层材料
--------
L1 结构层  器件 + 连接 + 网络名        → 谁连谁
L2 约束层  引擎判词：规则 + 图元 + 位置 → 引擎报了什么
L3 物料层  位号 + 料号 + 数量 + 类别    → 用了什么

项名规范
--------
器件 `U1`，网络 `VBAT`，规则 `MFG_SILKSCREEN_OVERLAP`。所有项名进材料前过一遍
`safe_item_name`，保证五个视角看到同一份写法，否则合并时按字符串比对会全部落空。

数据来源（依据官方 example 实测）
--------------------------------
- 器件：`COMPONENT` 行；位号在 `ATTR(key=Designator, parentId=器件id)` 里
- 器件名：`COMPONENT.attrs.DeviceName` 是可读名，`ATTR(key=Device)` 是 uuid
- 连接：`PAD_NET` 行，id 形如 `PAD_NET:器件id:焊盘号:局部id`，网络名在 `padNet`
- 一律只读 `Document.live()`：已删图元按最终一致性折叠掉
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Iterable

from .eprj3 import Document, Project, Record, safe_item_name

# 引擎判词字段的可能写法。不同调用方式返回的字段不一致，按优先级取第一个存在的；
# 全取不到就记 UNKNOWN_RULE——宁可显示未知，也不编一个规则名出来。
_RULE_KEYS = ("rule", "ruleName", "ruleId", "ruleID", "code", "type")
_TARGET_KEYS = ("elementId", "target", "id", "objId", "objectId")
_DESC_KEYS = ("message", "desc", "description", "text", "hint")
_SEVERITY_KEYS = ("severity", "level", "status")

# 电源/地类网络的识别关键词。这是行业惯例的命名约定，不是本项目发明。
_POWER_HINTS = (
    "VCC", "VDD", "VBAT", "VBUS", "VIN", "V33", "3V3", "5V", "1V8", "1V2",
    "GND", "VSS", "AGND", "PGND", "DGND", "VEE", "VPP",
)


@dataclass(frozen=True)
class Component:
    """一个器件实例。位号是它的身份，也是跨视角引用的项名。"""

    designator: str
    device: str = ""
    footprint: str = ""
    source: str = ""
    """位号来自哪个文档，用来在报告里指出位置。"""

    @property
    def item(self) -> str:
        return self.designator

    @property
    def prefix(self) -> str:
        """位号字母前缀：C / R / U / L …。相似视角按它分组。"""
        letters = ""
        for ch in self.designator:
            if ch.isalpha():
                letters += ch
            else:
                break
        return letters.upper()


@dataclass(frozen=True)
class NetRef:
    """一个焊盘接到哪个网络。`C5-VBAT` 这类关系项由它产生。"""

    designator: str
    pad: str
    net: str

    @property
    def item(self) -> str:
        return f"{self.designator}-{self.net}"


@dataclass(frozen=True)
class Finding:
    """引擎报的一条判词。不解释、不推断，只搬运。"""

    rule: str
    target: str
    severity: str
    message: str = ""

    @property
    def item(self) -> str:
        return self.rule

    @property
    def blamed_designator(self) -> str:
        """判词点到的位号。供图形背景视角把判词与器件关联起来。

        `obj1` 可能是 `U3`、`U3.1`、`U3-VBAT`、`PAD:xxx` 等各种形状。
        这里只取「以字母开头、字母后跟数字」的那一段；取不到就返回空，
        不猜——猜错会把问题归到无辜的器件上。
        """
        import re as _re

        match = _re.match(r"^([A-Za-z]+[0-9]+)", (self.target or "").strip())
        return match.group(1).upper() if match else ""


@dataclass
class Material:
    """一块板的三层材料。`as_text()` 是交给视角的唯一入口。"""

    name: str
    components: list[Component] = field(default_factory=list)
    nets: list[NetRef] = field(default_factory=list)
    findings: list[Finding] = field(default_factory=list)
    counts: dict[str, int] = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)

    def component_of(self, designator: str) -> Component | None:
        for comp in self.components:
            if comp.designator == designator:
                return comp
        return None

    def nets_of(self, designator: str) -> list[str]:
        return sorted({r.net for r in self.nets if r.designator == designator})

    def devices_on(self, net: str) -> list[str]:
        return sorted({r.designator for r in self.nets if r.net == net and r.designator})

    @property
    def net_names(self) -> list[str]:
        return sorted({r.net for r in self.nets if r.net})

    @property
    def items(self) -> set[str]:
        """材料里所有合法项名。视角引用项名时据此校验。"""
        out = {c.item for c in self.components}
        out |= set(self.net_names)
        out |= {r.item for r in self.nets if r.net}
        out |= {f.item for f in self.findings}
        return out

    def as_text(self) -> str:
        return render(self)


def is_power_net(net: str) -> bool:
    """是不是电源/地类网络。按命名约定判断，字面规则，不看拓扑。"""
    upper = net.upper()
    return any(hint in upper for hint in _POWER_HINTS)


def designator_map(project: Project) -> dict[str, str]:
    """`{器件 eprj3 id: 位号}`。

    引擎判词里的 `obj1` 是 eprj3 的复合图元 id，不是位号。要让五个视角把判词
    关联到器件，必须先把 id 折成位号——这张表就是那个折算依据。
    只收有效位号（跳过 `U?` 这类未实例化模板）。
    """
    out: dict[str, str] = {}
    for doc in project.pcbs + project.schematics:
        live = doc.live()
        by_parent: dict[str, str] = {}
        for attr in live:
            if attr.elem_type != "ATTR":
                continue
            if str(attr.payload.get("key", "")) not in ("Designator", "RefDes"):
                continue
            parent = str(attr.payload.get("parentId", "") or "")
            value = str(attr.payload.get("value", "") or "")
            if parent and value and "?" not in value:
                by_parent.setdefault(parent, safe_item_name(value))
        for rec in live:
            if rec.elem_type != "COMPONENT":
                continue
            designator = by_parent.get(rec.elem_id, "")
            if designator:
                out.setdefault(rec.elem_id, designator)
    return out


def build_material(
    project: Project,
    *,
    findings: Iterable[Finding | dict] | None = None,
    netlist: object | None = None,
) -> Material:
    """从工程构造材料。

    `findings` 由调用方从引擎取（`eda.pcb_Drc.check` 等）；本函数不连编辑器。
    没有 findings 时材料仍可用，只是缺 L2 层——五视角照读，少一路证据。

    `netlist` 是引擎网表（`boardphase.netlist.Netlist`）。给了它，连接关系与器件
    就改用网表——那是权威来源，原理图与 PCB 未布局器件都覆盖。不给则退回从
    `PAD_NET` 反推：那只有 PCB 已布局器件，原理图侧看不到连接。
    """
    mat = Material(name=project.name)

    components: dict[str, Component] = {}
    nets: list[NetRef] = []

    if netlist is not None:
        _from_netlist(project, netlist, components, nets, mat.warnings)
    else:
        # 先做 PCB（有 PAD_NET，连接关系最完整），再用原理图补器件。
        for doc in project.pcbs + project.schematics:
            _collect_components(doc, components, mat.warnings)
            _collect_pad_nets(doc, components, nets, mat.warnings)
        mat.warnings.append("连接关系来自 PAD_NET 反推，未使用引擎网表")

    mat.components = sorted(components.values(), key=lambda c: _designator_key(c.designator))
    mat.nets = _dedupe_nets(nets)
    mat.findings = _normalize_findings(findings or [])

    mat.counts = {
        "components": len(mat.components),
        "nets": len(mat.net_names),
        "pads": len(mat.nets),
        "findings": len(mat.findings),
        "documents": len(project.documents),
    }
    return mat


def _from_netlist(
    project: Project,
    netlist: object,
    components: dict[str, Component],
    nets: list[NetRef],
    warnings: list[str],
) -> None:
    """用引擎网表填器件与连接。

    网表是权威来源：它由原理图连接关系生成，覆盖 PCB 里还没布局的器件。
    工程解析仍然跑一遍——用来补齐网表里没有的字段，并保留 `designator_map`
    这类需要图元 id 的信息。
    """
    # 先从工程拿封装名等补充信息（网表里封装名可能只有型号）
    for doc in project.pcbs + project.schematics:
        _collect_components(doc, components, warnings)

    net_components = getattr(netlist, "components", [])
    net_pins = getattr(netlist, "pins", [])

    for comp in net_components:
        designator = getattr(comp, "designator", "")
        if not designator:
            continue
        existing = components.get(designator)
        device = getattr(comp, "device", "")
        footprint = getattr(comp, "footprint", "")
        components[designator] = Component(
            designator=designator,
            device=device or (existing.device if existing else ""),
            footprint=footprint or (existing.footprint if existing else ""),
            source="netlist",
        )

    for pin in net_pins:
        designator = getattr(pin, "designator", "")
        net = getattr(pin, "net", "")
        pad = getattr(pin, "pin", "")
        if not designator or not net:
            continue
        nets.append(NetRef(designator=designator, pad=pad, net=net))


def _designator_key(designator: str) -> tuple[str, int, str]:
    """按「字母前缀 + 数字」自然排序，让 R2 排在 R10 前面。"""
    letters = ""
    digits = ""
    rest = ""
    index = 0
    while index < len(designator) and designator[index].isalpha():
        letters += designator[index]
        index += 1
    while index < len(designator) and designator[index].isdigit():
        digits += designator[index]
        index += 1
    rest = designator[index:]
    return (letters.upper(), int(digits) if digits else 0, rest)


def _dedupe_nets(nets: list[NetRef]) -> list[NetRef]:
    """去重：同一 (器件, 焊盘, 网络) 只留一条；同一焊盘报了两个网络的保留两条。

    后者是真实冲突（一个焊盘挂在两个网上），不能悄悄丢掉——闭合视角要能看见它。
    """
    seen: dict[tuple[str, str, str], NetRef] = {}
    for ref in nets:
        seen.setdefault((ref.designator, ref.pad, ref.net), ref)
    return sorted(
        seen.values(),
        key=lambda r: (_designator_key(r.designator), r.pad, r.net),
    )


def _collect_components(
    doc: Document, into: dict[str, Component], warnings: list[str]
) -> None:
    """从 COMPONENT 行与挂在它上面的 ATTR 行还原器件。

    官方 example 实测：ATTR 的 `parentId` 直接写 COMPONENT 的 id；没挂上的
    ATTR（parentId 为空）是未实例化的模板位号 `U?`，不算器件。
    """
    live = doc.live()

    # 先把 ATTR 按 parentId 分组，避免对每个 COMPONENT 全表扫描。
    attrs_by_parent: dict[str, list[Record]] = {}
    for rec in live:
        if rec.elem_type != "ATTR":
            continue
        parent = str(rec.payload.get("parentId", "") or "")
        if parent:
            attrs_by_parent.setdefault(parent, []).append(rec)

    for rec in live:
        if rec.elem_type != "COMPONENT":
            continue

        designator = ""
        footprint = ""
        device_uuid = ""

        for attr in attrs_by_parent.get(rec.elem_id, []):
            key = str(attr.payload.get("key", ""))
            value = str(attr.payload.get("value", "") or "")
            if key in ("Designator", "RefDes") and not designator:
                designator = value
            elif key in ("Footprint", "FootprintName") and not footprint:
                footprint = value
            elif key == "Device" and not device_uuid:
                device_uuid = value

        # 官方 example 实测：ATTR(key=Footprint) 与 ATTR(key=Device) 的值都是 16 位
        # 十六进制 **库文档 uuid**，不是可读名。可读名在库文档的 META.title 里，
        # 而库文档不在工程目录内。所以 uuid 一律不当作名字用——把它塞进材料只会
        # 让工程师看到一串指纹，也让相似视角误以为「同 uuid = 同型号」等于可读信息。
        device = _device_name(rec) or ""
        if _is_uuid(footprint):
            footprint = ""
        if _is_uuid(device):
            device = ""

        if not designator or "?" in designator:
            # `U?` 这类未实例化位号引用不了，也不该算进物料。不编造名字，记警告跳过。
            warnings.append(f"{doc.name}: COMPONENT {rec.elem_id} 无有效位号，已跳过")
            continue

        designator = safe_item_name(designator)
        existing = into.get(designator)
        if existing is not None:
            # PCB 与原理图都有同一个位号，这是正常的：补齐缺失字段即可。
            merged = Component(
                designator=designator,
                device=existing.device or safe_item_name(device),
                footprint=existing.footprint or safe_item_name(footprint),
                source=existing.source,
            )
            into[designator] = merged
            continue

        into[designator] = Component(
            designator=designator,
            device=safe_item_name(device),
            footprint=safe_item_name(footprint),
            source=doc.name,
        )


def _device_name(rec: Record) -> str:
    """从 COMPONENT 的 attrs 里取器件可读名。

    PCB 侧 `DeviceName` 是一个 JSON 字符串，里面才有 `name`；直接取到会是一串
    转义引号，材料里没法看，所以解开一层。
    """
    attrs = rec.payload.get("attrs")
    if not isinstance(attrs, dict):
        return ""
    for key in ("DeviceName", "Device", "Name"):
        raw = attrs.get(key)
        if not isinstance(raw, str) or not raw.strip():
            continue
        text = raw.strip()
        if text.startswith("{"):
            try:
                decoded = json.loads(text)
            except json.JSONDecodeError:
                return ""
            if isinstance(decoded, dict):
                name = decoded.get("name") or decoded.get("Name") or ""
                return str(name)
            return str(decoded)
        return text
    return ""


_UUID_RE = __import__("re").compile(r"^[0-9a-f]{16}$|^[0-9a-f]{32}$")


def _is_uuid(value: str) -> bool:
    """16 或 32 位小写十六进制：库文档 uuid 的形状。"""
    return bool(_UUID_RE.match((value or "").strip()))


def _collect_pad_nets(
    doc: Document,
    components: dict[str, Component],
    into: list[NetRef],
    warnings: list[str],
) -> None:
    """从 PAD_NET 行还原「器件.焊盘 -> 网络」。

    id 是键式数组串，解析后形如 `PAD_NET:器件id:焊盘号:封装内局部id`。
    器件 id 在第 2 段，焊盘号在第 3 段。
    """
    if doc.kind != "pcb":
        return

    live = doc.live()

    # 先把 ATTR 按 parentId 分组，一次遍历建表。原来在循环里反复调 doc.live()
    # 是平方复杂度，真实工程（PCB 近 300 条有效记录）会明显卡。
    designator_by_parent: dict[str, str] = {}
    for attr in live:
        if attr.elem_type != "ATTR":
            continue
        if str(attr.payload.get("key", "")) not in ("Designator", "RefDes"):
            continue
        parent = str(attr.payload.get("parentId", "") or "")
        value = str(attr.payload.get("value", "") or "")
        if parent and value and "?" not in value:
            designator_by_parent.setdefault(parent, safe_item_name(value))

    id_to_designator: dict[str, str] = {}
    for rec in live:
        if rec.elem_type != "COMPONENT":
            continue
        designator = designator_by_parent.get(rec.elem_id, "")
        if designator:
            id_to_designator[rec.elem_id] = designator

    for rec in live:
        if rec.elem_type != "PAD_NET":
            continue
        net = safe_item_name(str(rec.payload.get("padNet", "") or ""))
        if not net:
            continue
        parts = rec.elem_id.split(":")
        if len(parts) < 3:
            warnings.append(f"{doc.name}: PAD_NET {rec.elem_id} 结构异常，已跳过")
            continue
        comp_id = parts[1]
        pad = safe_item_name(parts[2])
        designator = id_to_designator.get(comp_id, "")
        if not designator:
            # 器件可能只出现在原理图里（PCB 未布局），这不是错误，静默跳过。
            continue
        into.append(NetRef(designator=designator, pad=pad, net=net))


def _normalize_findings(raw: Iterable[object]) -> list[Finding]:
    """把引擎返回的判词折成统一结构。"""
    out: list[Finding] = []
    for item in raw:
        if isinstance(item, Finding):
            out.append(item)
            continue
        if not isinstance(item, dict):
            continue

        rule = _pick(item, _RULE_KEYS) or "UNKNOWN_RULE"
        target = _pick(item, _TARGET_KEYS)
        severity = _pick(item, _SEVERITY_KEYS) or "UNKNOWN"
        message = _pick(item, _DESC_KEYS)

        out.append(
            Finding(
                rule=safe_item_name(rule).upper(),
                target=safe_item_name(target),
                severity=str(severity).upper(),
                message=message,
            )
        )
    return out


def _pick(obj: dict, keys: tuple[str, ...]) -> str:
    for key in keys:
        value = obj.get(key)
        if value not in (None, ""):
            return str(value)
    return ""


def render(mat: Material) -> str:
    """把三层材料渲染成一段文本。格式固定，便于人读，也便于规则格子解析。"""
    lines: list[str] = []
    lines.append(f"# 板相材料 · {mat.name}")
    lines.append("")
    lines.append("## 计数")
    for key, value in mat.counts.items():
        lines.append(f"- {key}: {value}")
    lines.append("")

    lines.append("## L1 结构层 · 器件")
    if mat.components:
        for comp in mat.components:
            extra = " ".join(x for x in (comp.device, comp.footprint) if x)
            lines.append(f"- {comp.item}" + (f" [{extra}]" if extra else ""))
    else:
        lines.append("- （无）")
    lines.append("")

    lines.append("## L1 结构层 · 连接")
    if mat.nets:
        for ref in mat.nets:
            lines.append(f"- {ref.designator}.{ref.pad} -> {ref.net}")
    else:
        lines.append("- （无）")
    lines.append("")

    if mat.net_names:
        lines.append("## L1 结构层 · 网络清单")
        for net in mat.net_names:
            count = len(mat.devices_on(net))
            kind = "power" if is_power_net(net) else "signal"
            lines.append(f"- {net} [{kind}] {count}")
        lines.append("")

    lines.append("## L2 约束层 · 引擎判词")
    if mat.findings:
        for finding in mat.findings:
            tail = f" {finding.target}" if finding.target else ""
            msg = f" — {finding.message}" if finding.message else ""
            lines.append(f"- [{finding.severity}] {finding.rule}{tail}{msg}")
    else:
        lines.append("- （无判词）")
    lines.append("")

    if mat.warnings:
        lines.append("## 材料告警")
        for warning in mat.warnings:
            lines.append(f"- {warning}")
        lines.append("")

    return "\n".join(lines)
