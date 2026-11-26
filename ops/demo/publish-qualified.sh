#!/usr/bin/env bash
# Called once the existing private study has closed. Only the measured product is exposed.
set -euo pipefail
umask 077
tools=$(cd "$(dirname "$0")/../.." && pwd)
demo="$HOME/projects/cwnu-cse-ontology-v3/demo"
root="$demo/private/university-2026"
assets="$root/audit-split-paired/campus-breadth"
state="$root/public-rollout"
python="$demo/runtime/web-venv/bin/python"
mkdir -p "$state/attempts"
exec 7>"$state/publish.lock"
flock 7
cd "$tools"
sha=$("$python" -m evaluation.campus_breadth.publication "$assets" --output "$state/qualified.json")
stage="$demo/releases/$sha"
site=$("$python" - "$demo/private/ingress.env" <<'PY'
from pathlib import Path
from urllib.parse import urlsplit
import sys
cfg=dict(s.split("=",1) for s in Path(sys.argv[1]).read_text().splitlines() if "=" in s)
site=cfg.get("DEMO_SITE_URL",cfg["DEMO_PUBLIC_URL"]).strip().strip("'\x22").rstrip("/")
parts=urlsplit(site)
if parts.scheme!="https" or not parts.hostname or parts.username or parts.password or parts.query or parts.fragment:
    raise ValueError("Unexpected configured public demo URL")
print(site)
PY
)
cloudflare="$state/cloudflare"
if [[ -f "$cloudflare/enabled" ]]; then
    site=$(cat "$cloudflare/url")
    [[ "$site" =~ ^https://[a-z0-9-]+\.trycloudflare\.com$ ]]
    export PYTHONPATH="$demo/runtime/cloudflare-websockets-17.4${PYTHONPATH:+:$PYTHONPATH}"
fi
run=$(mktemp -d "$state/attempts/$sha.XXXXXXXX")
export DEMO_CHECK_ARCHIVE="$run"
previous=$(readlink -e "$demo/current" || true)
cutover=0
verified=0
save_measurements() {
    local part
    for part in staged active origin public public-courses public-extra-courses; do
        if [[ -s "$run/$part/responses.jsonl" || -s "$run/$part/workbooks.jsonl" ]]; then
            "$python" -m evaluation.qa_ledger "$state/public-evaluation.sqlite3" \
                --run "demo-$(basename "$run")-$part" "$run/$part" || return
        fi
    done
}
finish() {
    local status=$? saved
    trap - EXIT
    set +e
    if (( status != 0 && cutover && ! verified )) && [[ "$(readlink -e "$demo/current")" == "$stage" ]]; then
        bash "$tools/ops/demo/activate-slot.sh" public "${previous##*/}"
    fi
    save_measurements
    saved=$?
    if (( status == 0 )); then status=$saved; fi
    exit "$status"
}
trap finish EXIT
systemctl --user start cwnu-demo-live-writer.service cwnu-demo-live-planner.service
"$python" "$tools/ops/demo/resident_writer.py" --origin http://127.0.0.1:19986
exam="$root/audit-split-paired/additional-1000"
if [[ -n "$previous" && "$previous" != "$stage" ]]; then
    [[ "${previous%/*}" == "$demo/releases" && "${previous##*/}" =~ ^[0-9a-f]{40}$ ]]
    socket=$(bash "$tools/ops/demo/activate-slot.sh" public "$sha" --stage-only)
    [[ "$socket" == "$XDG_RUNTIME_DIR/cwnu-public-blue.sock" || "$socket" == "$XDG_RUNTIME_DIR/cwnu-public-green.sock" ]]
    "$python" -m evaluation.additional_holdout.verify_promotion http://slot "$sha" "$exam" \
        "$run/staged-check.json" --socket "$socket" --archive "$run/staged"
    if [[ -s "$assets/observed-course-source" ]]; then
        "$python" -m evaluation.public_demo.workbook_answers "$(cat "$assets/observed-course-source")" "$sha" "$run/staged-check.json" "$run/staged"
    fi
    cutover=1
    bash "$tools/ops/demo/activate-slot.sh" public "$sha" --activate-staged
else
    bash "$tools/ops/demo/activate-slot.sh" public "$sha"
fi
[[ "$(readlink -f "$demo/current")" == "$stage" ]]
systemctl --user enable --now cwnu-demo-handbook-graph.service cwnu-demo-live-writer.service \
    cwnu-demo-live-planner.service cwnu-demo-web.socket cwnu-demo-web.service
# A reboot already has a verified public smoke record. Restore the same listeners
# without issuing another student's question or replacing that original record.
recorded=$("$python" - "$state/published/delivery.json" "$state/qualified.json" "$site" <<'PY'
import json,sys
from pathlib import Path
old,selected=map(Path,sys.argv[1:3])
r=json.loads(old.read_bytes()) if old.exists() else {}
q=json.loads(selected.read_bytes())
print(int((r.get("build"),r.get("evidence_sha256"),r.get("url"))==(q["build"],q["evidence_sha256"],sys.argv[3])))
PY
)
if [[ $recorded == 0 && ! -s "$run/staged-check.json" ]]; then
    "$python" -m evaluation.additional_holdout.verify_promotion http://127.0.0.1:19929 "$sha" \
        "$exam" "$run/origin-check.json" --archive "$run/origin"
fi
if [[ -f "$cloudflare/enabled" ]]; then
    systemctl --user enable --now cwnu-demo-cloudflare.service cwnu-demo-cloudflare-edge.socket cwnu-demo-cloudflare-edge.service
else
    systemctl --user enable --now cwnu-demo-ingress.service
fi
systemctl --user enable --now cwnu-demo-health.timer
sync_demonstration() {
    if [[ -x "$state/active-demonstration/slots/ensure-origin.sh" ]]; then
        bash "$tools/ops/demo/activate-demonstration.sh" "$sha"
    fi
}
if [[ $recorded == 1 ]]; then
    sync_demonstration
    systemctl --user start cwnu-demo-health.service
    exit 0
fi
declare -a public_api=()
if [[ ! -f "$cloudflare/enabled" && -f "$state/student-site/enabled" ]]; then
    public_api+=(--api-origin "$(cat "$state/student-site/api")")
fi
"$python" -m evaluation.additional_holdout.verify_promotion "$site" "$sha" \
    "$exam" "$run/public-check.json" --browser --archive "$run/public" "${public_api[@]}"
if [[ -s "$assets/observed-course-source" ]]; then
    "$python" -m evaluation.public_demo.workbook_answers "$(cat "$assets/observed-course-source")" "$sha" "$run/public-check.json" "$run/public"
    "$python" -m evaluation.public_demo.observed_courses "$site" "$sha" "$(cat "$assets/observed-course-source")" "$run/public-courses"
fi
verified=1
sync_demonstration
systemctl --user start cwnu-demo-health.service
save_measurements
trap - EXIT
"$python" -m evaluation.campus_breadth.public_receipt store "$state" "$run"
