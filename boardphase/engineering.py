"""Plan bounded engineering work from evidence, never from executable model output."""

from collections import Counter
from pathlib import Path

from . import kicad
from .board_context import hash_json, read_artifact
from .workbench import inspect_board, try_copy, route_copy


def schedule(required, dependencies):
    """Ask the local kernel for a short plan; check the returned capabilities."""
    try:
        from agh_cgk.composition import Contract, plans
    except ImportError:
        steps = tuple(dependencies)
        planner = "boardphase"
    else:
        contracts = {
            name: Contract(frozenset(needs), frozenset([name]))
            for name, needs in dependencies.items()
        }
        steps = next(plans(contracts, frozenset(), frozenset(required)), ())
        planner = "agh-cgk"
    seen = set()
    for step in steps:
        if step not in dependencies or step in seen or not dependencies[step] <= seen:
            raise ValueError("计划包含未知、重复或缺少前置证据的操作")
        seen.add(step)
    if not required <= seen:
        raise ValueError("无法为目标构造完整计划")
    return planner, steps


def plan(snap, *, repair=False, route_net=None, learn=False):
    snap.check()
    if snap.candidate or snap.facts["issues"] is None:
        raise ValueError("需要原板的原生检查证据")
    if route_net is not None and not route_net.strip():
        raise ValueError("请指定网络")
    kc = snap.board.engine == "kicad"
    if learn and kc:
        raise ValueError("连接学习目前需要嘉立创原理图网表")
    folder = snap.report.parent
    evidence = folder / ("native.json" if kc else "check/evidence.bs.json")
    raw, digest = read_artifact(evidence)
    if kc:
        from .repair import plans as repairs
        from .physical import Physical

        Physical("kicad", snap.source, evidence=evidence)
        targets = [
            {"kind": r["kind"], "object": r["uuid"], "rule": r["rule"]}
            for r in repairs(raw)
        ]
    else:
        from .physical import Physical
        from .board_topology import BoardTopology

        BoardTopology(evidence)
        verified = Physical(
            "easyeda",
            snap.source,
            native=folder / "check/native",
            receipt=folder / "check/capture-receipt.json",
        )
        targets = [
            {"kind": "width_review", "rule": r["rule"], "object": r["object_ids"]}
            for r in verified.findings
            if r["rule"] == "Track Error" and not r["excluded"]
        ]
    research = snap.facts["research"]
    graph = research["circuit"]
    needs = {"connectivity": set(), "native_findings": {"connectivity"}}
    if graph["power"] or snap.facts["layout"] or snap.facts["gaps"]:
        needs["supply_return"] = {"connectivity"}
    if graph["buses"] or research.get("interfaces"):
        needs["interfaces"] = {"connectivity"}
    if research["chips"] or research["unknown"]:
        needs["manual_evidence"] = {"connectivity"}
    if learn:
        needs["learn_connections"] = {"native_findings"}
    blocked = []
    review = set(needs)
    if repair:
        if targets:
            needs["compare_repairs"] = review
        else:
            blocked.append("未发现受支持的原生试修项")
    if route_net:
        pads = [
            r
            for r in snap.board.records
            if r["kind"] == "pad" and r["net"] == route_net
        ]
        if len(pads) < 2 or (not kc and len(pads) != 2):
            blocked.append("目标网络焊盘数不受支持")
        else:
            needs["route_copy"] = review
    needs["handoff"] = set(needs)
    planner, steps = schedule({"handoff"}, needs)
    return dict(
        planner=planner,
        steps=list(steps),
        blocked=blocked,
        targets=targets,
        source=hash_json(snap.manifest),
        evidence_sha256=digest,
        route_net=route_net,
        questions=graph["questions"],
        ignored_graphics_and_stitching=research.get(
            "ignored_graphics_and_stitching", {}
        ),
        whole_board_verified=False,
    )


