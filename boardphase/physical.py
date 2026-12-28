"""Read-only layer-specific source record inventory and native finding joins.

Coordinates and sizes are recorded design values, not manufactured dimensions.
A via span is a declared span, not proof of electrically connected copper.
"""
from __future__ import annotations

from collections import Counter, defaultdict
from decimal import Decimal, InvalidOperation, localcontext
from pathlib import Path
import hashlib
import json
import re

from .board_context import ContextError, hash_json, read_artifact
from .repair import _atoms, _kind, Atom
from . import kicad

SCHEMA="boardphase.physical/1"
DIFF="boardphase.physical-diff/1"
MIL=Decimal("0.0254")
MAX_SOURCE=64*1024*1024
MAX_PCB=96*1024*1024
SECTIONS=("overview","layers","traces","vias","pads","zones","components","graphics","nets","findings","anomalies")

class PhysicalError(ValueError):
    pass

def _sha(path, limit=MAX_SOURCE):
    if path.is_symlink() or not path.is_file() or path.stat().st_size>limit:
        raise PhysicalError("源/证据文件不存在、过大或为符号链接")
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()

def _number(value,unit="mm"):
    if type(value) not in (int,float,str,Decimal) or len(str(value))>80:
        raise PhysicalError("非数值物理记录")
    try:
        d=Decimal(str(value))
        if not d.is_finite() or abs(d)>Decimal("1000000000") or d.as_tuple().exponent < -30:
            raise PhysicalError("无效或超界的物理数值")
        with localcontext() as ctx:
            ctx.prec=80
            if unit=="mil":d*=MIL
            elif unit!="mm":raise PhysicalError("未知单位")
            return format(d.normalize(),"f") if d else "0"
    except (InvalidOperation,ValueError,TypeError) as exc:
        raise PhysicalError("无效物理数值") from exc

def _optional(value,unit="mm"):
    return None if value is None else _number(value,unit)

def _point(values,unit="mm"):
    if len(values)!=2:return None
    return [_number(v,unit) for v in values]

def _children(row,key):
    return [x for x in row[1:] if isinstance(x,list) and _kind(x)==key]

def _fields(row,key):
    children=_children(row,key)
    if len(children)>1:raise PhysicalError(f"重复源字段：{key}")
    return [x.value for x in children[0][1:] if isinstance(x,Atom)] if children else []

def _one(row,key,default=None):
    values=_fields(row,key)
    return values[0] if len(values)==1 else default

def _identifier(row):
    return _one(row,"uuid") or _one(row,"tstamp")

def _copper(name):
    return name in ("F.Cu","B.Cu") or bool(re.fullmatch(r"In[1-9][0-9]*\.Cu",name))

def _kc_order(names):
    if len(set(names))!=len(names) or not {"F.Cu","B.Cu"}<=set(names):
        raise PhysicalError("无法核实铜层列表")
    inner=sorted([name for name in names if name not in ("F.Cu","B.Cu")],
                 key=lambda name:int(name[2:-3]))
    if inner!=[f"In{i}.Cu" for i in range(1,len(inner)+1)]:
        raise PhysicalError("内部铜层序号不连续")
    return ["F.Cu",*inner,"B.Cu"]

def _via_span(ends,order):
    if len(ends)!=2 or any(e not in order for e in ends) or ends[0]==ends[1]:
        return None
    x,y=sorted(order.index(e) for e in ends)
    return order[x:y+1]

def _kc_net(row,table):
    net=_fields(row,"net")
    if not net:return ""
    if len(net)==2:
        if net[0] in table and table[net[0]]!=net[1]:
            raise PhysicalError("网络编号与名称不一致")
        return net[1]
    if len(net)!=1:raise PhysicalError("网络字段无法识别")
    return table.get(net[0],net[0]) if table else net[0]

def _tree_value(row):
    return [_tree_value(x) if isinstance(x,list) else x.value for x in row]


def _missing_ring(diameter,hole):
    if diameter is None or hole is None:return None
    with localcontext() as ctx:
        ctx.prec=80
        return _number((Decimal(diameter)-Decimal(hole))/2)

def _kc_stack(root,order):
    setups=_children(root,"setup")
    stacks=_children(setups[0],"stackup") if len(setups)==1 else []
    if not stacks:return [],"not_recorded"
    if len(stacks)!=1:raise PhysicalError("多个叠层记录")
    rows=[]
    for layer in _children(stacks[0],"layer"):
        if len(layer)<2 or not isinstance(layer[1],Atom):raise PhysicalError("无效叠层项")
        names=[a.value for a in layer[1:] if isinstance(a,Atom)]
        name=" ".join(names)
        typ=_one(layer,"type","")
        # KiCad supports multiple sublayers within one dielectric.
        thicknesses=[x[1].value for x in _children(layer,"thickness") if len(x)==2 and isinstance(x[1],Atom)]
        sublayers=[_number(x) for x in thicknesses]
        rows.append({"name":name,"kind":"copper" if name in order else "dielectric" if name.startswith("dielectric") else "other",
                     "type":typ,"thickness_mm":_number(sum(map(Decimal,sublayers),Decimal(0))) if sublayers else None,
                     "sublayer_thickness_mm":sublayers,
                     "material_values":[x[1].value for x in _children(layer,"material") if len(x)==2 and isinstance(x[1],Atom)],
                     "epsilon_r_values":[_number(x[1].value) for x in _children(layer,"epsilon_r") if len(x)==2 and isinstance(x[1],Atom)]})
    actual=[r["name"] for r in rows if r["kind"]=="copper"]
    return rows,"declared_order_matches" if actual==order else "declared_order_mismatch"

