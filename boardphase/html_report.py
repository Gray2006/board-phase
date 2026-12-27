"""自包含的离线诊断报告。工程、模型和引擎文本均以纯文本输出。"""
from __future__ import annotations

from html import escape
from pathlib import Path
from typing import Iterable

from .diagnose import Evidence


def _text(value: object) -> str:
    return escape(str(value))


def _list(items: Iterable[object]) -> str:
    rows = "".join(f"<li>{_text(item)}</li>" for item in items)
    return f"<ul>{rows}</ul>" if rows else '<small>本次未记录</small>'


def render_html(evidence: Evidence) -> str:
    from .evaluation import single_device_nets
    from .workers import parse
    from .review import make_review, render_review_html

    d = evidence.diagnosis
    single = single_device_nets(evidence.material)
    origin = d.worker
    if d.worker == "llm":
        origin += " · " + str(evidence.config.get("llm_model") or "回放")

    drc = d.drc
    status = "未提供 DRC" if drc is None else (
        "DRC 数据完整" if d.drc_complete else "DRC 不完整 · 仅供参考"
    )
    stats = [
        ("器件", d.counts.get("components", 0)), ("网络", d.counts.get("nets", 0)),
        ("冲突项", len(d.contested)), ("共缺口", len(d.open_gaps)),
    ]
    cards = "".join(f"<div>{label}<strong>{value}</strong></div>" for label, value in stats)
    warnings = [msg for report in (drc or {}).get("reports", [])
                for msg in report.get("caveats", [])]
    if drc is not None:
        status += f" · 违规记录 {drc['totalCount']} 条"
    if d.llm_failed or d.failures:
        warnings.insert(0, "部分读数失败，结论可能缺少视角")
    if d.worker == "llm":
        parsed = parse(evidence.material)
        known = set(parsed.devices) | set(parsed.nets)
        known.update(f"{ref}.{pad}" for ref, pad, _ in parsed.edges)
        known.update(rule for _, rule, _, _ in parsed.findings)
        unknown = {item for r in evidence.readings for k in ("figure", "ground")
                   for item in r[k] if item not in known}
        if unknown:
            warnings.append("以下模型引用未匹配材料标识，请复核：" + "、".join(sorted(unknown)))
        overlap = [(r["frame"], sorted(set(r["figure"]) & set(r["ground"])))
                   for r in evidence.readings]
        for frame, items in overlap:
            if items:
                warnings.append(f"同一视角前景与背景重叠（{frame}）：{'、'.join(items)}，请复核")
    attention = _list(warnings) if warnings else ""
    conflicts = []
    for item in d.contested:
        stance = d.contested_stance.get(item, {})
        front = "、".join(stance.get("figure", [])) or "未记录"
        back = "、".join(stance.get("ground", [])) or "未记录"
        conflicts.append(f"{item} ｜ 前景 {front} ｜ 背景 {back}")

    readings = evidence.readings
    scale = max([1] + [len(r[k]) for r in readings for k in ("figure", "ground")])
    rows = []
    for r in readings:
        bars = []
        for key, label in (("figure", "前景"), ("ground", "背景")):
            n = len(r[key])
            bars.append(f'<div class="bar">{label}<meter min="0" max="{scale}" '
                        f'value="{n}" aria-label="{label}"></meter>{n}</div>')
        rows.append(f"""<details><summary><b>{_text(r['principle'])} · {_text(r['frame'])}</b>
          <span>{_text(r['summary'])}</span>{''.join(bars)}</summary>
          <h3>前景</h3>{_list(r['figure'])}<h3>背景</h3>{_list(r['ground'])}
          <h3>缺口</h3>{_list(r['gaps'])}</details>""")
    minority = [f"{gap} ｜ {'、'.join(frames)}" for gap, frames in d.minority_gaps]
    return f"""<!doctype html>
<html lang="zh-CN"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'">
<title>{_text(d.project)} · 板相</title><style>{_CSS}</style>
<body><main><header><b>板相　/　BOARDPHASE　{_text(evidence.tool_version)}</b>
<h1>{_text(d.project)}</h1>
<p>{_text(origin)} · {d.rounds_used} 轮 · {len(readings)} 条读数</p>
<div class="stats">{cards}</div></header>
<section class="notice"><b>{_text(status)}</b>{attention}
<p>数据完整性只说明检查资料是否齐全。请结合违规明细复核电路。</p></section>
<nav><a href="#actionable">问题定位</a><a href="#review">优先复核</a><a href="#frames">五视角</a><a href="#trace">证据索引</a></nav>
{render_review_html(make_review(evidence.as_dict()))}
<section id="review"><h2>01　优先复核</h2>
<details><summary>单器件网络复核清单 · {len(single)} 条</summary>
<p>按当前连接数据去重，包含电源网络。测试点和未布局器件也可能产生此现象，需对照原理图确认。</p>
{_list(single)}</details>
<h3>物理前提</h3>{_list(d.hard_gaps)}
<h3>共缺口</h3>{_list(d.open_gaps)}
<h3>冲突项 · 视角立场</h3>{_list(conflicts)}
<details><summary>少数视角的缺口 · {len(minority)} 条，待确认</summary>{_list(minority)}</details>
<details><summary>一致图形与诊断线索</summary><h3>一致图形</h3>{_list(d.agreed_figure)}
<h3>诊断线索</h3>{_list(d.supported)}</details></section>
<section id="frames"><h2>02　五视角读数</h2>
<p>按读数顺序展示。条形长度对应项数，共用刻度 0–{scale}。展开查看具体对象。</p>
{''.join(rows) or '无可用读数'}</section>
<section id="trace"><h2>03　证据索引</h2>{_list(d.notes)}
<p>材料 SHA-256</p><code>{_text(evidence.material_sha256)}</code>
<p>请用 bs verify 核验配套 JSON。此页面仅展示诊断快照。</p></section>
</main></body></html>"""


