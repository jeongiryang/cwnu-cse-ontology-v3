#!/usr/bin/env bash
set -euo pipefail
umask 077
base="$HOME/projects/cwnu-cse-ontology-v3/demo"
state="$base/private/university-2026/public-rollout"
tools=$(cd "$(dirname "$0")" && pwd -P)
slot=$1
[[ "$slot" =~ ^(public|development)-(blue|green)$ ]]
role=${slot%-*}
release=$(readlink -f "$state/slots/$slot.release")
cd "$release"
export V3_BUILD_ID=$(git rev-parse HEAD)
[[ "$release" == "$base/releases/$V3_BUILD_ID" ]]
deps=$(sha256sum requirements.txt | cut -d' ' -f1)
export CWNU_ENVIRONMENT="$role" CWNU_SLOT="$slot" CWNU_TRAFFIC_DIR="$state/traffic/$role"
export V3_AUDIT_RUNTIME_DIR="$XDG_RUNTIME_DIR/cwnu-session-$role" V3_UNIVERSITY_GRAPH=1
export PYTHONPATH="$release"
unset V3_LOOKUP_WRITER_URL V3_RC12_4B_WRITER_URL
install -d -m 700 "$V3_AUDIT_RUNTIME_DIR" "$CWNU_TRAFFIC_DIR"
if [[ "$role" == public ]]; then
    if [[ -s "$state/student-site/origin" ]]; then
        export CWNU_STUDENT_ORIGIN
        read -r CWNU_STUDENT_ORIGIN < "$state/student-site/origin"
    fi
    export V3_OLLAMA=http://127.0.0.1:19986 V3_DISTILLED_PLANNER=http://127.0.0.1:19984
    export V3_NEO4J_CONFIG="$base/private/handbook-neo4j.json"
    cores=0-7,32-39
else
    export V3_OLLAMA=http://127.0.0.1:18986 V3_DISTILLED_PLANNER=http://127.0.0.1:19804
    export V3_NEO4J_CONFIG="$base/private/development-handbook-neo4j.json"
    cores=8-31,40-63
fi
exec taskset -c "$cores" "$base/runtime/envs/$deps/bin/python" -m uvicorn journal_app:create \
    --factory --app-dir "$tools" --uds "$XDG_RUNTIME_DIR/cwnu-$slot.sock" --no-access-log --timeout-graceful-shutdown 70
