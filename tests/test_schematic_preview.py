from pathlib import Path
from types import SimpleNamespace

import pytest

from boardphase import schematic_preview as sp, workbench as wb
from test_physical import kc_project

SVG = b'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 20 10"><path d="M0 0L2 3"/></svg>'


def test_local_svg_only():
    assert sp.sanitize_svg(SVG)==SVG
    dtd=b'<!DOCTYPE svg PUBLIC "-//W3C//DTD SVG 1.1//EN" "http://www.w3.org/Graphics/SVG/1.1/DTD/svg11.dtd">'
    assert sp.sanitize_svg(dtd+SVG)==SVG


@pytest.mark.parametrize("bad",[
    b'<!DOCTYPE svg [<!ENTITY x SYSTEM "file:///etc/passwd">]>'+SVG,
    SVG.replace(b'<path',b'<script></script><path'),
    SVG.replace(b'<path',b'<path onload="alert(1)"'),
    SVG.replace(b'<path',b'<path style="fill:url(https://example.com/x)"'),
    SVG.replace(b'<path',b'<image href="file:///tmp/a"/><path'),
    SVG.replace(b'20 10',b'NaN 10'),
])
def test_svg_rejects_nonlocal_content(bad):
    with pytest.raises(ValueError):
        sp.sanitize_svg(bad)


def project(tmp_path):
    p=kc_project(tmp_path)
    p.with_suffix(".kicad_sch").write_text('(kicad_sch (version 20250114))')
    return p


def fake(engine,args,directory):
    if args==["version"]:
        return SimpleNamespace(stdout="10.0.8")
    assert args[:3]==["sch","export","svg"]
    src=Path(args[-1])
    assert src.parent.parent==directory
    (Path(args[args.index("--output")+1])/"main.svg").write_bytes(SVG)
    return SimpleNamespace(stdout="")


def test_schematic_from_frozen_project(tmp_path,monkeypatch):
    p=project(tmp_path)
    snapshot=wb.inspect_board(p,tmp_path/"reports")
    monkeypatch.setattr(sp,"_run",fake)
    out=tmp_path/"plot"
    receipt=sp.export_schematic(snapshot,out)
    assert receipt["pcb_sha256"]==snapshot.manifest[p.name]
    assert receipt["source_manifest"]==wb.fingerprint(p)
    assert receipt["pages"][0]["sha256"]==sp._digest(out/"main.svg")
    assert receipt["electrical_check"]=="not_performed_by_preview"


def test_schematic_requires_matching_root(tmp_path,monkeypatch):
    p=kc_project(tmp_path); p.with_suffix(".kicad_sch").unlink(); snap=wb.inspect_board(p,tmp_path/"reports")
    monkeypatch.setattr(sp,"_run",lambda *a:pytest.fail("should not render"))
    with pytest.raises(ValueError,match="同名原理图"):
        sp.export_schematic(snap,tmp_path/"plot")
    assert not (tmp_path/"plot").exists()


def test_stale_schematic_rejected(tmp_path,monkeypatch):
    p=project(tmp_path); snap=wb.inspect_board(p,tmp_path/"reports")
    p.with_suffix(".kicad_sch").write_text('(kicad_sch (version 20260101))')
    monkeypatch.setattr(sp,"_run",lambda *a:pytest.fail("should not render"))
    with pytest.raises(ValueError,match="变化"):
        sp.export_schematic(snap,tmp_path/"plot")


def test_schematic_hierarchy_outside_rejected(tmp_path,monkeypatch):
    p=project(tmp_path)
    p.with_suffix(".kicad_sch").write_text('(kicad_sch (sheet (property "Sheetfile" "../secret.kicad_sch")))')
    snap=wb.inspect_board(p,tmp_path/"reports")
    monkeypatch.setattr(sp,"_run",lambda *a:pytest.fail("should not render"))
    with pytest.raises(ValueError,match="不安全"):
        sp.export_schematic(snap,tmp_path/"plot")


def test_hierarchy_local_files(tmp_path):
    p=project(tmp_path)
    child=p.parent/"sub.kicad_sch"
    child.write_text('(kicad_sch (version 20250114))')
    p.with_suffix(".kicad_sch").write_text('(kicad_sch (sheet (property "Sheetfile" "sub.kicad_sch")))')
    snap=wb.inspect_board(p,tmp_path/"reports")
    sp._check_sheets(p.parent,set(snap.manifest),p.with_suffix(".kicad_sch").name)


def test_source_change_during_native_export(tmp_path,monkeypatch):
    p=project(tmp_path)
    snap=wb.inspect_board(p,tmp_path/"reports")
    def mutate(*args):
        result=fake(*args)
        if args[1]!=["version"]:
            p.with_suffix(".kicad_sch").write_text('(kicad_sch (version 20260101))')
        return result
    monkeypatch.setattr(sp,"_run",mutate)
    with pytest.raises(ValueError,match="变化"):
        sp.export_schematic(snap,tmp_path/"plot")
    assert not (tmp_path/"plot").exists()


def test_hierarchy_cycle_rejected(tmp_path):
    p=project(tmp_path)
    p.with_suffix(".kicad_sch").write_text('(kicad_sch (sheet (property "Sheetfile" "demo.kicad_sch")))')
    snap=wb.inspect_board(p,tmp_path/"reports")
    with pytest.raises(ValueError,match="循环"):
        sp._check_sheets(p.parent,set(snap.manifest),p.with_suffix(".kicad_sch").name)


def test_utf16_svg_rejected():
    with pytest.raises(ValueError):
        sp.sanitize_svg(SVG.decode().encode("utf-16"))
