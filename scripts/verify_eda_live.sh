#!/usr/bin/env bash
# Only run in a disposable CI environment with the pinned public fixture.
set -euo pipefail
exe=$1
root=$2
out=$3
mkdir -p "$root"/{profile,config,data,cache,runtime} "$out"
chmod 700 "$root/runtime"
# Keep the normal desktop sandbox. No account, network endpoint or login is configured.
export EDA_EXE="$exe" EDA_ROOT="$root"
wrapper="$root/cli"
cat > "$wrapper" <<'WRAPPER'
#!/usr/bin/env bash
set -euo pipefail
export HOME="$EDA_ROOT/profile" XDG_CONFIG_HOME="$EDA_ROOT/config" XDG_DATA_HOME="$EDA_ROOT/data" XDG_CACHE_HOME="$EDA_ROOT/cache" XDG_RUNTIME_DIR="$EDA_ROOT/runtime"
if [[ ${1:-} == open && " $* " != *" --mode "* ]]; then
  set -- "$@" --mode offline
fi
exec "$EDA_EXE" "$@"
WRAPPER
chmod u+x "$wrapper"
trap 'timeout 20 "$wrapper" stop > "$out/stop.json" 2>"$out/stop.stderr" || true' EXIT

timeout 30 "$wrapper" --help > "$out/version-help.txt" 2>"$out/version-help.stderr"
head -1 "$out/version-help.txt"
timeout 30 "$wrapper" open --help > "$out/open-help.txt" 2>"$out/open-help.stderr"
grep -q -- '--mode' "$out/open-help.txt"
# A cold doctor is expected to be disconnected before the first open.
timeout 30 "$wrapper" doctor > "$out/doctor-before.json" 2>"$out/doctor-before.stderr" || true
cat "$out/doctor-before.json"
set +e
timeout 60 "$wrapper" open --headless true > "$out/open-bare.json" 2>"$out/open-bare.stderr"
open_rc=$?
set -e
echo "Bare open exit: $open_rc"
cat "$out/open-bare.json"
tail -c 3000 "$out/open-bare.stderr" || true
for n in 1 2 3 4; do
  timeout 30 "$wrapper" doctor > "$out/doctor-after.json" 2>"$out/doctor-after.stderr" || true
  if python - "$out/doctor-after.json" <<'PY'
import json, sys
try:
    v = json.load(open(sys.argv[1], encoding="utf-8"))
except (OSError, ValueError):
    raise SystemExit(1)
print("Bridge doctor:", v)
raise SystemExit(0 if v.get("ok") is True and isinstance(v.get("value"), dict)
                 and v["value"].get("connected") is True else 1)
PY
  then
    break
  fi
  sleep 5
done
python - "$out/doctor-after.json" <<'PY'
import json,sys
d=json.load(open(sys.argv[1],encoding="utf-8"))
if d.get("ok") is not True or d.get("value",{}).get("connected") is not True:
    raise SystemExit("Native editor bridge never connected")
PY
# Reuse only our isolated editor; mode must be offline.
timeout 30 "$wrapper" mode query > "$out/mode.json" 2>"$out/mode.stderr"
cat "$out/mode.json"
# The global mode is not the session mode; verify the project session below.
# Run in a clean profile so routing and the rollback fixture cannot share editor state.
if [[ ${4:-} == six-layer ]]; then
    echo "six-layer native routing" > "$out/stage.txt"
    if ! python scripts/verify_eda_six_layer.py "$root/sample/hardware/optochess-v2-r12" "$root/result" --engine "$wrapper" > "$out/route.log" 2>&1; then
        tail -10 "$out/route.log" >&2
        echo "::error::Six-layer verification failed"
        if [[ -f "$root/result/native/native.json" ]]; then
            python - "$root/result/native/native.json" <<'PY'
import json,sys
data=json.load(open(sys.argv[1])).get("value") or {}
reason=str(data.get("reason","")).split(" ",1)[0]
if reason.replace("_","").isalpha():
    print("::error::",reason[:70],"editor reported restored",data.get("restored") is True)
PY
        fi
        exit 1
    fi
    cp "$root/result/summary.json" "$out/"
    echo "::notice::Six-layer verification passed $(cat "$out/route.log")"
    exit 0
