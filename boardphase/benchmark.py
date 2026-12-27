"""Reproducible, offline differential tests on copies of corpus graphs."""
from __future__ import annotations

import hashlib
import json
import random
import re
import sqlite3
from collections import Counter
from html import escape
from pathlib import Path

from .corpus import CorpusError, load_corpus
from .evaluation import metrics
from .drc import DrcError, load_any_result
from .frames import BOARD_FRAMES
from .html_report import _CSS
from .workers import BoardRuleWorker, parse

KINDS = ("signal", "device", "rewire", "power", "ground", "swap", "control")
POLICIES = ("two-views", "one-view", "views+degree", "degree", "edge-identity")


def rail(net):
    name = net.upper()
    if re.search(r"GND|GROUND|^VSS", name):
        return "ground"
    if re.match(r"^\+?(?:VCC|VDD|VBUS|VIN|VBAT|BAT|[0-9]+V|3V3|POWER)", name):
        return "power"
    return "signal"


def material(devices, edges):
    return "\n".join(["## L1 结构层 · 器件", *("- " + x for x in devices),
                      "## L1 结构层 · 连接", *(f"- {a}.{b} -> {n}" for a,b,n in edges)])


def mutations(edges, limit, seed):
    rng = random.Random(seed)
    nets = sorted({e[2] for e in edges})
    order = list(range(len(edges)))
    rng.shuffle(order)
    seen = set()
    counts = Counter()
    for i in order:
        a, b, net = edges[i]
        options = [(rail(net), (i,), None),
                   ("device", tuple(j for j,e in enumerate(edges) if e[0] == a), None)]
        choices = [n for n in nets if n != net and (a,b,n) not in edges]
        if choices:
            options.append(("rewire", (i,), (a,b,rng.choice(choices))))
        if counts["swap"] < limit:
            for j in order:
                x, y, other = edges[j]
                if x != a and other != net and (a,b,other) not in edges and (x,y,net) not in edges:
                    options.append(("swap", (i,j), [(a,b,other), (x,y,net)]))
                    break
        for kind, indices, replacement in options:
            if counts[kind] >= limit:
                continue
            removed = set(indices)
            changed = [e for j,e in enumerate(edges) if j not in removed]
            if replacement:
                changed.extend(replacement if kind == "swap" else [replacement])
            key = tuple(sorted(changed))
            if key in seen or key == tuple(sorted(edges)):
                continue
            seen.add(key)
            counts[kind] += 1
            yield kind, changed, [edges[j] for j in indices], replacement
        if all(counts[k] >= limit for k in KINDS[:-1]):
            break
    # Equivalent serializations exercise order sensitivity, not new boards.
    controls = set()
    for _ in range(limit * 3):
        shuffled = list(edges)
        rng.shuffle(shuffled)
        key = tuple(shuffled)
        if key not in controls and (shuffled != edges or len(edges) == 1):
            controls.add(key)
            yield "control", shuffled, [], None
        if len(controls) >= limit:
            break


def observe(devices, edges):
    text = material(sorted(devices), sorted(edges))
    worker = BoardRuleWorker()
    views = {}
    for frame in BOARD_FRAMES:
        reading = worker.read(text, frame)
        views[frame.name] = (set(reading.figure), set(reading.ground), set(reading.gaps))
    degrees = Counter((axis,e[axis]) for e in edges for axis in (0,2))
    return views, degrees, Counter(edges)


def signals(before, after):
    changes = [name for name in before[0] if before[0][name] != after[0][name]]
    degree = before[1] != after[1]
    # Exact connection records distinguish degree-preserving swaps. This is a
    # deterministic comparison of two snapshots, not a learned defect detector.
    identity = before[2] != after[2]
    return changes, dict(zip(POLICIES, (len(changes) >= 2, bool(changes),
                                      degree or bool(changes), degree, identity)))


def score(rows, policy):
    c = Counter(("t" if row["flags"][policy] == (row["kind"] != "control") else "f")
                + ("p" if row["flags"][policy] else "n") for row in rows)
    negatives = c["fp"] + c["tn"]
    return dict(policy=policy, **metrics(c["tp"], c["fp"], c["fn"]), tn=c["tn"],
                fpr=round(c["fp"]/negatives, 6) if negatives else None)


