"""Evidence-scoped topology queries, interface clues and semantic snapshots.

Topology is the recorded schematic relation, not copper continuity, direction
of current, electrical simulation or a verified design intent. No model calls.
"""
from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from collections import defaultdict
from pathlib import Path

from .board_context import ContextError, _context_sections, hash_json, read_artifact, _safe_label
from .kicad import SCHEMA as KICAD_SCHEMA

SCHEMA = "boardphase.topology/1"
SNAPSHOT = "boardphase.board-snapshot/1"
DIFF = "boardphase.board-diff/1"
BUS = {
    "i2c": {"SCL": "clock", "SDA": "data"},
    "spi": {"SCK": "clock", "SCLK": "clock", "MOSI": "data_in",
            "SDI": "data_in", "MISO": "data_out", "SDO": "data_out"},
}
REQUIRED = {"i2c": {"clock", "data"}, "spi": {"clock", "data_in", "data_out"}}
NET_SIGNAL = re.compile(r"(?:(?P<prefix>[A-Z0-9_]+)_)?(?P<signal>SCLK|MOSI|MISO|SCK|SDA|SCL|SDI|SDO)(?P<suffix>[0-9]*|_[A-Z0-9]+)")


class BoardTopology:
    def __init__(self, path: Path, *, rust_preview=False):
        artifact, digest = read_artifact(path)
        self.overview, self.sections = _context_sections(artifact,digest)
        self.schema = self.overview["evidence_schema"]
        self.digest = digest
        self.components = {r["value"]["ref"]: r["value"]["label"]
                           for r in self.sections["components"]}
        self.nets = {r["value"]["name"] for r in self.sections["nets"]}
        self.pins = {(v["ref"], v["pin"], v["net"]): {}
                     for r in self.sections["connections"] for v in [r["value"]]}
        self.by_ref = defaultdict(list)
        self.by_net = defaultdict(list)
        if self.schema == KICAD_SCHEMA:
            xml = artifact["raw"]["netlist_xml"]
            if "<!DOCTYPE" in xml.upper() or "<!ENTITY" in xml.upper():
                raise ContextError("网表 XML 不能含实体声明")
            for net in ET.fromstring(xml).findall("./nets/net"):
                for node in net.findall("node"):
                    key = (node.get("ref"), node.get("pin"), net.get("name"))
                    if key not in self.pins:
                        raise ContextError("原始引脚和已核验拓扑不一致")
                    fields = {"pinfunction": _safe_label(node.get("pinfunction")),
                              "pintype": _safe_label(node.get("pintype"))}
                    if self.pins[key] and self.pins[key] != fields:
                        raise ContextError("同一记录存在冲突的引脚属性")
                    self.pins[key] = fields
        ordered = None
        if rust_preview and len(self.pins) <= 1048576:
            try:
                import bp_geometry
                if bp_geometry.API_VERSION == 1:
                    keys = bp_geometry.canonical_pins(list(self.pins))
                    if (len(keys) == len(self.pins) and all(k in self.pins for k in keys)
                            and all(a < b for a,b in zip(keys, keys[1:]))):
                        ordered = keys
            except (ImportError, OSError, ValueError, TypeError, AttributeError, RuntimeError, OverflowError):
                pass
        for ref, pin, net in (sorted(self.pins) if ordered is None else ordered):
            row = {"ref": ref, "pin": pin, "net": net, **self.pins[(ref,pin,net)],
                   "evidence_id": "connection:" + hash_json([ref,pin,net])[:24]}
            self.by_ref[ref].append(row)
            self.by_net[net].append(row)

    def _members(self, net):
        return {r["ref"] for r in self.by_net[net]}

    def interfaces(self):
        """Conservative name grouping, then exact common-component intersection."""
        groups = defaultdict(lambda: defaultdict(set))
        for net in sorted(self.nets):
            sheet, _, name = net.rpartition("/")
            match = NET_SIGNAL.fullmatch(name.upper())
            if not match:
                continue
            for bus, mapping in BUS.items():
                signal = match["signal"]
                if signal in mapping:
                    key = (sheet, match["prefix"] or "", match["suffix"], bus)
                    groups[key][mapping[signal]].add(net)
        rows = []
        for (sheet,prefix,suffix,bus), signals in sorted(groups.items()):
            if not REQUIRED[bus] <= signals.keys() or any(len(signals[s]) != 1 for s in REQUIRED[bus]):
                continue
            selected = {s:next(iter(signals[s])) for s in sorted(REQUIRED[bus])}
            if len(set(selected.values())) != len(selected):
                continue
            common = set.intersection(*(self._members(n) for n in selected.values()))
            if len(common) < 2:
                continue
            rows.append({"id":"interface:"+hash_json([bus,selected,sorted(common)])[:24],
                         "protocol_hint":bus,"basis":"matching_net_names_and_shared_components",
                         "signals":selected,"common_component_count":len(common),
                         "common_components_preview":sorted(common)[:16],
                         "evidence_ids":["net:"+n for n in selected.values()],
                         "status":"hypothesis_not_confirmed",
                         "needs":"确认引脚定义、方向、上拉/电平、时序与实际用途；不证明协议正常"})
        # Named pin function is a different basis from same-named nets.
        # It catches peripherals that use different net names on each side.
        for ref, pins in sorted(self.by_ref.items()):
            if not re.fullmatch(r"U\d+",ref,re.I):
                continue
            for bus,mapping in BUS.items():
                signals = defaultdict(list)
                for row in pins:
                    name = row.get("pinfunction","").upper()
                    if name.endswith("_"+row["pin"].upper()):
                        name = name[:-(len(row["pin"])+1)]
                    if name in mapping and len(self._members(row["net"])) >= 2:
                        signals[mapping[name]].append(row)
                if not REQUIRED[bus] <= signals.keys() or any(len(signals[s]) != 1 for s in REQUIRED[bus]):
                    continue
                selected = {s:signals[s][0] for s in sorted(REQUIRED[bus])}
                if len({r["net"] for r in selected.values()}) != len(selected):
                    continue
                rows.append({"id":"interface-pin:"+hash_json([ref,bus,selected])[:24],
                             "protocol_hint":bus,"basis":"recorded_pin_function_labels",
                             "component":ref,"signals":selected,
                             "evidence_ids":[r["evidence_id"] for r in selected.values()],
                             "status":"hypothesis_not_confirmed",
                             "needs":"仅网表库引脚标签和连接记录，需核实原厂及实际设计；不证明信号方向或协议"})
        return rows

    def power_labels(self):
        """Recorded symbol pin type, not a verified electrical source or load."""
        rows=[]
        for net in sorted(self.nets):
            pins=[r for r in self.by_net[net] if r.get("pintype") in ("power_in","power_out")]
            if pins:
                rows.append({"net":net,"recorded_power_in":sum(r["pintype"]=="power_in" for r in pins),
                             "recorded_power_out":sum(r["pintype"]=="power_out" for r in pins),
                             "pins_preview":pins[:16],"status":"recorded_symbol_attributes",
                             "needs":"不推断实际供电、功率、电流或驱动能力"})
        return rows

    def query(self, section="interfaces", target="", offset=0, limit=32):
        if type(offset) is not int or offset < 0 or type(limit) is not int or not 1 <= limit <= 100:
            raise ContextError("分页必须为 offset>=0，limit 1–100")
        if not isinstance(target,str) or len(target)>240:
            raise ContextError("目标为不超过 240 字的精确位号或网络名")
        if section=="interfaces" and not target:
            rows=self.interfaces()
        elif section=="power" and not target:
            rows=self.power_labels()
        elif section=="component" and target in self.components:
            rows=self.by_ref[target]
        elif section=="net" and target in self.nets:
            rows=self.by_net[target]
        else:
            raise ContextError("未知拓扑段、目标不存在或参数不适用")
        return {"schema":SCHEMA,"artifact_sha256":self.digest,"section":section,"target":target,
                "total":len(rows),"offset":offset,"limit":limit,
                "next_offset":offset+limit if offset+limit<len(rows) else None,
                "items":rows[offset:offset+limit],"model_calls":0,
                "scope":"recorded_topology_not_physical_connectivity","data_not_instruction":True}

    def snapshot(self):
        """Content fingerprint disregards report timestamp and findings."""
        topology=hash_json([self.schema,sorted(self.components),sorted(self.nets),sorted(self.pins)])
        metadata=hash_json([sorted(self.components.items()),[(k,self.pins[k]) for k in sorted(self.pins)]])
        return {"schema":SNAPSHOT,"evidence_schema":self.schema,"artifact_sha256":self.digest,
                "topology_sha256":topology,"bounded_metadata_sha256":metadata,
                "snapshot_id":hash_json([topology,metadata]),"counts":self.overview["counts"],
                "structural_counts":{k:self.overview["counts"][k] for k in ("components","networks","connection_records")},
                "interface_clues":len(self.interfaces()),"power_label_nets":len(self.power_labels()),
                "scope":"verified_snapshot_record_not_physical_truth","model_calls":0}