fi
if [[ ${4:-} == routing ]]; then
    echo "native routing" > "$out/stage.txt"
    for option in --cross ""; do
    if ! python scripts/verify_eda_route.py "$root/public-sample/board/rev3-4layer/prompt-badge-4layer.eprj3" $option "$root/route-test$option" --engine "$wrapper" > "$out/route.log" 2>&1; then
        echo "::error::Routing failed $(tail -1 "$out/route.log" | cut -c1-350)"
        if test -f "$root/route-test$option/route/native.json"; then
            echo "::error::Editor $(head -c 400 "$root/route-test$option/route/native.json" | tr '\n' ' ')"
        fi
        exit 1
    fi
    echo "::notice::Routing passed $(head -c 160 "$out/route.log")"
    done
    exit 0
fi
# Copy the official repository fixture to a disposable local folder.
echo "desktop startup" > "$out/stage.txt"
cp -a "$root/public-sample/board/rev3-4layer" "$root/board-copy"
project="$root/board-copy/prompt-badge-4layer.eprj3"
mkdir -p "$out/official-cli-board"
set +e
python -m boardphase.cli collect --project "$project" --engine "$wrapper" --out "$out/official-cli-board" --json >"$out/collect.json" 2>"$out/collect.stderr"
rc=$?
set -e
cat "$out/collect.json"
cat "$out/collect.stderr"
echo "BoardPhase collection exit: $rc"
test "$rc" -eq 0
session=$(python - "$out/collect.json" <<'PY2'
import json, sys
rows = json.load(open(sys.argv[1], encoding="utf-8"))
assert len(rows) == 4 and all(r["ok"] is True for r in rows)
ids = {r["session_id"] for r in rows}
assert len(ids) == 1
print(ids.pop())
PY2
)
timeout 30 "$wrapper" mode query --session "$session" > "$out/project-mode.json" 2>"$out/project-mode.stderr"
python - "$out/project-mode.json" <<'PY2'
import json,sys
d=json.load(open(sys.argv[1],encoding="utf-8"))
assert d["ok"] is True and d["value"]["mode"]=="OFFLINE", "Project session is not offline"
print("Verified project session mode: OFFLINE")
PY2
# Explicitly reject cached PCB results or missing physical stackup.
python - "$out/official-cli-board" <<'PY'
from pathlib import Path
import json,sys
from boardphase.drc import load_any_result
from boardphase.netlist import load_netlist
from boardphase.material import parse_stackup
p=Path(sys.argv[1])
raw=json.loads((p/"pcb-drc.json").read_text(encoding="utf-8"))
assert raw.get("value",{}).get("source")=="checkDetailed", "PCB DRC was not freshly checked"
pcb=load_any_result(p/"pcb-drc.json")
sch=load_any_result(p/"sch-drc.json")
assert pcb.complete and sch.complete, "Incomplete DRC"
net=load_netlist(p/"netlist.json")
stack=parse_stackup(json.loads((p/"stackup.json").read_text(encoding="utf-8")))
assert stack is not None and stack.layers, "No stackup"
print("Fresh DRC counts:", pcb.total_count, sch.total_count)
print("Netlist/stackup data retrieved")
from boardphase.netlist import parse_jlc_eda, parse_protel2
raw_netlist=json.loads((p/"netlist.json").read_text(encoding="utf-8"))["value"]["netlist"]
a,b=parse_jlc_eda(raw_netlist["jlcEda"]),parse_protel2(raw_netlist["protel2"])
assert len(a.pins)==len(b.pins)==693 and a.nets==b.nets, "Pinned sample netlist formats disagree"
print("Exact cross-format netlist: 693 connections, identical membership")
PY
python -m boardphase.cli diagnose --project "$project" \
  --drc "$out/official-cli-board/pcb-drc.json" --drc "$out/official-cli-board/sch-drc.json" \
  --netlist "$out/official-cli-board/netlist.json" --stackup "$out/official-cli-board/stackup.json" \
  --out "$out/live.bs.json" --html "$out/live.html" --rounds 1 --json > "$out/diagnose.json"
python -m boardphase.cli verify "$out/live.bs.json" --json | tee "$out/verify.json"
python -m boardphase.cli review "$out/live.bs.json" --json > "$out/review.json"