def select(groups, current):
    # Never consult the test split during selection.
    def rank(row):
        return (row["f1"] or 0, -row["fp"])
    train = groups["train"]
    ceiling = next(row["fp"] for row in train if row["policy"] == current)
    candidate = max((row for row in train if row["fp"] <= ceiling), key=rank)["policy"]
    valid = {s["policy"]: s for s in groups["validation"]}
    old, new = valid[current], valid[candidate]
    accept = (new["f1"] or 0) > (old["f1"] or 0) and new["fp"] <= old["fp"]
    return candidate, candidate if accept else current


def record(root, fingerprint, groups, rollback=False):
    db = sqlite3.connect(root / "history.sqlite")
    try:
        with db:
            db.execute("CREATE TABLE IF NOT EXISTS runs(id INTEGER PRIMARY KEY, dataset TEXT, "
                       "previous TEXT, candidate TEXT, active TEXT, action TEXT, scores TEXT)")
            db.execute("BEGIN IMMEDIATE")
            last = db.execute("SELECT previous, active FROM runs WHERE dataset=? "
                              "ORDER BY id DESC LIMIT 1", (fingerprint,)).fetchone()
            old = last[1] if last else POLICIES[0]
            if rollback:
                chosen = db.execute("SELECT previous FROM runs WHERE dataset=? AND action='promote' "
                                    "ORDER BY id DESC LIMIT 1", (fingerprint,)).fetchone()
                if not chosen or old == chosen[0]:
                    raise ValueError("当前数据集没有可回滚的策略")
                candidate = active = chosen[0]
                action = "rollback"
            else:
                candidate, active = select(groups, old)
                action = "promote" if old != active else "retain"
            db.execute("INSERT INTO runs(dataset,previous,candidate,active,action,scores) "
                       "VALUES(?,?,?,?,?,?)", (fingerprint,old,candidate,active,action,json.dumps(groups)))
            return dict(previous=old, candidate=candidate, active=active, action=action)
    finally:
        db.close()


def benchmark(corpus, limit, out, rollback=False):
    if not 1 <= limit <= 100:
        raise ValueError("每类样本上限为 1 至 100")
    boards = {}
    references = {}
    graphs = set()
    for entry in corpus.entries:
        path = (corpus.root / entry.id / "material.md").resolve()
        if not path.is_relative_to(corpus.root.resolve()):
            raise ValueError("材料路径超出题库")
        parsed = parse(path.read_text(encoding="utf-8"))
        reports = [load_any_result(f) for f in sorted(path.parent.glob("drc-*.json"))]
        if reports:
            count = sum(r.total_count for r in reports)
            references[entry.id] = dict(files=len(reports), engine=count,
                                        snapshot=len(parsed.findings),
                                        complete=all(r.complete for r in reports))
            if not all(r.complete for r in reports) or count != len(parsed.findings):
                raise ValueError(f"{entry.id} DRC 不完整或快照条数不匹配")
        edges = sorted(parsed.edges)
        if not edges or entry.id in boards:
            raise ValueError(f"{entry.id} 缺少连接或样本重复")
        graph = tuple(edges)
        if graph in graphs:
            raise ValueError(f"{entry.id} 连接图重复，拒绝跨组泄漏")
        graphs.add(graph)
        boards[entry.id] = (sorted(parsed.devices), edges)
    if len(boards) < 3:
        raise ValueError("至少需要三个独立工程")
    ids = sorted(boards, key=lambda x: hashlib.sha256(x.encode()).digest())
    n = max(1,len(ids)//5)
    splits = {key: "test" if i<n else "validation" if i<2*n else "train"
              for i,key in enumerate(ids)}
    fingerprint = hashlib.sha256(json.dumps([3,limit,boards],sort_keys=True).encode()).hexdigest()
    rows = []
    for key in ids:
        devices, edges = boards[key]
        before = observe(devices, edges)
        for kind, changed, removed, added in mutations(edges, limit, key):
            changes, flags = signals(before, observe(devices, changed))
            restored = list(changed)
            if added:
                for edge in (added if kind == "swap" else [added]):
                    restored.remove(edge)
            restored.extend(removed)
            if sorted(restored) != edges:
                raise ValueError(f"{key} 变异不可逆")
            rows.append(dict(board=key, split=splits[key], kind=kind, removed=removed,
                             added=added, views=changes, flags=flags))
    groups = {}
    for split in ("train", "validation", "test"):
        subset = [r for r in rows if r["split"] == split]
        if not any(r["kind"] == "control" for r in subset):
            raise ValueError("缺少对照组")
        groups[split] = [score(subset,p) for p in POLICIES]
    out.mkdir(parents=True, exist_ok=True)
    state = record(out,fingerprint,groups,rollback)
    errors = [r for r in rows if r["split"] == "test"
              and r["flags"][state["active"]] != (r["kind"] != "control")]
    result = dict(drc=references, errors=Counter(r["kind"] for r in errors), dataset=fingerprint, splits=splits, counts=Counter(r["kind"] for r in rows),
                  scores=groups, state=state, cases=rows)
    (out/"results.json").write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding="utf-8")
    (out/"index.html").write_text(render(result),encoding="utf-8")
    return result


