"""Held-out real KiCad comparison: cold, positive, mixed, coarse-policy replay.

Provide already-verified RTC/sensor/rollback transaction directories produced
by verify_kicad_repair.py and an untouched public BME680 checkout with libraries.
This deliberately injects two controlled violations only into a new copy.
"""
import argparse
import json
import subprocess
from pathlib import Path

from boardphase.agent import Agent, REQUEST
from boardphase.kicad import collect, verify, write_json_new
from boardphase.learning import LearningJournal
from boardphase.repair import _guard, plans, repair
from boardphase.repair_report import build_report, write_report
from verify_kicad_repair import clone, digest, narrow

TRACK="18223476-7007-4663-b74f-b3fa175852c6"
SILK="be5bafe0-3ba7-41f6-a532-4d571a35fe00"
HELDOUT_COMMIT="2e2203617b65cf5a46a29c17a8726624ca91002b"

def train(journal, training, mixed):
    for name in ("rtc","sensor") + (("rollback",) if mixed else ()):
        folder=training/(name+"-result")
        source=verify(json.loads((folder/"source-check.json").read_text(encoding="utf-8")))
        expected="MAX31865.kicad_pcb" if name=="sensor" else "DS3231.kicad_pcb"
        if source["board"]!=expected:
            raise RuntimeError("Training fixture identity must differ from held-out board")
        journal.ingest(folder)
    return journal.strategy()

def run(args):
    out=args.out.resolve()
    out.mkdir(parents=True,exist_ok=False)
    source=args.heldout.resolve()
    commit=subprocess.check_output(["git","-C",str(source),"rev-parse","HEAD"],text=True).strip()
    if commit!=HELDOUT_COMMIT:
        raise RuntimeError("Held-out fixture commit does not match pinned test")
    input_sha=digest(source/"BME680.kicad_pcb")
    clone(source,out/"held-out")
    board=out/"held-out/BME680.kicad_pcb"
    narrow(board,1,TRACK)
    raw=board.read_text(encoding="utf-8");idx=raw.rfind(")")
    line=f'\t(gr_text "BP" (at 150 96.2 0) (layer "F.SilkS") (uuid "{SILK}") (effects (font (size 1 1) (thickness 0.15))))\n'
    board.write_text(raw[:idx]+line+raw[idx:],encoding="utf-8")
    heldout_sha=digest(board)
    baseline=collect(board,args.engine)
    initial=plans(baseline)
    assert any(p["kind"]=="minimum_width" and p["uuid"]==TRACK for p in initial)
    assert any(p["kind"]=="move_silk_text" and p["uuid"]==SILK for p in initial)
    result={"schema":"boardphase.learning-policy-ab/1","engine_version":baseline["engine_version"],
            "heldout_commit":commit,"heldout_source_sha256":input_sha,"injected_board_sha256":heldout_sha,
            "injection":{"track_uuid":TRACK,"silk_uuid":SILK},
            "baseline_observations":len(baseline["result"]["issues"]),"candidate_kinds":sorted({p["kind"] for p in initial}),
            "candidate_count":len(initial),"max_attempts":1,"cases":[]}
    for mode in ("cold","positive","mixed","coarse_replay"):
        j=LearningJournal(out/(mode+".sqlite"))
        strategy=train(j,args.training,mode in ("mixed","coarse_replay")) if mode!="cold" else j.strategy()
        target=out/(mode+"-result")
        if mode=="coarse_replay":
            # Old 1.2.0 authoritatively used coarse weights. Replay the exact
            # old ordering with the same unchanged acceptance gates.
            weights={(r["engine_version"],r["rule"],r["kind"]):r["priority_weight"] for r in strategy["priorities"]}
            repair(board,target,args.engine,1,priority=weights)
            report=write_report(target)
        else:
            a=Agent(out,journal=mode+".sqlite",kicad_engine=args.engine)
            a.execute({"schema":REQUEST,"id":mode,"action":"repair_copy","args":{
                "engine":"kicad","project":"held-out/BME680.kicad_pcb","out":mode+"-result","max_attempts":1}})
            report=build_report(target)
        final=verify(json.loads((target/"final.json").read_text(encoding="utf-8")))
        reopened=collect(target/"candidate/BME680.kicad_pcb",args.engine)
        okay,_,_= _guard(final,reopened)
        assert okay and reopened["project_files"]==final["project_files"]
        assert digest(board)==heldout_sha and digest(source/"BME680.kicad_pcb")==input_sha
        first=report["attempts"][0]
        result["cases"].append({"mode":mode,"strategy_before":strategy,
                                "first_choice":{k:first[k] for k in ("kind","rule","uuid","status","recorded_reason","ordering")},
                                "counts":report["counts"],
                                "attempts_to_first_acceptance":next((n for n,r in enumerate(report["attempts"],1) if r["status"]=="accepted_candidate"),None),
                                "candidate_verified":report["candidate_verification"]=="candidate_files_verified",
                                "independent_reopen_verified":okay,"source_unchanged":True,"model_calls":0})
    result["expected_10_0_8_outcome"] = "not_asserted_other_engine_version"
    if result["engine_version"]=="10.0.8":
        modes={r["mode"]:r for r in result["cases"]}
        expected=all(modes[m]["counts"]["accepted"]==1 and modes[m]["counts"]["rolled_back"]==0
                     for m in ("cold","positive","mixed")) and modes["coarse_replay"]["counts"]["accepted"]==0 and modes["coarse_replay"]["counts"]["rolled_back"]==1
        result["expected_10_0_8_outcome"]="matched" if expected else "different"
        write_json_new(out/"summary.json",result)
        if not expected:
            raise RuntimeError("Pinned engine held-out results differ from expected: see summary.json")
    else:
        write_json_new(out/"summary.json",result)
    for item in result["cases"]:
        print(item["mode"],item["first_choice"]["kind"],item["counts"],item["independent_reopen_verified"])

def main():
    p=argparse.ArgumentParser()
    p.add_argument("--training",type=Path,required=True)
    p.add_argument("--heldout",type=Path,required=True)
    p.add_argument("--out",type=Path,required=True)
    p.add_argument("--engine",default="kicad-cli")
    run(p.parse_args())

if __name__=="__main__":
    main()
