import json
from pathlib import Path
import shutil
import subprocess

import pytest

from boardphase import synthesis as syn, workbench as wb


@pytest.mark.parametrize("goal,refs", [("分压","R1 R2"),("RC 低通","R1 C1"),("高通","C1 R1")])
def test_prototype(tmp_path,goal,refs):
    kind,parts = syn.plan(goal)
    assert [parts[1][0],parts[3][0]]==refs.split()
    if shutil.which("kicad-cli") and subprocess.check_output(["kicad-cli","version"]).startswith(b"10."):
        board = syn.generate(goal,tmp_path/"prototype")
        proof = json.loads((board.parent/"verified.json").read_text())
        assert proof["template"]==kind
        snapshot = wb.inspect_board(board,tmp_path/"out",native=True)
        assert snapshot.facts["counts"]["trace"] == 4
        assert snapshot.facts["counts"]["pad"] == 7
        snapshot.check()


def test_refuse_overwrite_and_ambiguity(tmp_path):
    with pytest.raises(FileExistsError):
        syn.generate("分压",tmp_path)
    for goal in ("降压电源","高通和低通"):
        with pytest.raises(ValueError):
            syn.generate(goal,tmp_path/"project")
    assert not list(tmp_path.iterdir())


def test_failed_check_unverified(tmp_path,monkeypatch):
    monkeypatch.setattr(syn.subprocess,"run",lambda *a,**k: subprocess.CompletedProcess([],5,stderr=b"check failed"))
    with pytest.raises(ValueError,match="erc"):
        syn.generate("分压",tmp_path/"new")
    assert not (tmp_path/"new"/"verified.json").exists()


def test_context(tmp_path):
    s=wb.inspect_board(Path(wb.__file__).with_name("demo.kicad_pcb"),tmp_path)
    history=[dict(question="请查 U1 手册",answer="ok")]*4
    data=wb.evidence_for(s,"它的供电呢",history)
    assert "U1 6" in wb.offline(data)
    assert len(data["previous"])==3 and data["question"]=="它的供电呢"
    assert not wb.evidence_for(s,"它的供电呢")["components"]
    assert "U1" not in wb.offline(wb.evidence_for(s,"C1",history))


def test_pin_followup_without_external_request(tmp_path):
    s=wb.inspect_board(Path(wb.__file__).with_name("demo.kicad_pcb"),tmp_path)
    data=wb.evidence_for(s,"它的6号脚连接什么网络？",[dict(question="U1 手册",answer="unknown")])
    assert wb.ask(data,"openai","")=="工程记录 · U1 6 脚 → +3V3"
    data["question"]="它的6号脚为什么接到这个网络？"
    assert wb.pin_answer(data) is None


def test_design_targets():
    for goal, target, index, expected in [
        ("分压", .25, 1, 30000),
        ("低通", 1000, 1, 1591.55),
        ("高通", 500, 3, 3183.1),
    ]:
        _, rows = syn.design(goal, target)
        assert float(rows[0][index][1]) == pytest.approx(expected, rel=1e-5)
    for goal, target in [("分压", 1), ("低通", 0), ("高通", float("nan")), ("三路实验板", 1)]:
        with pytest.raises(ValueError):
            syn.design(goal, target)


def test_lab_preview(tmp_path):
    demo = Path(syn.__file__).parent / "assets/lab/Circuit.kicad_pcb"
    snap = wb.inspect_board(demo, tmp_path)
    assert snap.facts["counts"]["pad"] == 21
    assert snap.facts["counts"]["trace"] == 12
    html = snap.report.read_text(encoding="utf-8")
    assert html.count('class="legend"') == 15
    assert 'class="outline"' in html and "OUT3" in html
    assert demo.with_suffix(".kicad_sch").is_file()
    if shutil.which("kicad-cli") and subprocess.check_output(["kicad-cli","version"]).startswith(b"10."):
        generated = syn.generate("三路实验板", tmp_path/"lab")
        assert len((generated.parent/"BOM.csv").read_text(encoding="utf-8-sig").splitlines()) == 16
        wb.inspect_board(generated, tmp_path/"out", native=True).check()
