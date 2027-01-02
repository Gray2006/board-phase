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
        message = result.stdout.decode(errors="replace")[-900:].replace("\n", " ")
        print(f"::error::{args[0]} {message}")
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
    root / "native/geometry",
    "PySide6==6.10.3",
    "git+https://github.com/Gray2006/AGH.git@36ec0da031c5819fe207cd9bfa8265a99c68868d",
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
for attempt in range(2):
    run(installer, *silent, f"/DIR={app}")
try:
    python = app / "python.exe"
    run(
        python,
        "-IB",
        "-c",
        "import bp_geometry; from boardphase.rust_view import BINARY; assert BINARY.is_file()",
    )
    run(python, "-IB", "-X", "utf8", app / "start.py", "--self-test-preview")
finally:
    run(app / "unins000.exe", *silent)
    if python.exists() or (app / "start.py").exists():
        raise RuntimeError("Installer left application files behind")
