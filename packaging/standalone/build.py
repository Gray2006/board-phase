"""Rebuild from the extracted runtime bundle using stock Windows CPython with Tcl/Tk."""
import argparse
import os
from pathlib import Path
import shutil
import subprocess
import sys

parser = argparse.ArgumentParser()
parser.add_argument("runtime", type=Path)
parser.add_argument("--iscc", default="ISCC.exe")
args = parser.parse_args()
bundle = args.runtime.resolve()
if sys.platform != "win32" or sys.version_info[:2] != (3, 12) or sys.maxsize < 2**32:
    parser.error("Use Windows CPython 3.12 x64 with Tcl/Tk")
os.chdir(Path(__file__).parent)
subprocess.run([sys.executable, "-I", bundle / "handoff.py"], check=True)
base = Path(sys.base_prefix)
out = Path("payload")
out.mkdir(exist_ok=False)
for pattern in ("python*.exe", "python*.dll", "vcruntime*.dll", "LICENSE.txt"):
    for path in base.glob(pattern):
        shutil.copy2(path, out)
for name in ("Lib", "DLLs", "tcl"):
    shutil.copytree(base / name, out / name, ignore=shutil.ignore_patterns("site-packages", "__pycache__"))
site = out / "Lib/site-packages"
pip = [sys.executable, "-I", "-m", "pip", "install", "--no-compile", "--target", str(site)]
subprocess.run([*pip, "-r", "requirements.txt"], check=True)

hosts = ['agh_gestalt', 'boardphase']
extensions = ['agh_evidence_preview', 'bp_geometry_preview']
wheels = []
for folder, wanted in (("wheels", hosts), ("win", extensions)):
    for name in wanted:
        wheel, = (bundle / folder).glob(name + "-*.whl")
        wheels.append(wheel)
subprocess.run([*pip, "--no-index", "--no-deps", *wheels], check=True)
for path in [Path("start.py"),Path("project.ico"),*Path(".").glob("*.cmd")]:
    shutil.copy2(path,out)
(out/"Scripts").mkdir(exist_ok=True)
shutil.copy2(bundle/"win/bp-raster.exe",out/"Scripts")
subprocess.run([out/"python.exe","-IB","-X","utf8",out/"start.py","--self-test"],check=True)
subprocess.run([args.iscc,"install.iss"],check=True)