def write_html(evidence: Evidence, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(render_html(evidence), encoding="utf-8")


_CSS = """
*{box-sizing:border-box}body{margin:0;background:#eff4f5;color:#16323e;
font:16px/1.65 system-ui,sans-serif;overflow-wrap:anywhere}
main{max-width:980px;margin:auto;padding:clamp(12px,3vw,36px)}
header,section{padding:clamp(18px,4vw,36px);border-radius:16px;background:white;margin-bottom:15px}
header{background:#103644;color:white}header b{color:#8ce4ca;letter-spacing:2px}
h1{font-size:clamp(26px,5vw,46px);margin:12px 0 0}h2{margin:0 0 14px}h3{font-size:17px;margin-bottom:4px}
.stats{display:grid;grid-template-columns:repeat(4,1fr);gap:12px}
.stats div{border-top:1px solid #62828b;padding-top:10px}strong{display:block;font-size:30px}
.notice{background:#fff2d9;color:#684011;padding-block:16px}p{margin:4px 0 12px}
nav{display:flex;gap:20px;flex-wrap:wrap;padding:8px 4px 20px}a,b{color:#006958}
details{border-top:1px solid #dce6e8;padding:14px 0;margin-top:12px}
summary{cursor:pointer}summary span{display:block;margin:6px 0}
.bar{display:grid;grid-template-columns:46px 1fr 48px;align-items:center;gap:10px}
meter{width:100%;height:20px}meter::-webkit-meter-optimum-value{background:#008373}
.bar+.bar meter::-webkit-meter-optimum-value{background:#758ca8}
ul{padding-left:22px;margin:4px 0}small{color:#536a73}
@media(max-width:540px){.stats{grid-template-columns:1fr 1fr}h2{font-size:20px}}
@media print{body{background:white}nav{display:none}header,header b{background:white;color:black}}
"""