class Physical:
    def __init__(self,engine,project:Path,*,evidence:Path|None=None,native:Path|None=None,receipt:Path|None=None):
        self.engine=engine
        self.records=[]
        self.anomalies=[]
        self.findings=[]
        self.filled=[]
        self.stack=[]
        self.stack_status="not_recorded"
        self.persisted_stack_status=None
        self.persisted_copper_stack_records=None
        self.board_thickness=None
        self.finding_scope="not_supplied"
        self.project=Path(project)
        self.source_hash=None
        if engine=="kicad":
            if native or receipt:raise PhysicalError("KiCad 不接受 EasyEDA 采集回执")
            self._kicad(evidence)
        elif engine=="easyeda":
            if evidence:raise PhysicalError("EasyEDA 使用原生报告目录与采集回执，不使用脱离源工程的诊断包")
            self._easyeda(native,receipt)
        else:raise PhysicalError("未知 PCB 引擎")
        self.by_id=defaultdict(list)
        for r in self.records:
            if r["id"]:self.by_id[r["id"]].append(r)
            if r["kind"]=="trace" and (r["width_mm"] is None or Decimal(r["width_mm"])<=0):
                self.anomalies.append({"kind":"invalid_or_missing_width_record","id":r["id"],"status":"record_review_not_engine_verdict"})
            if r["kind"]=="via":
                if r["span_layers"] is None:
                    self.anomalies.append({"kind":"unresolved_via_span","id":r["id"],"status":"missing_span_evidence"})
                if r["declared_ring_mm"] is not None and Decimal(r["declared_ring_mm"])<=0:
                    self.anomalies.append({"kind":"nonpositive_declared_ring","id":r["id"],"status":"record_review_not_engine_verdict"})
        for r in self.records:
            if any(n not in self.order for n in r.get("copper_layers",[])):
                self.anomalies.append({"kind":"undeclared_copper_layer_record","id":r["id"],"status":"record_review_not_engine_verdict"})
        for id,rows in self.by_id.items():
            if len(rows)>1:self.anomalies.append({"kind":"ambiguous_object_id","id":id,"status":"cannot_join_uniquely"})
        if self.persisted_stack_status=="persisted_copper_records_incomplete":
            self.anomalies.append({"kind":"incomplete_persisted_copper_stack","status":"native_stackup_required_for_thickness_details"})
        if "mismatch" in self.stack_status:
            self.anomalies.append({"kind":"layer_stack_record_mismatch","status":"record_review_not_engine_verdict"})
        self._attach_findings()
        self.records.sort(key=lambda r:(r["kind"],r["id"] or "",r.get("record_key","")))

    def _kicad(self,evidence):
        if self.project.suffix!=".kicad_pcb":raise PhysicalError("需要明确 KiCad PCB 文件")
        source_sha=_sha(self.project, MAX_PCB)
        manifest=kicad._manifest(self.project) if evidence else None
        raw=self.project.read_text(encoding="utf-8-sig")
        root=_atoms(raw)
        del raw
        layer_rows=_children(root,"layers")
        if len(layer_rows)!=1:raise PhysicalError("缺少唯一铜层声明")
        self.layers={}
        all_declared=set()
        for item in layer_rows[0][1:]:
            if not isinstance(item,list) or len(item)<3:continue
            atoms=[x.value for x in item if isinstance(x,Atom)]
            if len(atoms)<3:continue
            name=atoms[1]
            if name in all_declared:raise PhysicalError("重复图层名称")
            all_declared.add(name)
            if _copper(name):
                self.layers[name]={"name":name,"source_layer_id":atoms[0],"declared_type":atoms[2],
                                   "alias":atoms[3] if len(atoms)>3 else None}
        self.order=_kc_order(list(self.layers))
        self.stack,self.stack_status=_kc_stack(root,self.order)
        general=_children(root,"general")
        if len(general)==1:self.board_thickness=_optional(_one(general[0],"thickness"))
        table={}
        for row in _children(root,"net"):
            vals=[x.value for x in row[1:] if isinstance(x,Atom)]
            if len(vals)==2:
                if vals[0] in table and table[vals[0]]!=vals[1]:raise PhysicalError("重复网络编号")
                table[vals[0]]=vals[1]
        for index,row in enumerate(root[1:],1):
            if not isinstance(row,list):continue
            kind=_kind(row)
            id=_identifier(row)
            if kind in ("segment","arc"):
                layer=_one(row,"layer")
                self.records.append({"kind":"trace","subtype":kind,"id":id,"record_key":str(index),
                    "net":_kc_net(row,table),"copper_layers":[layer] if layer else [],
                    "start_mm":_point(_fields(row,"start")),"end_mm":_point(_fields(row,"end")),
                    "mid_mm":_point(_fields(row,"mid")) if kind=="arc" else None,
                    "width_mm":_optional(_one(row,"width"))})
            elif kind=="via":
                ends=_fields(row,"layers")
                typ=next((x.value for x in row[1:] if isinstance(x,Atom) and x.value in ("blind","micro")),"through")
                d,h=_optional(_one(row,"size")),_optional(_one(row,"drill"))
                self.records.append({"kind":"via","subtype":typ,"id":id,"record_key":str(index),"net":_kc_net(row,table),
                    "copper_layers":[],"declared_end_layers":ends,"span_layers":_via_span(ends,self.order),
                    "center_mm":_point(_fields(row,"at")),"diameter_mm":d,"drill_mm":h,
                    "declared_ring_mm":_missing_ring(d,h),"copper_span_scope":"declared_span_not_pad_presence"})
            elif kind=="zone":
                layers=_fields(row,"layers") or _fields(row,"layer")
                def expand(names):
                    return self.order if "*.Cu" in names else [n for n in names if _copper(n)]
                for region in _children(row,"filled_polygon"):
                    for pts in _children(region,"pts"):
                        self.filled.append((_one(region,"layer") or _one(row,"layer"),_kc_net(row,table),
                            [(float(_number(pt[1].value)),float(_number(pt[2].value))) for pt in _children(pts,"xy")
                             if len(pt)==3 and isinstance(pt[1],Atom) and isinstance(pt[2],Atom)]))
                # Zone declaration only, not filled geometry or plane continuity.
                self.records.append({"kind":"zone","id":id,"record_key":str(index),"net":_kc_net(row,table),
                    "declared_layers":layers,"copper_layers":expand(layers),
                    "outline_record_sha256":hash_json([_tree_value(x) for x in _children(row,"polygon")]),
                    "scope":"zone_declaration_not_filled_copper"})
            elif kind in ("gr_text","gr_line","gr_arc","gr_rect","gr_poly","gr_circle","gr_curve","gr_text_box"):
                layer=_one(row,"layer")
                self.records.append({"kind":"graphic","subtype":kind,"id":id,"record_key":str(index),
                    "net":"","copper_layers":[layer] if layer and _copper(layer) else [],
                    "declared_layer":layer,"at_mm":_point(_fields(row,"at")[:2]),
                    "start_mm":_point(_fields(row,"start")),"end_mm":_point(_fields(row,"end")),
                    "selected_geometry_sha256":hash_json([_tree_value(x) for x in row[1:] if isinstance(x,list) and _kind(x) in ("start","end","mid","center","at","pts","stroke","width")]),
                    "scope":"board_graphic_record_not_electrical_feature"})
            elif kind=="footprint":
                props=[x for x in _children(row,"property") if len(x)>=3 and isinstance(x[1],Atom) and x[1].value=="Reference"]
                ref=props[0][2].value if len(props)==1 and isinstance(props[0][2],Atom) else None
                if ref is None:
                    labels=[x for x in _children(row,"fp_text") if len(x)>=3 and isinstance(x[1],Atom) and x[1].value=="reference"]
                    ref=labels[0][2].value if len(labels)==1 and isinstance(labels[0][2],Atom) else None
                values=[x[2].value for x in _children(row,"property") if len(x)>=3 and isinstance(x[1],Atom) and x[1].value=="Value" and isinstance(x[2],Atom)]
                anchor=_fields(row,"at")
                self.records.append({"kind":"component","id":id,"record_key":str(index),"net":"","copper_layers":[],
                                     "value":values[0] if len(values)==1 else None,"component_ref":ref,"placement_layer":_one(row,"layer"),
                                     "anchor_mm":_point(anchor[:2]),"angle_deg":_optional(anchor[2]) if len(anchor)>2 else None,
                                     "scope":"footprint_anchor_not_pad_center"})
                for j,graphic in enumerate(row[1:]):
                    if not isinstance(graphic,list) or _kind(graphic) not in ("fp_line","fp_arc","fp_rect","fp_circle","fp_poly","fp_text","fp_text_box","property"):
                        continue
                    if not _identifier(graphic):continue
                    layer=_one(graphic,"layer")
                    self.records.append({"kind":"graphic","subtype":_kind(graphic),"id":_identifier(graphic),
                        "record_key":f"{index}:g{j}","net":"","component_ref":ref,"footprint_id":id,
                        "copper_layers":[layer] if layer and _copper(layer) else [],"declared_layer":layer,
                        "relative_at_mm":_point(_fields(graphic,"at")[:2]),"relative_start_mm":_point(_fields(graphic,"start")),
                        "relative_end_mm":_point(_fields(graphic,"end")),
                        "footprint_anchor_mm":_point(anchor[:2]),
                        "scope":"footprint_relative_graphic_coordinates_not_absolute"})
                for j,pad in enumerate(_children(row,"pad")):
                    vals=[x.value for x in pad[1:] if isinstance(x,Atom)]
                    raw_layers=_fields(pad,"layers")
                    if "*.Cu" in raw_layers:layers=list(self.order)
                    elif "F&B.Cu" in raw_layers:layers=["F.Cu","B.Cu"]
                    else:layers=[n for n in raw_layers if _copper(n)]
                    self.records.append({"kind":"pad","id":_identifier(pad),"record_key":f"{index}:{j}",
                        "component_ref":ref,"footprint_id":id,"pin":vals[0] if vals else None,
                        "pad_type":vals[1] if len(vals)>1 else None,"net":_kc_net(pad,table),
                        "declared_layers":raw_layers,"copper_layers":layers,
                        "footprint_anchor_mm":_point(anchor[:2]),"footprint_layer":_one(row,"layer"),
                        "footprint_angle_deg":_optional(anchor[2]) if len(anchor)>2 else None,
                        "relative_center_mm":_point(_fields(pad,"at")[:2]),
                        "relative_angle_deg":_optional(_fields(pad,"at")[2]) if len(_fields(pad,"at"))>2 else None,
                        "pad_shape":vals[2] if len(vals)>2 else None,
                        "pad_size_mm":_point(_fields(pad,"size")),
                        "drill_declaration":_fields(pad,"drill"),
                        "scope":"declared_pad_layers_and_relative_coordinates_not_actual_absolute_pad_center"})
        self.source_hash=source_sha
        self.raw_issues=[]
        if evidence:
            ev,_=read_artifact(evidence)
            kicad.verify(ev)
            if ev["board"]!=self.project.name or ev["project_files"]!=manifest or ev["project_files"].get(self.project.name)!=source_sha:
                raise PhysicalError("KiCad 检查证据与当前工程文件不匹配")
            self.raw_issues=[x for x in ev["result"]["issues"] if x["side"]=="drc"]
            self.finding_scope="native_evidence_matches_current_project_files"
            if kicad._manifest(self.project)!=manifest:raise PhysicalError("工程在查询期间变化")
        if _sha(self.project, MAX_PCB)!=source_sha:raise PhysicalError("PCB 文件在查询期间变化")

    def _easyeda(self,native,receipt):
        from .eda_repair import _snapshot,_files
        from .engine import _manifest_of
        from .drc import load_any_result
        manifest=_manifest_of(self.project)
        files=_files(manifest.parent)
        self.source_hash=hash_json(files)
        snapshot=_snapshot(manifest)
        heads={k[:3] for k in snapshot if k[2]=="PCB"}
        if len(heads)!=1:raise PhysicalError("需要唯一 PCB 文档")
        head=next(iter(heads))
        rows=[(k[3],k[4],v) for k,v in snapshot.items() if k[:3]==head]
        self.layers={}
        by_layer={}
        for typ,id,v in rows:
            if typ!="LAYER":continue
            lid,name=v.get("layerId"),v.get("layerName")
            if type(lid) is not int or not isinstance(name,str):continue
            if lid in by_layer:raise PhysicalError("重复源图层 ID")
            by_layer[lid]=name
            if v.get("use") is True and v.get("layerType") in ("TOP","SIGNAL","BOTTOM"):
                self.layers[name]={"name":name,"source_layer_id":lid,"declared_type":v["layerType"],"alias":None}
        top=[n for n,l in self.layers.items() if l["declared_type"]=="TOP"]
        bottom=[n for n,l in self.layers.items() if l["declared_type"]=="BOTTOM"]
        inner=sorted([n for n,l in self.layers.items() if l["declared_type"]=="SIGNAL"],key=lambda n:self.layers[n]["source_layer_id"])
        if len(top)!=1 or len(bottom)!=1:raise PhysicalError("无法核实源铜层")
        self.order=top+inner+bottom
        if len(set(self.order))!=len(self.order):raise PhysicalError("重复铜层")
        raw_phys=[]
        for typ,id,v in rows:
            if typ=="LAYER_PHYS":
                part=id.rpartition(":")[2]
                if not part.isdigit():continue
                lid=int(part);name=by_layer.get(lid)
                raw_phys.append({"name":name or f"layerId:{lid}","source_layer_id":lid,
                                 "kind":"copper" if name in self.order else "other_or_dielectric",
                                 "thickness_mm":_optional(v.get("thickness"),"mil"),"source":"persisted_layer_phys",
                                 "z_index":v.get("zIndex")})
        self.stack=sorted(raw_phys,key=lambda r:(r["z_index"] if type(r["z_index"]) is int else 0,r["source_layer_id"]))
        self.stack_status=("persisted_copper_records_match" if [r["name"] for r in self.stack if r["kind"]=="copper"]==self.order
                           else "persisted_copper_records_incomplete")
        self.persisted_stack=self.stack
        self.persisted_stack_status=self.stack_status
        self.persisted_copper_stack_records=sum(r["kind"]=="copper" for r in self.stack)
        self.eda_geometry = (snapshot, rows, by_layer)
        components={id:v for typ,id,v in rows if typ=="COMPONENT"}
        compids=set(components)
        refs={}
        for typ,id,v in rows:
            if typ=="ATTR" and v.get("key") in ("Designator","RefDes") and v.get("parentId") in compids:
                val=v.get("value")
                if isinstance(val,str) and val:refs.setdefault(v["parentId"],set()).add(val)
        def lname(lid):
            return by_layer.get(lid,f"layerId:{lid}")
        def field(v,key):
            x=v.get(key);return _optional(x,"mil")
        def xy(v,x,y):
            return _point([v[x],v[y]],"mil") if x in v and y in v else None
        for typ,id,v in rows:
            net=v.get("netName") or ""
            layer=lname(v.get("layerId"))
            if typ in ("LINE","ARC") and (layer in self.order or (net and type(v.get("layerId")) is int)):
                # Native PCB ARC payload has an angle rather than a KiCad mid point.
                self.records.append({"kind":"trace","subtype":typ.lower(),"id":id,"record_key":id,
                    "net":net,"copper_layers":[layer],"start_mm":xy(v,"startX","startY"),
                    "end_mm":xy(v,"endX","endY"),"mid_mm":None,"width_mm":field(v,"width"),
                    "arc_angle_deg":_optional(v.get("angle")) if typ=="ARC" else None,
                    "source_coordinate_unit":"mil"})
            elif typ=="VIA":
                d,h=field(v,"viaDiameter"),field(v,"holeDiameter")
                subtype=v.get("viaType")
                # Official NORMAL without a named span rule is through-hole.
                # BLIND/SUTURE or a named rule requires additional span data.
                ends=[self.order[0],self.order[-1]] if subtype=="NORMAL" and not v.get("ruleName") else []
                self.records.append({"kind":"via","subtype":subtype,"id":id,"record_key":id,"net":net,
                    "copper_layers":[],"declared_end_layers":ends,"span_layers":_via_span(ends,self.order),
                    "center_mm":xy(v,"centerX","centerY"),"diameter_mm":d,"drill_mm":h,
                    "declared_ring_mm":_missing_ring(d,h),"rule_name":v.get("ruleName"),
                    "unused_inner_layer_ids":v.get("unusedInnerLayers",[]),
                    "copper_span_scope":"declared_span_not_pad_presence","source_coordinate_unit":"mil"})
            elif typ=="POUR":
                self.records.append({"kind":"zone","id":id,"record_key":id,"net":net,
                    "declared_layers":[layer],"copper_layers":[layer],
                    "outline_record_sha256":hash_json(v.get("path")),
                    "scope":"pour_declaration_not_filled_copper"})
            elif typ=="COMPONENT":
                candidates=refs.get(id,set())
                attrs = v.get("attrs") or {}
                label = attrs.get("DeviceName") if isinstance(attrs,dict) else None
                if isinstance(label,str) and label.startswith("{"):
                    try:
                        label = json.loads(label).get("name")
                    except (ValueError, AttributeError):
                        label = None
                self.records.append({"kind":"component","id":id,"record_key":id,"net":"","copper_layers":[],
                    "component_ref":next(iter(candidates)) if len(candidates)==1 else None,
                    "value":label if isinstance(label,str) else None,
                    "placement_layer":layer,"anchor_mm":xy(v,"x","y"),"angle_deg":_optional(v.get("angle")),
                    "scope":"component_anchor_not_pad_center"})
            elif typ in ("FILL","REGION","POLY","RECT","ELLIPSE","CIRCLE","TEXT","ATTR"):
                self.records.append({"kind":"graphic","subtype":typ,"id":id,"record_key":id,
                    "net":net,"copper_layers":[layer] if layer in self.order else [],
                    "declared_layer":layer,"at_mm":xy(v,"x","y") if v.get("x") is not None and v.get("y") is not None else None,
                    "selected_geometry_sha256":hash_json([v.get(k) for k in ("path","x","y","width","height","angle","value")]),
                    "scope":"PCB_graphic_record_not_filled_copper_or_connectivity"})
            elif typ=="PAD_NET":
                parts=id.split(":")
                if len(parts)<3:continue
                cid,pin=parts[1:3]; candidates=refs.get(cid,set())
                component=components.get(cid,{})
                self.records.append({"kind":"pad","id":id,"record_key":id,"net":v.get("padNet") or "",
                    "component_ref":next(iter(candidates)) if len(candidates)==1 else None,
                    "footprint_id":cid,"pin":pin,"copper_layers":[],
                    "component_anchor_mm":xy(component,"x","y"),"component_layer":lname(component["layerId"]) if "layerId" in component else None,
                    "scope":"pad_net_assignment_only_no_pad_layer_or_absolute_pad_geometry"})
        self.raw_issues=[]
        if bool(native)!=bool(receipt):raise PhysicalError("原生报告和采集回执必须同时提供")
        if native and receipt:
            r,_=read_artifact(receipt)
            required={"pcb-drc.json","sch-drc.json","netlist.json","stackup.json"}
            hashes=r.get("engine_report_sha256")
            if (r.get("schema")!="boardphase.native-capture/1" or r.get("source_files_digest")!=self.source_hash
                or r.get("offline") is not True or r.get("source_unchanged") is not True
                or not isinstance(hashes,dict) or set(hashes)!=required
                or any(_sha(native/name)!=hashes[name] for name in required)):
                raise PhysicalError("原生报告、源文件或采集回执不一致")
            raw,_=read_artifact(native/"pcb-drc.json")
            stack,_=read_artifact(native/"stackup.json")
            value=raw.get("value",{})
            stack_value=stack.get("value",{}).get("value",{})
            if value.get("pcb",{}).get("uuid")!=head[1] or stack_value.get("pcbUuid")!=head[1]:
                raise PhysicalError("原生报告 PCB 文档标识不一致")
            if value.get("source")!="checkDetailed" or not load_any_result(native/"pcb-drc.json").complete:
                raise PhysicalError("需要完整原生 DRC 重检")
            self.raw_issues=value["value"]["violations"]
            self.finding_scope="local_capture_hashes_match_current_source_not_signature"
            s=stack_value.get("stackup",{})
            if not s.get("unitKnown") or not isinstance(s.get("layers"),list):
                raise PhysicalError("官方叠层单位或数据不完整")
            unit=str(s.get("unit","")).lower()
            scale={"mil":"mil","mm":"mm"}.get(unit)
            engine_rows=[]
            for item in s["layers"]:
                # Current collector stores raw source units under legacy
                # thicknessUm. Never interpret that field as micrometers.
                raw_thickness=item.get("rawThickness",item.get("thicknessUm"))
                mm=_optional(raw_thickness,scale) if scale and raw_thickness is not None else _optional(item.get("thickness"))
                engine_rows.append({"name":item["name"],"kind":item["kind"],"thickness_mm":mm,
                    "source":"native_stackup_raw_unit" if scale and raw_thickness is not None else "native_report_normalized_mm",
                    "raw_thickness":raw_thickness,"raw_unit":unit,"material":item.get("material"),
                    "epsilon_r":item.get("permittivity"),"loss_tangent":item.get("lossTangent")})
            self.stack=engine_rows
            self.board_thickness=_optional(s.get("rawTotalThickness"),scale) if scale and s.get("rawTotalThickness") is not None else _optional(s.get("totalThickness"))
            actual=[r["name"] for r in engine_rows if r["kind"]=="copper"]
            self.stack_status="native_and_source_copper_order_match" if actual==self.order else "native_source_copper_order_mismatch"
            if any(_sha(native/name)!=hashes[name] for name in required):
                raise PhysicalError("原生报告在查询期间发生变化")
        if _files(manifest.parent)!=files:raise PhysicalError("源工程在查询期间变化")
        self.eda_layer_names=by_layer

    def _attach_findings(self):
        for i,r in enumerate(self.raw_issues,1):
            if self.engine=="kicad":
                ids=[o.get("uuid") for o in r["objects"] if o.get("uuid")]
                detail=r["message"];rule=r["rule"]
                native_layers=[]
                location=[o.get("position") for o in r["objects"] if o.get("position")]
            else:
                ids=[r[k] for k in ("obj1","obj2") if r.get(k)]
                detail=r.get("explanation");rule=r.get("ruleName")
                native_layers=[self.eda_layer_names.get(n,f"layerId:{n}") for n in r.get("layerIds",[])]
                location=[r.get("position")] if ids and r.get("position") else []
            matched=[];unresolved=[]
            for id in ids:
                hits=self.by_id.get(id,[])
                if len(hits)==1:
                    matched.append(hits[0])
                else:unresolved.append(id)
            layers=sorted({n for o in matched for n in o.get("copper_layers",[])})
            row={"id":f"finding:{i}","rule":rule,"message":detail,"severity":r.get("severity"),
                 "excluded":r.get("excluded"),"reported_layers":native_layers,
                 "source_declared_via_spans":[{"id":o["id"],"span_layers":o["span_layers"]} for o in matched if o["kind"]=="via"],
                 "source_object_layers":layers,"reported_positions":location,
                 "reported_position_unit":"mm" if self.engine=="kicad" else "mil",
                 "object_ids":ids,"resolved_objects":matched,"unresolved_ids":unresolved,
                 "localization":"exact_object_id" if ids and not unresolved else "partial_or_unresolved",
                 "status":"engine_observation_not_electrical_verdict"}
            if self.engine=="kicad" and rule=="track_width" and len(matched)==1:
                from .repair import _WIDTH
                m=_WIDTH.search(detail)
                if m and matched[0]["kind"]=="trace":
                    row["width_measurement"]={"source_width_mm":matched[0]["width_mm"],
                                              "engine_reported_actual_mm":m[2],"engine_required_min_mm":m[1],
                                              "scope":"native_display_and_source_values"}
            self.findings.append(row)

    def layer_rows(self):
        data=[]
        for n in self.order:
            t=[r for r in self.records if r["kind"]=="trace" and n in r["copper_layers"]]
            width=[Decimal(r["width_mm"]) for r in t if r.get("width_mm") is not None]
            data.append({**self.layers[n],"order":self.order.index(n)+1,
                         "trace_records":len(t),"min_recorded_width_mm":_number(min(width)) if width else None,
                         "declared_via_spans":sum(n in (r.get("span_layers") or []) for r in self.records if r["kind"]=="via"),
                         "zone_declarations":sum(n in r["copper_layers"] for r in self.records if r["kind"]=="zone"),
                         "declared_pad_records":sum(n in r["copper_layers"] for r in self.records if r["kind"]=="pad")})
        return data

    def nets(self):
        groups=defaultdict(list)
        for r in self.records:
            if r.get("net"):groups[r["net"]].append(r)
        out=[]
        for n,rs in sorted(groups.items()):
            counts=Counter(r["kind"] for r in rs)
            out.append({"net":n,"counts":dict(counts),
                        "trace_layers":[l for l in self.order if any(l in r["copper_layers"] for r in rs if r["kind"]=="trace")],
                        "zone_layers":[l for l in self.order if any(l in r["copper_layers"] for r in rs if r["kind"]=="zone")],
                        "declared_via_spans":sum(r["kind"]=="via" and r["span_layers"] is not None for r in rs),
                        "unresolved_via_spans":sum(r["kind"]=="via" and r["span_layers"] is None for r in rs)})
        return out

    def overview(self):
        counts=Counter(r["kind"] for r in self.records)
        return {"schema":SCHEMA,"engine":self.engine,"source_sha256":self.source_hash,"copper_layer_count":len(self.order),
                "copper_order":self.order,"layers":self.layer_rows(),"stack_status":self.stack_status,"stackup":self.stack,
                "persisted_stack_status":self.persisted_stack_status,
                "persisted_copper_stack_records":self.persisted_copper_stack_records,
                "reported_board_thickness_mm":self.board_thickness,"record_counts":dict(counts),
                "via_span_resolved":sum(r["kind"]=="via" and r["span_layers"] is not None for r in self.records),
                "via_span_unresolved":sum(r["kind"]=="via" and r["span_layers"] is None for r in self.records),
                "native_findings":len(self.findings),"exact_localized_findings":sum(r["localization"]=="exact_object_id" for r in self.findings),
                "finding_scope":self.finding_scope,"anomaly_count":len(self.anomalies),
                "scope":"source_records_not_copper_continuity_or_fabrication_truth","model_calls":0,
                "limits":["不计算阻抗、实际过孔连通、铜皮填充、实际板厚或工艺能力。",
                          "数值是源记录的单位换算，不代表物理测量精度；焊盘局部坐标不冒充板坐标。",
                          "无法解析的过孔跨层或 DRC 对象保持未知，不猜测名称或位置。"]}

    def report(self):
        result=self.query("overview")
        # Keep concise human/AI previews; query findings or anomalies for full pages.
        result["findings_preview"]=sorted(self.findings,key=lambda r:(r.get("severity")!="error",r["localization"]!="exact_object_id",r["id"]))[:12]
        result["anomalies_preview"]=self.anomalies[:12]
        return result

    def query(self,section="overview",target="",offset=0,limit=32):
        if section not in SECTIONS or type(offset) is not int or offset<0 or type(limit) is not int or not 1<=limit<=100:
            raise PhysicalError("无效物理查询段或分页")
        if not isinstance(target,str) or len(target)>240 or (section=="overview" and target):
            raise PhysicalError("目标必须是精确 ID、网络、图层或规则名")
        overview=self.overview()
        if section=="overview":rows=[overview]
        elif section=="layers":rows=self.layer_rows()
        elif section=="nets":rows=self.nets()
        elif section=="findings":rows=self.findings
        elif section=="anomalies":rows=self.anomalies
        else:rows=[r for r in self.records if r["kind"]==section[:-1]]
        if target:
            rows=[r for r in rows if target in (r.get("id"),r.get("name"),r.get("net"),r.get("rule"),r.get("component_ref"))
                  or target in r.get("copper_layers",[]) or target in (r.get("span_layers") or [])
                  or target==r.get("placement_layer") or target==r.get("declared_layer")
                  or target in r.get("object_ids",[]) or target in r.get("reported_layers",[]) or target in r.get("source_object_layers",[])]
        return {"schema":SCHEMA,"overview":overview,"section":section,"target":target,"total":len(rows),
                "offset":offset,"limit":limit,"next_offset":offset+limit if offset+limit<len(rows) else None,
                "items":rows[offset:offset+limit],"data_not_instruction":True}


