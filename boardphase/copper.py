"""Planar evidence for review only. No impedance or current-flow simulation."""
from collections import defaultdict, Counter
from math import cos, sin, radians, tan, ceil, dist, isfinite
from html import escape
import re

from shapely.geometry import LineString, Point, Polygon
from shapely import STRtree, union_all, prepare, make_valid, get_parts

MIL = 0.0254


def rotate(point, degrees):
    a = radians(degrees)
    x, y = point
    return x*cos(a)-y*sin(a), x*sin(a)+y*cos(a)


def arc(start, end, angle):
    """Sample signed sweeps in native Cartesian coordinates, max 5 degrees."""
    if not angle or abs(angle) >= 360 or start == end:
        raise ValueError("圆弧参数无效")
    x,y = start
    dx,dy = end[0]-x,end[1]-y
    f = .5/tan(radians(angle)/2)
    cx,cy = x+dx/2-dy*f, y+dy/2+dx*f
    n = ceil(abs(angle)/5)
    for step in range(1,n):
        u,v = rotate((x-cx,y-cy),angle*step/n)
        yield cx+u,cy+v
    yield end


def outline(seq):
    if not isinstance(seq,list) or len(seq)<2:
        raise ValueError("轮廓不完整")
    def num(v):
        if type(v) not in (float,int) or not isfinite(v) or abs(v)>1e8:
            raise ValueError("无效轮廓数值")
        return v
    pts = [(num(seq[0]),num(seq[1]))]
    i = 2
    while i<len(seq):
        if seq[i]=="L":
            i+=1
        if i<len(seq) and seq[i]=="ARC":
            pts.extend(arc(pts[-1],(num(seq[i+2]),num(seq[i+3])),num(seq[i+1])))
            i+=4
        else:
            pts.append((num(seq[i]),num(seq[i+1])))
            i+=2
    return pts


def ground(net):
    return bool(re.fullmatch(r"(?:[ADP]?GND|VSS|0V)",net.split("/")[-1],re.I))


def power(net):
    return bool(re.fullmatch(r"(?:VCC|VDD|VIN|VBUS|VBAT|\+?\d+(?:\.\d+)?V\d*)",net.split("/")[-1],re.I))


def line_rectangle(path):
    """Recognize only a closed, axis-aligned four-edge EasyEDA L path."""
    if len(path) != 11 or path[2] != "L":
        return None
    coords = path[:2] + path[3:]
    if not all(type(v) in (float, int) and isfinite(v) for v in coords):
        return None
    points = list(zip(coords[::2], coords[1::2]))
    if points[0] != points[-1] or len(set(points)) != 4:
        return None
    if any((x == u) == (y == v) for (x,y),(u,v) in zip(points,points[1:])):
        return None
    return [(x*MIL,y*MIL) for x,y in points]


