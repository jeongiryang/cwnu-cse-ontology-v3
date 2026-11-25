#!/usr/bin/env bash
# One internal comparison. Its model requests start after the preceding single-user jobs finish.
set -euo pipefail
umask 077
demo=$1
driver=$2
build=$3
mode=${4:-matched}
tools_release=${5:-}
[[ "$mode" == matched || "$mode" == history || "$mode" == breadth ]]
[[ "$build" =~ ^[0-9a-f]{40}$ ]]
root=$demo/private/university-2026
study=$root/audit-split-paired
release=$root/releases/$build
state=$root/internal-candidates/$build/qualification
results=$study/retest-internal-report-$build
if [[ "$mode" == history || "$mode" == breadth ]]; then state=$root/internal-candidates/$build/qualification-supplement; fi
python=$demo/runtime/web-venv/bin/python
assets=$study/campus-breadth
boundary=$assets/isolation-boundary.json
frozen=a38889cbee4aa19a17962972451c120c8fde25df
replay=$assets/isolated-timing-$frozen
profile_dir=$assets/runs/$build/timing-hardware
hardware_profile() {
    (cd "$tools_release" && PYTHONPATH="$tools_release" "$python" -m evaluation.campus_breadth.isolated_timing profile "$1" "$boundary")
}
mkdir -p "$state"
exec 9>"$state/run.lock"
flock -n 9
if [[ "$mode" == matched && -s "$results/delivery.json" && -z "$tools_release" ]]; then exit 0; fi
if [[ -n "$tools_release" ]]; then
    marker=history-complete
    if [[ $mode == breadth ]]; then marker=complete; fi
    if [[ -f "$assets/runs/$build/$marker" ]]; then
        if [[ ! -f "$boundary" || "$mode" != history || "$build" != "$frozen" || -s "$replay/receipt.json" ]]; then exit 0; fi
    fi
fi
phase() { echo "$1" > "$state/phase.next"; mv "$state/phase.next" "$state/phase"; }
phase waiting-for-first-report
while [[ ! -s "$study/internal-report/delivery.json" ]]; do sleep 30; done
phase waiting-for-shared-model
for unit in cwnu-audit-split-paired cwnu-2026-independent-verified-report cwnu-2026-bounded-full-qualification cwnu-2026-unseen-qualification; do
    while systemctl --user is-active --quiet "$unit"; do sleep 20; done
done
cd "$release"
phase verifying-private-graph
export V3_NEO4J_CONFIG="$state/connection.json" V3_NEO4J_STATE="$state/graph" V3_UNIVERSITY_GRAPH=1
export V3_BUILD_ID="$build" PYTHONPATH="$release" PYTHONUNBUFFERED=1
read -r V3_NEO4J_BOLT_PORT web_port < <("$python" - "$state/ports.json" <<'PY'
import json, socket, sys
from pathlib import Path
path = Path(sys.argv[1])
if not path.exists():
    with socket.socket() as bolt, socket.socket() as web:
        for listener in (bolt, web):
            listener.bind(("127.0.0.1", 0))
        ports = [bolt.getsockname()[1], web.getsockname()[1]]
    pending = path.with_suffix(".next")
    pending.write_text(json.dumps(ports))
    pending.replace(path)
print(*json.loads(path.read_text()))
PY
)
export V3_NEO4J_BOLT_PORT
export V3_OLLAMA=http://127.0.0.1:18986 V3_DISTILLED_PLANNER=http://127.0.0.1:19804
unset V3_RC12_4B_WRITER_URL V3_LOOKUP_WRITER_URL
graph_pid= web_pid=
cleanup() {
    for pid in "$web_pid" "$graph_pid"; do
        if [[ -n "$pid" ]]; then kill -- "-$pid" 2>/dev/null || true; wait "$pid" 2>/dev/null || true; fi
    done
}
trap cleanup EXIT
setsid "$python" ops/demo/database.py >> "$state/database.log" 2>&1 &
graph_pid=$!
"$python" - "$graph_pid" <<'PY'
import os, sys, time
from curriculum.store import connection
from neo4j.exceptions import ServiceUnavailable
for attempt in range(90):
    os.kill(int(sys.argv[1]), 0)
    try:
        driver, _ = connection()
        with driver: driver.verify_connectivity()
        break
    except (FileNotFoundError, ServiceUnavailable):
        if attempt == 89: raise
        time.sleep(1)
