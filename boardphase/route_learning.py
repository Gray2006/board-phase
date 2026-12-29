"""Opt-in KiCad single-pair retry. History may reorder only two approved values."""

import json
import math
from pathlib import Path

from . import kicad, router
from .board_context import hash_json, read_artifact
from .cgk_bridge import _learn


def _read(folder, name):
    return read_artifact(folder / (name + ".json"))[0]


def _same(a, b):
    return {k: v for k, v in a.items() if k != "date"} == {
        k: v for k, v in b.items() if k != "date"
    }


def _rejection(folder):
    before = _read(folder, "before")
    trial = _read(folder, "trial-1")
    restored = _read(folder, "rollback-1")
    final = _read(folder, "final")
    delta = router._bag(trial["violations"]) - router._bag(before["violations"])
    reasons = sorted({json.loads(r)["type"] for r in delta})
    if not _same(before, restored) or not _same(final, before):
        raise ValueError("历史回滚记录不一致")
    return reasons


def _comparison(folder, profile):
    first, second = folder / "run-1", folder / "run-2"
    a, b = (_read(d, "routing") for d in (first, second))
    before = _read(first, "before")
    final = _read(second, "final")
    gap_mode = profile.get("parameter") == "gap"
    reason = "clearance" if gap_mode else "track_width"
    if not (
        a["rolled_back"] == b["accepted"] == 1
        and len(a["attempts"]) == len(b["attempts"]) == 1
        and a["board_sha256"] == a["original_sha256"] == b["original_sha256"]
        and _rejection(first) == [reason]
        and _same(before, _read(second, "before"))
        and _same(final, _read(second, "trial-1"))
        and len(before["unconnected_items"]) == 1
        and router._improved(before, final, before["unconnected_items"][0])
    ):
        raise ValueError("缺少可复核的失败与成功对照")
    x, y = a["attempts"][0], b["attempts"][0]
    widths = [x["width_mm"], y["width_mm"]]
    gaps = [a["gap_mm"], b["gap_mm"]]
    values = gaps if gap_mode else widths
    if not (
        x["pads"] == y["pads"]
        and x["net"] == y["net"] == profile["net"]
        and widths == profile["widths"]
        and gaps == profile["gaps"]
        and a["engine_version"] == b["engine_version"] == profile["version"]
    ):
        raise ValueError("对照条件不一致")
    filename = Path(final["source"]).name
    if not filename.endswith(".kicad_pcb") or filename != final["source"]:
        raise ValueError("历史板文件名无效")
    candidate = second / "candidate" / filename
    if (
        not candidate.resolve().is_relative_to(second.resolve())
        or candidate.is_symlink()
    ):
        raise ValueError("历史工程路径异常")
    manifest = kicad._manifest(candidate)
    if (
        any(
            manifest.get(candidate.with_suffix(ext).name) != digest
            for ext, digest in profile["rules"].items()
        )
        or manifest.get(filename) != b["board_sha256"]
    ):
        raise ValueError("历史候选已变化")
    label = "搜索间距" if gap_mode else "线宽"
    key = hash_json(profile)
    return dict(
        claim=f"规则组 {key} 的历史试验中，{label} {values[0]} mm 触发 {reason} 并回滚，{values[1]} mm 补线通过复检。",
        preferred=values[1],
        scope="one_pair_observation_only",
        source_record=dict(
            kind=reason + "_rollback",
            sha256=hash_json(
                [a, before, _read(first, "trial-1"), _read(first, "rollback-1")]
            ),
            width=widths[0],
            gap=gaps[0],
            vias=x["vias"],
            cause=reason,
        ),
        engine_record=dict(
            kind="accepted_reopened_candidate",
            sha256=hash_json([b, final]),
            width=widths[1],
            gap=gaps[1],
            vias=y["vias"],
            remaining=0,
        ),
    )


def _verified(folder, profile):
    return _learn(
        lambda: _comparison(folder, profile), "routing-" + profile["parameter"]
    )