# The versioned machine interface independently checks a second disposable copy.
# This is an actual editor run, not an imported/mock replay.
cat > "$root/agent-native-request.json" <<'JSON'
{"schema":"boardphase.agent-request/1","id":"public-native","action":"review_cycle","args":{"engine":"easyeda","project":"public-sample/board/rev3-4layer/prompt-badge-4layer.eprj3","out":"agent-cycle","board_key":"public-badge","cgk_learning_budget":2,"physical_review":true}}
JSON
PYTHONDONTWRITEBYTECODE=1 PYTHONPATH="$root/cgk/src:$PWD" python -m boardphase.cli agent --workspace "$root" --journal agent-learning.sqlite3 --enable-cgk-local-learning --eda-engine "$wrapper" --request agent-native-request.json > "$out/agent-native-response.json"
python - "$out/agent-native-response.json" <<'PY2'
import json,sys
x=json.load(open(sys.argv[1],encoding="utf-8"))
assert x["status"]=="ok" and x["model_calls"]==0
cycle=x["result"]
assert cycle["status"]=="checked" and cycle["repair"] is None and cycle["snapshot"]["new_snapshot"] is True
board=cycle["initial_check"]["board"]
assert board["counts"]["components"]==295 and board["counts"]["connection_records"]==693
assert board["coverage"]["pcb_drc"]=="declared_complete"
assert cycle["interface_preview"]["total"]==3
assert cycle["cgk_learning"]["attempted"]==cycle["cgk_learning"]["learned"]==2
assert all(r["cgk_memory_verified"] for r in cycle["cgk_learning"]["receipts"])
assert sorted(r["protocol_hint"] for r in cycle["interface_preview"]["items"])==["i2c","i2c","spi"]
phys=cycle["physical_review"]["overview"]
assert phys["copper_order"]==["Top Layer","Inner1","Inner2","Bottom Layer"]
assert phys["record_counts"]["trace"]==2475 and phys["record_counts"]["via"]==380
assert phys["via_span_resolved"]==380 and phys["via_span_unresolved"]==0
assert phys["stack_status"]=="native_and_source_copper_order_match"
assert phys["persisted_copper_stack_records"]==2
assert [l["zone_declarations"] for l in phys["layers"]]==[1,1,1,1]
print("Native four-layer physical records:",phys["copper_order"],phys["record_counts"],phys["stack_status"])
print("Autonomous native cycle and topology:",board["counts"],"interface clues",cycle["interface_preview"]["total"])
PY2
cat > "$root/agent-context-request.json" <<'JSON'
{"schema":"boardphase.agent-request/1","id":"board-functions","action":"inspect","args":{"evidence":"agent-cycle/check/evidence.bs.json","section":"functions","limit":20}}
JSON
python -m boardphase.cli agent --workspace "$root" --request agent-context-request.json > "$out/agent-context-response.json"
python - "$out/agent-context-response.json" <<'PY2'
import json,sys
x=json.load(open(sys.argv[1],encoding="utf-8"))
assert x["status"]=="ok"
f=x["result"]["items"]
assert all(r["status"]=="hypothesis_not_confirmed" for r in f)
assert any(r["role"]=="led_display_or_matrix" and r["connected_labelled_led_count"]==256 for r in f)
print("Agent context hypotheses:",[r["role"] for r in f])
PY2
# Pin CGK source and run its real LearningLoop without installing conflicting
# AGH dependencies or calling any model. Only the derived presence agreement.
cat > "$root/agent-cgk-request.json" <<'JSON'
{"schema":"boardphase.agent-request/1","id":"cgk-learning","action":"cgk_learn_presence","args":{"project":"public-sample/board/rev3-4layer/prompt-badge-4layer.eprj3","netlist":"agent-cycle/check/native/netlist.json","ref":"U1"}}
JSON
PYTHONDONTWRITEBYTECODE=1 PYTHONPATH="$root/cgk/src:$PWD" python -m boardphase.cli agent --workspace "$root" --journal agent-learning.sqlite3 --enable-cgk-local-learning --request agent-cgk-request.json > "$out/agent-cgk-response.json"
python - "$out/agent-cgk-response.json" <<'PY2'
import json,sys
x=json.load(open(sys.argv[1],encoding="utf-8"))
assert x["status"]=="ok" and x["result"]["cgk_memory_verified"] is True and x["result"]["model_calls"]==0
assert x["result"]["journal_added"] is True
print("CGK verified artifact presence receipt; zero model calls")
PY2
cat > "$root/agent-cgk-connection.json" <<'JSON'
{"schema":"boardphase.agent-request/1","id":"learn-connection","action":"cgk_learn_connection","args":{"project":"public-sample/board/rev3-4layer/prompt-badge-4layer.eprj3","netlist":"agent-cycle/check/native/netlist.json","ref":"U1","pin":"21","net":"SCL2"}}
JSON
PYTHONDONTWRITEBYTECODE=1 PYTHONPATH="$root/cgk/src:$PWD" python -m boardphase.cli agent --workspace "$root" --journal agent-learning.sqlite3 --enable-cgk-local-learning --request agent-cgk-connection.json > "$out/agent-cgk-connection-response.json"
python - "$out/agent-cgk-connection-response.json" <<'PY2'
import json,sys
x=json.load(open(sys.argv[1],encoding="utf-8"))
r=x["result"]
assert x["status"]=="ok" and r["cgk_memory_verified"] and r["model_calls"]==0
assert (r["ref"],r["pin"],r["net"])==("U1","21","SCL2")
print("CGK verified literal PCB pad / schematic net agreement; zero model calls")
PY2
PYTHONDONTWRITEBYTECODE=1 PYTHONPATH="$root/cgk/src:$PWD" python - "$root" <<'PY2' > "$out/agent-cgk-governed.json"
import json,sys
from pathlib import Path
from agh_cgk.loop import CGKContext
from boardphase.agent import Agent
from boardphase.cgk_bridge import build_cgk_read_tools
ctx=CGKContext()
a=Agent(Path(sys.argv[1]),journal="agent-learning.sqlite3")
tools=build_cgk_read_tools(a,ctx)
r=tools["boardphase_inspect"](evidence="agent-cycle/check/evidence.bs.json",section="overview",idempotency_key="native-board-context")
topology=tools["boardphase_topology"](evidence="agent-cycle/check/evidence.bs.json",section="interfaces",limit=3,idempotency_key="native-interfaces")
assert topology["status"]=="ok" and topology["result"]["total"]==3
history=tools["boardphase_board_history"](board_key="public-badge",idempotency_key="native-history")
assert history["status"]=="ok" and history["result"]["total"]==1
events=[e.event_type for e in ctx.store.events]
assert r["status"]=="ok" and "framework.invoked" in events and "tool.called" in events and ctx.llm is None
print(json.dumps({"governed":True,"model_calls":0,"event_types":events,"counts":r["result"]["overview"]["counts"],"interface_clues":topology["result"]["total"],"history_snapshots":history["result"]["total"]},ensure_ascii=False))
PY2


