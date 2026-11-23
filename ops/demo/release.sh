#!/usr/bin/env bash
set -euo pipefail
base="$HOME/projects/cwnu-cse-ontology-v3/demo"
repo="$base/repository.git"
export GIT_SSH_COMMAND="ssh -i $base/private/deploy_ed25519 -o IdentitiesOnly=yes -o BatchMode=yes -o ConnectTimeout=10 -o StrictHostKeyChecking=yes -o UserKnownHostsFile=$base/private/github_hosts"
exec 9>"$base/deploy.lock"
flock -n 9 || exit 0
git -C "$repo" fetch -q --depth=2 origin +refs/heads/main:refs/remotes/origin/main
sha=$(git -C "$repo" rev-parse refs/remotes/origin/main)
stage="$base/releases/$sha"
old=$(readlink -f "$base/current" || true)
[[ "$stage" != "$old" ]] || exit 0
if [[ ! -d "$stage" ]]; then git -C "$repo" worktree add -q --detach "$stage" "$sha"; fi
cd "$stage"
deps=$(sha256sum requirements.txt | cut -d' ' -f1)
venv="$base/runtime/envs/$deps"
if [[ ! -f "$venv/.installed" ]]; then
    /usr/bin/python3.12 -m venv "$venv"
    "$venv/bin/python" -m pip --disable-pip-version-check install -q -r requirements.txt
    touch "$venv/.installed"
fi
export V3_NEO4J_CONFIG="$base/private/neo4j.json"
# The importer refuses foreign or mismatched snapshots before writing any records.
"$venv/bin/python" -m curriculum load
# Never switch the live socket to a candidate that fails on real application requests.
DEMO_RELEASE="$stage" bash ops/demo/serve.sh --host 127.0.0.1 --port 19842 9>&- &
candidate=$!
trap 'kill "$candidate" 2>/dev/null || true; wait "$candidate" 2>/dev/null || true' EXIT
"$venv/bin/python" ops/demo/check.py http://127.0.0.1:19842 "$sha"
activate() {
    ln -sfn "$1" "$base/current.next"
    mv -Tf "$base/current.next" "$base/current"
}
activate "$stage"
if ! systemctl --user restart cwnu-demo-web.service || ! "$venv/bin/python" ops/demo/check.py http://127.0.0.1:19929 "$sha"; then
    if [[ -d "$old" && "$old" != "$base/current" ]]; then
        activate "$old"
        systemctl --user restart cwnu-demo-web.service
    fi
    exit 1
fi
bash ops/demo/install-units.sh
echo "Deployed $sha"
