#!/usr/bin/env bash
# Warm and promote a release behind the public listener without disconnecting students.
set -euo pipefail
umask 077
sha=$1
action=${2:-activate}
[[ "$action" == activate || "$action" == --stage-only ]]
[[ "$sha" =~ ^[0-9a-f]{40}$ ]]
base="$HOME/projects/cwnu-cse-ontology-v3/demo"
site="$base/private/university-2026/public-rollout/active-demonstration"
stage="$base/releases/$sha"
listener="$HOME/.local/state/cwnu-demo/demonstration.sock"
exec 9>"$site/slots/promotion.lock"; flock 9
if [[ ! -d "$stage" ]]; then
    export GIT_SSH_COMMAND="ssh -i $base/private/deploy_ed25519 -o IdentitiesOnly=yes -o BatchMode=yes -o StrictHostKeyChecking=yes -o UserKnownHostsFile=$base/private/github_hosts"
    git -C "$base/repository.git" fetch -q --no-tags origin "$sha"
    git -C "$base/repository.git" worktree add -q --detach "$stage" "$sha"
fi
[[ "$(git -C "$stage" rev-parse HEAD)" == "$sha" ]]
git -C "$stage" diff --quiet HEAD --
old_socket=$(readlink "$listener")
case "$old_socket" in
    "$XDG_RUNTIME_DIR/cwnu-demonstration-blue.sock") old=blue; next=green ;;
    "$XDG_RUNTIME_DIR/cwnu-demonstration-green.sock") old=green; next=blue ;;
    *) echo 'Unknown demonstration slot' >&2; exit 1 ;;
esac
previous=$(readlink -e "$site/slots/$old.release")
[[ "$previous" == "$(readlink -e "$site/site/current")" ]]
public_url=$(cat "$site/site/private/university-2026/public-rollout/cloudflare/url")
[[ "$public_url" =~ ^https://[a-z0-9-]+\.trycloudflare\.com$ ]]

healthy() {
    local expected=$1
    shift
    curl -fsS --max-time 7 "$@" | "$base/runtime/web-venv/bin/python" -c \
        'import json, sys; v=json.load(sys.stdin); sys.exit(v.get("build")!=sys.argv[1] or v.get("answer_mode")!="grounded_llm_stream")' "$expected"
}
switch_link() {
    ln -sfn "$1" "$2.next"
    mv -Tf "$2.next" "$2"
}
if [[ "$previous" == "$stage" ]]; then
    healthy "$sha" "$public_url/api/health"
    exit 0
fi
socket="$XDG_RUNTIME_DIR/cwnu-demonstration-$next.sock"
service="cwnu-rehearsal-origin@$next.service"
if [[ "$(readlink -e "$site/slots/$next.release")" != "$stage" ]] || ! healthy "$sha" --unix-socket "$socket" http://localhost/api/health 2>/dev/null; then
    if systemctl --user is-active --quiet "$service"; then
        retiring=$(basename "$(readlink -e "$site/slots/$next.release")")
        "$base/runtime/web-venv/bin/python" - "$site/traffic/traffic.sqlite3" "$retiring" <<'PY'
from pathlib import Path
import sqlite3, sys, time
with sqlite3.connect(Path(sys.argv[1]).resolve().as_uri()+"?mode=ro",uri=True,timeout=3) as db:
    deadline=time.monotonic()+75
    while db.execute("""SELECT 1 FROM requests WHERE build=? AND finished_utc IS NULL
            AND julianday(received_utc)>=julianday('now','-70 seconds') LIMIT 1""",sys.argv[2:]).fetchone():
        if time.monotonic()>=deadline:raise SystemExit("A student is still using the previous release")
        time.sleep(0.25)
PY
    fi
    switch_link "$stage" "$site/slots/$next.release"
    systemctl --user restart "$service"
fi
ready=0
for attempt in {1..65}; do
    if healthy "$sha" --unix-socket "$socket" http://localhost/api/health 2>/dev/null; then ready=1; break; fi
    sleep 1
done
if (( ! ready )); then echo "Staged demonstration origin failed readiness" >&2; exit 1; fi
if [[ "$action" == --stage-only ]]; then printf '%s\n' "$socket"; exit 0; fi
monitor="$site/question-monitor"
mkdir -p "$monitor"
# Validate the warmed slot while the current public listener keeps serving.
(cd "$stage" && export PYTHONPATH="$stage" && {
    for bank in evaluation/question_sets/*.json; do
        suite=$(basename "$bank" .json)
        run="$sha-$suite-$(date -u +%Y%m%dT%H%M%S%N)"
        "$base/runtime/web-venv/bin/python" -m evaluation.student_monitor "$bank" --socket "$socket" \
            --arm promotion --build "$sha" --run "$run" --compare latest --db "$monitor/results.sqlite" \
            --output "$monitor/$run.jsonl" > "$monitor/$run-summary.json"
        "$base/runtime/web-venv/bin/python" - "$monitor/$run-summary.json" <<'PY'
import json, sys
with open(sys.argv[1]) as file: record=json.load(file)
if record["errors"]:raise SystemExit("Student monitor found a broken student request")
PY
    done
})
systemctl --user enable "$service"
# New connections move together. The old process continues serving open streams.
restore() {
    local status=$?
    trap - EXIT
    if (( status )); then
        switch_link "$old_socket" "$listener"
        switch_link "$previous" "$site/site/current"
        systemctl --user enable "cwnu-rehearsal-origin@$old.service"
        systemctl --user disable "$service"
    fi
    exit "$status"
}
trap restore EXIT
switch_link "$socket" "$listener"
switch_link "$stage" "$site/site/current"
healthy "$sha" http://127.0.0.1:20029/api/health
healthy "$sha" "$public_url/api/health"
systemctl --user disable "cwnu-rehearsal-origin@$old.service"
printf '%s\t%s\t%s\t%s\n' "$(date -u +%FT%TZ)" "$old" "$next" "$sha" >> "$site/slots/promotions.tsv"
trap - EXIT
