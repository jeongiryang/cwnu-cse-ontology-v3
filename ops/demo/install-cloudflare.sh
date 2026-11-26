#!/usr/bin/env bash
set -euo pipefail
umask 077
tools=$(cd "$(dirname "$0")/../.." && pwd -P)
demo="$HOME/projects/cwnu-cse-ontology-v3/demo"
state="$demo/private/university-2026/public-rollout"
cf="$state/cloudflare"
units="$HOME/.config/systemd/user"
python="$demo/runtime/web-venv/bin/python"
binary="$demo/runtime/cloudflared"
version=2026.11.2
checksum=56f13335143ec0e22772963290683a84a04114a35ec64cbc794a4d39ff9bb8cf
install -d -m700 "$binary" "$cf" "$units"
exec 7>"$cf/install.lock"; flock 7
if [[ ! -s "$binary/cloudflared-$version" ]]; then
    temp=$(mktemp "$binary/download.XXXXXXXX")
    curl --fail --location --silent --show-error --retry 3 \
        "https://github.com/cloudflare/cloudflared/releases/download/$version/cloudflared-linux-amd64" -o "$temp"
    printf '%s  %s\n' "$checksum" "$temp" | sha256sum -c -
    chmod 700 "$temp"
    mv "$temp" "$binary/cloudflared-$version"
fi
printf '%s  %s\n' "$checksum" "$binary/cloudflared-$version" | sha256sum -c -
ln -sfn "cloudflared-$version" "$binary/current.next"
mv -Tf "$binary/current.next" "$binary/current"
deps="$demo/runtime/cloudflare-websockets-17.4"
if [[ ! -f "$deps/websockets/__init__.py" ]]; then
    temp=$(mktemp -d "$demo/runtime/cloudflare-deps.XXXXXXXX")
    "$python" -m pip --disable-pip-version-check install -q --only-binary=:all: --no-deps --target "$temp" websockets==17.4
    mv "$temp" "$deps"
fi
export PYTHONPATH="$deps"
"$python" -c 'import websockets; from uvicorn.protocols.websockets.websockets_sansio_impl import WebSocketsSansIOProtocol; assert websockets.__version__=="17.4"'
bash "$tools/ops/demo/install-publication.sh"
for unit in cwnu-demo-cloudflare.service cwnu-demo-cloudflare-edge.socket cwnu-demo-cloudflare-edge.service; do
    install -m644 "$tools/ops/demo/$unit" "$units/$unit"
done
systemctl --user daemon-reload
systemctl --user enable --now cwnu-demo-cloudflare.service cwnu-demo-cloudflare-edge.socket cwnu-demo-cloudflare-edge.service
cd "$tools"
site=$("$python" - "$cf" "$demo" <<'PY'
import sys,time
from pathlib import Path
import httpx
from ops.demo.student_site import StudentPage,quick_origin
cf,demo=map(Path,sys.argv[1:])
with httpx.Client(trust_env=False,timeout=6) as client:
    for _ in range(36):
        try:
            origin=quick_origin((cf/"url").read_text().strip())
            build=(demo/"current").resolve().name
            homescreen=client.get(origin+"/").raise_for_status()
            health=client.get(origin+"/api/health").raise_for_status()
            if (health.headers.get("x-cwnu-environment")=="public" and health.json()["build"]==build
                    and StudentPage(homescreen.text).matches(build,origin)):
                print(origin);break
        except (OSError,httpx.HTTPError,ValueError,TypeError):
            pass
        time.sleep(3)
    else:
        raise SystemExit("Waiting for the new Cloudflare address")
PY
)
if [[ ! -f "$cf/enabled" ]]; then
    build=$(basename "$(readlink -f "$demo/current")")
    check=$(mktemp -d "$cf/verification.XXXXXXXX")
    "$python" -m evaluation.additional_holdout.verify_promotion "$site" "$build" evaluation/additional_holdout \
        "$check/result.json" --browser --archive "$check/observations"
    "$python" -m evaluation.qa_ledger "$state/public-evaluation.sqlite3" --run "cloudflare-$(basename "$check")" "$check/observations"
    touch "$cf/enabled"
fi
printf '%s/\n' "$site"
