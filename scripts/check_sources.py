"""Rebuild the two sets of structural facts from pinned Adafruit EAGLE XML.

Pass a directory with <sample-id>.brd files from the URLs in corpus.json.
This checks both the input snapshots and the separately derived reference.
"""
import json
from pathlib import Path
import sys
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[1] / "corpus"


def check(directory: Path):
    entries = json.loads((ROOT / "corpus.json").read_text(encoding="utf-8"))["entries"]
    labels = json.loads((ROOT / "single-device.json").read_text(encoding="utf-8"))
    checked = set()
    for entry in entries:
        name = entry["id"]
        if name not in labels:
            continue
        signals = ET.parse(directory / f"{name}.brd").findall(".//board/signals/signal")
        gold = sorted(s.attrib["name"] for s in signals
                      if len({c.attrib["element"] for c in s.findall("contactref")}) == 1)
        edges = sorted({(c.attrib["element"], s.attrib["name"])
                        for s in signals for c in s.findall("contactref")})
        lines = [f"- {ref}.{i} -> {net}" for i, (ref, net) in enumerate(edges, 1)]
        snapshot = (ROOT / name / "material.md").read_text(encoding="utf-8")
        if gold != labels[name] or lines != [line for line in snapshot.splitlines() if " -> " in line]:
            raise ValueError(f"Source mismatch: {name}")
        checked.add(name)
    if not checked or checked != set(labels):
        raise ValueError("Missing samples")
    print(f"Verified {len(checked)} sources")


if __name__ == "__main__":
    check(Path(sys.argv[1]))