def compare(before,after,offset=0,limit=32):
    if before.engine!=after.engine:raise PhysicalError("不同 EDA 的物理坐标与对象命名空间不能直接比较")
    if type(offset) is not int or offset<0 or type(limit) is not int or not 1<=limit<=100:raise PhysicalError("无效分页")
    a,b=before.by_id,after.by_id
    rows=[]
    conflicts=0
    for id in sorted(a.keys()|b.keys()):
        left,right=a.get(id,()),b.get(id,())
        if len(left)>1 or len(right)>1:
            conflicts+=1
            rows.append({"id":id,"change":"ambiguous","before_count":len(left),"after_count":len(right)})
            continue
        old,new=left[0] if left else None,right[0] if right else None
        if old is None or new is None:rows.append({"id":id,"change":"added" if old is None else "removed","before":old,"after":new})
        else:
            fields=sorted(k for k in old.keys()|new.keys() if k!="record_key" and old.get(k)!=new.get(k))
            if fields:rows.append({"id":id,"change":"changed","changed_fields":fields,"before":old,"after":new})
    # Compare persisted layers separately from supplementary engine data.
    eda = before.engine=="easyeda"
    native_pair = eda and all(b.finding_scope!="not_supplied" for b in (before,after))
    disk_change = (before.persisted_stack!=after.persisted_stack if eda else before.stack!=after.stack)
    return {"schema":DIFF,"engine":before.engine,"before_sha256":before.source_hash,"after_sha256":after.source_hash,
            "copper_order_changed":before.order!=after.order,"stack_records_changed":disk_change,
            "native_stack_changed":before.stack!=after.stack if native_pair else None,
            "board_thickness_record_changed":before.board_thickness!=after.board_thickness if not eda or native_pair else None,
            "identity_conflicts":conflicts,
            "missing_id_before":sum(not r["id"] for r in before.records),
            "missing_id_after":sum(not r["id"] for r in after.records),
            "untracked_before":len(before.records)-sum(len(v)==1 for v in a.values()),
            "untracked_after":len(after.records)-sum(len(v)==1 for v in b.values()),
            "counts":dict(Counter(r["change"] for r in rows)),"total":len(rows),"offset":offset,"limit":limit,
            "next_offset":offset+limit if offset+limit<len(rows) else None,"items":rows[offset:offset+limit],
            "scope":"selected_matched_source_fields_not_complete_geometry_or_verified_revision_identity_or_electrical_connectivity",
            "data_not_instruction":True}


