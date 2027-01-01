"""An explicit end-to-end teaching-project workflow, not arbitrary PCB synthesis."""
from pathlib import Path
import json

from . import synthesis, preview3d


# Only the actual supported natural-language intents are accepted. Extra design
# constraints must be separately understood before a future general generator.
INTENTS = {
    "分压教学原型": "分压", "设计一块分压教学板": "分压",
    "RC低通教学原型": "低通", "设计一块RC低通教学板": "低通",
    "RC高通教学原型": "高通", "设计一块RC高通教学板": "高通",
}


def teaching_intent(goal: str) -> str:
    if not isinstance(goal, str):
        raise ValueError("需要明确的教学原型需求")
    normalized = goal.strip().rstrip("。")
    if normalized not in INTENTS:
        raise ValueError("当前仅支持明确的分压、RC低通、RC高通教学原型；未理解的约束不执行")
    return INTENTS[normalized]


def create_teaching_project(goal: str, out: Path, engine: str = "kicad-cli") -> dict:
    intent = teaching_intent(goal)
    out = Path(out).resolve()
    out.mkdir(parents=True, exist_ok=False)
    board = synthesis.generate(intent, out / "project", engine)
    preview = preview3d.export_preview(board, out / "preview", engine)
    report = {
        "schema": "boardphase.design-studio/1",
        "status": "teaching_preview" if preview["status"] == "native_geometry_exported" else "teaching_preview_partial",
        "template": synthesis.plan(intent)[0],
        "native_error_checks": {"erc": "project/erc.json", "drc": "project/drc.json"},
        "project": "project/Circuit.kicad_pcb",
        "preview": "preview/preview.json",
        "pcb_sha256": preview["pcb_sha256"],
        "assembly_complete": preview["assembly_complete"],
        "manufacturing_verified": False,
        "limits": "固定教学原型，不支持任意需求；未验证警告、实物装配或生产。"
    }
    with (out / "studio.json").open("x", encoding="utf-8") as stream:
        json.dump(report, stream, ensure_ascii=False, indent=2)
    return report
