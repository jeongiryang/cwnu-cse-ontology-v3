#!/usr/bin/env bash
# Register qualified rolling deployments on the existing public endpoint.
set -euo pipefail
umask 077
tools=$(cd "$(dirname "$0")/../.." && pwd -P)
demo="$HOME/projects/cwnu-cse-ontology-v3/demo"
state="$demo/private/university-2026/public-rollout"
units="$HOME/.config/systemd/user"
install -d -m 700 "$state" "$units" "$units/cwnu-demo-web.service.d" "$units/cwnu-demo-health.service.d" \
    "$units/cwnu-demo-live-writer.service.d"
install -d -m 700 "$demo/control"
for entry in release.sh install-units.sh; do
    install -m 700 "$tools/ops/demo/$entry" "$demo/control/$entry.next"
    mv -f "$demo/control/$entry.next" "$demo/control/$entry"
done
if [[ -e "$state/tools" && ! -L "$state/tools" ]]; then exit 1; fi
ln -sfn "$tools" "$state/tools.next"
mv -Tf "$state/tools.next" "$state/tools"
for name in cwnu-demo-qualified-publish.path cwnu-demo-qualified-publish.service; do
    install -m 644 "$tools/ops/demo/$name" "$units/$name"
done
if [[ -f "$state/cloudflare/enabled" ]]; then
    for name in cwnu-demo-cloudflare.service cwnu-demo-cloudflare-edge.socket cwnu-demo-cloudflare-edge.service; do
        install -m 644 "$tools/ops/demo/$name" "$units/$name"
    done
fi
cat > "$units/cwnu-demo-web.service.d/qualified.conf" <<'UNIT'
[Unit]
Wants=cwnu-demo-handbook-graph.service
After=cwnu-demo-handbook-graph.service
[Service]
UnsetEnvironment=V3_RC12_4B_WRITER_URL V3_LOOKUP_WRITER_URL
UNIT
if [[ -f "$units/cwnu-demo-model@writer.service.d/qualified.conf" ]] && grep -q -- '--when-qualified' "$units/cwnu-demo-model@writer.service.d/qualified.conf"; then
    mv "$units/cwnu-demo-model@writer.service.d/qualified.conf" "$state/previous-development-warm.conf"
fi
cat > "$units/cwnu-demo-live-writer.service.d/qualified.conf" <<'UNIT'
[Service]
ExecStartPost=-%h/projects/cwnu-cse-ontology-v3/demo/runtime/web-venv/bin/python %h/projects/cwnu-cse-ontology-v3/demo/private/university-2026/public-rollout/tools/ops/demo/resident_writer.py --origin http://127.0.0.1:19986
TimeoutStartSec=5min
UNIT
cat > "$units/cwnu-demo-health.service.d/qualified.conf" <<'UNIT'
[Service]
ExecStart=
ExecStart=%h/projects/cwnu-cse-ontology-v3/demo/runtime/web-venv/bin/python %h/projects/cwnu-cse-ontology-v3/demo/private/university-2026/public-rollout/tools/ops/demo/monitor.py --dependencies
UNIT
systemctl --user daemon-reload
systemctl --user enable --now cwnu-demo-qualified-publish.path
