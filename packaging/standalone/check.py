"""Build and smoke-test the preview installer on a disposable Windows runner."""

import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

if sys.platform != "win32" or os.getenv("RUNNER_ENVIRONMENT") != "github-hosted":
    raise SystemExit("Install tests require a disposable hosted Windows runner")

source = Path(__file__).resolve().parent
root = source.parents[1]
work = Path(tempfile.mkdtemp(dir=os.environ["RUNNER_TEMP"]))
base = Path(sys.base_prefix)
payload = work / "payload"
payload.mkdir()


def run(*args):
    print("Running", args[0], flush=True)
    result = subprocess.run(
        args,
        check=False,
        cwd=work,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        timeout=360,
    )
    if result.returncode:
        message = " ".join(result.stdout.decode(errors="replace")[-900:].splitlines())
        probe = args[-1][:100] if "-c" in args else " ".join(map(str, args[1:4]))
        print(
            f"::error::{args[0]} exit {result.returncode} {probe} {message}", flush=True
        )
        result.check_returncode()


for pattern in (
    "python.exe",
    "pythonw.exe",
    "python*.dll",
    "vcruntime*.dll",
    "LICENSE.txt",
):
    for path in base.glob(pattern):
        shutil.copy2(path, payload)
for name in ("Lib", "DLLs", "tcl"):
    shutil.copytree(
        base / name,
        payload / name,
        ignore=shutil.ignore_patterns("site-packages", "__pycache__"),
    )
for name in ("start.py", "project.ico"):
    shutil.copy2(source / name, payload)
run(
    sys.executable,
    "-I",
    "-m",
    "pip",
    "install",
    "--no-compile",
    "--target",
    payload / "Lib/site-packages",
    root,
    "git+https://github.com/Gray2006/AGH.git@fa8e5fde303500579f52a69a98b89669b7877576#subdirectory=native/evidence",
    root / "native/geometry",
    "PySide6==6.10.3",
    "git+https://github.com/Gray2006/AGH.git@fa8e5fde303500579f52a69a98b89669b7877576",
)
(payload / "Scripts").mkdir(exist_ok=True)
shutil.copy2(root / "native/target/release/bp-raster.exe", payload / "Scripts")
compiler = Path(os.environ["ProgramFiles(x86)"]) / "Inno Setup 6/ISCC.exe"
recipe = (source / "install.iss").read_text()
if not (compiler.parent / "Languages/ChineseSimplified.isl").exists():
    recipe = "\n".join(
        line for line in recipe.splitlines() if "ChineseSimplified" not in line
    )
(work / "install.iss").write_text(recipe)
run(compiler, "/Q", "install.iss")
(installer,) = (work / "Output").glob("*.exe")
app = work / "Installed Preview"
silent = ("/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART")
previous = Path(os.environ["RUNNER_TEMP"]) / "old-preview"
(old_setup,) = previous.glob("*/Output/*.exe")
python = app / "python.exe"
marker = app / "用户记录.txt"
run(old_setup, *silent, f"/DIR={app}")
try:
    run(
        python,
        "-IB",
        "-c",
        "import agh; assert agh.__version__ == '5.14.0', agh.__version__",
    )
    marker.write_bytes(b"preserve-on-upgrade")
    for attempt in range(2):
        run(installer, *silent, f"/DIR={app}")
        assert marker.read_bytes() == b"preserve-on-upgrade"
        metadata = sorted(
            p.name for p in (app / "Lib/site-packages").glob("agh_gestalt-*.dist-info")
        )
        if metadata != ["agh_gestalt-5.16.0.dist-info"]:
            raise RuntimeError(f"Unexpected AGH installation metadata: {metadata}")
        run(
            python,
            "-IB",
            "-c",
            "import agh, agh_evidence; from importlib.metadata import version; "
            "assert agh.__version__ == '5.16.0' and agh_evidence.API_VERSION == 1; "
            "assert version('agh-gestalt') == '5.16.0', version('agh-gestalt')",
        )

    run(
        python,
        "-IB",
        "-c",
        "import bp_geometry; from boardphase.rust_view import BINARY; assert BINARY.is_file()",
    )
    run(python, "-IB", "-X", "utf8", app / "start.py", "--self-test-preview")
finally:
    run(app / "unins000.exe", *silent)
    assert marker.read_bytes() == b"preserve-on-upgrade"
    if python.exists() or (app / "start.py").exists():
        raise RuntimeError("Installer left application files behind")
