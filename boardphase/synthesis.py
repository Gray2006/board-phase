"""Generate small, inspectable KiCad circuits with embedded symbols and footprints."""
import argparse
import math
import csv
import json
import re
import subprocess
from pathlib import Path
from uuid import uuid4


def plan(goal):
    kinds = [k for k, pattern in {
        "divider": r"分压|divider", "lowpass": r"低通|lowpass", "highpass": r"高通|highpass"
    }.items() if re.search(pattern, goal, re.I)]
    if len(kinds) != 1:
        raise ValueError("请选择一种原型：分压、RC 低通或 RC 高通")
    kind = kinds[0]
    # Series and shunt branches share the output node.
    pair = {"divider": "RR", "lowpass": "RC", "highpass": "CR"}[kind]
    values = {"R": "10k", "C": "100n"}
    parts = [("TP1","IN"), (pair[0]+"1",values[pair[0]]), ("TP2","OUT"),
             (pair[1]+str(pair.count(pair[1])),values[pair[1]]), ("TP3","GND")]
    return kind, parts


def symbol(kind):
    body = {
        "R": "(rectangle (start -2.54 1.016)(end 2.54 -1.016)(stroke (width 0.254)(type default))(fill (type none)))",
        "C": "".join(f"(polyline (pts (xy {x} -2.54)(xy {x} 2.54))(stroke (width 0.4)(type default))(fill (type none)))" for x in (-0.508,0.508)),
        "TP": "(circle (center 0 1.27)(radius 1.27)(stroke (width 0.254)(type default))(fill (type none)))"
    }[kind]
    pins = [(0,90)] if kind=="TP" else [(-5.08,0),(5.08,180)]
    length = {"R":2.54,"C":4.572,"TP":0}[kind]
    for i,(x,angle) in enumerate(pins,1):
        body += f'(pin passive line (at {x} 0 {angle})(length {length})(name "~")(number "{i}"))'
    return f'''(symbol "BP:{kind}" (pin_numbers hide)(pin_names hide)(in_bom yes)(on_board yes)
        (property "Reference" "{kind}" (at 0 5.08 0))
        (property "Value" "{kind}" (at 0 3.81 0))
        (symbol "{kind}_1_1" {body}))'''


def design(goal, target=None):
    """Target is a no-load divider ratio or a first-order RC corner in Hz."""
    if goal == "三路实验板":
        if target is not None:
            raise ValueError("三路实验板使用默认参数")
        return "lab", [plan(g)[1] for g in ("分压","低通","高通")]
    kind, parts = plan(goal)
    if target is not None:
        if kind == "divider":
            if not 0.01 <= target <= 0.99:
                raise ValueError("分压比应在 0.01 至 0.99")
            resistance = 10000 * (1-target) / target
        else:
            if not 10 <= target <= 10000:
                raise ValueError("截止频率应在 10 至 10000 Hz")
            resistance = 1 / (2 * math.pi * target * 100e-9)
        index = 3 if kind == "highpass" else 1
        parts[index] = ("R1",f"{resistance:.6g}")
    return kind, [parts]


