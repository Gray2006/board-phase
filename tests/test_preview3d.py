import hashlib
import json
from pathlib import Path
import shutil
import struct
import subprocess

import pytest

from boardphase import preview3d, synthesis
from boardphase.cli import main


def test_bad_glb_rejected(tmp_path):
    path = tmp_path / "board.glb"
    # A declared binary GLTF with no data or meshes must never pass.
    path.write_bytes(struct.pack("<4sII", b"glTF", 2, 12))
    with pytest.raises((ValueError, struct.error)):
        preview3d._glb(path)


def test_refuses_original_and_existing_output(tmp_path):
    project = tmp_path / "source"
    project.mkdir()
    board = project / "board.kicad_pcb"
    board.write_text("(kicad_pcb)")
    with pytest.raises(ValueError, match="原工程外"):
        preview3d.export_preview(board, project / "out")
    out = tmp_path / "out"
    out.mkdir()
    with pytest.raises(FileExistsError):
        preview3d.export_preview(board, out)


def test_engine_failure_no_verified_manifest(tmp_path, monkeypatch):
    project = tmp_path / "source"
    project.mkdir()
    board = project / "board.kicad_pcb"
    board.write_text("(kicad_pcb)")
    def fail(*args):
        raise ValueError("engine not available")
    monkeypatch.setattr(preview3d, "_run", fail)
    out = tmp_path / "output"
    before = board.read_bytes()
    assert main(["preview-3d", "--board", str(board), "--out", str(out)]) != 0
    assert board.read_bytes() == before and not (out / "preview.json").exists()


@pytest.mark.skipif(shutil.which("kicad-cli") is None, reason="native KiCad unavailable")
def test_native_teaching_board(tmp_path, monkeypatch):
    for key in ("XDG_CONFIG_HOME", "XDG_CACHE_HOME", "XDG_DATA_HOME"):
        monkeypatch.setenv(key, str(tmp_path / key))
    if not subprocess.check_output(["kicad-cli", "version"]).startswith(b"10."):
        pytest.skip("requires KiCad 10")
    board = synthesis.generate("分压教学原型", tmp_path / "source")
    before = {p.name: p.read_bytes() for p in board.parent.iterdir() if p.is_file()}
    out = tmp_path / "output"
    assert main(["preview-3d", "--board", str(board), "--out", str(out)]) == 0
    report = json.loads((out / "preview.json").read_text())
    assert report["schema"] == preview3d.SCHEMA
    assert report["pcb_sha256"] == hashlib.sha256(before[board.name]).hexdigest()
    assert report["source_pcb_unchanged"]
    assert 936 <= report["outputs"]["board.png"]["width"] <= 1000
    assert 656 <= report["outputs"]["board.png"]["height"] <= 720
    assert report["outputs"]["board.glb"]["mesh_count"] > 0
    assert report["footprints"] == 5
    assert report["footprints_with_model_reference"] == 0
    assert report["assembly_complete"] is False
    assert {p.name: p.read_bytes() for p in board.parent.iterdir() if p.is_file()} == before


def test_studio_refuses_unimplemented_requirement(tmp_path):
    from boardphase.design_studio import teaching_intent
    assert teaching_intent("设计一块分压教学板。") == "分压"
    out = tmp_path / "unimplemented"
    assert main(["design-studio", "--goal", "分压教学原型并增加自定义模块", "--out", str(out)]) != 0
    assert not out.exists()


def test_project_local_assets_copy_without_traversal(tmp_path):
    project, scratch = tmp_path / "project", tmp_path / "scratch"
    project.mkdir()
    scratch.mkdir()
    asset = project / "local.step"
    asset.write_bytes(b"sample data only; not a native model")
    (tmp_path / "private.step").write_bytes(b"do not copy")
    board = project / "board.kicad_pcb"
    rows = preview3d._atoms('(kicad_pcb (footprint "first" (model "${KIPRJMOD}/local.step"))'
                             '(footprint "second" (model "${KIPRJMOD}/local.step")'
                             '(model "${KIPRJMOD}/../private.step"))'
                             '(footprint "third" (model "${KIPRJMOD}/missing.step")))')
    result = preview3d._local_models(rows[1:], board, scratch)
    assert result == {"copied_files": {"local.step": hashlib.sha256(asset.read_bytes()).hexdigest()},
                      "unresolved_references": 2}
    assert (scratch / "local.step").read_bytes() == asset.read_bytes()
    assert list(scratch.iterdir()) == [scratch / "local.step"]


