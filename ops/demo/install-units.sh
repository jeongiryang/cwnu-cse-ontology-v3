#!/usr/bin/env bash
set -euo pipefail
src=$(cd "$(dirname "$0")" && pwd)
base="$HOME/projects/cwnu-cse-ontology-v3/demo"
slots="$base/private/university-2026/public-rollout/tools/ops/demo"
if [[ -L "$HOME/.local/state/cwnu-demo/public.sock" && -f "$slots/install-gateways.sh" ]]; then
    bash "$slots/install-gateways.sh"
    exec /bin/bash "$slots/install-publication.sh"
fi
install -d -m 700 "$base/control" "$HOME/.config/systemd/user"
for file in database.py model_service.py serve.sh release.sh install-units.sh; do
    if [[ "$src" != "$base/control" ]]; then install -m 700 "$src/$file" "$base/control/$file.new"; mv -f "$base/control/$file.new" "$base/control/$file"; fi
done
for file in "$src"/cwnu-demo-*.service "$src"/cwnu-demo-*.socket "$src"/cwnu-demo-*.timer; do
    install -m 644 "$file" "$HOME/.config/systemd/user/"
done
systemctl --user daemon-reload
