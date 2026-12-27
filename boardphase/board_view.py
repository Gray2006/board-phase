"""Standalone synchronized source-coordinate views, no third-party scripts."""
from html import escape
from math import isfinite
from .physical import compare


def esc(value):
    return escape(str(value))


def geometry(r):
    if r["kind"] == "trace" and r["subtype"] in ("segment", "line"):
        pts = [r["start_mm"], r["end_mm"]]
    elif r["kind"] in ("component", "via"):
        pts = [r.get("anchor_mm") or r.get("center_mm")]
    else:
        return []
    if not all(pts):
        return []
    result = [(float(x), float(y)) for x,y in pts]
    return result if all(isfinite(v) and abs(v)<1e7 for p in result for v in p) else []


def render(first, second=None, research=None):
    boards = [first] + ([second] if second else [])
    delta = compare(first, second, limit=100) if second else None
    changed = set()
    if delta:
        for ident in first.by_id.keys() | second.by_id.keys():
            a,b = first.by_id.get(ident, []),second.by_id.get(ident, [])
            if max(len(a),len(b)) == 1 and (not a or not b or any(
                    a[0].get(k)!=b[0].get(k) for k in (a[0].keys()|b[0].keys())-{"record_key"})):
                changed.add(ident)
    points, links, panels = [], {}, []
    for i,board in enumerate(boards):
        issues = {o["id"] for f in board.findings if not f.get("excluded") for o in f["resolved_objects"]}
        shapes = []
        for r in board.records:
            pts = geometry(r)
            if not pts:
                continue
            points.extend(pts)
            ident = r["id"]
            kind = "issue" if ident in issues else "diff" if ident in changed else "normal"
            layer = ", ".join(r.get("span_layers") or r["copper_layers"]) or r.get("placement_layer") or "跨度未知"
            label = f'{r.get("component_ref") or r["net"]} · {layer} · {ident}'
            if r.get("width_mm"):
                label += " · " + r["width_mm"] + " mm"
            x,y = pts[0]
            if len(pts)==2:
                u,v = pts[1]
                shape = f'line x1="{x}" y1="{y}" x2="{u}" y2="{v}"'
                x,y = (x+u)/2,(y+v)/2
            else:
                shape = f'circle cx="{x}" cy="{y}" r="{0.38 if r["kind"]=="component" else 0.14}"'
            if kind != "normal":
                links.setdefault(ident, (x,y))
            shapes.append((kind!="normal",f'<{shape} class="{kind}" data-layer="{esc(layer)}"><title>{esc(label)}</title></{shape.split()[0]}>'))
        status = f'已载入 {len(board.findings)} 条 PCB 提示' if board.finding_scope!="not_supplied" else "未提供原生复检证据"
        panels.append(f'<section><b>{["原板","候选板"][i]}</b> · {status}<svg role="img" aria-label="PCB {i+1}">'
                      + "".join(s for _,s in sorted(shapes,key=lambda t:t[0])) + '</svg></section>')
    if not points:
        points = [(0,0)]
    xs,ys = zip(*points)
    box = f'{min(xs)-1} {min(ys)-1} {max(xs)-min(xs)+2} {max(ys)-min(ys)+2}'
    def locate(ident, text):
        if ident not in links:
            return esc(text)
        x,y = links[ident]
        return f'<button data-box="{x-3} {y-3} 6 6">{esc(text)}</button>'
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
        for hint in research.get("interfaces", []):
            target = hint.get("component") or hint.get("common_components_preview")
            notes += f'<p>接口假设 · {esc(target)} · {esc(hint["protocol_hint"])} · {esc(hint["basis"])}。请核对模式选择与设计目标，信号名称不能证明工作模式。</p>'
        for chip in research["chips"]:
            manual = chip["manual"]
            notes += f'<h3>{esc(chip["ref"])} · {esc(chip["part"])}</h3><p>{esc(manual["source"])} · {"固定版本" if manual["pinned"] else "本地未认证"} · {manual["sha256"]}</p>'
            notes += '<p>'+esc(chip["pins"])+'</p>' + ''.join('<p>'+esc(c)+'</p>' for c in chip["checks"])
            notes += '<details><summary>检索片段</summary>'+''.join(f'<p>p.{p["page"]} {esc(p["text"])}</p>' for p in chip["passages"])+'</details>'
        notes += '<p>未匹配手册 · '+esc(", ".join(research["unknown"]) or "无")+'</p>'
        if "advice" in research:
            a = research["advice"]
            notes += f'<details><summary>模型优先复核项 · 未验证 · {esc(a["model"])} · {esc(a["finish"])}</summary><pre>{esc(a["text"])}</pre></details>'
    layers = ''.join(f'<option>{esc(l)}</option>' for l in dict.fromkeys(l for b in boards for l in b.order))
    hashes = '<details><summary>源板 SHA-256</summary>' + ''.join('<p>'+esc(b.source_hash)+'</p>' for b in boards) + '</details>'
    return HEAD + hashes + f'<button data-box="{box}" id="reset">全板</button> <select aria-label="铜层"><option value="">全部铜层</option>{layers}</select><main>'+''.join(panels)+'</main>'+changes+notes+'<h2>原生检查 · 点击网络同步放大</h2><ol>'+''.join(findings)+'</ol>'+SCRIPT


HEAD = """<!doctype html><html lang="zh"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>BoardPhase · 设计复核</title><style>
body{max-width:1220px;margin:3% auto;padding:0 18px;color:#17364a;font:16px/1.65 system-ui;overflow-wrap:anywhere}
main{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(360px,100%),1fr));gap:14px;margin:16px 0}
svg{display:block;width:100%;height:45vh;background:#092c36;border-radius:12px}
line,circle{stroke:#77a7af;stroke-width:.065;fill:none;stroke-linecap:round}
.issue{stroke:#ff735c;stroke-width:.19}.diff{stroke:#ffda70;stroke-width:.16}
button,select,summary{cursor:pointer;background:#e3f4f3;border:none;color:#095766;padding:8px;border-radius:6px}
li{margin:10px 0}pre{white-space:pre-wrap}h2{border-top:1px solid #cadcdf;padding-top:12px}
</style><h1>BoardPhase · 设计复核</h1>
<p>红色为原生提示，黄色为源记录变化，提示优先。仅投影直线、过孔及器件锚点，线宽示意。未显示圆弧、焊盘、铺铜和无法定位的对象。差异不代表修复通过。</p>"""
SCRIPT = """<script>
const views=document.querySelectorAll('svg'),layer=document.querySelector('select');
function filter(){document.querySelectorAll('[data-layer]').forEach(e=>e.style.display=
 !layer.value||e.dataset.layer.split(', ').includes(layer.value)?'':'none')}
layer.onchange=filter;
document.querySelectorAll('button').forEach(b=>b.onclick=()=>{
 layer.value='';filter();views.forEach(v=>v.setAttribute('viewBox',b.dataset.box));
 document.querySelector('main').scrollIntoView()});
document.getElementById('reset').click();window.scrollTo(0,0);
</script></html>"""
