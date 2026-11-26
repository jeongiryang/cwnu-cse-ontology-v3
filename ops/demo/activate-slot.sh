#!/usr/bin/env bash
set -euo pipefail
umask 077
role=$1
sha=$2
action=${3:-activate}
[[ "$action" == activate || "$action" == --roll || "$action" == --stage-only || "$action" == --activate-staged ]]
[[ "$role" == public || "$role" == development ]]
[[ "$sha" =~ ^[0-9a-f]{40}$ || ( "$sha" == --current && "$action" == activate ) ]]
base="$HOME/projects/cwnu-cse-ontology-v3/demo"
state="$base/private/university-2026/public-rollout"
if [[ -f "$state/public-main.enabled" ]]; then
    if [[ "$role" == development ]]; then
        echo 'The independent development listener is suspended.' >&2
        exit 2
    fi
    if [[ "$sha" == --current ]]; then sha=$(basename "$(readlink -e "$state/active-demonstration/site/current")"); fi
    case "$action" in
        --stage-only) exec bash "$state/active-demonstration/site/current/ops/demo/activate-demonstration.sh" "$sha" --stage-only ;;
        *) exec bash "$state/active-demonstration/site/current/ops/demo/activate-demonstration.sh" "$sha" ;;
    esac
fi
routes="$HOME/.local/state/cwnu-demo"
repo="$base/repository.git"
python="$base/runtime/web-venv/bin/python"
exec 7>"$state/slots/$role.lock"
flock 7
if [[ "$sha" == --current ]]; then
    active_socket=$(readlink "$routes/$role.sock")
    case "$active_socket" in
        "$XDG_RUNTIME_DIR/cwnu-$role-blue.sock") color=blue ;;
        "$XDG_RUNTIME_DIR/cwnu-$role-green.sock") color=green ;;
        *) echo 'Unrecognized active slot' >&2; exit 1 ;;
    esac
    release=$(readlink -f "$state/slots/$role-$color.release")
    sha=${release##*/}
    [[ "$sha" =~ ^[0-9a-f]{40}$ && "$release" == "$base/releases/$sha" ]]
fi
stage="$base/releases/$sha"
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
if [[ -f "$stage/curriculum/roadmap_cells.py" && "$action" != --activate-staged ]]; then
    graph_config="$base/private/handbook-neo4j.json"
    if [[ "$role" == development ]]; then graph_config="$base/private/development-handbook-neo4j.json"; fi
    (cd "$stage" && V3_NEO4J_CONFIG="$graph_config" "$base/runtime/envs/$deps/bin/python" -m curriculum.roadmap_cells)
    if [[ -f "$stage/curriculum/department_rules.py" ]]; then
        (cd "$stage" && V3_NEO4J_CONFIG="$graph_config" "$base/runtime/envs/$deps/bin/python" -m curriculum.department_rules)
    fi
fi
publish_student_site() {
    if [[ "$role" == public && -f "$state/student-site/enabled" && ! -f "$state/cloudflare/enabled" ]]; then
        bash "$state/tools/ops/demo/publish-student-site.sh" "${1:-$sha}"
    fi
}
restore_student_site() {
    if [[ -n "$old" && "$role" == public ]]; then
        local prior
        prior=$(readlink -f "$state/slots/$old.release")
        publish_student_site "${prior##*/}"
    fi
}
if [[ -n "$old" && "$(readlink -f "$state/slots/$old.release")" == "$stage" && "$action" == activate ]]; then
    systemctl --user enable --now "cwnu-demo-slot@$old.service" "$gateway.socket" "$gateway.service"
    "$python" -c 'import httpx,sys; assert httpx.get(sys.argv[1],timeout=10,trust_env=False).raise_for_status().json()["build"]==sys.argv[2]' "http://127.0.0.1:$port/api/health" "$sha"
    publish_student_site
    exit 0
fi
control=$(readlink -f "$state/tools")
record="$state/slots/$slot.checked"
if [[ "$action" == --activate-staged ]]; then
    [[ "$(cat "$record")" == "$sha $control" && "$(readlink -f "$state/slots/$slot.release")" == "$stage" ]]
    systemctl --user is-active --quiet "cwnu-demo-slot@$slot.service"
else
    ln -sfn "$stage" "$state/slots/$slot.next"
    mv -Tf "$state/slots/$slot.next" "$state/slots/$slot.release"
    systemctl --user restart "cwnu-demo-slot@$slot.service"
fi
socket="$XDG_RUNTIME_DIR/cwnu-$slot.sock"
"$python" "$control/ops/demo/slot_health.py" "$slot"
printf '%s %s\n' "$sha" "$control" > "$record"
if [[ "$action" == --stage-only ]]; then
    echo "Staged $role $slot $sha" >&2
    printf '%s\n' "$socket"
    exit 0
fi
systemctl --user enable "cwnu-demo-slot@$slot.service"
if ! publish_student_site; then
    systemctl --user disable --now "cwnu-demo-slot@$slot.service"
    restore_student_site
    exit 1
fi
switch_to() { ln -sfn "$1" "$routes/$role.next"; mv -Tf "$routes/$role.next" "$routes/$role.sock"; }
switch_to "$socket"
printf '%s\t%s\t%s\t%s\t%s\n' "$(date -u +'%Y-%m-%dT%H:%M:%S.%NZ')" "$role" "${old:-none}" "$slot" "$sha" >> "$state/slots/promotions.tsv"
if ! systemctl --user enable --now "$gateway.socket" "$gateway.service" || ! "$python" -c 'import httpx,sys; h=httpx.get(sys.argv[1],timeout=12,trust_env=False).raise_for_status().json(); assert h["build"]==sys.argv[2]' "http://127.0.0.1:$port/api/health" "$sha"; then
    if [[ -n "$old" ]]; then
        switch_to "$active"
        printf '%s\t%s\t%s\t%s\t%s\n' "$(date -u +'%Y-%m-%dT%H:%M:%S.%NZ')" "$role" "$slot" "$old" rollback >> "$state/slots/promotions.tsv"
    fi
    systemctl --user disable --now "cwnu-demo-slot@$slot.service"
    restore_student_site
    exit 1
fi
if [[ "$role" == public ]]; then
    ln -sfn "$stage" "$base/current.next"; mv -Tf "$base/current.next" "$base/current"
fi
drop="$HOME/.config/systemd/user/$gateway.service.d"
install -d -m 700 "$drop"
printf '[Unit]\nWants=cwnu-demo-slot@%s.service\nAfter=cwnu-demo-slot@%s.service\n' "$slot" "$slot" > "$drop/active-slot.next"
mv -f "$drop/active-slot.next" "$drop/active-slot.conf"
systemctl --user daemon-reload
if [[ -n "$old" ]]; then systemctl --user disable --now "cwnu-demo-slot@$old.service"; fi
echo "$role $slot $sha"