def test_partial_native_image_preserved(tmp_path, monkeypatch):
    project=tmp_path/"source"
    project.mkdir()
    board=project/"board.kicad_pcb"
    board.write_text("(kicad_pcb)")
    out=tmp_path/"out"
    def export(engine,args,directory):
        if args[0]=="version":
            return subprocess.CompletedProcess(args,0,stdout="10.0.8")
        if args[1]=="render":
            assert args[args.index("--side")+1]=="top"
            image=Path(args[args.index("--output")+1])
            image.write_bytes(b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR"+struct.pack(">II",984,704))
            return subprocess.CompletedProcess(args,0)
        raise ValueError("unsupported model")
    monkeypatch.setattr(preview3d,"_run",export)
    assert main(["preview-3d","--board",str(board),"--out",str(out)])==5
    result=json.loads((out/"preview.json").read_text())
    assert result["status"]=="native_preview_partial"
    assert result["view"]=="top"
    assert result["named_component_meshes"] is None
    assert (out/"board.png").is_file() and not (out/"board.glb").exists()


def test_board_body_fallback_stays_partial(tmp_path, monkeypatch):
    project=tmp_path/"source"
    project.mkdir()
    board=project/"board.kicad_pcb"
    board.write_text("(kicad_pcb)")
    out=tmp_path/"output"
    def export(engine,args,directory):
        if args[0]=="version":
            return subprocess.CompletedProcess(args,0,stdout="10.0.8")
        if args[1]=="render":
            Path(args[args.index("--output")+1]).write_bytes(
                b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR"+struct.pack(">II",984,704))
        elif "--board-only" in args:
            # Minimal synthetic GLB test receipt. Real native geometry has a separate test.
            data=json.dumps({"asset":{"version":"2.0"},"meshes":[{}],"nodes":[{"mesh":0}]}).encode()
            data+=b" "*((-len(data))%4)
            body=struct.pack("<I4s",len(data),b"JSON")+data+struct.pack("<I4s",4,b"BIN\x00")+b"\x00"*4
            Path(args[args.index("-o")+1]).write_bytes(struct.pack("<4sII",b"glTF",2,12+len(body))+body)
        else:
            # Producing bytes on a failed native command must not publish that artifact.
            Path(args[args.index("-o")+1]).write_bytes(b"rejected assembly")
            raise ValueError("unsupported component geometry")
        return subprocess.CompletedProcess(args,0)
    monkeypatch.setattr(preview3d,"_run",export)
    assert main(["preview-3d","--board",str(board),"--out",str(out)])==5
    result=json.loads((out/"preview.json").read_text())
    assert result["status"]=="native_preview_partial"
    assert result["board_body_glb_status"]=="native_board_body_only"
    assert result["named_component_meshes"] is None and result["assembly_complete"] is False
    assert not (out/"board.glb").exists()
    assert result["outputs"]["board-body.glb"]["geometry_scope"]=="board_body_only"
    assert set(result["outputs"])=={"board.png","board-body.glb"}


def test_local_model_manifest_ignores_symlinks(tmp_path):
    project=tmp_path/"project"
    project.mkdir()
    external=tmp_path/"external.step"
    external.write_bytes(b"private")
    try:
        (project/"linked.step").symlink_to(external)
    except (OSError, NotImplementedError):
        pytest.skip("no symlink permission")
    board=project/"board.kicad_pcb"
    board.write_text('(kicad_pcb (footprint "test" (model "${KIPRJMOD}/linked.step")))')
    result=preview3d.local_model_manifest(board,tmp_path/"new")
    assert result=={"files":{},"unresolved_references":1}
    assert not (tmp_path/"new").exists()


def test_preview_rejects_model_mutation_during_render(tmp_path, monkeypatch):
    project=tmp_path/"project"
    project.mkdir()
    model=project/"part.step"
    model.write_bytes(b"first")
    board=project/"board.kicad_pcb"
    board.write_text('(kicad_pcb (footprint "test" (model "${KIPRJMOD}/part.step")))')
    before=board.read_bytes()
    def fake_run(engine,args,directory):
        if args[0]=="version":
            return subprocess.CompletedProcess(args,0,stdout="10.0.8")
        if args[1]=="render":
            model.write_bytes(b"second")
            Path(args[args.index("--output")+1]).write_bytes(
                b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR"+struct.pack(">II",984,704))
            return subprocess.CompletedProcess(args,0)
        raise ValueError("synthetic failed export")
    monkeypatch.setattr(preview3d,"_run",fake_run)
    out=tmp_path/"out"
    with pytest.raises(ValueError,match="本地模型已变更"):
        preview3d.export_preview(board,out)
    assert board.read_bytes()==before and list(out.iterdir())==[]


def test_project_model_path_preserves_native_portable_components():
    from pathlib import PureWindowsPath

    rel = preview3d._project_model_path("models/extra parts/Part.STEP")
    assert rel is not None and rel.as_posix() == "models/extra parts/Part.STEP"
    assert PureWindowsPath("C:/project").joinpath(rel) == PureWindowsPath(
        "C:/project/models/extra parts/Part.STEP")
    for name in ("../private.step", "/absolute.step", "C:/outside.step",
                 "C:outside.step", "models/a.step:stream", "models\\part.step",
                 "models/$VAR.step", "CON.step", "models/NUL/part.step",
                 "models /part.step", "models./part.step", "models/x?.step"):
        assert preview3d._project_model_path(name) is None, name
