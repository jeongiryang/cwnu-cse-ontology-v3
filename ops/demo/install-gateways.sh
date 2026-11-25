#!/usr/bin/env bash
# The public and internal gateways have separate sockets and independently replaceable app instances.
set -euo pipefail
umask 077
base="$HOME/projects/cwnu-cse-ontology-v3/demo"
state="$base/private/university-2026/public-rollout"
u="$HOME/.config/systemd/user"
install -d -m 700 "$state/slots" "$state/traffic" "$HOME/.local/state/cwnu-demo" "$u"
test -x /usr/lib/systemd/systemd-socket-proxyd
cat > "$u/cwnu-demo-slot@.service" <<UNIT
[Unit]
Description=CWNU application %i
StartLimitIntervalSec=0
[Service]
Type=simple
ExecStart=/bin/bash $state/tools/ops/demo/serve-slot.sh %i
ExecStartPost=$base/runtime/web-venv/bin/python $state/tools/ops/demo/slot_health.py %i
Restart=always
RestartSec=2
TimeoutStartSec=140
TimeoutStopSec=90
UMask=0077
[Install]
WantedBy=default.target
UNIT
for desc in public development; do
    if [[ "$desc" == public ]]; then
        name=cwnu-demo-web; port=19929
        dependencies="cwnu-demo-live-writer.service cwnu-demo-live-planner.service cwnu-demo-handbook-graph.service"
    else
        name=cwnu-demo-development; port=19939
        dependencies="cwnu-demo-model@writer.service cwnu-demo-model@planner.service cwnu-demo-development-graph.service"
    fi
    for color in blue green; do
        drop="$u/cwnu-demo-slot@$desc-$color.service.d"
        install -d -m 700 "$drop"
        printf '[Unit]\nWants=%s\nAfter=%s\n' "$dependencies" "$dependencies" > "$drop/dependencies.conf"
    done
    cat > "$u/$name.socket" <<UNIT
[Unit]
Description=CWNU $desc HTTP listener
[Socket]
ListenStream=127.0.0.1:$port
NoDelay=true
[Install]
WantedBy=sockets.target
UNIT
    cat > "$u/$name.service" <<UNIT
[Unit]
Description=CWNU $desc streaming gateway
Requires=$name.socket
After=$name.socket
StartLimitIntervalSec=0
[Service]
ExecStart=/usr/lib/systemd/systemd-socket-proxyd %h/.local/state/cwnu-demo/$desc.sock
Restart=always
RestartSec=2
UMask=0077
[Install]
WantedBy=default.target
UNIT
done
systemctl --user daemon-reload
