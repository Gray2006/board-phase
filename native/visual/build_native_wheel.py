"""Build a platform-tagged add-on wheel from an explicit host release binary.

Run only in an isolated candidate. Does not install/publish anything.
"""
from pathlib import Path
import argparse, hashlib, json, platform, shutil, subprocess, sys, tempfile, struct
NAME="boardphase_raster_visual"
VERSION="0.1.0"

def main():
    cli=argparse.ArgumentParser()
    cli.add_argument("binary",type=Path)
    cli.add_argument("wheel_dir",type=Path)
    args=cli.parse_args()
    source=args.binary.resolve(strict=True)
    system=platform.system()
    machine=platform.machine().lower()
    if machine in ("amd64","x86_64"):machine="x86_64"
    tags={("Linux","x86_64"):"linux_x86_64",("Windows","x86_64"):"win_amd64"}
    tag=tags.get((system,machine))
    if not tag:raise SystemExit("host unsupported; no misleading platform wheel")
    size=source.stat().st_size
    if not 0<size<=32*1024*1024:raise SystemExit("binary length")
    with source.open("rb") as f:
        header=f.read(64)
        if len(header)!=64:
            raise SystemExit("binary header truncated")
        if system=="Linux":
            if header[:6]!=b"\x7fELF\x02\x01" or struct.unpack_from("<H",header,18)[0]!=62:
                raise SystemExit("not little-endian ELF64 x86-64")
        else:
            pe_offset=struct.unpack_from("<I",header,60)[0]
            if header[:2]!=b"MZ" or not 64<=pe_offset<=min(size-26,1024*1024):
                raise SystemExit("not a bounded PE header")
            f.seek(pe_offset);pe=f.read(26)
            if pe[:6]!=b"PE\x00\x00\x64\x86" or struct.unpack_from("<H",pe,24)[0]!=0x20b:
                raise SystemExit("not PE32+ AMD64")
        f.seek(0);digest=hashlib.file_digest(f,"sha256").hexdigest()
    dest=args.wheel_dir.resolve()
    dest.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="bp-visual-wheel-") as temp:
        root=Path(temp);pkg=root/"boardphase_visual_native";(pkg/"bin").mkdir(parents=True)
        binary=pkg/"bin"/("bp-raster.exe" if system=="Windows" else "bp-raster")
        shutil.copy2(source,binary)
        if system=="Linux":binary.chmod(0o755)
        (pkg/"__init__.py").write_text('"""Optional BoardPhase local visual renderer; no import side effects."""\n')
        (pkg/"manifest.json").write_text(json.dumps({"schema":"boardphase.visual-native/1","version":VERSION,"protocol":"BPR1","system":system,"machine":machine,"size":size,"sha256":digest},sort_keys=True)+"\n")
        di=root/f"{NAME}-{VERSION}.dist-info";di.mkdir()
        (di/"METADATA").write_text("Metadata-Version: 2.1\nName: boardphase-raster-visual\nVersion: 0.1.0\nSummary: Optional BoardPhase visual raster prototype for isolated research\nRequires-Python: >=3.11\nLicense: MIT\n\n")
        (di/"WHEEL").write_text(f"Wheel-Version: 1.0\nGenerator: boardphase local native-wheel builder\nRoot-Is-Purelib: false\nTag: py3-none-{tag}\n")
        (di/"RECORD").touch()
        license_path=Path(__file__).with_name("LICENSE")
        if license_path.is_file():shutil.copy2(license_path,di/"LICENSE")
        subprocess.run([sys.executable,"-m","wheel","pack",str(root),"--dest-dir",str(dest)],check=True)
    print(f"{NAME}-{VERSION}-py3-none-{tag}.whl",digest,size)

if __name__=="__main__":main()
