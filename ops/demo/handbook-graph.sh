#!/usr/bin/env bash
# Install the expanded handbook in its own database so the excerpt release can be restored instantly.
set -euo pipefail
base="$HOME/projects/cwnu-cse-ontology-v3/demo"
python=$1
export V3_NEO4J_CONFIG="$base/private/handbook-neo4j.json"
install -d -m 700 "$base/control" "$HOME/.config/systemd/user"
install -m 700 ops/demo/database.py "$base/control/database.py.next"
mv -f "$base/control/database.py.next" "$base/control/database.py"
install -m 644 ops/demo/cwnu-demo-handbook-graph.service "$HOME/.config/systemd/user/"
systemctl --user daemon-reload
systemctl --user enable --now cwnu-demo-handbook-graph.service
"$python" - <<'PY'
import time
from curriculum.store import connection
from neo4j.exceptions import ServiceUnavailable,SessionExpired
for attempt in range(45):
    try:
        driver,_=connection()
        with driver:driver.verify_connectivity()
        break
    except (FileNotFoundError,ServiceUnavailable,SessionExpired):
        if attempt==44:raise
        time.sleep(1)
PY
if ! "$python" -m curriculum verify; then "$python" -m curriculum load; fi
if ! "$python" -m curriculum.university_verify; then
    "$python" -m curriculum.university_graph
    "$python" -m curriculum.university_verify
fi
"$python" -m curriculum.roadmap_cells
