"""Offline KiCad 10 CM5 Minima regression. See docs/v3.0.0/SIX_LAYER.md."""

import argparse
import hashlib
import json
import re
from collections import Counter
from pathlib import Path

from shapely import LineString, Point, Polygon, union_all
from boardphase import kicad, router
from boardphase.physical import Physical

MANIFEST = "fb869435821c58a19ecd0c8a39da6322931489699579c2b1668c43f2727a3897"
NET = "/CM5/PWM"
LAYERS = ["F.Cu", "In2.Cu", "B.Cu"]
STACK = ["F.Cu", "In1.Cu", "In2.Cu", "In3.Cu", "In4.Cu", "B.Cu"]
RULE = """(version 1)
(rule "controlled" (condition "A.NetName == '/CM5/PWM'") (constraint track_width (min 0.35mm)))
"""


def require(condition, message):
    if not condition:
        raise ValueError(message)


def read(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def same(a, b):
    return {k: v for k, v in a.items() if k != "date"} == {
        k: v for k, v in b.items() if k != "date"
    }


def counts(report):
    return dict(
        violations=len(report["violations"]),
        errors=Counter(
            x["type"] for x in report["violations"] if x["severity"] == "error"
        ),
        parity=len(report["schematic_parity"]),
        open=len(report["unconnected_items"]),
    )


def cut(raw):
    removed = Counter()

    def replace(match):
        if b"(net 77)" not in match[0]:
            return match[0]
        removed[match[1].decode()] += 1
        return b""

    data = re.sub(rb"(?ms)^\t\((segment|via)\n.*?^\t\)\n", replace, raw)
    require(removed["via"] and removed["segment"], "目标网络格式异常")
    return data, removed


def reference_gap(lines, plane, centers):
    # Fixture-specific inspection radius, not an electrical clearance rule.
    neighborhoods = union_all([Point(pt).buffer(0.5) for pt in centers])
    return lines.difference(plane).difference(neighborhoods).length


def copper(board, out, engine):
    # KiCad rewrites the board on save. Only save a disposable inspection copy.
    snapshot = kicad._copy_project(board, out / "refilled", kicad._manifest(board))
    kicad._run(
        engine,
        [
            "pcb",
            "drc",
            "--refill-zones",
            "--save-board",
            "--format",
            "json",
            "-o",
            str(out / "refill.json"),
            snapshot.name,
        ],
        snapshot.parent,
        120,
        (0,),
    )
    pcb = Physical("kicad", snapshot)
    require(pcb.order == STACK, "层叠不匹配")
    traces = [r for r in pcb.records if r["net"] == NET and r["kind"] == "trace"]
    vias = [r for r in pcb.records if r["net"] == NET and r["kind"] == "via"]
    layers = Counter(r["copper_layers"][0] for r in traces)
    require(
        set(layers) == set(LAYERS)
        and len(vias) == 2
        and all(r["subtype"] == "through" and r["span_layers"] == STACK for r in vias),
        "走线或换层异常",
    )
    lines = union_all(
        [
            LineString([r["start_mm"], r["end_mm"]])
            for r in traces
            if r["copper_layers"] == ["In2.Cu"]
        ]
    )
    fills = Counter()
    ground = []
    repaired = 0
    for layer, net, points in pcb.filled:
        if net != "GND":
            continue
        poly = Polygon(points)
        if not poly.is_valid:
            # KiCad links holes to outlines by zero-width cuts.
            poly = poly.buffer(0)
            repaired += 1
        if poly.area > 0:
            fills[layer] += 1
            if layer == "In1.Cu":
                ground.append(poly)
    require(
        all(fills[layer] for layer in ("In1.Cu", "In2.Cu", "In4.Cu")), "重铺后缺少地铜"
    )
    plane = union_all(ground)
    covered = lines.intersection(plane).length
    residual = reference_gap(lines, plane, [v["center_mm"] for v in vias])
    require(residual < 1e-6, "过孔邻域外出现参考地铜缺口")
    require(covered > 0, "In2 下方未检出 In1 地铜")
    return dict(
        tracks=layers,
        through_vias=len(vias),
        ground_polygons=fills,
        normalized_ground_polygons=repaired,
        gap_outside_via_neighborhood_mm=round(residual, 6),
        in2_mm=round(lines.length, 4),
        in1_projected_ground_mm=round(covered, 4),
        uncovered_mm=round(lines.length - covered, 4),
    )


def verify(project, out, engine="kicad-cli"):
    root = Path(project).resolve(strict=True)
    source = root / "CM5_MINIMA_3.kicad_pcb"
    out = Path(out).resolve()
    require(not out.is_relative_to(root), "输出须在工程外")
    manifest = kicad._manifest(source)
    require(
        hashlib.sha256(json.dumps(manifest, sort_keys=True).encode()).hexdigest()
        == MANIFEST,
        "工程版本或内容不匹配",
    )
    out.mkdir(parents=True)
    baseline = kicad._copy_project(source, out / "baseline", manifest)
    require(kicad._manifest(baseline) == manifest, "工程副本变化")
    original = router._check(baseline, out / "baseline.json", engine)
    require(not original["unconnected_items"], "原板存在未连接")
    data, removed = cut(baseline.read_bytes())
    summary = dict(
        project="CM5 Minima",
        license="CERN-OHL-S-2.0",
        manifest_sha256=MANIFEST,
        pcb_sha256=manifest[source.name],
        engine=original["kicad_version"],
        net=NET,
        removed=removed,
        baseline=counts(original),
    )
    for label in ("route", "rollback"):
        folder = out / label
        board = kicad._copy_project(baseline, folder / "input", manifest)
        board.write_bytes(data)
        if label == "rollback":
            board.with_suffix(".kicad_dru").write_text(RULE, encoding="utf-8")
        before_files = kicad._manifest(board)
        run = folder / "run"
        result = router.route(
            board,
            run,
            engine,
            layers=LAYERS,
            width=0.13,
            gap=0.13,
            grid=0.1,
            selected=[NET],
            budget=1,
        )
        require(
            kicad._manifest(board) == before_files and result["before"] == 1,
            "输入发生变化或故障注入失败",
        )
        before, trial, final = [
            read(run / f"{name}.json") for name in ("before", "trial-1", "final")
        ]
        require(same(dict(before, unconnected_items=[]), original), "断线引入额外差异")
        summary[label] = dict(
            before=counts(before),
            trial=counts(trial),
            final=counts(final),
            sha256=result["board_sha256"],
        )
        if label == "route":
            require(
                result["accepted"] == 1
                and same(original, trial)
                and same(trial, final),
                "原生复检与原板不符",
            )
            candidate = run / result["candidate"]
            raw = candidate.read_bytes()
            require(
                raw.startswith(data[: data.rindex(b")")])
                and kicad._sha(candidate) == result["board_sha256"],
                "已有图元变化",
            )
            require(
                same(
                    router._check(candidate, folder / "reopen.json", engine), original
                ),
                "再次打开复检失败",
            )
            summary["refill"] = copper(candidate, folder, engine)
        else:
            failures = [
                v
                for v in trial["violations"]
                if v["type"] == "track_width" and "controlled" in v["description"]
            ]
            require(
                failures
                and not trial["unconnected_items"]
                and result["rolled_back"] == 1
                and not result["candidate"]
                and not (run / "candidate").exists(),
                "反例未拒绝",
            )
            require(
                same(before, read(run / "rollback-1.json"))
                and same(before, final)
                and result["board_sha256"] == before_files[board.name],
                "回滚证据不一致",
            )
            summary[label]["controlled_width_failures"] = len(failures)
    require(kicad._manifest(source) == manifest, "原工程变化")
    summary["original_manifest_unchanged"] = True
    kicad.write_json_new(out / "summary.json", summary)
    return summary


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--engine", default="kicad-cli")
    print(json.dumps(verify(**vars(parser.parse_args())), indent=2))
