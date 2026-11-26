#!/usr/bin/env bash
# Promote the already-qualified release on the separate public demonstration listener.
set -euo pipefail
umask 077
sha=$1
[[ "$sha" =~ ^[0-9a-f]{40}$ ]]
base="$HOME/projects/cwnu-cse-ontology-v3/demo"
site="$base/private/university-2026/public-rollout/active-demonstration"
stage="$base/releases/$sha"
[[ "$(git -C "$stage" rev-parse HEAD)" == "$sha" ]]
listener="$HOME/.local/state/cwnu-demo/demonstration.sock"
exec 9>"$site/slots/promotion.lock"; flock 9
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
switch_link "$stage" "$site/slots/$next.release"
systemctl --user restart "$service"
ready=0
for attempt in {1..65}; do
    if healthy "$sha" --unix-socket "$socket" http://localhost/api/health 2>/dev/null; then ready=1; break; fi
    sleep 1
done
if (( ! ready )); then echo "Staged demonstration origin failed readiness" >&2; exit 1; fi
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
