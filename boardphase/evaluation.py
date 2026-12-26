"""两条独立评测路径，人工关键项和机器提取的拓扑事实绝不混算。"""
from __future__ import annotations

import json
from collections import Counter

from agh.hive import HiveConfig, run_hive_chain

from .corpus import Corpus, CorpusError
from .frames import BOARD_FRAMES, by_name
from .workers import BoardRuleWorker, read_closure


def metrics(tp: int, fp: int, fn: int) -> dict:
    def ratio(n, d):
        return round(n / d, 6) if d else None

    return dict(tp=tp, fp=fp, fn=fn, precision=ratio(tp, tp + fp),
                recall=ratio(tp, tp + fn), f1=ratio(2 * tp, 2 * tp + fp + fn))


def evaluate(corpus: Corpus, task: str = "human", provider=None, model=None) -> dict:
    labels = {}
    if task in ("single-device", "review-list"):
        if provider:
            raise CorpusError("结构基准仅评估闭合规则，请勿指定模型")
        labels = json.loads((corpus.root / "single-device.json").read_text(encoding="utf-8"))
        if not isinstance(labels, dict) or not labels or set(labels) - {e.id for e in corpus.entries}:
            raise CorpusError("结构标签与题库不匹配")
    complete = None
    totals = Counter()
    rows = []
    skipped = []
    seen = set()
    for entry in corpus.entries:
        if entry.id in seen:
            raise CorpusError(f"重复样本 {entry.id}")
        seen.add(entry.id)
        if task == "human":
            if not entry.labeled_by.strip() or not entry.key_items:
                skipped.append(entry.id)
                continue
            raw = entry.key_items
        else:
            if entry.id not in labels:
                skipped.append(entry.id)
                continue
            raw = labels[entry.id]
        if not isinstance(raw, list) or not all(isinstance(x, str) and x.strip() for x in raw):
            raise CorpusError(f"{entry.id} 标签格式错误")
        gold = {x.strip() for x in raw}
        path = (corpus.root / entry.id / "material.md").resolve()
        if not path.is_relative_to(corpus.root.resolve()):
            raise CorpusError("材料路径超出题库")
        material = path.read_text(encoding="utf-8")
        if not material.strip():
            raise CorpusError(f"{entry.id} 材料为空")
        if task in ("single-device", "review-list"):
            predicted = (set(single_device_nets(material)) if task == "review-list"
                         else set(read_closure(material, by_name("closure")).ground))
        else:
            workers = [BoardRuleWorker()]
            if provider:
                from .llm import build_completion, make_llm_arm

                if complete is None:
                    complete, model = build_completion(provider, model)
                workers, _ = make_llm_arm(complete, model=model)
            result = run_hive_chain(material, workers, frames=BOARD_FRAMES,
                                    cfg=HiveConfig(max_rounds=1))
            if result.failures or result.reads != len(BOARD_FRAMES):
                raise CorpusError(f"{entry.id} 读数不完整，停止评分")
            predicted = set(result.final.agreed_figure) | set(result.final.contested)
        totals.update(tp=len(gold & predicted), fp=len(predicted - gold),
                      fn=len(gold - predicted))
        rows.append(dict(id=entry.id, hits=sorted(gold & predicted),
                         extra=sorted(predicted - gold), missed=sorted(gold - predicted)))
    return dict(task=task, provider=provider or "rule", model=model or "",
                evaluated=len(rows), skipped=skipped, boards=rows,
                micro=metrics(totals["tp"], totals["fp"], totals["fn"]))


def single_device_nets(material: str) -> list[str]:
    """工程复核附表。按独立器件计数，包含电源，保留原有五视角语义。"""
    from .workers import parse

    devices = {}
    for part, _, net in parse(material).edges:
        devices.setdefault(net, set()).add(part)
    return sorted(net for net, parts in devices.items() if len(parts) == 1)