def generate(goal, folder, engine="kicad-cli", *, target=None):
    kind, rows = design(goal,target)
    parts = []
    counts = {}
    for i,row in enumerate(rows):
        for ref,val in row:
            prefix = ref.rstrip("123")
            counts[prefix] = counts.get(prefix,0)+1
            if len(rows)>1 and prefix=="TP":
                val += str(i+1)
            parts.append((prefix+str(counts[prefix]),val))
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=False)
    base = folder/"Circuit"
    root = uuid4()
    sch = [f'(kicad_sch (version 20231120)(generator "boardphase")(uuid "{root}")(paper "A4")',
           "(lib_symbols "+"".join(symbol(k) for k in sorted({r.rstrip("0123456789") for r,_ in parts}))+")"]
    pcb = [f'''(kicad_pcb (version 20240108)(generator "boardphase")(general (thickness 1.6))
        (layers (0 "F.Cu" signal)(31 "B.Cu" signal)(36 "B.SilkS" user "b.silkscreen")
        (37 "F.SilkS" user "f.silkscreen")(44 "Edge.Cuts" user))
        (gr_rect (start 20 20)(end 44 {20+10*len(rows)})(stroke (width 0.05)(type default))(fill none)(layer "Edge.Cuts"))''']
    names = [""]+[val for ref,val in parts if ref.startswith("TP")]
    for n,name in enumerate(names[1:],1):
        pcb.append(f'(net {n} "/{name}")')
    for index,(ref,val) in enumerate(parts):
        row,i = divmod(index,5)
        y,sy = 25+10*row, round(76.2+25.4*row,2)
        k = ref.rstrip("0123456789")
        uid = uuid4()
        x, sx = 22+5*i, round(50.8+12.7*i,2)
        fp = "BP:"+("Probe" if k=="TP" else k+"_0805")
        sch.append(f'''(symbol (lib_id "BP:{k}")(at {sx} {sy} 0)(unit 1)(in_bom yes)(on_board yes)(uuid "{uid}")
          (property "Reference" "{ref}" (at {sx} {sy-6.35:.2f} 0))
          (property "Value" "{val}" (at {sx} {sy-3.81:.2f} 0))
          (property "Footprint" "{fp}" (at {sx} {sy} 0)(effects (font (size 1 1)) hide))
          (instances (project "Circuit" (path "/{root}" (reference "{ref}")(unit 1)))))''')
        pcb.append(f'''(footprint "{fp}" (layer "F.Cu")(uuid "{uuid4()}")(at {x} {y})
          (property "Reference" "{ref}" (at 0 -2 0)(layer "F.SilkS")(effects (font (size 0.8 0.8)(thickness 0.13))))
          (property "Value" "{val}" (at 0 2 0)(layer "F.SilkS")(effects (font (size 0.8 0.8)(thickness 0.13))))
          (path "/{root}/{uid}")(attr smd)''')
        if k=="TP":
            sch.append(f'(label "{val}" (at {sx} {sy} 270)(effects (font (size 1 1))(justify left bottom)))')
        for pin,dx in enumerate([0] if k=="TP" else [-1,1],1):
            net = 3*row+i//2+pin
            pcb.append(f'(pad "{pin}" smd rect (uuid "{uuid4()}")(at {dx} 0)(size 1.2 1.4)(layers "F.Cu" "F.Mask" "F.Paste")(net {net} "/{names[net]}"))')
        pcb.append(")")
        if i:
            a,b = (x-5,x-1) if i%2 else (x-4,x)
            left,right = (sx-12.7,sx-5.08) if i%2 else (sx-7.62,sx)
            sch.append(f'(wire (pts (xy {left:.2f} {sy})(xy {right:.2f} {sy}))(stroke (width 0)(type default)))')
            pcb.append(f'(segment (uuid "{uuid4()}")(start {a} {y})(end {b} {y})(width 0.3)(layer "F.Cu")(net {3*row+(i+1)//2}))')
    sch.append('(sheet_instances (path "/" (page "1"))))')
    pcb.append(")")
    for suffix,lines in [(".kicad_sch",sch),(".kicad_pcb",pcb)]:
        base.with_suffix(suffix).write_text("\n".join(lines),encoding="utf8")
    base.with_suffix(".kicad_pro").write_text("{}",encoding="utf8")
    for command,check,suffix,extra in [("sch","erc",".kicad_sch",[]),("pcb","drc",".kicad_pcb",["--schematic-parity"])]:
        result = subprocess.run([engine,command,check,*extra,"--severity-error","--exit-code-violations",
            "--format","json","-o",str(folder/(check+".json")),str(base.with_suffix(suffix))],
            capture_output=True,timeout=90)
        if result.returncode:
            raise ValueError(f"{check} 未通过，请查看 {folder} "+result.stderr.decode(errors="replace")[:300])
        evidence = json.loads((folder/(check+".json")).read_text(encoding="utf8"))
        if check=="erc":
            clean = evidence["sheets"] and all(not sheet["violations"] for sheet in evidence["sheets"])
        else:
            clean = all(evidence[field]==[] for field in ("violations","unconnected_items","schematic_parity"))
        if not clean or not evidence["kicad_version"].startswith("10."):
            raise ValueError("需要 KiCad 10，且检查无错误")
    with (folder/"BOM.csv").open("w",encoding="utf-8-sig",newline="") as stream:
        writer=csv.writer(stream)
        writer.writerow(["Reference","Value","Footprint"])
        for ref,val in parts:
            writer.writerow([ref,val,"BP:Probe" if ref.startswith("TP") else "BP:"+ref[0]+"_0805"])
    (folder/"verified.json").write_text(json.dumps(dict(template=kind,parts=parts,target=target)),encoding="utf8")
    return base.with_suffix(".kicad_pcb")


if __name__=="__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("goal")
    parser.add_argument("folder")
    args = parser.parse_args()
    print(generate(args.goal,args.folder))
