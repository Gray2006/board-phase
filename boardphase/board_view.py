"""Standalone synchronized source-coordinate views, no third-party scripts."""
from html import escape
from math import isfinite
from .physical import compare
from .copper import analyze, describe, native_views


def esc(value):
    return escape(str(value))


def geometry(r):
    if r["kind"] == "trace":
        pts = [r["start_mm"], r["end_mm"]]
    elif r["kind"] in ("component", "via"):
        pts = [r.get("anchor_mm") or r.get("center_mm")]
    else:
        return []
    if not all(pts):
        return []
    result = [(float(x), float(y)) for x,y in pts]
    return result if all(isfinite(v) and abs(v)<1e7 for p in result for v in p) else []


def arc_path(r, start, end):
    from math import hypot, radians, sin
    x,y=start
    u,v=end
    if r.get("mid_mm"):
        m,n=map(float,r["mid_mm"])
        cross=(m-x)*(v-y)-(n-y)*(u-x)
        if not cross:
            return None
        radius=hypot(m-x,n-y)*hypot(m-u,n-v)*hypot(u-x,v-y)/(2*abs(cross))
        large=int((x-m)*(u-m)+(y-n)*(v-n)>0)
        sweep=int(cross>0)
    elif r.get("arc_angle_deg") and 0<abs(float(r["arc_angle_deg"]))<360:
        angle=float(r["arc_angle_deg"])
        radius=hypot(u-x,v-y)/(2*abs(sin(radians(angle)/2)))
        large,sweep=int(abs(angle)>180),int(angle>0)
    else:
        return None
    return f'path d="M{x},{y} A{radius},{radius} 0 {large} {sweep} {u},{v}"'