def eda_features(board, stats):
    snapshot,rows,by_layer = board.eda_geometry
    pads = {(k[1],k[4]):v for k,v in snapshot.items()
            if k[2:4]==("FOOTPRINT","PAD") and k[0].endswith(".epcb2")}
    footprints = {v.get("parentId"):v.get("value") for t,i,v in rows
                  if t=="ATTR" and v.get("key")=="Footprint"}
    comps = {i:v for t,i,v in rows if t=="COMPONENT"}
    pours = {i:v for t,i,v in rows if t=="POUR"}
    for t,i,v in rows:
        if t=="PAD_NET":
            fields=i.split(":")
            if len(fields)!=4:
                stats["unknown_pad"]+=1
                continue
            _,cid,pin,pid=fields
            c=comps.get(cid)
            pad=pads.get((footprints.get(cid),pid))
            if not c or not pad or str(pad.get("num"))!=pin:
                stats["unknown_pad"]+=1
                continue
            angle=float(c.get("angle",0))
            flip=-1 if c.get("layerId")==2 else 1
            dx,dy=rotate((flip*pad["centerX"],pad["centerY"]),angle)
            loc=((c["x"]+dx)*MIL,(c["y"]+dy)*MIL)
            d=pad["defaultPad"]
            if d.get("padType") not in ("RECT","OVAL","ELLIPSE"):
                stats["unknown_pad"]+=1
                continue
            layers=board.order if pad["layerId"]==12 else [by_layer.get(c["layerId"],"")]
            yield "pad",layers,v.get("padNet") or "",(loc,d["width"]*MIL,d["height"]*MIL,
                  angle+flip*float(pad.get("padAngle",0)),d["padType"],i)
        elif t=="POURED" and i.partition(":")[2] in pours:
            parent=pours[i.partition(":")[2]]
            layer=by_layer.get(parent["layerId"])
            for fill in v["pourFill"]:
                if not fill.get("fill"):
                    try:
                        for path in fill["path"]:
                            route=LineString([(x*10*MIL,y*10*MIL) for x,y in outline(path)])
                            width=float(fill["strokeWidth"])*MIL
                            if 0 < width < 10:
                                yield "stroke",[layer],parent.get("netName",""),route.buffer(width/2)
                    except (ValueError,IndexError,TypeError,KeyError):
                        stats["unsupported_fill"]+=1
                    continue
                try:
                    # POURED contours in the supported source format use 10 mil per unit.
                    rings=[[(x*10*MIL,y*10*MIL) for x,y in outline(path)] for path in fill["path"]]
                    polygon=Polygon(rings[0],rings[1:])
                    if polygon.is_empty:
                        raise ValueError
                    if not polygon.is_valid:
                        for piece in get_parts(make_valid(polygon)):
                            if piece.geom_type=="Polygon":
                                yield "approx",[layer],parent.get("netName",""),piece
                        stats["invalid_fill"]+=1
                        continue
                except (ValueError,IndexError,TypeError,KeyError):
                    stats["unsupported_fill"]+=1
                    continue
                yield "fill",[layer],parent.get("netName",""),polygon
        elif t=="POLY" and v.get("layerId")==11:
            seq=v.get("path",[])
            if len(seq)>=5 and seq[0]=="R":
                x,y,w,h=map(float,seq[1:5])
                yield "edge",[],"",[(x*MIL,y*MIL),((x+w)*MIL,y*MIL),((x+w)*MIL,(y-h)*MIL),
                                      (x*MIL,(y-h)*MIL),(x*MIL,y*MIL)]
            elif rect := line_rectangle(seq):
                yield "edge",[],"",rect
            else:
                stats["unknown_edge"]+=1


def features(board, stats):
    if board.engine=="easyeda":
        yield from eda_features(board,stats)
    else:
        for layer,net,pts in getattr(board,"filled",[]):
            polygon=Polygon(pts) if len(pts)>=3 else None
            if polygon is not None and polygon.is_valid:
                yield "fill",[layer],net,polygon
            elif polygon is not None:
                for piece in get_parts(make_valid(polygon)):
                    if piece.geom_type=="Polygon":
                        yield "approx",[layer],net,piece
                stats["invalid_fill"]+=1
            else:
                stats["unsupported_fill"]+=1
        for r in board.records:
            if r["kind"]!="pad" or not r.get("relative_center_mm") or not r.get("pad_size_mm") or not r.get("footprint_anchor_mm"):
                continue
            a=float(r["footprint_angle_deg"] or 0)
            dx,dy=rotate(tuple(map(float,r["relative_center_mm"])),-a)
            x,y=map(float,r["footprint_anchor_mm"])
            w,h=map(float,r["pad_size_mm"])
            yield "pad",r["copper_layers"],r["net"],((x+dx,y+dy),w,h,
                    -float(r["relative_angle_deg"] or 0),r["pad_shape"].upper(),r["id"])


