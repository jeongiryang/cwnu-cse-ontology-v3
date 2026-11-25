#!/usr/bin/env bash
set -euo pipefail
umask 077
role=$1
sha=$2
[[ "$role" == public || "$role" == development ]]
[[ "$sha" =~ ^[0-9a-f]{40}$ ]]
base="$HOME/projects/cwnu-cse-ontology-v3/demo"
state="$base/private/university-2026/public-rollout"
routes="$HOME/.local/state/cwnu-demo"
repo="$base/repository.git"
stage="$base/releases/$sha"
python="$base/runtime/web-venv/bin/python"
exec 7>"$state/slots/$role.lock"
flock 7
if [[ ! -d "$stage" ]]; then
    export GIT_SSH_COMMAND="ssh -i $base/private/deploy_ed25519 -o IdentitiesOnly=yes -o BatchMode=yes -o StrictHostKeyChecking=yes -o UserKnownHostsFile=$base/private/github_hosts"
    git -C "$repo" fetch -q --no-tags origin "$sha"
    [[ "$(git -C "$repo" rev-parse FETCH_HEAD)" == "$sha" ]]
    git -C "$repo" worktree add -q --detach "$stage" "$sha"
fi
[[ "$(git -C "$stage" rev-parse HEAD)" == "$sha" ]]
git -C "$stage" diff --quiet HEAD --
deps=$(sha256sum "$stage/requirements.txt" | cut -d' ' -f1)
if [[ ! -f "$base/runtime/envs/$deps/.installed" ]]; then
    exec 8>"$base/runtime/envs/$deps.lock"
    flock 8
    if [[ ! -f "$base/runtime/envs/$deps/.installed" ]]; then
        /usr/bin/python3.12 -m venv "$base/runtime/envs/$deps"
        "$base/runtime/envs/$deps/bin/python" -m pip install -q -r "$stage/requirements.txt"
        touch "$base/runtime/envs/$deps/.installed"
    fi
    flock -u 8
fi
active=$(readlink "$routes/$role.sock" || true)
old=
if [[ "$active" == "$XDG_RUNTIME_DIR/cwnu-$role-blue.sock" ]]; then old=$role-blue; slot=$role-green
elif [[ "$active" == "$XDG_RUNTIME_DIR/cwnu-$role-green.sock" ]]; then old=$role-green; slot=$role-blue
elif [[ -z "$active" ]]; then slot=$role-blue
else echo 'Unexpected gateway target' >&2; exit 1; fi
if [[ "$role" == public ]]; then gateway=cwnu-demo-web; port=19929; else gateway=cwnu-demo-development; port=19939; fi
if [[ -n "$old" && "$(readlink -f "$state/slots/$old.release")" == "$stage" && "${3:-}" != --roll ]]; then
    systemctl --user enable --now "cwnu-demo-slot@$old.service" "$gateway.socket" "$gateway.service"
    "$python" -c 'import httpx,sys; assert httpx.get(sys.argv[1],timeout=10,trust_env=False).raise_for_status().json()["build"]==sys.argv[2]' "http://127.0.0.1:$port/api/health" "$sha"
    exit 0
fi
ln -sfn "$stage" "$state/slots/$slot.next"
mv -Tf "$state/slots/$slot.next" "$state/slots/$slot.release"
systemctl --user restart "cwnu-demo-slot@$slot.service"
socket="$XDG_RUNTIME_DIR/cwnu-$slot.sock"
"$python" - "$socket" "$sha" <<'PY'
import httpx,sys,time
with httpx.Client(transport=httpx.HTTPTransport(uds=sys.argv[1]),base_url="http://slot",timeout=5) as c:
    for attempt in range(90):
        try:
            h=c.get("/api/health").raise_for_status().json()
            if h["build"]==sys.argv[2] and h["source_pages"]==615 and h["answer_mode"]=="grounded_llm_stream":
                assert h["models"]["answer"]=="qwen3.8:27b-q4_K_M"
                assert h.get("university_offering_rows",0)>4000
                assert 'id="q"' in c.get("/").raise_for_status().text
                break
        except httpx.HTTPError:pass
        time.sleep(.5)
    else:raise RuntimeError("Standby slot did not serve the selected build")
PY
systemctl --user enable "cwnu-demo-slot@$slot.service"
switch_to() { ln -sfn "$1" "$routes/$role.next"; mv -Tf "$routes/$role.next" "$routes/$role.sock"; }
switch_to "$socket"
if ! systemctl --user enable --now "$gateway.socket" "$gateway.service" || ! "$python" -c 'import httpx,sys; h=httpx.get(sys.argv[1],timeout=12,trust_env=False).raise_for_status().json(); assert h["build"]==sys.argv[2]' "http://127.0.0.1:$port/api/health" "$sha"; then
    if [[ -n "$old" ]]; then switch_to "$active"; fi
    systemctl --user disable --now "cwnu-demo-slot@$slot.service"
    exit 1
fi
if [[ "$role" == public ]]; then
    ln -sfn "$stage" "$base/current.next"; mv -Tf "$base/current.next" "$base/current"
fi
if [[ -n "$old" ]]; then systemctl --user disable --now "cwnu-demo-slot@$old.service"; fi
echo "$role $slot $sha"
