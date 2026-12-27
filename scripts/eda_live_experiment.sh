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
if [[ ${1:-} == open ]]; then
  set -- "$@" --mode offline
fi
if [[ ${1:-} == invoke ]]; then
  prev=""
  for arg in "$@"; do
    if [[ "$prev" == --code-file && "$arg" == */collect_drc.js ]]; then
      set -- "$@" --args '{"fresh":true}'
      break
    fi
    prev="$arg"
  done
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
# Copy the official repository fixture to a disposable local folder.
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
PY
python -m boardphase.cli diagnose --project "$project" \
  --drc "$out/official-cli-board/pcb-drc.json" --drc "$out/official-cli-board/sch-drc.json" \
  --netlist "$out/official-cli-board/netlist.json" --stackup "$out/official-cli-board/stackup.json" \
  --out "$out/live.bs.json" --html "$out/live.html" --rounds 1 --json > "$out/diagnose.json"
python -m boardphase.cli verify "$out/live.bs.json" --json | tee "$out/verify.json"
python -m boardphase.cli review "$out/live.bs.json" --json > "$out/review.json"
