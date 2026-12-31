"""Native, local KiCad 3D preview with explicit coverage and source evidence.

No model synthesis, electrical acceptance or manufacturing claim is made here.
The original PCB is never passed to the native renderer.
"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path, PurePosixPath, PureWindowsPath
import shutil
import struct
import subprocess
import tempfile

from .repair import Atom, _atoms, _kind


SCHEMA = "boardphase.native-3d/1"
MAX_INPUT = 64 * 1024 * 1024
MAX_OUTPUT = 256 * 1024 * 1024
MAX_MODELS = 128 * 1024 * 1024


def _digest(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def _valid_file(path: Path, maximum: int) -> None:
    if path.is_symlink() or not path.is_file() or not 0 < path.stat().st_size <= maximum:
        raise ValueError("文件不存在、为空、过大或为符号链接")


def _png(path: Path) -> dict:
    _valid_file(path, MAX_OUTPUT)
    with path.open("rb") as stream:
        head = stream.read(24)
    if len(head) != 24 or head[:16] != b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR":
        raise ValueError("原生 PNG 文件头无效")
    width, height = struct.unpack(">II", head[16:24])
    # KiCad 10 may crop its requested viewport (observed 984 x 704).
    if not (936 <= width <= 1000 and 656 <= height <= 720):
        raise ValueError("原生预览尺寸异常")
    return {"width": width, "height": height, "requested_width": 1000, "requested_height": 720}


def _glb(path: Path, expected_refs: set[str] | None = None) -> dict:
    _valid_file(path, MAX_OUTPUT)
    if path.stat().st_size < 28:
        raise ValueError("GLB 文件过短")
    with path.open("rb") as stream:
        magic, version, size = struct.unpack("<4sII", stream.read(12))
        if magic != b"glTF" or version != 2 or size != path.stat().st_size:
            raise ValueError("GLB 头或长度无效")
        length, chunk = struct.unpack("<I4s", stream.read(8))
        if chunk != b"JSON" or not 0 < length <= min(size - 20, 16 * 1024 * 1024):
            raise ValueError("GLB JSON 块无效")
        model = json.loads(stream.read(length))
        count = 0
        while stream.tell() < size:
            raw = stream.read(8)
            if len(raw) != 8:
                raise ValueError("GLB 残缺块头")
            n, kind = struct.unpack("<I4s", raw)
            if kind != b"BIN\x00" or n <= 0 or stream.tell() + n > size:
                raise ValueError("GLB 二进制块无效")
            stream.seek(n, os.SEEK_CUR)
            count += 1
        if count != 1:
            raise ValueError("GLB 缺少独立二进制数据")
    if model.get("asset", {}).get("version") != "2.0" or not model.get("meshes"):
        raise ValueError("GLB 未包含可预览网格")
    if any("uri" in item for key in ("buffers", "images") for item in model.get(key, [])):
        raise ValueError("GLB 包含外部资源")
    nodes, meshes = model.get("nodes", []), model["meshes"]
    def has_mesh(index):
        seen, stack = set(), [index]
        while stack:
            i = stack.pop()
            if type(i) is not int or not 0 <= i < len(nodes) or i in seen:
                continue
            seen.add(i)
            node = nodes[i]
            mesh = node.get("mesh")
            if type(mesh) is int and 0 <= mesh < len(meshes):
                return True
            stack.extend(node.get("children", []))
        return False
    # A matching native GLB node with actual mesh descendants is stronger than
    # the existence of a source model path, but not proof of mechanical fit.
    exported = []
    for ref in sorted(expected_refs or ()):
        hits = [i for i, node in enumerate(nodes) if node.get("name") == ref]
        if len(hits) == 1 and has_mesh(hits[0]):
            exported.append(ref)
    return {"mesh_count": len(meshes), "node_count": len(nodes),
            "named_component_meshes": exported}


def _run(engine: str, args: list[str], directory: Path) -> subprocess.CompletedProcess:
    env = os.environ.copy()
    # Keep renderer's writable preferences confined to this disposable directory.
    for key, name in (("XDG_CACHE_HOME", "cache"), ("XDG_CONFIG_HOME", "config"),
                      ("XDG_DATA_HOME", "data")):
        env[key] = str(directory / name)
    try:
        result = subprocess.run([engine, *args], cwd=directory, env=env,
                                capture_output=True, text=True, errors="replace", timeout=120)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise ValueError("原生 3D 引擎不可用或超时") from exc
    if result.returncode:
        raise ValueError("原生 3D 命令失败：" + " ".join(args[:2]) + f" ({result.returncode})")
    return result


def _project_model_path(name: str) -> PurePosixPath | None:
    """Check the KiCad slash-delimited name before native path conversion."""
    rel = PurePosixPath(name)
    if (not rel.parts or rel.is_absolute() or ".." in rel.parts or
            rel.suffix.lower() not in {".step", ".stp", ".wrl"} or
            any(c in name for c in '\\:$<>|"?*') or
            any(ord(c) < 32 for c in name) or
            any(part.endswith((" ", ".")) or PureWindowsPath(part).is_reserved()
                for part in rel.parts)):
        return None
    return rel


def _local_models(footprints: list, board: Path, scratch: Path | None) -> dict:
    """Inventory or copy explicitly referenced project-local STEP/VRML assets only."""
    files = {}
    unresolved = 0
    total = 0
    for footprint in footprints:
        for row in footprint[1:]:
            if not isinstance(row, list) or _kind(row) != "model":
                continue
            if len(row) < 2 or not isinstance(row[1], Atom):
                unresolved += 1
                continue
            value = row[1].value
            prefix = "${KIPRJMOD}/"
            if not value.startswith(prefix):
                unresolved += 1
                continue
            rel = _project_model_path(value[len(prefix):])
            if rel is None:
                unresolved += 1
                continue
            candidate = board.parent / rel
            try:
                if (board.parent not in candidate.resolve().parents or
                        any((board.parent / Path(*rel.parts[:i])).is_symlink()
                            for i in range(1, len(rel.parts) + 1))):
                    unresolved += 1
                    continue
                _valid_file(candidate, MAX_INPUT)
            except (OSError, RuntimeError, ValueError):
                unresolved += 1
                continue
            name = rel.as_posix()
            if name not in files:
                total += candidate.stat().st_size
                if total > MAX_MODELS:
                    raise ValueError("本地模型资产总量过大")
                digest = _digest(candidate)
                if scratch is not None:
                    target = scratch / rel
                    target.parent.mkdir(parents=True, exist_ok=True)
                    if target.exists() or target.is_symlink():
                        raise ValueError("器件模型目标已存在，拒绝覆盖")
                    shutil.copyfile(candidate, target)
                    if _digest(target) != digest or _digest(candidate) != digest:
                        raise ValueError("器件模型复制期间已变更")
                files[name] = digest
    return {"copied_files": {name: digest for name, digest in sorted(files.items())},
            "unresolved_references": unresolved}


def local_model_manifest(board: Path, dest: Path | None = None) -> dict:
    """Only explicitly referenced, verified local files; no library lookup or download."""
    board = Path(board)
    _valid_file(board, MAX_INPUT)
    board = board.resolve()
    if dest is not None:
        dest = Path(dest).resolve()
        if dest == board.parent or board.parent in dest.parents:
            raise ValueError("模型副本必须位于原工程外")
    root = _atoms(board.read_text(encoding="utf-8"))
    footprints = [r for r in root[1:] if isinstance(r, list) and _kind(r) == "footprint"]
    result = _local_models(footprints, board, dest)
    return {"files": result["copied_files"], "unresolved_references": result["unresolved_references"]}


def export_preview(board: Path, out: Path, engine: str = "kicad-cli", *, view: str = "top") -> dict:
    if view not in {"top", "bottom", "isometric"}:
        raise ValueError("未知预览方向")
    board, out = Path(board), Path(out)
    _valid_file(board, MAX_INPUT)
    if board.suffix != ".kicad_pcb":
        raise ValueError("当前原生 3D 入口仅支持 KiCad PCB")
    board, out = board.resolve(), out.resolve()
    if out == board.parent or board.parent in out.parents:
        raise ValueError("预览输出须位于原工程外")
    if out.exists():
        raise FileExistsError(out)
    data = board.read_bytes()
    source_sha = hashlib.sha256(data).hexdigest()
    root = _atoms(data.decode("utf-8"))
    footprints = [r for r in root[1:] if isinstance(r, list) and _kind(r) == "footprint"]
    refs = 0
    expected_refs = set()
    for row in footprints:
        if not any(isinstance(c, list) and _kind(c) == "model" for c in row[1:]):
            continue
        refs += 1
        for c in row[1:]:
            if (isinstance(c, list) and _kind(c) == "property" and len(c) >= 3
                    and isinstance(c[1], Atom) and c[1].value == "Reference"
                    and isinstance(c[2], Atom)):
                expected_refs.add(c[2].value)
    out.mkdir(parents=True, exist_ok=False)
    # Keep a valid native image even when the independent GLB exporter fails.
    with tempfile.TemporaryDirectory(prefix="boardphase-preview-") as name:
        scratch = Path(name)
        snapshot = scratch / board.name
        snapshot.write_bytes(data)
        model_assets = _local_models(footprints, board, scratch)
        version = _run(engine, ["version"], scratch).stdout.strip()
        if not version.startswith("10."):
            raise ValueError("此预览入口需要 KiCad 10")
        image, glb = scratch / "board.png", scratch / "board.glb"
        angle = ["--rotate", "40,0,35"] if view == "isometric" else ["--side", view]
        _run(engine, ["pcb", "render", "--width", "1000", "--height", "720",
                      *angle, "--quality", "high", "--background", "opaque",
                      "--output", str(image), str(snapshot)], scratch)
        image_info = _png(image)
        exports = [(image, image_info)]
        glb_info = None
        body_info = None
        body_error = None
        mesh_error = None
        try:
            _run(engine, ["pcb", "export", "glb", "--include-pads", "--include-tracks",
                          "--include-silkscreen", "--include-soldermask", "-o", str(glb),
                          str(snapshot)], scratch)
            glb_info = _glb(glb, expected_refs)
            exports.append((glb, glb_info))
        except (OSError, ValueError, TypeError, KeyError, struct.error) as exc:
            mesh_error = type(exc).__name__
            # A rejected assembly export is never published. Native board-only
            # geometry is a separate, explicitly incomplete viewing artifact.
            body = scratch / "board-body.glb"
            try:
                _run(engine, ["pcb", "export", "glb", "--board-only", "-o", str(body),
                              str(snapshot)], scratch)
                body_info = _glb(body)
                exports.append((body, {**body_info, "geometry_scope": "board_body_only"}))
            except (OSError, ValueError, TypeError, KeyError, struct.error) as body_exc:
                body_error = type(body_exc).__name__
        if (_digest(board) != source_sha or _digest(snapshot) != source_sha or
                _local_models(footprints, board, None) != model_assets):
            raise ValueError("源 PCB 或已引用的本地模型已变更，拒绝确认预览")
        outputs = {}
        for path, info in exports:
            target = out / path.name
            shutil.copyfile(path, target)
            outputs[target.name] = {"sha256": _digest(target), "bytes": target.stat().st_size, **info}
    report = {
        "schema": SCHEMA, "status": "native_geometry_exported" if glb_info else "native_preview_partial",
        "engine_version": version, "view": view, "glb_error_type": mesh_error,
        "board_body_glb_status": ("not_requested" if glb_info else
                                  "native_board_body_only" if body_info else "export_failed"),
        "board_body_glb_error_type": body_error,
        "pcb_sha256": source_sha, "source_pcb_unchanged": True,
        "outputs": outputs, "footprints": len(footprints),
        "footprints_with_model_reference": refs, "local_model_assets": model_assets,
        "loaded_component_models": None,
        "named_component_meshes": glb_info["named_component_meshes"] if glb_info else None,
        "assembly_complete": False, "electrical_check": "not_performed_by_preview",
        "limits": "PCB 快照及明确引用的项目本地模型；不复制项目配置或第三方库。"
                  "未独立核对器件模型加载覆盖、机械公差、实物或制造条件。"
    }
    with (out / "preview.json").open("x", encoding="utf-8") as stream:
        json.dump(report, stream, ensure_ascii=False, indent=2)
    return report
