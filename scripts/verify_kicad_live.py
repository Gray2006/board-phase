"""Actual KiCad 10 integration benchmark on a disposable copy of a public RTC board.

Use a checkout of https://github.com/solar-cooker-UHasselt/kicad-adafruit-ds3231
at 8fbc5a9e655ebda5d5584384a06ec621eab71373, with its submodule and KiCad libraries.
No network, model, or original design editing occurs here.
"""
import argparse
import json
import re
import shutil
import tempfile
from pathlib import Path

from boardphase.kicad import collect, recheck, write_json_new

TRACK = "2ff86aa9-27c7-4889-95ea-a9e4ce14563d"


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--project", type=Path, required=True)
    p.add_argument("--engine", default="kicad-cli")
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--expanded", action="store_true", help="Additional deterministic multi-net cases")
    args = p.parse_args()
    source = args.project.resolve()
    args.out.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="bp-kicad-validation-") as temp:
        root = Path(temp) / "copy"
        shutil.copytree(source, root, ignore=shutil.ignore_patterns(".git", "*.kicad_prl", "*-backups"))
        board = root / "DS3231.kicad_pcb"
        original = board.read_bytes()
        raw = original.decode("utf-8")
        parts = re.findall(r"(?m)^\t\(segment\n(?:^\t\t.*\n)+^\t\)\n", raw)
        selected = [s for s in parts if TRACK in s]
        if len(selected) != 1:
            raise RuntimeError("Pinned test track missing or duplicated")
        track = selected[0]
        cases = {
            "disconnect": "",
            "narrow": track.replace("(width 0.4064)", "(width 0.0001)"),
            "wrong-net-record": track.replace('(net "/32KHZ")', '(net "GND")'),
        }
        if any(v == track for v in cases.values()):
            raise RuntimeError("Unexpected source board format")
        baseline = collect(board, args.engine)
        write_json_new(args.out / "baseline.json", baseline)
        summary = {"engine": baseline["engine_version"],
                   "board_sha256": baseline["project_files"][board.name],
                   "baseline_rules": [(r["side"], r["rule"], r["excluded"]) for r in baseline["result"]["issues"]],
                   "policy": baseline["result"]["policy"],
                   "net_count": len(baseline["result"]["netlist"]),
                   "routing_records": len(baseline["routing_assignments"]), "cases": {}}
        for label, mutation in cases.items():
            board.write_bytes(raw.replace(track, mutation, 1).encode("utf-8"))
            changed = collect(board, args.engine)
            delta = recheck(baseline, changed)
            board.write_bytes(original)
            repaired = collect(board, args.engine)
            restored = recheck(changed, repaired)
            control = recheck(baseline, repaired)
            for name, val in (("changed", changed), ("delta", delta), ("repaired", repaired),
                              ("restored", restored), ("control", control)):
                write_json_new(args.out / f"{label}-{name}.json", val)
            # An independent predeclared structural target. A DRC miss is not turned
            # into a claimed electrical detection by the source record comparison.
            new = delta["new_observations"]
            if label == "disconnect":
                detected = any(r["group"] == "unconnected_items" for r in new)
            elif label == "narrow":
                detected = any(r["rule"] == "track_width" and
                               any(o["uuid"] == TRACK for o in r["objects"]) for r in new)
            else:
                detected = any(r["uuid"] == TRACK and r["before"]["net"] == "/32KHZ"
                               and r["after"]["net"] == "GND"
                               for r in delta["route_record_changes"]["changed_assignments"])
            stable = (not control["new_observations"] and not control["cleared_observations"]
                      and not control["untracked"]["before"] and not control["untracked"]["after"]
                      and control["netlist_unchanged"] and all(not v for v in control["route_record_changes"].values()))
            closed = (stable and not restored["new_observations"] and restored["netlist_unchanged"]
                      and len(restored["cleared_observations"]) == len(new))
            summary["cases"][label] = {"detected": detected, "new_engine_observations": new,
                                       "source_changes": delta["route_record_changes"], "closed": closed,
                                       "cleared": len(restored["cleared_observations"]),
                                       "new_after_restore": len(restored["new_observations"]),
                                       "control_stable": stable}
            if not detected or not closed:
                raise RuntimeError(f"Live benchmark failed: {label}")
        if args.expanded:
            representatives = {}
            for segment in parts:
                net = re.search(r'\(net "([^"]+)"\)', segment)
                uuid = re.search(r'\(uuid "([^"]+)"\)', segment)
                width = re.search(r'\(width ([0-9.]+)\)', segment)
                if net and uuid and width and float(width[1]) > 0.001:
                    representatives.setdefault(net[1], (segment, uuid[1], width[0]))
            expanded = []
            for net, (seg, uuid, width) in sorted(representatives.items()):
                for kind, replacement in (
                    ("width", seg.replace(width, "(width 0.0001)", 1)),
                    ("disconnect", ""),
                    ("assignment", seg.replace(f'(net "{net}")',
                                              '(net "GND")' if net != "GND" else '(net "3.3V")', 1)),
                ):
                    board.write_bytes(raw.replace(seg, replacement, 1).encode("utf-8"))
                    changed = collect(board, args.engine)
                    diff = recheck(baseline, changed)
                    case = f"expanded-{len(expanded):02d}-{kind}"
                    write_json_new(args.out / f"{case}.json", changed)
                    expanded.append((case, kind, net, uuid, changed, diff))
            board.write_bytes(original)
            restored = collect(board, args.engine)
            control = recheck(baseline, restored)
            write_json_new(args.out / "expanded-restored.json", restored)
            stable = not control["new_observations"] and not control["cleared_observations"] and not any(control["route_record_changes"].values())
            results = []
            for case, kind, net, uuid, changed, diff in expanded:
                new = diff["new_observations"]
                repair = recheck(changed, restored)
                engine_hit = bool(new)
                if kind == "width":
                    target_hit = any(r["rule"] == "track_width" and any(o["uuid"] == uuid for o in r["objects"]) for r in new)
                elif kind == "disconnect":
                    target_hit = any(r["group"] == "unconnected_items" for r in new)
                else:
                    target_hit = any(r["uuid"] == uuid for r in diff["route_record_changes"]["changed_assignments"])
                results.append(dict(case=case, kind=kind, net=net, uuid=uuid,
                                    target_hit=target_hit, engine_new_observation=engine_hit,
                                    source_removed=uuid in diff["route_record_changes"]["removed"],
                                    source_assignment_changed=any(r["uuid"] == uuid for r in diff["route_record_changes"]["changed_assignments"]),
                                    new_count=len(new), cleared_after_restore=len(repair["cleared_observations"]),
                                    new_after_restore=len(repair["new_observations"]),
                                    rules=sorted({r["rule"] for r in new})))
            summary["expanded"] = {"cases": results, "control_stable": stable}
        write_json_new(args.out / "summary.json", summary)
        print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