def render(result):
    def percent(v):
        return "—" if v is None else f"{v:.1%}"
    cards = []
    for row in sorted(result["scores"]["test"],key=lambda x: -(x["f1"] or 0)):
        rows = "".join(f"<p>{name}　{percent(row[k])}</p>" for name,k in
                       [("精确率","precision"),("召回率","recall"),("误报率","fpr")])
        cards.append(f"""<section><h2>{escape(row['policy'])}</h2>
        F1 {percent(row['f1'])}<meter min="0" max="1" value="{row['f1'] or 0}"></meter>
        {rows}TP {row['tp']} · FP {row['fp']} · FN {row['fn']} · TN {row['tn']}</section>""")
    state = result["state"]
    errors = "、".join(f"{k} {v}" for k,v in result["errors"].items()) or "无"
    return f"""<!doctype html><html lang="zh-CN"><meta charset="utf-8">
    <meta name="viewport" content="width=device-width,initial-scale=1">
    <title>板相 · 差异评测</title><style>{_CSS}</style><main><header>
    <h1>留出工程 · 结构变化检出</h1>{len(result['splits'])} 块板 / 全部 {len(result['cases'])} 个场景
    <p>当前策略 {escape(state['active'])} · {escape(state['action'])}</p></header>
    <section class="notice">仅衡量相对已知基线的结构变化。未测电气正确性或 AI 准确率。
    对照组只改变连接记录顺序。degree 比较器件和网络度数；edge-identity
    直接比较连接记录多重集合，是已知基线的确定性参照，不代表 AI 诊断能力。</section>
    <section>当前策略误判分布　{escape(errors)}</section>
    {''.join(cards)}</main></html>"""


def compare_files(before_path, after_path, root):
    """Apply the latest accepted policy to two previously exported material files."""
    db_path = root / "history.sqlite"
    if not db_path.is_file():
        raise ValueError("请先在同一输出目录运行 bs benchmark")
    db = sqlite3.connect(db_path)
    try:
        row = db.execute("SELECT active FROM runs ORDER BY id DESC LIMIT 1").fetchone()
    finally:
        db.close()
    if not row or row[0] not in POLICIES:
        raise ValueError("没有可用的历史策略")
    inputs = []
    for path in (before_path, after_path):
        graph = parse(Path(path).read_text(encoding="utf-8"))
        if not graph.edges:
            raise ValueError("请使用包含连接记录的 material.md")
        inputs.append(graph)
    changes, flags = signals(*(observe(g.devices, g.edges) for g in inputs))
    a, b = [Counter(g.edges) for g in inputs]
    return dict(policy=row[0], alert=flags[row[0]], structural_change=flags["edge-identity"], views=changes,
                removed=sorted((a-b).elements()), added=sorted((b-a).elements()))


def command(args):
    from .report import fail
    try:
        if args.before or args.after:
            if not (args.before and args.after) or args.rollback:
                return fail("差异复核需要同时提供 --before 与 --after，不能同时回滚", 4)
            print(json.dumps(compare_files(args.before, args.after, Path(args.out)),
                             ensure_ascii=False, indent=2))
            return 0
        result = benchmark(load_corpus(args.manifest), args.limit, Path(args.out), args.rollback)
    except (ValueError, CorpusError, DrcError, OSError, sqlite3.Error) as exc:
        return fail(str(exc))
    print("场景", len(result["cases"]), dict(result["counts"]))
    print("策略", result["state"])
    print("留出集", next(x for x in result["scores"]["test"] if x["policy"] == result["state"]["active"]))
    print("报告", Path(args.out).resolve()/"index.html")
    return 0
