from types import SimpleNamespace
import hashlib

import pytest

from boardphase.cross_probe import resolve_native_issue

ROOT="11111111-1111-4111-8111-111111111111"
SYM="22222222-2222-4222-8222-222222222222"
FP="33333333-3333-4333-8333-333333333333"
PAD="44444444-4444-4444-8444-444444444444"


def fixture(tmp_path,*,path=None,reference="R1",hierarchy=False,kind="pad",ambiguous=False):
    path=path or f"/{ROOT}/{SYM}"
    pcb=tmp_path/"test.kicad_pcb"
    sch=pcb.with_suffix(".kicad_sch")
    pcb.write_text(f'(kicad_pcb (footprint "test" (uuid "{FP}") (property "Reference" "R1") (path "{path}") (pad "1" smd rect (uuid "{PAD}"))))')
    sch.write_text(f'(kicad_sch (uuid "{ROOT}") (symbol (uuid "{SYM}") (property "Reference" "{reference}") (unit 1)'
                   f' (instances (project "test" (path "/{ROOT}" (reference "{reference}") (unit 1)))))'
                   + (' (sheet (property "Sheetfile" "child.kicad_sch"))' if hierarchy else '')+')')
    manifest={p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in (pcb,sch)}
    def check():
        if any(hashlib.sha256((tmp_path/n).read_bytes()).hexdigest()!=h for n,h in manifest.items()):
            raise ValueError("变化")
    f={"id":"finding:1","rule":"unconnected_items","excluded":False}
    raw={"side":"drc","identity":"stable","objects":[{"uuid":PAD,"position":{"x":22,"y":25,"unit":"mm"}}]}
    pad={"id":PAD,"kind":kind,"footprint_id":FP,"component_ref":"R1","pin":"1"}
    board=SimpleNamespace(engine="kicad",finding_scope="native_evidence_matches_current_project_files",findings=[f],
                          raw_issues=[raw],by_id={PAD:[pad,pad] if ambiguous else [pad]})
    return SimpleNamespace(source=pcb,candidate=None,board=board,manifest=manifest,check=check)


def test_exact_probe(tmp_path):
    s=fixture(tmp_path)
    p=resolve_native_issue(s,"finding:1")
    assert p["endpoints"][0]["uuid"]==PAD
    assert p["symbols"][0]["symbol_uuid"]==SYM
    assert p["root_schematic"]=="test.kicad_sch"
    assert p["schematic_unmapped_count"]==0


@pytest.mark.parametrize("options",[
    {"path":f"/{ROOT}/aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa"},
    {"reference":"R99"},{"hierarchy":True},{"kind":"trace"},
])
def test_cannot_guess_schematic(tmp_path,options):
    p=resolve_native_issue(fixture(tmp_path,**options),"finding:1")
    assert p["endpoints"] and not p["symbols"] and not p["root_schematic"]


def test_ambiguous_uuid_rejected(tmp_path):
    with pytest.raises(ValueError,match="唯一"):
        resolve_native_issue(fixture(tmp_path,ambiguous=True),"finding:1")


def test_source_mutation_blocks(tmp_path):
    s=fixture(tmp_path);s.source.write_text("changed")
    with pytest.raises(ValueError,match="变化"):
        resolve_native_issue(s,"finding:1")


def test_duplicate_reference_stays_pcb_only(tmp_path):
    s=fixture(tmp_path)
    txt=s.source.read_text()
    s.source.write_text(txt[:-1]+' (footprint "test" (uuid "55555555-5555-4555-8555-555555555555") (property "Reference" "R1")))')
    s.manifest[s.source.name]=hashlib.sha256(s.source.read_bytes()).hexdigest()
    result=resolve_native_issue(s,"finding:1")
    assert result["endpoints"] and result["symbols"]==[]


SHEET="55555555-5555-4555-8555-555555555555"
CHILD="66666666-6666-4666-8666-666666666666"
NEXT="77777777-7777-4777-8777-777777777777"
NESTED="88888888-8888-4888-8888-888888888888"


def hierarchy_snapshot(tmp_path):
    sheet_path=f"/{ROOT}/{SHEET}/{NEXT}"
    s=fixture(tmp_path,path=sheet_path+f"/{SYM}")
    root=s.source.with_suffix(".kicad_sch")
    child=tmp_path/"child.kicad_sch"; nested=tmp_path/"nested.kicad_sch"
    original=root.read_text()
    nested.write_text(original.replace(f'(uuid "{ROOT}")',f'(uuid "{NESTED}")',1)
                     .replace(f'(path "/{ROOT}"',f'(path "{sheet_path}"'))
    child.write_text(f'(kicad_sch (uuid "{CHILD}") (sheet (uuid "{NEXT}")'
                     ' (property "Sheetname" "Filter") (property "Sheetfile" "nested.kicad_sch")'
                     f' (instances (project "test" (path "/{ROOT}/{SHEET}" (page "3"))))))')
    root.write_text(f'(kicad_sch (uuid "{ROOT}") (sheet_instances (path "/" (page "1")))'
                    f' (sheet (uuid "{SHEET}") (property "Sheetname" "Divider")'
                    ' (property "Sheetfile" "child.kicad_sch")'
                    f' (instances (project "test" (path "/{ROOT}" (page "2"))))))')
    for p in (root,child,nested):
        s.manifest[p.name]=hashlib.sha256(p.read_bytes()).hexdigest()
    return s


def test_exact_nested_instance_probe(tmp_path):
    s=hierarchy_snapshot(tmp_path)
    p=resolve_native_issue(s,"finding:1")
    assert p["root_schematic"]=="test.kicad_sch"
    assert p["symbols"][0]["sheet_instance"]==f"/{ROOT}/{SHEET}/{NEXT}"
    assert p["symbols"][0]["source_schematic"]=="nested.kicad_sch"
    assert p["symbols"][0]["symbol_uuid"]==SYM
    assert p["source_manifest"]==s.manifest


@pytest.mark.parametrize("mutation",["wrong_parent","wrong_unit","wrong_file","duplicate_sheet"])
def test_nested_ambiguity_refuses_link(tmp_path,mutation):
    s=hierarchy_snapshot(tmp_path)
    child=tmp_path/"child.kicad_sch"; nested=tmp_path/"nested.kicad_sch"
    if mutation=="wrong_parent":
        child.write_text(child.read_text().replace(f'(path "/{ROOT}/{SHEET}"',f'(path "/{ROOT}"'))
    elif mutation=="wrong_unit":
        nested.write_text(nested.read_text().replace("(reference \"R1\") (unit 1)", "(reference \"R1\") (unit 2)"))
    elif mutation=="wrong_file":
        child.write_text(child.read_text().replace("nested.kicad_sch","../nested.kicad_sch"))
    else:
        root=s.source.with_suffix(".kicad_sch")
        txt=root.read_text()
        root.write_text(txt[:-1]+txt[txt.index("(sheet (uuid"): -1]+")")
        s.manifest[root.name]=hashlib.sha256(root.read_bytes()).hexdigest()
    for p in (child,nested):
        s.manifest[p.name]=hashlib.sha256(p.read_bytes()).hexdigest()
    result=resolve_native_issue(s,"finding:1")
    assert result["endpoints"] and not result["symbols"]