PY
if ! "$python" -m curriculum verify > "$state/excerpt.log" 2>&1; then
    "$python" -m curriculum load >> "$state/excerpt.log" 2>&1
fi
if ! "$python" -m curriculum.university_verify > "$state/graph.json" 2>"$state/verify.log"; then
    "$python" -m curriculum.university_graph > "$state/graph-load.log" 2>&1
    "$python" -m curriculum.university_verify > "$state/graph.json"
fi
phase starting-internal-api
setsid "$python" -m uvicorn evaluation.rc12_app:app --host 127.0.0.1 --port "$web_port" --no-access-log >> "$state/web.log" 2>&1 &
web_pid=$!
url=http://127.0.0.1:$web_port
"$python" - "$url" "$build" "$web_pid" "$state/graph.json" <<'PY'
import json, os, sys, time
from pathlib import Path
from urllib.error import URLError
from urllib.request import urlopen
url, sha, child, graph = sys.argv[1:]
for attempt in range(90):
    os.kill(int(child), 0)
    try:
        with urlopen(url + "/api/health", timeout=5) as response: health = json.load(response)
    except (URLError, TimeoutError):
        if attempt == 89: raise
        time.sleep(1)
        continue
    expected = dict.fromkeys(("intent", "cypher", "answer"), "qwen3.8:27b-q4_K_M")
    assert health["build"] == sha and health["models"] == expected
    assert health["university_pages"] == 615 and health["answer_mode"] == "grounded_llm_stream"
    assert health["university_offering_rows"] == json.loads(Path(graph).read_bytes())["offering_rows"]
    break
PY
if [[ "$mode" == history && "$build" == "$frozen" && -f "$boundary" && -n "$tools_release" && ! -s "$replay/receipt.json" ]]; then
    phase measuring-frozen-questions-on-isolated-hardware
    hardware_profile "$replay/start.json"
    (
        cd "$driver"
        export PYTHONPATH="$driver" EVALUATION_FIXTURE_ROOT="$driver"
        extra=$study/additional-1000
        followup=$study/internal-200
        previous=7a07f95aba2c9fdf89a41816cced4a3e41231825
        "$python" "$extra/retest.py" "$root" "$extra" "$driver" "$previous" "$frozen" "$frozen" "$url"
        "$python" "$followup/capture.py" capture "$root" "$followup" "$extra" --fixed "$frozen" --url "$url"
        "$python" "$followup/history.py" "$root" "$followup" "$driver" --fixed "$frozen" --url "$url"
        "$python" "$extra/verify_intervals.py" "$root" "$frozen" --require-serial
    )
    hardware_profile "$replay/end.json"
    (cd "$tools_release" && PYTHONPATH="$tools_release" "$python" -m evaluation.campus_breadth.isolated_timing seal "$root" "$assets" "$frozen")
fi
if [[ "$mode" == matched ]]; then
    phase running-matched-retest
    first_capture="$assets/closed-input-capture-$build/receipt.json"
    if [[ -f "$boundary" && -n "$tools_release" ]]; then
        if [[ -s "$first_capture" ]]; then
            (cd "$tools_release" && PYTHONPATH="$tools_release" "$python" -m evaluation.campus_breadth.isolated_timing import-first-capture "$root" "$assets" "$build")
        else
            hardware_profile "$profile_dir/start.json"
        fi
    fi
    if [[ ! -s "$results/delivery.json" ]]; then
        bash "$study/additional-1000/retest.sh" "$demo" "$driver" "$study/additional-1000" "$build" "$url" "$V3_NEO4J_CONFIG"
    fi
    test -s "$results/delivery.json"
    if [[ -f "$boundary" && -n "$tools_release" && ! -s "$first_capture" ]]; then hardware_profile "$profile_dir/end.json"; fi
fi
if [[ -n "$tools_release" ]]; then
    stage=history
    if [[ $mode == breadth ]]; then stage=breadth; fi
    phase "verifying-$stage"
    arm=retest
    if [[ "$build" == a38889cbee4aa19a17962972451c120c8fde25df ]]; then arm=frozen; fi
    PYTHON="$python" bash "$tools_release/evaluation/campus_breadth/qualify.sh" "$root" "$tools_release" "$study/campus-breadth" "$build" "$arm" "$url" "$stage"
fi
phase complete
