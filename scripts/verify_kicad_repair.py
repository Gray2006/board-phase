"""Run real repair and rollback cases on copies of two public KiCad projects.

The input checkouts must include their pinned local library submodules.
No circuit modification is applied to either original checkout.
"""
import argparse
import hashlib
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
RTC_TRACK="2ff86aa9-27c7-4889-95ea-a9e4ce14563d"
SILK="99a4ac1e-dc23-4cb8-8df0-2bb027468a5b"


def clone(source, dest):
    shutil.copytree(source,dest,ignore=shutil.ignore_patterns(".git",".agents",".github","*.kicad_prl","AGENTS.md","CLAUDE.md"))


def narrow(board, count, selected=None):
    raw=board.read_text(encoding="utf-8")
    parts=re.findall(r"(?m)^\t\(segment\n(?:^\t\t.*\n)+^\t\)\n",raw)
    chosen=[]
    for part in parts:
        net=re.search(r'\(net "([^"]+)"\)',part)
        width=re.search(r'\(width ([0-9.]+)\)',part)
        uuid=re.search(r'\(uuid "([^"]+)"\)',part)
        if not net or not uuid or not width or float(width[1])<0.15:continue
        if selected and uuid[1]!=selected:continue
        if net[1] in [n for n,_ in chosen]:continue
        raw=raw.replace(part,part.replace(width[0],"(width 0.0001)",1),1)
        chosen.append((net[1],uuid[1]))
        if len(chosen)==count:break
    if len(chosen)!=count:raise RuntimeError("Expected pinned tracks missing")
    board.write_text(raw,encoding="utf-8")
    return chosen


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def run_case(board,out,engine,expected,attempts=16):
    before=digest(board)
    subprocess.run([sys.executable,"-m","boardphase.cli","kicad-repair","--board",str(board),
                    "--out",str(out),"--max-attempts",str(attempts),"--engine",engine],cwd=ROOT,check=True)
    result=json.loads((out/"repair.json").read_text(encoding="utf-8"))
    if digest(board)!=before or not result["source_unchanged"]:raise RuntimeError("Original input changed")
    if (result["accepted_count"],result["rolled_back_count"])!=expected:
        raise RuntimeError(f" Unexpected repair results: {result}")
    return result


def main():
    p=argparse.ArgumentParser();p.add_argument("--rtc",type=Path,required=True)
    p.add_argument("--sensor",type=Path,required=True);p.add_argument("--out",type=Path,required=True)
    p.add_argument("--engine",default="kicad-cli");a=p.parse_args()
    out=a.out.resolve();out.mkdir(parents=True,exist_ok=False)
    rtc=a.rtc.resolve();sensor=a.sensor.resolve()
    results={}
    for label,src,file in (("rtc",rtc,"DS3231.kicad_pcb"),("sensor",sensor,"MAX31865.kicad_pcb"),
                           ("silk",rtc,"DS3231.kicad_pcb"),("rollback",rtc,"DS3231.kicad_pcb"),("control",rtc,"DS3231.kicad_pcb")):
        project=out/(label+"-input");clone(src,project);board=project/file
        if label=="rtc":narrow(board,1,RTC_TRACK);expected=(1,0)
        elif label=="sensor":narrow(board,4);expected=(4,0)
        elif label=="silk":
            raw=board.read_text(encoding="utf-8");idx=raw.rfind(")")
            text=f'\t(gr_text "BP" (at 137.1 105 90) (layer "F.SilkS") (uuid "{SILK}") (effects (font (size 1 1) (thickness 0.15))))\n'
            board.write_text(raw[:idx]+text+raw[idx:],encoding="utf-8");expected=(1,0)
        elif label=="rollback":
            narrow(board,1,RTC_TRACK)
            rules=board.with_suffix(".kicad_dru")
            rules.write_text(rules.read_text()+'\n(rule "Controlled rollback challenge"\n (condition "A.NetName == \'/32KHZ\'")\n (constraint track_width (min 1mm)))\n',encoding="utf-8")
            expected=(0,5)
        else:expected=(0,0)
        result=run_case(board,out/(label+"-result"),a.engine,expected,5 if label=="rollback" else 16)
        results[label]=result
    (out/"summary.json").write_text(json.dumps(results,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    print({k:(v["accepted_count"],v["rolled_back_count"]) for k,v in results.items()})


if __name__=="__main__":
    main()
