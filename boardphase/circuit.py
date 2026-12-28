"""Conservative hypotheses from physical pad assignments, independent of PDFs."""
import re
from collections import defaultdict

ROLES = (
    ("主控", r"STM32|ESP32|RP2040|ATMEGA|CH32[VPX]"),
    ("环境传感器", r"BME(?:280|680|688)|BMP(?:280|388|390)|SHT[34]|AHT20"),
    ("稳压", r"ME6211|AMS1117|AP2112|LM1117|TPS7A"),
    ("显示驱动", r"HT16K33|SSD1306|SH1106"),
    ("运动传感器", r"LSM6|MPU6050|BMI270"),
    ("静电保护", r"USBLC6|ESD9|TPD[124]E"),
    ("模数转换", r"ADS1[01]15|MCP3008"),
)
RAIL = re.compile(r"(?:VCC|VDD|VBUS|VIN|VOUT|VDDA|VDDIO|\+?\d+(?:\.\d+V|V\d*))", re.I)
BUS = re.compile(r"(?P<prefix>.*?)(?P<line>SCL|SDA)(?P<suffix>\d*)", re.I)


def circuit(parts, pins, intent):
    """Keep raw net identities, including hierarchical paths and bus numbers."""
    nodes = defaultdict(list)
    refs = defaultdict(set)
    nets = defaultdict(set)
    for ref, pads in pins.items():
        if not ref:
            continue
        for pin, names in pads.items():
            if len(names) == 1:
                net = next(iter(names))
                refs[net].add(ref)
                nodes[net].append(f"{ref}.{pin}")
                nets[ref].add(net)

    modules = {}
    for ref, value in sorted(parts.items()):
        role = next((name for name, pattern in ROLES if re.match(pattern, value)), None)
        if role:
            modules[ref] = dict(role=role, value=value, nets=sorted(nets[ref]))

    power = {}
    pairs = defaultdict(lambda: defaultdict(list))
    for net in sorted(nodes):
        if RAIL.fullmatch(net.rsplit("/", 1)[-1]):
            power[net] = sorted(nodes[net])
        match = BUS.fullmatch(net)
        if match:
            prefix = match["prefix"]
            if not prefix or prefix[-1] in "/_-" or re.search(r"I2C\d*$", prefix, re.I):
                pairs[prefix, match["suffix"]][match["line"].upper()].append(net)

    questions, buses = [], []
    summary = "用途待确认"
    for pair in pairs.values():
        if len(pair) != 2 or any(len(v) != 1 for v in pair.values()):
            continue
        scl, sda = pair["SCL"][0], pair["SDA"][0]
        shared = sorted(ref for ref in refs[scl] & refs[sda]
                        if not re.fullmatch(r"[RCLD]\d+", ref, re.I))
        if not shared:
            continue
        roles = {modules[r]["role"] for r in shared if r in modules}
        if {"主控", "环境传感器"} <= roles:
            summary = "可能用于环境数据采集，主控和传感器共用疑似 I²C 总线"
        if {"主控", "显示驱动"} <= roles and summary == "用途待确认":
            summary = "可能用于显示控制，主控和显示驱动共用疑似 I²C 总线"
        pulls = {}
        for line in (scl, sda):
            pulls[line] = sorted(
                f"{ref} → {rail}" for ref in refs[line]
                if re.fullmatch(r"R\d+", ref, re.I) and len(pins[ref]) == 2
                and len(nets[ref]) == 2
                for rail in nets[ref] if rail in power
            )
            if not pulls[line]:
                questions.append(f"{line} 未识别到外部上拉电阻，是否由模块或板外电路提供？")
        buses.append(dict(scl=scl, sda=sda, shared=shared, pulls=pulls))
    if not buses and re.search(r"I[2²]C|双线", intent, re.I):
        questions.append("未识别到同一器件共用的 SCL 和 SDA，实际总线网络名是什么？")
    links = []
    for ref, module in modules.items():
        if module["role"] == "稳压":
            for rail in sorted(nets[ref] & power.keys()):
                peers = sorted((refs[rail] & modules.keys()) - {ref})
                if peers:
                    links.append(f"{ref} ↔ {rail} ↔ {', '.join(peers)}")
        if module["role"] == "主控":
            for net in module["nets"]:
                name = net.rsplit("/", 1)[-1].upper()
                for role, pattern in (("复位", r"N?RST|RESET_?N?"), ("启动", r"BOOT[01]?"),
                                      ("时钟", r"(?:OSC|XTAL|HSE|LSE)[_-]?(?:IN|OUT|[12])")):
                    if re.fullmatch(pattern, name):
                        links.append(f"{role}候选 · {net} · {', '.join(sorted(nodes[net]))}")
    return dict(links=links, summary=summary, modules=modules, power=power, buses=buses,
                questions=questions)
