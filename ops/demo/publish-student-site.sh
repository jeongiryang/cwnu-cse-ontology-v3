#!/usr/bin/env bash
# The public repository receives only the files rendered from the student interface.
set -euo pipefail
umask 077
demo="$HOME/projects/cwnu-cse-ontology-v3/demo"
control=$(cd "$(dirname "$0")" && pwd -P)
state="$demo/private/university-2026/public-rollout/student-site"
build=$1
[[ "$build" =~ ^[0-9a-f]{40}$ ]]
[[ -s "$state/repository" && -s "$state/site" && -s "$state/api" && -s "$state/deploy-key" ]]
repo=$(cat "$state/repository")
[[ "$repo" == git@github.com:jeongiryang/cwnu-handbook-demo.git ]]
site=$(cat "$state/site"); api=$(cat "$state/api")
release="$demo/releases/$build"
python="$demo/runtime/web-venv/bin/python"
[[ "$(git -C "$release" rev-parse HEAD)" == "$build" ]]
exec 8>"$state/publish.lock"; flock 8
receipt="$build $(git -C "$control" rev-parse HEAD)"
if [[ ! -e "$state/publishing-build" && -s "$state/published-build" && "$(cat "$state/published-build")" == "$receipt" ]]; then exit 0; fi
export GIT_SSH_COMMAND="ssh -i $state/deploy-key -o IdentitiesOnly=yes -o BatchMode=yes -o StrictHostKeyChecking=yes -o UserKnownHostsFile=$demo/private/github_hosts"
checkout="$state/checkout"
if [[ ! -d "$checkout/.git" ]]; then git clone -q --branch main "$repo" "$checkout"; fi
[[ "$(git -C "$checkout" remote get-url origin)" == "$repo" ]]
git -C "$checkout" pull -q --ff-only origin main
"$python" "$control/student_site.py" "$release" "$checkout" "$build" "$api"
git -C "$checkout" add -- index.html source.html .nojekyll 'student-client-*.js' 'answer-view-*.js'
if ! git -C "$checkout" diff --cached --quiet; then
    git -C "$checkout" -c user.name="CWNU demo deployment" -c user.email="noreply@users.noreply.github.com" \
        commit -q -m "Publish student interface for ${build:0:12}"
fi
printf '%s\n' "$receipt" > "$state/publishing-build.next"
mv -f "$state/publishing-build.next" "$state/publishing-build"
git -C "$checkout" push -q origin HEAD:refs/heads/main
cd "$control"
"$python" - "$site" "$api" "$build" <<'PY'
import sys,time
import httpx
from student_site import StudentPage
site,api,build=sys.argv[1:]
with httpx.Client(timeout=9,trust_env=False,follow_redirects=True) as c:
    for _ in range(100):
        try:
            r=c.get(site.rstrip("/")+"/",params={"release":build,"check":time.time_ns()})
            if r.is_success and StudentPage(r.text).matches(build,api):
                print("Student page verified",site,build);break
        except httpx.HTTPError:
            pass
        time.sleep(5)
    else:
        raise SystemExit("The static host has not served this release yet")
PY
printf '%s\n' "$receipt" > "$state/published-build.next"
mv -f "$state/published-build.next" "$state/published-build"
unlink "$state/publishing-build"
