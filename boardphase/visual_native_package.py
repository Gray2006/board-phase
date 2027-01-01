"""Resolve the optional, locally installed visual raster package.

No import/execution from the add-on until the host opted in; no PATH search,
network access or automatic installation. Integrity check is a compatibility
barrier for a trusted local package, not a signature or adversarial sandbox.
"""
from dataclasses import dataclass
from importlib import metadata
import hashlib
import json
import os
from pathlib import Path
import platform
import stat

DIST = "boardphase-raster-visual"
VERSION = "0.1.0"
SCHEMA = "boardphase.visual-native/1"
PROTOCOL = "BPR1"
MAX_BINARY = 32 * 1024 * 1024
MAX_MANIFEST = 4096

@dataclass(frozen=True)
class Resolution:
    executable: Path | None
    status: str

def host_identity():
    system = platform.system()
    machine = platform.machine().lower()
    if machine in ("amd64", "x86_64"):
        machine = "x86_64"
    return system, machine

def _unique(pairs):
    out = {}
    for k, v in pairs:
        if k in out:
            raise ValueError("duplicate manifest key")
        out[k] = v
    return out

def resolve_native():
    system, machine = host_identity()
    if (system, machine) not in (("Linux", "x86_64"), ("Windows", "x86_64")):
        return Resolution(None, "unsupported")
    try:
        dist = metadata.distribution(DIST)
    except metadata.PackageNotFoundError:
        return Resolution(None, "missing")
    try:
        if dist.version != VERSION:
            raise ValueError("native package version")
        base = Path(dist.locate_file("boardphase_visual_native")).resolve(strict=True)
        manifest = (base / "manifest.json").resolve(strict=True)
        binary = (base / "bin" / ("bp-raster.exe" if system=="Windows" else "bp-raster")).resolve(strict=True)
        if not manifest.is_relative_to(base) or not binary.is_relative_to(base):
            raise ValueError("native path")
        if manifest.stat().st_size > MAX_MANIFEST:
            raise ValueError("manifest size")
        data = json.loads(manifest.read_text(encoding="utf-8"), object_pairs_hook=_unique)
        if not isinstance(data, dict) or set(data) != {"schema","protocol","version","system","machine","size","sha256"}:
            raise ValueError("manifest fields")
        if (data["schema"],data["protocol"],data["version"],data["system"],data["machine"]) != (SCHEMA,PROTOCOL,VERSION,system,machine):
            raise ValueError("native protocol")
        info = binary.stat()
        if not stat.S_ISREG(info.st_mode) or type(data["size"]) is not int or not 0 < info.st_size <= MAX_BINARY or info.st_size != data["size"]:
            raise ValueError("binary size")
        if system == "Linux" and not os.access(binary, os.X_OK):
            raise ValueError("executable bit")
        with binary.open("rb") as f:
            digest = hashlib.file_digest(f, "sha256").hexdigest()
        if data["sha256"] != digest:
            raise ValueError("binary digest")
        return Resolution(binary, "ready")
    except (OSError, ValueError, TypeError, KeyError):
        return Resolution(None, "integrity")
