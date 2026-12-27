"""Before/after comparison for separately collected EasyEDA evidence packages."""
from __future__ import annotations

import re
from collections import defaultdict
from typing import Any

from .review import make_review
from .verify import verify_evidence


def compare_imported(before: dict[str, Any], after: dict[str, Any]) -> dict:
    """Compare observed records, never certify an engineering fix.

    EasyEDA imports currently do not attest the engine version, rules, freshness,
    or exact relationship to the project. Repeated identical reports may be stale.
    """
    if not before.get("project") or before.get("project") != after.get("project"):
        raise ValueError("前后工程名不一致")
    reviews = []
    source_hashes = []
    for ev in (before, after):
        if not verify_evidence(ev).ok:
            raise ValueError("证据核验失败")
        review = make_review(ev)
        coverage = review["coverage"]
        if any(coverage[k] != "declared_complete" for k in ("drc", "pcb_drc", "schematic_drc")):
            raise ValueError("前后两次 PCB 与原理图 DRC 都必须完整")
        if any(r["level"] == "incomplete_drc" for r in review["items"]):
            raise ValueError("存在未关联的 DRC 判词，无法复检")
        reviews.append(review)
        hashes = sorted(r.get("source_sha256", "") for r in ev["diagnosis"]["drc"]["reports"])
        if any(not re.fullmatch(r"[0-9a-f]{64}", h) for h in hashes):
            raise ValueError("报告缺少原始导入摘要")
        source_hashes.append(hashes)
    old, new = defaultdict(list), defaultdict(list)
    untracked = {"before": [], "after": []}
    for label, review, bucket in (("before", reviews[0], old), ("after", reviews[1], new)):
        for item in review["items"]:
            if item["level"] != "reported_drc":
                continue
            location = item.get("location", {})
            objects = location.get("objects" if item["source"] == "pcb" else "primitives", [])
            if not objects or any(not o.get("id") for o in objects):
                untracked[label].append(item)
                continue
            identity = (item["source"], item["title"], item["severity"],
                        tuple(sorted((o["id"], o.get("sheet", "")) for o in objects)))
            bucket[identity].append(item)
    cleared, added, persisted = [], [], []
    for key in sorted(old.keys() | new.keys()):
        a, b = old[key], new[key]
        n = min(len(a), len(b))
        cleared.extend(a[n:])
        added.extend(b[n:])
        persisted.extend(b[:n])
    return {"schema": "boardphase.imported-recheck/1", "project": before["project"],
            "before_material_sha256": before["material_sha256"],
            "after_material_sha256": after["material_sha256"],
            "before_report_hashes": source_hashes[0], "after_report_hashes": source_hashes[1],
            "identical_report_hashes": source_hashes[0] == source_hashes[1],
            "no_longer_reported": cleared, "newly_reported": added, "still_reported": persisted,
            "untracked": untracked, "before_coverage": reviews[0]["coverage"],
            "after_coverage": reviews[1]["coverage"],
            "status": "imported_observations_only",
            "limits": "只比较导入判词，不验证报告是否最新或规则配置相同。需在同一编辑器和规则下重新采集，人工确认未追踪项；不能据此认证修改已生效。"}