# Real native repair case: inject a width problem on the already-disposable
# official complex board copy, save, close, then run public CLI on a new copy.
timeout 180 "$wrapper" invoke --session "$session" --code-file "$PWD/scripts/inject_native_test_width.js" --timeout 120000 > "$out/inject-width.json" 2>"$out/inject-width.stderr"
python - "$out/inject-width.json" <<'PY2'
import json,sys
x=json.load(open(sys.argv[1],encoding="utf-8"))
print(json.dumps(x,ensure_ascii=False))
assert x["ok"] is True and x["value"]["ok"] is True
PY2
timeout 30 "$wrapper" session close "$session" --destroy > "$out/inject-close.json"
python - "$out/inject-close.json" <<'PY2'
import json,sys
assert json.load(open(sys.argv[1],encoding="utf-8"))["ok"] is True
PY2
repair_out="$root/repair-cycle/repair"
set +e
cat > "$root/agent-repair-request.json" <<'JSON'
{"schema":"boardphase.agent-request/1","id":"native-repair","action":"review_cycle","args":{"engine":"easyeda","project":"board-copy/prompt-badge-4layer.eprj3","out":"repair-cycle","board_key":"public-badge","repair":true,"max_attempts":1,"physical_review":true}}
JSON
python -m boardphase.cli agent --workspace "$root" --journal agent-learning.sqlite3 --eda-engine "$wrapper" --request agent-repair-request.json > "$out/agent-repair-response.json"
repair_rc=$?
cat "$out/agent-repair-response.json"
set -e
# Keep diagnostic evidence, not the modified source design.
mkdir -p "$out/repair"
if [[ -d "$repair_out" ]]; then
    find "$repair_out" -maxdepth 1 -type f \( -name '*.json' -o -name '*.md' \) -exec cp {} "$out/repair/" \;
    for name in before after; do
        if [[ -d "$repair_out/$name" ]]; then
            mkdir -p "$out/repair/$name"
            find "$repair_out/$name" -maxdepth 1 -type f -name '*.json' -exec cp {} "$out/repair/$name/" \;
        fi
    done