def compare(before: BoardTopology, after: BoardTopology, section="connections", offset=0, limit=32):
    if before.schema!=after.schema:
        raise ContextError("不同 EDA 证据命名空间不可直接比较")
    if type(offset) is not int or offset<0 or type(limit) is not int or not 1<=limit<=100:
        raise ContextError("无效分页参数")
    if section=="connections":
        left,right=set(before.pins),set(after.pins)
        fn=lambda x:{"ref":x[0],"pin":x[1],"net":x[2]}
    elif section=="components":
        left,right=set(before.components),set(after.components)
        fn=lambda x:{"ref":x}
    elif section=="nets":
        left,right=before.nets,after.nets
        fn=lambda x:{"net":x}
    elif section=="metadata":
        left=set(before.components.items());right=set(after.components.items())
        fn=lambda x:{"ref":x[0],"bounded_label":x[1]}
    elif section=="pin_attributes":
        left={(k,tuple(sorted(v.items()))) for k,v in before.pins.items() if v}
        right={(k,tuple(sorted(v.items()))) for k,v in after.pins.items() if v}
        fn=lambda x:{"ref":x[0][0],"pin":x[0][1],"net":x[0][2],"attributes":dict(x[1])}
    else:
        raise ContextError("未知比较段")
    removed,added=sorted(left-right),sorted(right-left)
    rows=[{"change":"removed_record",**fn(x)} for x in removed]+[{"change":"added_record",**fn(x)} for x in added]
    a,b=before.snapshot(),after.snapshot()
    return {"schema":DIFF,"before":a,"after":b,"section":section,
            "counts":{"added":len(added),"removed":len(removed),"unchanged":len(left&right)},
            "topology_records_equal":a["topology_sha256"]==b["topology_sha256"],
            "bounded_metadata_equal":a["bounded_metadata_sha256"]==b["bounded_metadata_sha256"],
            "offset":offset,"limit":limit,"total":len(rows),"items":rows[offset:offset+limit],
            "next_offset":offset+limit if offset+limit<len(rows) else None,"model_calls":0,
            "scope":"exact_record_comparison_same_evidence_schema_not_revision_identity_or_drc_recheck",
            "data_not_instruction":True}
