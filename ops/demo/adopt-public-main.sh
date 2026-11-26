#!/usr/bin/env bash
# Keep old public links working on the same release, sessions, and queue.
set -euo pipefail
umask 077
base="$HOME/projects/cwnu-cse-ontology-v3/demo"
state="$base/private/university-2026/public-rollout"
site="$state/active-demonstration"
routes="$HOME/.local/state/cwnu-demo"
proof="$site/public-main-transition"
mkdir -p "$proof"
exec 9>"$site/slots/promotion.lock"; flock 9
sha=$(basename "$(readlink -e "$site/site/current")")
healthy() {
    curl -fsS --max-time 10 "$1/api/health" | python3 -c 'import json,sys;sys.exit(json.load(sys.stdin).get("build")!=sys.argv[1])' "$sha"
}
swap() { ln -sfn "$1" "$2.next"; mv -Tf "$2.next" "$2"; }
healthy http://127.0.0.1:20029
if [[ ! -f "$state/public-main.enabled" ]]; then
    # The earlier origin has its own session database. Never switch away from an unexpired student session.
    python3 - "$XDG_RUNTIME_DIR/cwnu-session-public" <<'PY'
from pathlib import Path
import sqlite3,sys,time
for name,table in (("chat-rooms-v1.sqlite","rooms"),("audit-v1.sqlite","results")):
    path=Path(sys.argv[1])/name
    if path.is_file():
        with sqlite3.connect(path.resolve().as_uri()+"?mode=ro",uri=True) as db:
            if db.execute(f"select 1 from {table} where expires>? limit 1",(time.monotonic(),)).fetchone():
                raise SystemExit("An earlier public session is still active")
PY
    [[ -L "$base/current" && -L "$routes/public.sock" && -L "$routes/demonstration.sock" ]]
    old_release=$(readlink "$base/current"); old_socket=$(readlink "$routes/public.sock")
    printf '%s\n%s\n' "$old_release" "$old_socket" > "$proof/previous-public-links"
    trap 'swap "$old_socket" "$routes/public.sock"; swap "$old_release" "$base/current"' ERR
    swap "$routes/demonstration.sock" "$routes/public.sock"
    swap "$site/site/current" "$base/current"
    healthy http://127.0.0.1:19929
    healthy "$(cat "$state/cloudflare/url")"
    date -u +%FT%TZ > "$state/public-main.enabled"
    trap - ERR
fi
units="$HOME/.config/systemd/user"
mkdir -p "$units/cwnu-demo-web.service.d"
cat > "$units/cwnu-demo-web.service.d/active-slot.conf" <<'UNIT'
[Unit]
Wants=cwnu-rehearsal-student.socket
After=cwnu-rehearsal-student.socket
UNIT
systemctl --user daemon-reload
systemctl --user disable --now cwnu-demo-qualified-publish.path cwnu-demo-development.socket cwnu-demo-development.service
healthy "$(cat "$site/site/private/university-2026/public-rollout/cloudflare/url")"