fi
test "$repair_rc" -eq 0
python - "$out/agent-repair-response.json" <<'PY2'
import json,sys
x=json.load(open(sys.argv[1],encoding="utf-8"))
r=x["result"]
assert x["status"]=="ok" and r["status"]=="repair_reviewed" and r["repair"]["counts"]["accepted"]==1
assert r["snapshot"]["new_snapshot"] is False  # injected width does not change recorded schematic topology
assert r["repair"]["feedback"]["aggregate_feedback_recorded"] is True
assert r["physical_review"]["overview"]["exact_localized_findings"]>=1
assert r["physical_comparison"]["counts"]=={"changed":1}
assert not r["physical_comparison"]["copper_order_changed"] and not r["physical_comparison"]["stack_records_changed"]
print("Autonomous native repair cycle and repeated topology verified")
PY2
test -s "$root/repair-cycle/physical-comparison.html"
echo "trial comparison" > "$out/stage.txt"
python -m boardphase.cli trials --board "$root/board-copy/prompt-badge-4layer.eprj3" --engine "$wrapper" --budget 1 --out "$root/native-trials" > "$out/trials.json"
python - "$out/trials.json" <<'PY2'
import json,sys
r=json.load(open(sys.argv[1],encoding="utf-8"))
assert [x["strategy"] for x in r["trials"]]==["forward","reverse","minimal"]
assert all(row["accepted"]==1 and row["remaining"]<row["baseline"] for row in r["trials"])
print("Three EasyEDA repair orders passed independent checks")
PY2
cp "$root/repair-cycle/workflow.json" "$out/repair/workflow.json"
cp "$root/repair-cycle/physical-diff.json" "$out/repair/physical-diff.json"
cp "$root/repair-cycle/physical-report.json" "$out/repair/physical-report.json"
cp "$root/repair-cycle/physical-report.md" "$out/repair/physical-report.md"
cp "$root/agent-cycle/physical-report.json" "$out/physical-report.json"
cp "$root/agent-cycle/physical-report.md" "$out/physical-report.md"
python - "$repair_out/repair.json" <<'PY2'
import json,sys
x=json.load(open(sys.argv[1],encoding="utf-8"))
print("Native repair result:",json.dumps(x,ensure_ascii=False))
assert x["accepted_count"]==1 and x["reopened_verified"] is True and x["source_unchanged"] is True
assert x["pcb_observations_after"]+1==x["pcb_observations_before"]
from pathlib import Path
r=Path(sys.argv[1]).parent
report=json.load(open(r/"repair-report.json",encoding="utf-8"))
assert report["candidate_verification"]=="candidate_files_verified" and report["whole_board_verified"] is False
assert report["counts"]["accepted"]==1 and (r/"repair-report.md").is_file()
print("Agent native automatic repair reports verified")
PY2
# Independent rollback challenge on the original (already injected) disposable
# board-copy, never on the accepted candidate or upstream source.
echo "rollback setup" > "$out/stage.txt"
timeout 90 "$wrapper" open --path "$project" --headless true > "$out/challenge-open.json"
echo "rollback session" > "$out/stage.txt"
challenge_session=$(python - "$out/challenge-open.json" <<'PY2'
import json,sys
x=json.load(open(sys.argv[1],encoding="utf-8")); assert x["ok"] and x["value"]["mode"]=="OFFLINE"
print(x["value"]["sessionId"])
PY2
)
# A first native probe can return ready:false while the project is loading.
# Use the same production polling and exact-path guard that repairs use.
echo "rollback readiness" > "$out/stage.txt"
python - "$wrapper" "$challenge_session" "$project" > "$out/challenge-ready.json" <<'PY2'
import json,sys
from pathlib import Path
from boardphase.engine import Engine
ready=Engine(sys.argv[1]).wait_project_ready(sys.argv[2],Path(sys.argv[3]))
assert ready is True
print(json.dumps({"ready":ready}))
PY2
echo "rollback injection" > "$out/stage.txt"
challenge_rc=0
timeout 360 "$wrapper" invoke --session "$challenge_session" --code-file "$PWD/scripts/inject_native_rollback_challenge.js" --timeout 330000 > "$out/challenge.json" 2> "$out/challenge.stderr" || challenge_rc=$?
challenge=$(python - "$out/challenge.json" "$out/stage.txt" "$challenge_rc" <<'PY2'
import json,re,sys
from pathlib import Path
response,stage=map(Path,sys.argv[1:3])
rc=int(sys.argv[3])
def fail(label):
    stage.write_text("rollback injection / "+label+"\n")
    raise SystemExit(1)
if rc:
    fail("timeout" if rc==124 else f"CLI exit {rc}")
try:
    result=json.loads(response.read_text(encoding="utf-8-sig"))
except (ValueError,OSError):
    fail("invalid JSON")
if not isinstance(result,dict) or result.get("ok") is not True:
    fail("invoke failed")
value=result.get("value")
if not isinstance(value,dict):
    fail("missing result")
if value.get("ok") is not True:
    detail=f"{value.get('stage','setup')} / {value.get('reason','UNKNOWN')}"
    fail(detail if re.fullmatch(r"[a-z-]{1,32} / [A-Z_]{1,64}",detail) else "unknown error")
if type(value.get("constructed")) is not bool:
    fail("missing construction evidence")
print("yes" if value["constructed"] else "no")
PY2
) || {
    timeout 30 "$wrapper" session close "$challenge_session" --destroy > "$out/challenge-close.json" || true
    exit 1
}
cat "$out/challenge.json"
echo "rollback close" > "$out/stage.txt"
timeout 30 "$wrapper" session close "$challenge_session" --destroy > "$out/challenge-close.json"
if [[ "$challenge" == yes ]]; then
echo "rollback verification" > "$out/stage.txt"
    challenge_out="$root/challenge-result"
    set +e
    python -m boardphase.cli eda-repair --project "$project" --out "$challenge_out" --engine "$wrapper" --max-attempts 1
    challenge_rc=$?
    set -e
    if [[ -d "$challenge_out" ]]; then
        mkdir -p "$out/challenge"
        find "$challenge_out" -maxdepth 1 -type f \( -name '*.json' -o -name '*.md' \) -exec cp {} "$out/challenge/" \;
    fi
    test "$challenge_rc" -eq 0
    python - "$challenge_out/repair.json" <<'PY2'