def analyze(board):
    stats=Counter()
    extra=[]
    bounds=[]
    planes=defaultdict(list)
    stack = {layer: dict(layer=layer, copper=set(), traces=0, spans=0,
                         covered=0, projection_review=0, reference_unknown=0)
             for layer in board.order}
    pins=defaultdict(list)
    for kind,layers,net,obj in features(board,stats):
        stats[kind]+=1
        label=", ".join(layers)
        title=escape(net)
        if kind in ("fill","stroke","approx"):
            x1,y1,x2,y2=obj.bounds
            bounds.extend([(x1,y1),(x2,y2)])
            rings=[obj.exterior,*obj.interiors]
            path=" ".join("M"+" ".join(f"{x:.5f},{y:.5f}" for x,y in ring.coords)+"Z" for ring in rings)
            shape=f'<path d="{path}" fill-rule="evenodd" fill="#398c78" opacity=".28"/>'
            if kind != "approx" and len(layers) == 1 and label in stack:
                if ground(net) or power(net):
                    stack[label]["copper"].add(net)
                if ground(net):
                    planes[label, net].append(obj)
        elif kind=="pad":
            (x,y),w,h,a,style,ident=obj
            bounds.extend([(x-max(w,h),y-max(w,h)),(x+max(w,h),y+max(w,h))])
            if style in ("ELLIPSE","CIRCLE"):
                shape=f'<ellipse rx="{w/2}" ry="{h/2}"/>'
            else:
                radius=min(w,h)/2 if style=="OVAL" else 0
                shape=f'<rect x="{-w/2}" y="{-h/2}" width="{w}" height="{h}" rx="{radius}"/>'
            shape=f'<g fill="#ffcf81" transform="translate({x} {y}) rotate({a})">{shape}</g>'
            if ident and len(board.by_id.get(ident,()))==1:
                ref=board.by_id[ident][0].get("component_ref")
                if ref:
                    pins[ref].append((net,(x,y)))
        else:
            bounds.extend(obj)
            shape='<polyline stroke="#ecf9f7" stroke-width=".12" fill="none" points="'+" ".join(f"{x},{y}" for x,y in obj)+'"/>'
        attr=f' data-layer="{escape(label)}"' if label else ''
        extra.append((kind=="pad",f'<g{attr}><title>{title}</title>{shape}</g>'))
    ground_shapes={k:union_all(v) for k,v in planes.items()}
    for shape in ground_shapes.values():
        prepare(shape)
    adjacent = {}
    for index, layer in enumerate(board.order):
        neighbors = board.order[max(0,index-1):index] + board.order[index+1:index+2]
        adjacent[layer] = [(name, net, shape) for (name, net), shape in ground_shapes.items()
                           if name in neighbors]
        stack[layer]["references"] = [f"{name} · {net}" for name, net, _ in adjacent[layer]]
        stack[layer]["copper"] = sorted(stack[layer]["copper"])
    via_groups = defaultdict(list)
    for r in board.records:
        if r["kind"] == "via" and ground(r["net"]) and r["center_mm"] and r["span_layers"]:
            via_groups[frozenset(r["span_layers"])].append(Point(*map(float, r["center_mm"])))
    indexes = {span: STRtree(points) for span, points in via_groups.items()}
    rails=defaultdict(list)
    gaps=[]
    for r in board.records:
        if r["kind"] == "via":
            if not r["span_layers"]:
                stats["unknown_span"] += 1
            for layer in r["span_layers"] or []:
                if layer in stack:
                    stack[layer]["spans"] += 1
        if r["kind"]=="via" and r["span_layers"] and r["center_mm"] and not (ground(r["net"]) or power(r["net"])):
            pos = Point(*map(float, r["center_mm"]))
            required = set(r["span_layers"])
            near = min((pos.distance(tree.geometries[tree.nearest(pos)])
                        for span, tree in indexes.items() if required <= span), default=None)
            if near is None or near>2:
                stats["via_review"]+=1
                gaps.append((r["id"],r["net"],"未找到同跨度地过孔" if near is None else f"最近覆盖跨度的地过孔 {near:.2f} mm"))
        if r["kind"]!="trace":
            continue
        for layer in r["copper_layers"]:
            if layer in stack:
                stack[layer]["traces"] += 1
        if r["subtype"] not in ("segment","line") or not r["start_mm"] or not r["end_mm"]:
            stats["not_sampled"]+=1
            continue
        line=LineString([tuple(map(float,r[k])) for k in ("start_mm","end_mm")])
        if power(r["net"]) and r["width_mm"]:
            rails[r["net"]].append((line.length,float(r["width_mm"]),r["id"]))
        elif r["net"] and not ground(r["net"]) and r["copper_layers"]:
            layer=r["copper_layers"][0]
            refs = adjacent.get(layer, [])
            if not refs:
                state = "reference_unknown"
            elif any(shape.covers(line) for _, _, shape in refs):
                state = "covered"
            else:
                state = "projection_review"
                gaps.append((r["id"],r["net"],f"{layer} · 无单一邻层地网完整覆盖线段投影"))
            stats[state] += 1
            if layer in stack:
                stack[layer][state] += 1
    layout=[]
    for ref,connections in pins.items():
        if not re.match(r"^(U|IC)\d",ref,re.I):
            continue
        for net,p in connections:
            if not power(net):
                continue
            candidates=[(dist(p,q),cap) for cap,items in pins.items() if re.fullmatch("C[0-9]+",cap,re.I)
                        and any(ground(n) for n,_ in items) for n,q in items if n==net]
            if candidates:
                d,cap=min(candidates)
                layout.append(f"{ref} · {net} → {cap} 电源焊盘 {d:.2f} mm，核对回路与容值"+("，优先检查缩短距离" if d>3 else ""))
            else:
                layout.append(f"{ref} · {net} 未匹配接地电容，核对型号与网络别名")
    return {"stack":list(stack.values()),"bounds":bounds,"stats":dict(stats),"gaps":gaps,"layout":layout,
            "rails":[(n,sum(t[0] for t in ts),*min(((w,i) for _,w,i in ts),key=lambda x:x[0])) for n,ts in sorted(rails.items())],
            "svg":"".join(s for _,s in sorted(extra,key=lambda v:v[0]))}


