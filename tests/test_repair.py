import copy
import json
from pathlib import Path
import pytest

from boardphase.kicad import KiCadError
from boardphase.repair import patch_width, patch_text, plans, repair, _guard
from boardphase.eda_repair import _expect, _gate, _snapshot
from test_kicad import evidence, row, seal, U, V

PLAN = {"kind":"minimum_width","uuid":U,"reported_actual_mm":"0.0500","min_width_mm":"0.1500"}
TEXT = f'(kicad_pcb (segment (start 1 2) (end 3 4) (width 0.05) (net "N") (uuid "{U}")))'


def test_patch_width_only_numeric_atom():
    result = patch_width(TEXT.encode(), PLAN).decode()
    assert result == TEXT.replace("(width 0.05)", "(width 0.1500)")
    assert patch_width(("\ufeff"+TEXT).encode(), PLAN).startswith(b"\xef\xbb\xbf")


@pytest.mark.parametrize("text", [
    TEXT.replace("(width 0.05)", "(width 0.06)"),
    TEXT.replace("(net \"N\")", "(net \"\")"),
    TEXT.replace("(start", "(locked yes) (start"),
    TEXT.replace("(start", "(locked) (start"),
    TEXT.replace("(segment", "(via"),
    TEXT.replace("(width 0.05)", "(width 0.05) (width 0.05)"),
])
def test_patch_refuses_nonmatching_or_unsafe_record(text):
    with pytest.raises(KiCadError):
        patch_width(text.encode(), PLAN)


def test_patch_board_text_preserves_angle_layer_and_message():
    original = f'(kicad_pcb (gr_text "BP (A)" (at 10.2 -3.4 90) (layer "F.SilkS") (uuid "{U}")) (gr_rect (start 0 -10) (end 20 10) (layer "Edge.Cuts")))'
    p={"uuid":U,"dx_mm":1,"dy_mm":0}
    assert patch_text(original.encode(),p).decode()==original.replace("10.2", "11.2")
    with pytest.raises(KiCadError):
        patch_text(original.replace("F.SilkS","F.Cu").encode(),p)
    with pytest.raises(KiCadError):
        patch_text(original.encode(),dict(p,dx_mm=3))


def with_width(uuid=U, text="Track width (rule 'min' min width 0.1500 mm; actual 0.0500 mm)"):
    r=row("track_width",uuid)
    r["description"]=text
    return r


def test_only_bounded_explicit_rule_plan():
    e=evidence([with_width(),with_width(V,"ambiguous width"),row("short")])
    p=plans(e)
    assert len(p)==1 and p[0]["uuid"]==U
    assert not plans(evidence([with_width(U,"Track width (rule 'min' min width 2.0000 mm; actual 0.0500 mm)")]))


def test_guard_accepts_target_clear_rejects_new_and_worsened():
    old=evidence([with_width(),row("clearance",V)])
    new=evidence([row("clearance",V)])
    target=plans(old)[0]["identity"]
    assert _guard(old,new,target)[0]
    assert not _guard(old,evidence([row("clearance",V),row("short")]),target)[0]
    changed=row("clearance",V)
    changed["description"]="actual separation reduced"
    assert not _guard(old,evidence([changed]),target)[0]
    assert not _guard(old,old,target)[0]
    assert not _guard(old,evidence([row(uuid="")]),target)[0]


def test_repair_refuses_same_tree(tmp_path):
    root=tmp_path/"project";root.mkdir()
    board=root/"demo.kicad_pcb";board.touch()
    with pytest.raises(KiCadError):
        repair(board,root/"out")
    assert not (root/"out").exists()


def test_native_expected_disk_change_requires_exact_uuid():
    key=("pcb/PCB1.epcb2","pcb","PCB","LINE",U)
    before={key:{"width":0.1,"netName":"N","startX":1}}
    attempts=[{"status":"accepted_candidate","uuid":U,"beforeMil":0.1,"afterMil":5.0}]
    after=_expect(before,attempts)
    assert after[key]=={"width":5.0,"netName":"N","startX":1}
    assert before[key]["width"]==0.1
    with pytest.raises(ValueError):
        _expect(before,[dict(attempts[0],beforeMil=0.2)])


def test_native_global_index_is_not_new_observation():
    from types import SimpleNamespace
    r={"ruleName":"Import Changes","errorType":"Netlist Error","obj1":"","globalIndex":"err1"}
    t={"ruleName":"width","errorType":"Track Error","obj1":U,"globalIndex":"err2"}
    sch=SimpleNamespace(findings=[],locations=[],total_count=0)
    a=dict(pcb=[r,t],sch=sch,net="unchanged",stack="same")
    b=dict(pcb=[dict(r,globalIndex="err5")],sch=sch,net="unchanged",stack="same")
    attempt=[{"status":"accepted_candidate","uuid":U,"rule":"width"}]
    _gate(a,b,attempt)
    with pytest.raises(ValueError):
        _gate(a,dict(b,pcb=[dict(r,errorType="new")]),attempt)
    with pytest.raises(ValueError):
        _gate(a,dict(b,net="changed"),attempt)


def test_transaction_rolls_back_new_engine_observation(monkeypatch,tmp_path):
    from boardphase import kicad
    import boardphase.repair as module
    project=tmp_path/"project";project.mkdir()
    board=project/"demo.kicad_pcb";board.write_text(TEXT,encoding="utf-8")
    board.with_suffix(".kicad_pro").write_text("{}",encoding="utf-8")
    board.with_suffix(".kicad_sch").write_text("{}",encoding="utf-8")
    def fake_collect(path,engine):
        rows=[row("short",V)] if "(width 0.1500)" in path.read_text() else [with_width()]
        ev=evidence(rows)
        ev["project_files"]=kicad._manifest(path)
        return seal(ev)
    monkeypatch.setattr(module,"collect",fake_collect)
    out=tmp_path/"out"
    result=repair(board,out)
    assert result["rolled_back_count"]==1 and result["accepted_count"]==0
    assert board.read_text()==TEXT
    assert (out/result["candidate"]).read_text()==TEXT
    assert (out/"attempt-00-rollback.json").is_file()


def test_transaction_discards_unverified_rollback(monkeypatch,tmp_path):
    from boardphase import kicad
    import boardphase.repair as module
    project=tmp_path/"project";project.mkdir()
    board=project/"demo.kicad_pcb";board.write_text(TEXT,encoding="utf-8")
    board.with_suffix(".kicad_pro").write_text("{}",encoding="utf-8")
    board.with_suffix(".kicad_sch").write_text("{}",encoding="utf-8")
    count=0
    def fake_collect(path,engine):
        nonlocal count
        count+=1
        if count>=3:
            raise KiCadError("engine unavailable")
        ev=evidence([with_width()]);ev["project_files"]=kicad._manifest(path)
        return seal(ev)
    monkeypatch.setattr(module,"collect",fake_collect)
    out=tmp_path/"out"
    with pytest.raises(KiCadError):
        repair(board,out)
    assert board.read_text()==TEXT
    assert not (out/"candidate").exists() and not (out/"working").exists()
    assert json.loads((out/"failed.json").read_text())["status"]=="discarded"

def test_text_candidate_must_remain_inside_outline():
    source=f'(kicad_pcb (gr_text "BP" (at 0.1 2) (layer "F.SilkS") (uuid "{U}")) (gr_rect (start 0 0) (end 10 10) (layer "Edge.Cuts")))'
    with pytest.raises(KiCadError,match="板框"):
        patch_text(source.encode(),{"uuid":U,"dx_mm":-1,"dy_mm":0})