import json,sys
x=json.load(open(sys.argv[1],encoding="utf-8"))
print("Native rollback result:",json.dumps(x,ensure_ascii=False))
assert x["rolled_back_count"]==1 and x["accepted_count"]==0 and x["source_unchanged"] and x["reopened_verified"]
PY2
else
    echo "Native rollback challenge could not be constructed; no rollback result claimed." >&2
    exit 1
fi

echo "desktop evidence capture" > "$out/stage.txt"
# Exercise the same native capture backend as the desktop window, without Qt.
PYTHONPATH="$root/cgk/src:$PWD" python - "$root" "$wrapper" <<'PY2'
from pathlib import Path
import sys
from boardphase.workbench import inspect_board, evidence_for
root = Path(sys.argv[1])
snap = inspect_board(root/"public-sample/board/rev3-4layer/prompt-badge-4layer.eprj3",
                     root/"desktop-reviews", native=True, engine=sys.argv[2])
assert snap.report.is_file() and len(snap.board.order)==4
assert snap.facts["issues"] is not None and snap.facts["counts"]["trace"]==2475
assert evidence_for(snap,"U5")["components"]
from boardphase.cgk_local import feedback, recall, forget
from agh_cgk.loop import CGKContext
ctx=CGKContext()
print(feedback(root/"desktop-reviews",snap,context=ctx))
rows=recall(root/"desktop-reviews",snap)
assert 1<=len(rows)<=3
assert {r["claim"] for r in rows}=={m.content for m in ctx.memory.all()}
forget(root/"desktop-reviews",snap)
assert not recall(root/"desktop-reviews",snap)
print("Desktop capture, local CGK feedback and deletion verified")
PY2
echo "complete" > "$out/stage.txt"