def _recall(root, profile):
    paths = [
        p
        for p in root.glob("review-*/routing/experience.json")
        if p.is_file() and not p.is_symlink()
    ]
    for path in sorted(paths, key=lambda p: p.stat().st_mtime_ns, reverse=True)[:50]:
        if not path.resolve().is_relative_to(root.resolve()):
            continue
        try:
            row = read_artifact(path)[0]
            if row["profile"] != profile:
                continue
            learned = _verified(path.parent, profile)
            if learned["receipt_id"] == row["receipt_id"]:
                return learned
        except (
            OSError,
            ValueError,
            RuntimeError,
            KeyError,
            TypeError,
            IndexError,
            AttributeError,
        ):
            continue
    return None


def adaptive(
    snapshot, root, folder, engine, fallback_width=None, fallback_gap=None, **settings
):
    source = snapshot.source
    if len(settings.get("selected", [])) != 1:
        raise ValueError("请选择单个网络")
    (net,) = settings["selected"]
    pads = [p for p in snapshot.board.records if p["kind"] == "pad" and p["net"] == net]
    if snapshot.board.engine != "kicad" or len(pads) != 2 or settings.get("widths"):
        raise ValueError("经验试布限 KiCad 单个双焊盘网络")
    if (fallback_width is None) == (fallback_gap is None):
        raise ValueError("一次仅允许一个备用参数")
    parameter = "gap" if fallback_gap is not None else "width"
    reason = "clearance" if fallback_gap is not None else "track_width"
    fallback = fallback_gap if fallback_gap is not None else fallback_width
    settings.setdefault("gap", 0.2)
    settings.setdefault("width", 0.2)
    primary = settings[parameter]
    if not (math.isfinite(fallback) and 0.05 <= primary < fallback <= 2):
        raise ValueError("备用值必须大于首选值且不超过 2 mm")
    folder.mkdir()
    engine = engine or "kicad-cli"
    if Path(engine).is_file():
        engine = str(Path(engine).resolve())
    version = kicad._run(engine, ["version"], folder, 15).stdout.strip()
    profile = dict(
        net=net,
        version=version,
        pad_layers=sorted([sorted(p["copper_layers"]) for p in pads]),
        parameter=parameter,
        widths=[
            settings["width"],
            fallback_width if fallback_width is not None else settings["width"],
        ],
        gaps=[
            settings["gap"],
            fallback_gap if fallback_gap is not None else settings["gap"],
        ],
        layers=list(snapshot.board.order),
        policy={
            k: v for k, v in settings.items() if k not in ("width", "gap", "selected")
        },
        rules={
            suffix: snapshot.manifest.get(source.with_suffix(suffix).name)
            for suffix in (".kicad_pro", ".kicad_dru")
        },
    )
    prior = _recall(root, profile) if all(profile["rules"].values()) else None
    choices = [primary, fallback]
    if prior and prior["preferred"] == fallback:
        choices.reverse()
    log = dict(profile=profile, origin=prior["receipt_id"] if prior else None, runs=[])
    for index, size in enumerate(choices, 1):
        snapshot.check()
        run = folder / f"run-{index}"
        result = router.route(source, run, engine, **{**settings, parameter: size})
        snapshot.check()
        reasons = _rejection(run) if result["rolled_back"] else []
        log["runs"].append(
            dict(
                width=size if parameter == "width" else settings["width"],
                gap=size if parameter == "gap" else settings["gap"],
                vias=sum(a.get("vias", 0) for a in result["attempts"]),
                accepted=result["accepted"],
                rollback=result["rolled_back"],
                new_violations=reasons,
            )
        )
        if index == 1 and choices[0] != primary and not result["accepted"]:
            continue
        if reasons != [reason] or size >= fallback or result["accepted"]:
            break
    if (
        index == 2
        and result["accepted"]
        and choices[0] == primary
        and all(profile["rules"].values())
    ):
        try:
            proof = _verified(folder, profile)
            kicad.write_json_new(
                folder / "experience.json",
                dict(
                    profile=profile,
                    receipt_id=proof["receipt_id"],
                    claim=proof["claim"],
                ),
            )
            log["learned"] = proof["receipt_id"]
        except (ValueError, RuntimeError, ImportError, OSError) as exc:
            log["error"] = str(exc)
    kicad.write_json_new(folder / "decision.json", log)
    if result["candidate"]:
        result["candidate"] = f"run-{index}/" + result["candidate"]
    result["rolled_back"] = sum(r["rollback"] for r in log["runs"])
    result["decision"] = log
    return result
