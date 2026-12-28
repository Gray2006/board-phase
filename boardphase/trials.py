"""Compare independently checked copies, never combine patches."""
import json
from . import eda_repair, repair
from .engine import _manifest_of
from .kicad import _manifest, write_json_new
from .repair_report import write_report


def choose(rows):
    eligible = [r for r in rows if r["accepted"] and r["remaining"] < r["baseline"]]
    if not eligible:
        return []
    def rank(row):
        return row["remaining"], row["rollbacks"], row["accepted"]
    best = min(map(rank, eligible))
    return [r["strategy"] for r in eligible if rank(r) == best]


def run(board, out, engine=None, budget=1):
    if type(budget) is not int or not 1 <= budget <= 8:
        raise ValueError("单方案预算必须在 1 到 8 之间")
    kc = board.suffix == ".kicad_pcb"
    src = board.resolve() if kc else _manifest_of(board)
    if out.resolve().is_relative_to(src.parent):
        raise ValueError("试修输出必须在工程目录外")
    def manifest():
        return _manifest(src) if kc else eda_repair._files(src.parent)
    original = manifest()
    out.mkdir(parents=True,exist_ok=False)
    rows = []
    baseline = None
    for name in ("forward","reverse","minimal"):
        dest = out/name
        if manifest() != original:
            raise ValueError("工程已变化，终止比较")
        if kc:
            result = repair.repair(src,dest,engine or "kicad-cli",budget,reverse=name=="reverse",minimal=name=="minimal")
            start = json.loads((dest/"initial.json").read_text(encoding="utf-8"))
            if baseline is not None and not repair._guard(baseline,start)[0]:
                raise ValueError("各方案原生基线不同")
            baseline = start
            n = len(start["result"]["issues"])
            remaining = result["remaining_engine_observations"]
        else:
            result = eda_repair.easyeda_repair(src,dest,engine,budget,reverse=name=="reverse",minimal=name=="minimal")
            start = eda_repair._load(dest/"before")
            if baseline is not None:
                eda_repair._gate(baseline,start,[])
                eda_repair._gate(start,baseline,[])
            baseline = start
            n = result["pcb_observations_before"]
            remaining = result["pcb_observations_after"]
        write_report(dest)
        candidate = dest/result["candidate"]
        if manifest() != original:
            raise ValueError("原工程在试修期间变化")
        rows.append(dict(strategy=name,baseline=n,remaining=remaining,
                         accepted=result["accepted_count"],rollbacks=result["rolled_back_count"],
                         candidate=str(candidate.relative_to(out)),
                         digest=_manifest(candidate) if kc else eda_repair._files(candidate.parent)))
    distinct = any(row["digest"] != rows[0]["digest"] for row in rows[1:])
    for i, row in enumerate(rows):
        row["same_as"] = next((prev["strategy"] for prev in rows[:i]
                               if prev["digest"] == row["digest"]), None)
    for row in rows:
        candidate = out/row["candidate"]
        if row.pop("digest") != (_manifest(candidate) if kc else eda_repair._files(candidate.parent)):
            raise ValueError("候选文件变化，停止比较")
    summary = dict(trials=rows, distinct_files=distinct, recommended=choose(rows),
                   scope="相同原生基线，按剩余提示、回滚和采纳次数从少到多排序。并列保留，需人工复核。")
    write_json_new(out/"comparison.json",summary)
    return summary
