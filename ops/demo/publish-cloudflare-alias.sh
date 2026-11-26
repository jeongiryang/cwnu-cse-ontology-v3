#!/usr/bin/env bash
# Keep one bookmark usable when Cloudflare assigns a different Quick Tunnel hostname.
set -euo pipefail
umask 077
origin=$1
[[ "$origin" =~ ^https://[a-z0-9-]+\.trycloudflare\.com$ ]]
demo="$HOME/projects/cwnu-cse-ontology-v3/demo"
rollout="$demo/private/university-2026/public-rollout"
cf="$rollout/cloudflare"
pages="$rollout/student-site"
bookmark=cloudflare
if [[ ${2:-} == --demonstration ]]; then
    [[ $# == 2 ]]
    cf="${CWNU_EDGE_ROOT:?}/private/university-2026/public-rollout/cloudflare"
    bookmark=demonstration
else
    [[ $# == 1 ]]
fi
[[ -f "$cf/enabled" && "$(cat "$cf/url")" == "$origin" ]]
exec 8>"$pages/publish.lock"; flock 8
repo=$(cat "$pages/repository")
[[ "$repo" == git@github.com:jeongiryang/cwnu-handbook-demo.git ]]
checkout="$pages/alias-checkout"
export GIT_SSH_COMMAND="ssh -i $pages/deploy-key -o IdentitiesOnly=yes -o BatchMode=yes -o StrictHostKeyChecking=yes -o UserKnownHostsFile=$demo/private/github_hosts"
if [[ ! -d "$checkout/.git" ]]; then git clone -q --branch main "$repo" "$checkout"; fi
[[ "$(git -C "$checkout" remote get-url origin)" == "$repo" ]]
git -C "$checkout" pull -q --ff-only origin main
cat > "$checkout/$bookmark.html" <<HTML
<!doctype html><html lang="ko"><meta charset="utf-8"><title>창원캠퍼스 교육과정 챗봇</title>
<meta name="referrer" content="no-referrer"><a id="current" href="$origin/">현재 공개 챗봇 열기</a>
<script>
(async () => {
  const link = document.getElementById("current");
  try {
    const source = new URL("./$bookmark-url.json", location.href);
    source.searchParams.set("t", Date.now());
    const response = await fetch(source, {cache: "no-store"});
    if (response.ok) {
      const {url} = await response.json();
      if (/^https:\/\/[a-z0-9-]+\.trycloudflare\.com\/$/.test(url)) link.href = url;
    }
  } finally { location.replace(link.href); }
})();
</script></html>
HTML
printf '{"url":"%s/"}\n' "$origin" > "$checkout/$bookmark-url.json"
git -C "$checkout" add -- "$bookmark.html" "$bookmark-url.json"
if ! git -C "$checkout" diff --cached --quiet -- "$bookmark.html" "$bookmark-url.json"; then
    git -C "$checkout" -c user.name="CWNU demo deployment" -c user.email="noreply@users.noreply.github.com" \
        commit -q -m "Update the current Cloudflare demo address" -- "$bookmark.html" "$bookmark-url.json"
fi
git -C "$checkout" push -q origin HEAD:refs/heads/main
"$demo/runtime/web-venv/bin/python" - "$(cat "$pages/site")" "$origin" "$bookmark" <<'PY'
import sys,time
import httpx
site,origin,bookmark=sys.argv[1:]
with httpx.Client(timeout=8,trust_env=False) as web:
    for _ in range(85):
        try:
            page=web.get(f"{site.rstrip('/')}/{bookmark}.html",params={"check":time.time_ns()})
            current=web.get(f"{site.rstrip('/')}/{bookmark}-url.json",params={"check":time.time_ns()})
            if (page.is_success and f"./{bookmark}-url.json" in page.text and current.is_success
                    and current.json()=={"url":origin+"/"}):
                break
        except (httpx.HTTPError,ValueError):
            pass
        time.sleep(4)
    else:
        raise SystemExit("The bookmark update is still unavailable")
PY
[[ "$(cat "$cf/url")" == "$origin" ]]
printf '%s\n' "$origin" > "$cf/published-alias.next"
mv -f "$cf/published-alias.next" "$cf/published-alias"