def execute(
    snap,
    root,
    *,
    engine=None,
    repair=False,
    route_net=None,
    learn=False,
    route_options=None,
):
    """Use separate candidates for each branch. Never promote a candidate to source."""
    outline = plan(snap, repair=repair, route_net=route_net, learn=learn)
    research = snap.facts["research"]
    graph = research["circuit"]
    folder = snap.report.parent
    options = dict(route_options or {})
    if options.keys() - {
        "width",
        "fallback_width",
        "fallback_gap",
        "gap",
        "grid",
        "layers",
        "vias",
        "budget",
    }:
        raise ValueError("未知布线参数")
    if "fallback_gap" in options and (
        "fallback_width" in options or not route_net or snap.board.engine != "kicad"
    ):
        raise ValueError("备用间距仅适用于指定 KiCad 网络且不能同时设置备用线宽")
    if "fallback_width" in options and (
        not route_net or "width" not in options or snap.board.engine != "kicad"
    ):
        raise ValueError("备用线宽需要 KiCad 网络和首选线宽")
    result = {
        "schema": "boardphase.engineering/1",
        **outline,
        "completed": {},
        "candidates": [],
    }
    kicad.write_json_new(folder / "plan.json", outline)
    outputs = result["completed"]
    steps = iter(outline["steps"])
    for step in steps:
        snap.check()
        if step == "connectivity":
            outputs[step] = {k: graph[k] for k in ("summary", "modules", "links")}
        elif step == "native_findings":
            outputs[step] = dict(Counter(rule for rule, _ in snap.facts["issues"]))
        elif step == "interfaces":
            outputs[step] = dict(
                buses=graph["buses"], hypotheses=research.get("interfaces", [])
            )
        elif step == "supply_return":
            outputs[step] = dict(
                rails=graph["power"],
                layout=snap.facts["layout"],
                gaps=snap.facts["gaps"],
            )
        elif step == "manual_evidence":
            outputs[step] = dict(
                missing=research["unknown"],
                errors=research["manual_errors"],
                citations=[
                    {
                        k: chip[k]
                        for k in ("ref", "part", "manual", "checks", "passages")
                    }
                    for chip in research["chips"]
                ],
            )
        elif step == "learn_connections" and learn:
            from .cgk_local import feedback

            outputs[step] = feedback(root, snap)
        elif step == "compare_repairs" and repair:
            try:
                summary, candidates = try_copy(snap, root, engine)
            except (OSError, ValueError, RuntimeError) as exc:
                snap.check()
                result["blocked"].append(f"停止试修，未接受副本 · {exc}")
                result["stopped_at"] = step
                result["skipped"] = list(steps)
                break
            outputs[step] = summary
            result["candidates"].extend(str(c.candidate) for c in candidates)
            if not candidates:
                result["blocked"].append("试修没有产生通过复核的推荐副本")
        elif step == "route_copy" and route_net:
            try:
                routed, dest, candidate = route_copy(
                    snap, root, engine, selected=[route_net], **options
                )
            except (OSError, ValueError, RuntimeError) as exc:
                snap.check()
                result["blocked"].append(f"停止布线，未接受副本 · {exc}")
                result["stopped_at"] = step
                result["skipped"] = list(steps)
                break
            outputs[step] = dict(
                report=str(dest),
                accepted=routed["accepted"],
                remaining=routed["remaining"],
                rollbacks=routed["rolled_back"],
            )
            if candidate:
                result["candidates"].append(str(candidate.candidate))
            else:
                result["blocked"].append("没有可保留的布线副本")
        elif step == "handoff":
            outputs[step] = "候选相互独立，须人工复核。未修改原工程。"
        else:
            raise ValueError("未授权操作")
        snap.check()
        kicad.write_json_new(
            folder / f"step-{step}.json",
            outputs[step]
            if isinstance(outputs[step], dict)
            else {"message": outputs[step]},
        )
    snap.check()
    kicad.write_json_new(folder / "engineering.json", result)
    return result


def run(args):
    root = Path(args.out)
    snap = inspect_board(
        args.board,
        root,
        intent=args.intent,
        native=True,
        engine=args.engine,
        manuals=args.manuals,
        fetch=args.fetch,
    )
    options = {"width": args.width, "gap": args.gap}
    if args.fallback_gap is not None:
        options["fallback_gap"] = args.fallback_gap
    if args.fallback_width is not None:
        options["fallback_width"] = args.fallback_width
    result = execute(
        snap,
        root,
        engine=args.engine,
        repair=args.repair,
        route_net=args.route_net,
        learn=args.learn_connections,
        route_options=options,
    )
    return {
        "report": str(snap.report.parent / "engineering.json"),
        **{
            k: result[k]
            for k in (
                "planner",
                "steps",
                "blocked",
                "questions",
                "candidates",
                "whole_board_verified",
            )
        },
    }


def desktop_review(snapshot, root):
    """Run the read-only plan on the already captured evidence."""
    result = execute(snapshot, root)
    labels = {
        "connectivity": "连接关系",
        "native_findings": "原生判词",
        "supply_return": "电源与回流",
        "interfaces": "接口假设",
        "manual_evidence": "手册证据",
        "handoff": "人工复核",
    }
    lines = [result["planner"] + " · " + " → ".join(labels[s] for s in result["steps"])]
    if result["targets"]:
        lines.append(f"发现 {len(result['targets'])} 个待复核的试修目标，请先预览。")
    missing = result["completed"].get("manual_evidence", {}).get("missing", [])
    if missing:
        lines.append("缺少手册证据 · " + "、".join(missing[:6]))
    if result["ignored_graphics_and_stitching"]:
        lines.append("已从功能推断排除重复图形或缝合孔位号，详见 engineering.json。")
    snapshot.facts["plan_summary"] = "\n".join(lines)
    return snapshot