def render(first, second=None, research=None, native=False, *, first_metrics=None):
    boards = [first] + ([second] if second else [])
    delta = compare(first, second, limit=100) if second else None
    changed = set()
    if delta:
        for ident in first.by_id.keys() | second.by_id.keys():
            a,b = first.by_id.get(ident, []),second.by_id.get(ident, [])
            if max(len(a),len(b)) == 1 and (not a or not b or any(
                    a[0].get(k)!=b[0].get(k) for k in (a[0].keys()|b[0].keys())-{"record_key"})):
                changed.add(ident)
    points, links, panels, analyses = [], {}, [], []
    sign = -1 if first.engine=="easyeda" else 1
    for i,board in enumerate(boards):
        issues = {o["id"] for f in board.findings if not f.get("excluded") for o in f["resolved_objects"]}
        metrics = first_metrics if i == 0 and first_metrics is not None else analyze(board)
        analyses.append(metrics)
        points.extend((x,y*sign) for x,y in metrics["bounds"])
        shapes = []
        outlines = []
        labels = []
        for r in board.records:
            if r.get("declared_layer")=="Edge.Cuts" and r["subtype"] in ("gr_rect","gr_line"):
                if r.get("start_mm") and r.get("end_mm"):
                    x,y=map(float,r["start_mm"])
                    u,v=map(float,r["end_mm"])
                    if all(isfinite(n) and abs(n)<1e7 for n in (x,y,u,v)):
                        points.extend([(x,y),(u,v)])
                        if r["subtype"]=="gr_rect":
                            outlines.append(f'M{x},{y} H{u} V{v} H{x} Z')
                        else:
                            outlines.append(f'M{x},{y} L{u},{v}')
            pts = geometry(r)
            if not pts:
                continue
            points.extend((x,y*sign) for x,y in pts)
            ident = r["id"]
            kind = "issue" if ident in issues else "diff" if ident in changed else "normal"
            layer = ", ".join(r.get("span_layers") or r["copper_layers"]) or r.get("placement_layer") or "跨度未知"
            label = f'{r.get("component_ref") or r["net"]} · {layer} · {ident}'
            if r.get("width_mm"):
                label += " · " + r["width_mm"] + " mm"
            x,y = pts[0]
            if r["kind"]=="component" and r.get("component_ref"):
                ref=esc(r["component_ref"])
                value=esc(r.get("value") or "")
                labels.append(f'<g class="legend" data-layer="{esc(layer)}" transform="translate({x} {y}) scale(1 {sign})"><text y="-1.6">{ref}</text><text y="2.25">{value}</text></g>')
            if len(pts)==2:
                u,v = pts[1]
                shape = f'line x1="{x}" y1="{y}" x2="{u}" y2="{v}"'
                if r["subtype"]=="arc":
                    shape=arc_path(r,pts[0],pts[1])
                    if shape is None:
                        continue
                x,y = (x+u)/2,(y+v)/2
            else:
                shape = f'circle cx="{x}" cy="{y}" r="{0.38 if r["kind"]=="component" else 0.14}"'
            if ident and len(board.by_id[ident])==1:
                links.setdefault(ident, (x,y*sign))
            if r.get("width_mm") and kind=="normal":
                shape+=f' style="stroke-width:{float(r["width_mm"])}"'
            shapes.append((kind!="normal",f'<{shape} class="{kind}" data-name="{esc(r.get("component_ref") or r["net"])}" data-layer="{esc(layer)}"><title>{esc(label)}</title></{shape.split()[0]}>'))
        edge = f'<path class="outline" fill-rule="evenodd" d="{" ".join(outlines)}"/>' if outlines else ""
        status = f'已载入 {len(board.findings)} 条 PCB 提示' if board.finding_scope!="not_supplied" else "未提供原生复检证据"
        panels.append(f'<section><b>{["原板","候选板"][i]}</b> · {status}<svg role="img" aria-label="PCB {i+1}">'
                      + f'<g transform="scale(1 {sign})">'+edge+metrics["svg"]+"".join(s for _,s in sorted(shapes,key=lambda t:t[0])) + ''.join(labels) + '</g></svg>'
                      + (native_views(board) if native else "") + '</section>')
    if not points:
        points = [(0,0)]
    xs,ys = zip(*points)
    box = f'{min(xs)-1} {min(ys)-1} {max(xs)-min(xs)+2} {max(ys)-min(ys)+2}'
    def locate(ident, text):
        if ident not in links:
            return esc(text)
        x,y = links[ident]
        return f'<button data-box="{x-3} {y-3} 6 6">{esc(text)}</button>'
    analysis = "<h2>电源、回流与布局</h2><p>按网络名和几何关系初筛。地孔 2 mm、电容 3 mm 为提示阈值。未计算电流、阻抗或实际回流，缺少参考时需查原板。</p>"
    for index, metrics in enumerate(analyses):
        analysis += "<h3>"+["原板","候选板"][index]+"</h3>"+describe(metrics,locate)
    changes = ""
    if delta:
        changes = f'<h2>源记录差异 · {delta["total"]} 项（最多列出 100 项）</h2>'
        changes += f'身份冲突 {delta["identity_conflicts"]} · 未跟踪 {delta["untracked_before"]} → {delta["untracked_after"]}'
        for d in delta["items"]:
            a,b = d.get("before") or {}, d.get("after") or {}
            details = " · ".join(f'{k}: {a.get(k)} → {b.get(k)}' for k in d.get("changed_fields",[]))
            changes += '<p>'+locate(d["id"],f'{d["change"]} · {d["id"]}')+' '+esc(details)+'</p>'
    findings = []
    for i,board in enumerate(boards):
        for f in sorted(board.findings,key=lambda f:f["rule"]!="track_width"):
            prefix = ["原板","候选"][i] + (" · 排除项" if f["excluded"] else "")
            buttons = " ".join(locate(o["id"],o.get("net") or o["id"]) for o in f["resolved_objects"])
            findings.append(f'<li>{prefix} · {esc(f["rule"])} {buttons} {esc(f["message"])}</li>')
    notes = ""
    if research:
        notes = '<h2>设计目标 · '+esc(research["intent"])+'</h2>'
        if graph := research.get("circuit"):
            notes += '<h2>原板电路推断 · ' + esc(graph["summary"]) + '</h2>'
            notes += '<p>根据型号和焊盘网络推断，供电方向、总线模式与上拉阻值仍需核实。</p>'
            for ref, module in graph["modules"].items():
                notes += f'<p>{esc(module["role"])}候选 · {esc(ref)} {esc(module["value"])} · {esc(", ".join(module["nets"]))}</p>'
            for rail, pads in graph["power"].items():
                notes += f'<details><summary>供电候选 · {esc(rail)} · {len(pads)} 个焊盘</summary>{esc(", ".join(pads))}</details>'
            for link in graph["links"]:
                notes += f'<p>网络关联 · {esc(link)}</p>'
            for bus in graph["buses"]:
                notes += f'<p>I²C 候选 · {esc(bus["scl"])} / {esc(bus["sda"])} · 共用器件 {esc(", ".join(bus["shared"]))}</p>'
                for line, pulls in bus["pulls"].items():
                    if pulls:
                        notes += f'<p>{esc(line)} 上拉候选 · {esc(", ".join(pulls))}</p>'
            notes += "".join("<p>请确认 · " + esc(q) + "</p>" for q in graph["questions"])
        for hint in research.get("interfaces", []):
            target = hint.get("component") or hint.get("common_components_preview")
            notes += f'<p>接口假设 · {esc(target)} · {esc(hint["protocol_hint"])} · {esc(hint["basis"])}。请核对模式选择与设计目标，信号名称不能证明工作模式。</p>'
        for part, message in research.get("manual_errors", {}).items():
            notes += f'<p>手册未引用 · {esc(part)} · {esc(message)}</p>'
        for chip in research["chips"]:
            manual = chip["manual"]
            notes += f'<h3>{esc(chip["ref"])} · {esc(chip["part"])}</h3><p>{esc(manual["source"])} · {"固定版本" if manual["pinned"] else "型号匹配，版本未认证"} · {manual["sha256"]}</p>'
            notes += '<p>'+esc(chip["pins"])+'</p>' + ''.join('<p>'+esc(c)+'</p>' for c in chip["checks"])
            notes += '<details><summary>检索片段</summary>'+''.join(f'<p>p.{p["page"]} {esc(p["text"])}</p>' for p in chip["passages"])+'</details>'
        notes += '<p>未匹配手册 · '+esc(", ".join(research["unknown"]) or "无")+'</p>'
        if "advice" in research:
            a = research["advice"]
            notes += f'<details><summary>模型优先复核项 · 未验证 · {esc(a["model"])} · {esc(a["finish"])}</summary><pre>{esc(a["text"])}</pre></details>'
    layers = ''.join(f'<option>{esc(l)}</option>' for l in dict.fromkeys(l for b in boards for l in b.order))
    hashes = '<details><summary>源板 SHA-256</summary>' + ''.join('<p>'+esc(b.source_hash)+'</p>' for b in boards) + '</details>'
    return HEAD + hashes + f'<nav aria-label="板图工具"><button data-box="{box}" id="reset">全板</button> <button id="smaller" aria-label="缩小">−</button> <button id="larger" aria-label="放大">＋</button> <select aria-label="铜层"><option value="">全部铜层</option>{layers}</select> <input id="lookup" placeholder="位号或网络，回车定位" aria-label="位号或网络"> <button id="names" aria-pressed="true">标注</button></nav><output id="selected" aria-live="polite"></output><main>'+''.join(panels)+'</main>' +changes+analysis+notes+'<h2>原生检查 · 点击网络同步放大</h2><ol>'+''.join(findings)+'</ol>'+SCRIPT


