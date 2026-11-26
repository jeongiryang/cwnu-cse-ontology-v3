#!/usr/bin/env bash
# All timed student requests must already be captured before running the readers.
set -euo pipefail
old=$1
new=$2
evidence_release=$3
if [[ "$old" == --independent ]];then runs=("$new");else runs=("$old" "$new");fi
runner=$(cd "$(dirname "$0")/../.." && pwd)
python=${PYTHON:-python3}
: "${V3_NEO4J_CONFIG:?The frozen graph configuration is required}"
export V3_UNIVERSITY_GRAPH=1
cd "$runner"
"$python" - "${runs[@]}" <<'PY'
import json,sys
from pathlib import Path
for directory in map(Path,sys.argv[1:]):
    cases=json.loads((directory/"cases.json").read_bytes())
    samples=[json.loads(s) for s in (directory/"responses.jsonl").read_bytes().splitlines()]
    if [s["key"] for s in samples]!=[c["key"] for c in cases]:
        raise ValueError(f"Unsealed capture at {directory}")
PY
if [[ "$old" != --independent ]];then
    archives=(reports/grounded-writer/optimized reports/grounded-writer/first)
    if [[ -n "${PRIOR_LEGACY:-}" ]];then archives+=("$PRIOR_LEGACY");fi
    "$python" -m evaluation.grounded_writer.reuse "$old" "${archives[@]}"
fi
for run in "${runs[@]}";do
    extra=();explicit=();mode=()
    if [[ "$old" == --independent ]];then
        reference=$("$python" -m evaluation.audit_split.thesis_references "$run")
        extra=(--cases "$reference")
    elif [[ "$run" == "$new" ]];then
        "$python" -m evaluation.university.reference_errata "$run"
        extra=(--cases "$run/grading-cases.json")
        if [[ -n "${PRIOR_INDEPENDENT:-}" ]];then "$python" -m evaluation.grounded_writer.reuse "$run" "$PRIOR_INDEPENDENT" "${extra[@]}";fi
    else explicit=(--explicit "$run/explicit.json");mode=(--legacy);fi
    reader_input="$run/responses.jsonl"
    if [[ ${EVALUATION_ROOM_CONTEXT:-0} == 1 ]];then
        reader_input=$("$python" -m evaluation.internal_followup.reader_context "$run")
    fi
    "$python" -u -m evaluation.grounded_writer.review "$reader_input" "$run/reader4.jsonl" \
        --protocol vllm --url "${REVIEW4_URL:-http://127.0.0.1:19631}" --model Qwen/Qwen3.5-4B --workers 12 "${extra[@]}" &
    small=$!
    "$python" -u -m evaluation.grounded_writer.review "$reader_input" "$run/reader27.jsonl" \
        --protocol ollama --url "${REVIEW27_URL:-http://127.0.0.1:18986}" --model qwen3.8:27b-q4_K_M --workers 1 "${extra[@]}"
    wait "$small"
    if [[ "$run" == "$old" ]];then "$python" -m evaluation.grounded_writer.explicit_checks "$run" "$run/explicit.json";fi
    "$python" -m evaluation.grounded_writer.adjudicate "$run" "$run/preliminary.json" "${explicit[@]}" --nonpass-keys "$run/nonpass.json"
    if [[ ${EVALUATION_ROOM_CONTEXT:-0} == 1 ]];then
        "$python" "$runner/evaluation/campus_breadth/room_evidence.py" --release "$evidence_release" \
            --fixtures "${EVALUATION_FIXTURE_ROOT:-$evidence_release}" --build "${V3_BUILD_ID:?Missing capture build}" \
            --also-keys "$run/nonpass.json" --output "$run/room-evidence.jsonl.gz" "$run"
        gzip -dc "$run/room-evidence.jsonl.gz" > "$run/evidence.pending"
        mv "$run/evidence.pending" "$run/evidence.jsonl"
    else
        (cd "$evidence_release"; "$python" -u -m evaluation.grounded_writer.evidence "$run" "${EVALUATION_FIXTURE_ROOT:-$evidence_release}" "$run/evidence.jsonl" --only "$run/nonpass.json")
    fi
    "$python" -m evaluation.grounded_writer.diagnose "$reader_input" "$run/preliminary.json" "$run/evidence.jsonl" "$run/diagnoses.jsonl" \
        --url "${REVIEW4_URL:-http://127.0.0.1:19631}" "${extra[@]}"
    "$python" -m evaluation.grounded_writer.adjudicate "$run" "$run/judgments.json" "${explicit[@]}" --stages "$run/diagnoses.jsonl"
    "$python" -m evaluation.university.report "$run" "$run/report" "${mode[@]}"
    "$python" -m evaluation.qa_ledger "$run/evaluation.sqlite3" --run "$(basename "$run")" "$run"
done
