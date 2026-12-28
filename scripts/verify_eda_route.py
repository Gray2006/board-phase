"""Run from an editable checkout against Prompt Badge rev3-4layer @ 84560a02."""

import argparse
import json
import shutil
from pathlib import Path

from boardphase.eda_repair import _files
from boardphase.router import route


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("project", type=Path)
    parser.add_argument("out", type=Path)
    parser.add_argument("--engine")
    parser.add_argument("--plan-only", action="store_true")
    args = parser.parse_args()
    src = args.project.resolve(strict=True)
    out = args.out.resolve()
    if out.is_relative_to(src.parent):
        raise ValueError("输出目录需位于工程外")
    original = _files(src.parent)
    out.mkdir(parents=True, exist_ok=False)
    copy = out / "input"
    for name in original:
        (copy / name).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src.parent / name, copy / name)
    pcb = copy / "pcb/PCB1.epcb2"
    missing = {"7bf44e0717281313", "70025003380bbc42"}
    kept = []
    for row in pcb.read_bytes().splitlines(keepends=True):
        if b"||" in row:
            head, body = row.split(b"||", 1)
            header = json.loads(head)
            if header.get("id") in missing:
                if (
                    header["type"] != "LINE"
                    or json.loads(body.rstrip()[:-1])["netName"] != "BOOT1"
                ):
                    raise ValueError("unexpected fixture")
                missing.remove(header["id"])
                continue
        kept.append(row)
    if missing:
        raise ValueError("fixture version mismatch")
    pcb.write_bytes(b"".join(kept))
    baseline = _files(copy)
    result = route(
        copy / src.name,
        out / "route",
        args.engine,
        selected=["BOOT1"],
        width=0.1778,
        gap=0.127,
        grid=0.1,
        plan_only=args.plan_only,
    )
    if _files(copy) != baseline or _files(src.parent) != original:
        raise RuntimeError("source changed")
    if args.plan_only:
        if result["candidate"] or result["verified"] or result["plan"]["layer"] != 1:
            raise RuntimeError("invalid preview")
    elif not result["verified"] or result["remaining"] >= result["before"]:
        raise RuntimeError("no verified improvement")
    print(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    main()