HEAD = """<!doctype html><html lang="zh"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>BoardPhase · 设计复核</title><style>
body{max-width:1220px;margin:3% auto;padding:0 18px;color:#17364a;font:16px/1.65 system-ui;overflow-wrap:anywhere}
main{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(360px,100%),1fr));gap:14px;margin:16px 0}
svg{display:block;width:100%;height:50vh;touch-action:none;cursor:grab;background:#092c36;border-radius:12px}
line,circle,path.normal,path.issue,path.diff{stroke:#77a7af;stroke-width:.065;fill:none;stroke-linecap:round}
.issue{stroke:#ff735c;stroke-width:.19}.diff{stroke:#ffda70;stroke-width:.16}
input{border:1px solid #99c3c5;padding:8px;border-radius:6px;width:175px}
output{display:block;min-height:1.7em;font-size:14px;color:#08545d}
svg .picked{stroke:#fff;stroke-width:.26;filter:drop-shadow(0 0 .18px #0cf)}
button,select,summary{cursor:pointer;background:#e3f4f3;border:none;color:#095766;padding:8px;border-radius:6px}
li{margin:10px 0}pre{white-space:pre-wrap}h2{border-top:1px solid #cadcdf;padding-top:12px}
.outline{stroke:#98cfc3;stroke-width:.09;fill:none}.legend{display:none;pointer-events:none}
body.preview{max-width:none;margin:12px auto}
.preview> :is(h1,p,h2,ol,details,div,ul,table),.preview main~*{display:none}
.preview main{margin:0}.preview svg{height:calc(100vh - 142px);min-height:240px;background:#08252b}
.preview .outline{fill:#116456;stroke:#65cfad}
nav{display:flex;flex-wrap:wrap;gap:6px;align-items:center;position:sticky;top:0;z-index:2;background:white;padding:6px 0}
nav button:hover,nav button[aria-pressed=true]{background:#08766d;color:white}
nav select{max-width:145px}nav input{flex:1;min-width:120px;max-width:245px}
main{scroll-margin-top:58px}button:focus-visible,input:focus-visible{outline:2px solid #00968a}
body:not(.preview) #names{display:none}
.preview:not(.no-labels) .legend{display:block;fill:#effff5;font:0.72px sans-serif;text-anchor:middle}
.preview line.normal{stroke:#54ceab}.preview circle.normal{fill:#153337;stroke:#fff4bd}
</style><h1>BoardPhase · 设计复核</h1>
<p>滚轮缩放，拖动平移。红色为原生提示，黄色为源记录变化，提示优先。显示可定位走线、过孔、焊盘和填充。高亮线宽和封装形状为示意。差异不代表修复通过。</p>"""
SCRIPT = """<script>
function mode(){
 document.body.classList.toggle('preview',location.hash==='#preview');
 window.scrollTo(0,0)
}
window.addEventListener('hashchange',mode);mode();
const views=document.querySelectorAll('svg'),layer=document.querySelector('select');
function filter(){document.querySelectorAll('[data-layer]').forEach(e=>e.style.display=
 !layer.value||e.dataset.layer.split(', ').includes(layer.value)?'':'none')}
const lookup=document.getElementById('lookup'),selected=document.getElementById('selected');
const byName=new Map(), firstMatch=new Map();
for(const el of document.querySelectorAll('[data-name]')){
 const name=el.dataset.name;
 if(!name)continue;
 if(!byName.has(name))byName.set(name,[]);
 byName.get(name).push(el);
 if(!firstMatch.has(name.toUpperCase()))firstMatch.set(name.toUpperCase(),el)
}
function pick(el,zoom){
 document.querySelectorAll('.picked').forEach(o=>o.classList.remove('picked'));
 if(!el){selected.textContent='未找到可定位的器件或网络';return}
 const name=el.dataset.name;
 for(const item of byName.get(name)||[el])item.classList.add('picked')
 selected.textContent=el.querySelector('title').textContent;
 if(zoom){
   layer.value='';filter();
   const b=el.getBBox();
   const point=new DOMPoint(b.x+b.width/2,b.y+b.height/2).matrixTransform(el.parentNode.transform.baseVal.consolidate().matrix);
   const size=Math.max(8,b.width*1.5,b.height*1.5);
   sync([point.x-size/2,point.y-size/2,size,size])
 }
}
lookup.onkeydown=e=>{
 if(e.key==='Enter'){
  const query=lookup.value.trim().toUpperCase();
  pick(byName.get(lookup.value.trim())?.[0]||firstMatch.get(query),true)
 }
};

layer.onchange=filter;
document.getElementById('names').onclick=e=>{
 const hidden=document.body.classList.toggle('no-labels');
 e.currentTarget.setAttribute('aria-pressed',String(!hidden))
};
for(const [id,k] of [['larger',.8],['smaller',1.25]]){
 document.getElementById(id).onclick=()=>{
  const r=views[0].viewBox.baseVal;
  if(r.width*k>=.25&&r.width*k<=10000)
   sync([r.x+r.width*(1-k)/2,r.y+r.height*(1-k)/2,r.width*k,r.height*k])
 }
}
document.querySelectorAll('button[data-box]').forEach(b=>b.onclick=()=>{
 document.querySelectorAll('.picked').forEach(o=>o.classList.remove('picked'));
 selected.textContent='';lookup.value='';
 layer.value='';filter();views.forEach(v=>v.setAttribute('viewBox',b.dataset.box));
 document.querySelector('main').scrollIntoView()});
function sync(box){views.forEach(v=>v.setAttribute('viewBox',box.join(' ')))}
for(const v of views){
 let drag=null;
 const point=e=>new DOMPoint(e.clientX,e.clientY).matrixTransform(v.getScreenCTM().inverse());
 v.addEventListener('wheel',e=>{
   e.preventDefault();
   const p=point(e),r=v.viewBox.baseVal,k=e.deltaY<0?.8:1.25;
   if(r.width*k<.25||r.width*k>10000)return;
   sync([p.x+(r.x-p.x)*k,p.y+(r.y-p.y)*k,r.width*k,r.height*k]);
 },{passive:false});
 let target=null,origin=null;
 v.onpointerdown=e=>{
   if(!e.isPrimary||e.button!==0)return;
   target=e.target.closest('[data-name]');origin=[e.clientX,e.clientY];
   drag=point(e);v.setPointerCapture(e.pointerId)
 };
 v.onpointermove=e=>{if(!drag||!e.isPrimary)return;
   if(origin&&Math.hypot(e.clientX-origin[0],e.clientY-origin[1])<4)return;
   target=origin=null;
   const p=point(e),r=v.viewBox.baseVal;
   sync([r.x+drag.x-p.x,r.y+drag.y-p.y,r.width,r.height])};
 v.onpointerup=e=>{
   if(!e.isPrimary)return;
   if(target&&origin&&Math.hypot(e.clientX-origin[0],e.clientY-origin[1])<4)pick(target,false);
   drag=target=origin=null
 };
 v.onlostpointercapture=v.onpointercancel=()=>{drag=target=origin=null};
}
document.getElementById('reset').click();window.scrollTo(0,0);
</script></html>"""
