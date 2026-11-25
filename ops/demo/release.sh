#!/usr/bin/env bash
set -euo pipefail
base="$HOME/projects/cwnu-cse-ontology-v3/demo"
repo="$base/repository.git"
tool_dir=$(cd "$(dirname "$0")" && pwd)
slots="$base/private/university-2026/public-rollout/tools/ops/demo"
if [[ -L "$HOME/.local/state/cwnu-demo/public.sock" && -f "$slots/activate-slot.sh" ]]; then
    if [[ $# -eq 0 ]]; then
        # The qualification event promotes new builds. A routine check keeps the active release.
        sha=--current
    elif [[ $# -eq 2 && $1 == --commit && $2 =~ ^[0-9a-f]{40}$ ]]; then
        sha=$2
    else
        echo 'Usage: release.sh [--commit <Git commit>]' >&2
        exit 2
    fi
    exec /bin/bash "$slots/activate-slot.sh" public "$sha"
fi
export GIT_SSH_COMMAND="ssh -i $base/private/deploy_ed25519 -o IdentitiesOnly=yes -o BatchMode=yes -o ConnectTimeout=10 -o StrictHostKeyChecking=yes -o UserKnownHostsFile=$base/private/github_hosts"
exec 9>"$base/deploy.lock"
if [[ $# -eq 0 ]]; then
    flock -n 9 || exit 0
    git -C "$repo" fetch -q --depth=2 origin +refs/heads/main:refs/remotes/origin/main
    sha=$(git -C "$repo" rev-parse refs/remotes/origin/main)
elif [[ $# -eq 2 && $1 == --commit && $2 =~ ^[0-9a-f]{40}$ ]]; then
    flock -w 120 9
    sha=$2
    git -C "$repo" fetch -q --no-tags origin "$sha"
    [[ "$(git -C "$repo" rev-parse FETCH_HEAD)" == "$sha" ]]
else
    echo 'Usage: release.sh [--commit <qualified Git commit>]' >&2
    exit 2
fi
stage="$base/releases/$sha"
old=$(readlink -f "$base/current" || true)
if [[ ! -d "$stage" ]]; then git -C "$repo" worktree add -q --detach "$stage" "$sha"; fi
cd "$stage"
[[ "$(git rev-parse HEAD)" == "$sha" ]]
git diff --quiet HEAD --
[[ "$stage" != "$old" ]] || exit 0
deps=$(sha256sum requirements.txt | cut -d' ' -f1)
venv="$base/runtime/envs/$deps"
if [[ ! -f "$venv/.installed" ]]; then
    /usr/bin/python3.12 -m venv "$venv"
    "$venv/bin/python" -m pip --disable-pip-version-check install -q -r requirements.txt
    touch "$venv/.installed"
fi
if [[ -f ops/demo/handbook-graph.sh ]]; then
    bash ops/demo/handbook-graph.sh "$venv/bin/python"
else
    export V3_NEO4J_CONFIG="$base/private/neo4j.json"
    if ! "$venv/bin/python" -m curriculum verify; then "$venv/bin/python" -m curriculum load; fi
fi
# Never switch the live socket to a candidate that fails on real application requests.
DEMO_RELEASE="$stage" bash ops/demo/serve.sh --host 127.0.0.1 --port 19842 9>&- &
candidate=$!
trap 'kill "$candidate" 2>/dev/null || true; wait "$candidate" 2>/dev/null || true' EXIT
check=ops/demo/check.py
if [[ $# -ne 0 ]]; then check="$tool_dir/check.py"; fi
DEMO_CHECK_PHASE=staged "$venv/bin/python" "$check" http://127.0.0.1:19842 "$sha"
activate() {
    ln -sfn "$1" "$base/current.next"
    mv -Tf "$base/current.next" "$base/current"
}
activate "$stage"
if ! bash ops/demo/install-units.sh || ! systemctl --user restart cwnu-demo-web.service || ! DEMO_CHECK_PHASE=active "$venv/bin/python" "$check" http://127.0.0.1:19929 "$sha"; then
    if [[ -d "$old" && "$old" != "$base/current" ]]; then
        activate "$old"
        if [[ -f "$old/ops/demo/install-units.sh" ]]; then bash "$old/ops/demo/install-units.sh"; fi
        systemctl --user restart cwnu-demo-web.service
    fi
    exit 1
fi
if [[ -d "$old" && "$old" != "$base/current" ]]; then
    ln -sfn "$old" "$base/previous"
fi
if [[ $# -ne 0 ]]; then echo "Deployed qualified commit $sha"; exit 0; fi
# Keep both live targets and four recent checkouts. Git refuses dirty worktrees.
mapfile -t retired < <(find "$base/releases" -mindepth 1 -maxdepth 1 -type d -printf '%T@ %f\n' | sort -nr | tail -n +5 | cut -d' ' -f2)
for name in "${retired[@]}"; do
    [[ "$name" =~ ^[0-9a-f]{40}$ ]] || continue
    path="$base/releases/$name"
    [[ "$path" != "$stage" && "$path" != "$old" ]] || continue
    git -C "$repo" worktree remove "$path" || true
done
echo "Deployed $sha"