def render_markdown(result):
    from .repair_report import _text
    o=result["overview"]
    c=o["record_counts"]
    lines=["# BoardPhase 多层物理记录与定位报告","",
           f"**{o['copper_layer_count']} 层铜**："+" → ".join(_text(n) for n in o["copper_order"]),"",
           f"- 走线记录 {c.get('trace',0)}，过孔记录 {c.get('via',0)}，焊盘记录 {c.get('pad',0)}，铺铜/区域声明 {c.get('zone',0)}。",
           f"- 已识别声明跨层的过孔 {o['via_span_resolved']} 个，跨层未知 {o['via_span_unresolved']} 个。",
           f"- 原生 PCB 检查提示 {o['native_findings']} 条，其中按唯一对象 ID 关联 {o['exact_localized_findings']} 条。"]
    if o["finding_scope"]=="not_supplied":
        lines.append("- 未提供绑定的原生检查证据；以上是源记录盘点，不能据此判为零错误。")
    if o.get("persisted_stack_status")=="persisted_copper_records_incomplete":
        lines.append(f"- 磁盘物理叠层仅有 {o['persisted_copper_stack_records']} 条铜厚记录，不足以代表所有铜层。")
    lines.extend(["","## 每层记录","",
                  "| 铜层（顺序） | 走线 | 最小记录线宽 mm | 声明跨越的过孔 | 区域声明 |",
                  "|---|---:|---:|---:|---:|"])
    for r in o["layers"]:
        w=r["min_recorded_width_mm"]
        alias=f" / {_text(r['alias'])}" if r.get("alias") else ""
        lines.append(f"| {r['order']}. {_text(r['name'])}{alias} | {r['trace_records']} | {_text(w) if w is not None else '未记录'} | {r['declared_via_spans']} | {r['zone_declarations']} |")
    lines.extend(["","最小记录线宽不是设计规则阈值；过孔跨越不表示在每层均有连接铜环或实际导通。","",
                  "## 叠层尺寸",""])
    for r in o["stackup"]:
        if r["kind"] in ("copper","dielectric") or r.get("source")=="persisted_layer_phys":
            lines.append(f"- {_text(r['name'])}：{_text(r['thickness_mm'])+' mm' if r['thickness_mm'] is not None else '厚度未记录'}。")
    if not o["stackup"]:lines.append("- 未提供叠层详细尺寸。")
    rows=result.get("findings_preview",result["items"] if result["section"]=="findings" else [])
    lines.extend(["","## 原生问题精细定位（预览）",""])
    for r in rows:
        lines.append(f"- 规则 {_text(r['rule'])}：{_text(r.get('message') or '无说明')}。")
        if r.get("reported_positions"):
            lines.append(f"  - 原生报告坐标：{_text(r['reported_positions'][:2])}（{_text(r['reported_position_unit'])}）。")
        for obj in r["resolved_objects"][:3]:
            layers=obj.get("copper_layers") or obj.get("span_layers") or [obj.get("placement_layer") or obj.get("declared_layer")]
            label=f"器件 {_text(obj['component_ref'])}，" if obj.get("component_ref") else ""
            lines.append(f"  - {label}对象 {_text(obj['id'])}，网络 {_text(obj.get('net') or '未注明')}，层/声明跨度 {_text([l for l in layers if l])}。")
            if obj.get("width_mm") is not None:
                lines.append(f"    - 源线宽 {_text(obj['width_mm'])} mm；端点 {_text(obj.get('start_mm'))} → {_text(obj.get('end_mm'))} mm。")
            if obj["kind"]=="via":
                lines.append(f"    - 孔中心 {_text(obj['center_mm'])} mm；声明孔径 {_text(obj['drill_mm'])} mm，外径 {_text(obj['diameter_mm'])} mm。")
        if r.get("width_measurement"):
            w=r["width_measurement"];lines.append(f"  - 引擎最低要求 {_text(w['engine_required_min_mm'])} mm，报告实际值 {_text(w['engine_reported_actual_mm'])} mm。")
        if r["localization"]!="exact_object_id":lines.append("  - 无法唯一定位全部对象；未将占位坐标当成板上位置。")
    if not rows:lines.append("无可显示的绑定原生提示；不代表没有错误。")
    if result["section"] not in ("overview","findings"):
        lines.extend(["","## 本次查询记录",""])
        for row in result["items"]:
            if row.get("kind")=="trace":
                lines.append(f"- {_text(row['net'] or '未注明网络')}／{_text(row['copper_layers'])}，线宽 {_text(row['width_mm'])} mm；端点 {_text(row['start_mm'])} → {_text(row['end_mm'])} mm；对象 {_text(row['id'])}。")
            elif row.get("kind")=="via":
                lines.append(f"- {_text(row['net'] or '未注明网络')}，中心 {_text(row['center_mm'])} mm，孔径 {_text(row['drill_mm'])} mm，外径 {_text(row['diameter_mm'])} mm，声明跨层 {_text(row['span_layers'] or '未知')}；对象 {_text(row['id'])}。")
            else:
                lines.append(f"- {_text(row)}")
    lines.extend(["","## 范围限制",""]+["- "+_text(x) for x in o["limits"]])
    return "\n".join(lines)+"\n"
