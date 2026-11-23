#!/usr/bin/env bash
set -euo pipefail
base="$HOME/projects/cwnu-cse-ontology-v3/demo"
release=$(readlink -f "${DEMO_RELEASE:-$base/current}")
cd "$release"
deps=$(sha256sum requirements.txt | cut -d' ' -f1)
export V3_NEO4J_CONFIG="$base/private/neo4j.json"
export V3_DISTILLED_PLANNER=http://127.0.0.1:19804 V3_OLLAMA=http://127.0.0.1:18986
export V3_BUILD_ID="${release##*/}"
exec "$base/runtime/envs/$deps/bin/python" -m uvicorn evaluation.rc12_app:app --no-access-log "$@"
