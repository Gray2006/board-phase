"""新手入口，以及同一工程上的独立模型对比。"""
from __future__ import annotations

import json
from pathlib import Path

from .diagnose import diagnose
from .eprj3 import ProjectError, open_project
from .html_report import write_html
from .llm import LlmError, build_completion
from .models import models
from .report import fail
from .verify import VERIFIED, verify_evidence


def cmd_models(args):
    rows = models()
    if args.json:
        print(json.dumps(rows, ensure_ascii=False, indent=2))
    else:
        print("仅检查配置，不会联网。可连接性以实际调用为准。")
        for row in rows:
            state = "已配置" if row["configured"] else "未配置"
            print(row["provider"], row["model"], row["variable"] or "本地服务", state)
    return 0


def cmd_compare(args):
    demo = args.command == "demo"
    specs = [] if demo else args.model
    dest = Path(args.out)
    source = Path(__file__).resolve().parents[1] / "tests/fixtures/eprj3-example" if demo else args.project
    if demo and not source.is_dir():
        return fail("演示需要仓库中的 tests/fixtures，请从源码目录执行可编辑安装")
    try:
        project = open_project(source)
        dest.mkdir(parents=True, exist_ok=True)
    except (OSError, ProjectError) as exc:
        return fail(str(exc))
    rows = []
    baseline = set()
    for index, spec in enumerate(["rule", *specs]):
        provider, _, requested = spec.partition(":")
        try:
            complete, model = (None, "") if index == 0 else build_completion(provider, requested or None)
            diag, evidence = diagnose(project, max_rounds=1, llm_complete=complete, llm_model=model)
            path = evidence.write(dest / f"{index}.bs.json")
            html = dest / f"{index}.html"
            write_html(evidence, html)
            verified = verify_evidence(path).status == VERIFIED
            keys = set(diag.agreed_figure) | set(diag.contested)
            if index == 0:
                baseline = keys
            rows.append(dict(provider=provider, model=model, reads=diag.reads,
                             ok=verified and not diag.failures and not diag.llm_failed and diag.reads == 5,
                             verified=verified, evidence=path.name, report=html.name,
                             shared=sorted(keys & baseline), added=sorted(keys - baseline),
                             missing=sorted(baseline - keys)))
        except (LlmError, OSError, ValueError, RuntimeError) as exc:
            rows.append(dict(provider=provider, ok=False, error=str(exc)))
    review = cross_review(rows)
    summary = dest / "summary.json"
    try:
        summary.write_text(json.dumps(rows, ensure_ascii=False, indent=2), encoding="utf-8")
        if not demo:
            (dest / "review.json").write_text(json.dumps(review, ensure_ascii=False, indent=2),
                                              encoding="utf-8")
            (dest / "index.html").write_text(comparison_page(rows), encoding="utf-8")
    except OSError as exc:
        return fail(str(exc))
    for row in rows:
        print(row["provider"], row.get("model", ""), "核验通过" if row["ok"] else "失败或不完整",
              row.get("error") or dest / row["report"])
    if not demo:
        print(f"对照结果：{(dest / 'index.html').resolve()}")
    if demo and rows[0]["ok"]:
        print(f"请用浏览器打开 {(dest / '0.html').resolve()}")
        print("检查自己的工程：bs diagnose --project 工程目录 --html evidence/review.html")
    return 0 if all(row["ok"] for row in rows) else 5


def cross_review(rows):
    """每个成功模型只计一票；基线不参与投票。"""
    from collections import Counter

    voters = {}
    for row in rows[1:]:
        if row["ok"]:
            voters.setdefault((row["provider"], row["model"]),
                              set(row["shared"]) | set(row["added"]))
    votes = Counter(item for keys in voters.values() for item in keys)
    n = len(voters)
    return dict(models=n, available=n >= 2, votes=dict(sorted(votes.items())),
                majority=sorted(k for k,v in votes.items() if n >= 2 and v * 2 > n),
                disputed=sorted(k for k,v in votes.items() if v < n))


def comparison_page(rows: list[dict]) -> str:
    from html import escape

    from .html_report import _CSS

    review = cross_review(rows)
    cards = []
    if review["available"]:
        majority = escape("、".join(review["majority"]) or "无")
        disputed = escape("、".join(review["disputed"]) or "无")
        cards.append(f"<section><h2>模型交叉复核</h2>过半支持　{majority}"
                     f"<p>未获全票　{disputed}</p>投票仅用于筛选待复核项。</section>")
    for row in rows:
        name = escape(row["provider"] + " " + row.get("model", ""))
        title = "核验通过" if row["ok"] else "失败或不完整"
        parts = [f"<section><h2>{name}</h2><p>{title}</p>"]
        if "report" in row:
            parts.append(f'<a href="{escape(row["report"])}">查看报告</a> · '
                         f'<a href="{escape(row["evidence"])}">证据 JSON</a>')
            if row["ok"]:
                for key, label in (("shared", "与基线共有"), ("added", "模型新增"),
                                   ("missing", "仅基线提出")):
                    parts.append(f"<h3>{label}</h3>{escape('、'.join(row[key]) or '无')}")
        else:
            parts.append(f'<p>{escape(row["error"])}</p>')
        cards.append("".join(parts) + "</section>")
    return f"""<!doctype html><html lang="zh-CN"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'">
<title>板相 · 模型对照</title><style>{_CSS}</style>
<body><main><header><h1>模型对照</h1>
<p>以 rule 为基线，比较一致图形和冲突项。差异需人工复核，核验通过仅代表结果可重放。</p>
</header>{''.join(cards)}</main></body></html>"""