def describe(result, locate):
    s=result["stats"]
    html = [f'<p>焊盘 {s.get("pad",0)} · 填充面 {s.get("fill",0)} · 描边 {s.get("stroke",0)} · '
            f'异常轮廓 {s.get("invalid_fill",0)}（仅近似显示） · 未解析填充 {s.get("unsupported_fill",0)} · 未定位焊盘 {s.get("unknown_pad",0)}</p>']
    html.append(f'<h3>铜层与参考面 · {len(result["stack"])} 层</h3>'
                f'<p>过孔按声明跨度统计，不能证明层间导通。跨度未知 {s.get("unknown_span",0)} 个。'
                '仅统计可解析的铜形状，地网分别判断。投影按信号直线中心线计算。</p>')
    for i, row in enumerate(result["stack"], 1):
        copper = escape(", ".join(row["copper"]) or "未识别")
        refs = escape("、".join(row["references"]) or "无可用数据")
        html.append(f'<p>L{i} {escape(row["layer"])} · 走线 {row["traces"]} · 跨越过孔 {row["spans"]}'
                    f' · 电源及地铜 {copper} · 邻层地铜 {refs} · 投影覆盖 {row["covered"]}'
                    f' / 需复核 {row["projection_review"]} / 未知 {row["reference_unknown"]}</p>')
    for net,length,width,ident in result["rails"]:
        html.append("<p>"+locate(ident,net)+f" · 直线总长 {length:.2f} mm · 最窄 {width:.4f} mm</p>")
    html.append(f'<p>信号直线在邻层地铜上的投影 · 覆盖 {s.get("covered",0)} · 部分或无覆盖 {s.get("projection_review",0)} · '
                f'无可用参考 {s.get("reference_unknown",0)} · 未分析线段 {s.get("not_sampled",0)}。'
                f'换层邻近地孔复核 {s.get("via_review",0)} 项。</p>')
    html.append('<details><summary>定位回流复核项（前 100 条）</summary>')
    for ident,net,note in result["gaps"][:100]:
        html.append("<p>"+locate(ident,net+" · "+str(ident))+" "+escape(note)+"</p>")
    html.append('</details><details><summary>布局建议 · 供电引脚至候选电容</summary>')
    html.extend("<p>"+escape(row)+"</p>" for row in result["layout"])
    return "".join(html)+"</details>"


def native_views(board):
    """Treat SVG as image data only. Run the plotter on a temporary PCB copy."""
    import base64
    import hashlib
    import subprocess
    import tempfile
    from pathlib import Path
    data=board.project.read_bytes()
    if hashlib.sha256(data).hexdigest()!=board.source_hash:
        raise ValueError("导出前板文件已变化")
    sections=[]
    with tempfile.TemporaryDirectory() as root:
        src=Path(root)/"board.kicad_pcb"
        src.write_bytes(data)
        for layer in board.order:
            if not re.fullmatch(r"(F|B|In[0-9]+)\.Cu",layer):
                raise ValueError("原生绘图需要标准 KiCad 铜层名称")
            dst=Path(root)/"board.svg"
            dst.unlink(missing_ok=True)
            silk={ "F.Cu":",F.Silkscreen", "B.Cu":",B.Silkscreen" }.get(layer,"")
            try:
                subprocess.run(["kicad-cli","pcb","export","svg","--mode-single","--layers",
                                layer+",Edge.Cuts"+silk,"--fit-page-to-board","--exclude-drawing-sheet",
                                "-o",str(dst),str(src)], timeout=90,check=True,capture_output=True)
            except subprocess.SubprocessError as exc:
                raise ValueError("KiCad 原生 SVG 导出失败") from exc
            payload=base64.b64encode(dst.read_bytes()).decode()
            sections.append(f'<details><summary>KiCad 原生绘图 · {layer}</summary>'
                            f'<img style="width:100%" alt="{layer}" src="data:image/svg+xml;base64,{payload}"></details>')
    return "".join(sections)
