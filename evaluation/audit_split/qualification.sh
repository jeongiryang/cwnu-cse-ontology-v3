#!/usr/bin/env bash
# Coordinate the sealed paired study with the preceding single-student evaluation on the same 27B.
set -euo pipefail
demo=$1
root=$demo/private/university-2026
coordinator=$(cd "$(dirname "$0")" && pwd)
driver=${2:-$(cd "$coordinator/../.." && pwd)}
additional=${3:-}
previous=7a07f95aba2c9fdf89a41816cced4a3e41231825
candidate=a38889cbee4aa19a17962972451c120c8fde25df
original=017b7150a81be33ef4c15399e4f704816651de4b
state=$root/audit-split-paired
prior_work=$root/frozen-$original
waiters=(cwnu-2026-independent-verified-report cwnu-2026-bounded-full-qualification cwnu-2026-unseen-qualification)
mkdir -p "$state"
exec 8>"$state/worker.lock"
flock -n 8
export PYTHON="$demo/runtime/web-venv/bin/python" PYTHONUNBUFFERED=1
export V3_NEO4J_CONFIG="$demo/private/grounded-writer/academic-graph/neo4j.json" V3_UNIVERSITY_GRAPH=1
export V3_DISTILLED_PLANNER=http://127.0.0.1:19804 EVALUATION_FIXTURE_ROOT="$driver"
cd "$driver"
phase(){ printf '%s\n' "$1" > "$state/phase.partial"; mv "$state/phase.partial" "$state/phase"; }
thaw(){
    for unit in "${waiters[@]}";do
        if [[ -f "$state/$unit.held" ]];then
            systemctl --user thaw "$unit" || true
            if [[ "$(systemctl --user show -p FreezerState --value "$unit")" == running ]];then unlink "$state/$unit.held";fi
        fi
    done
}
finish(){
    local code=$?
    if [[ "$code" == 0 || ! -e "$state/started-capture" ]];then thaw;fi
}
trap finish EXIT
if [[ ! -e "$state/started-capture" ]];then phase scheduling;fi
for unit in "${waiters[@]}";do
    if systemctl --user is-active --quiet "$unit";then
        # These are this project's waiting successor jobs. The original student capture continues.
        if [[ ! -f "$state/$unit.held" && ! -e "$state/started-capture" ]];then
            if [[ -s "$root/independent-$original/responses.jsonl" || -s "$root/rooms-legacy-$previous/responses.jsonl" ]];then
                echo 'Existing qualification already started; wait for uncontended access' >&2
                while systemctl --user is-active --quiet cwnu-2026-unseen-qualification;do sleep 30;done
                break
            fi
        fi
        touch "$state/$unit.held";systemctl --user freeze "$unit"
    fi
done
install_input(){
    local src=$1 dest=$2 name
    mkdir -p "$dest"
    for name in cases.json sheets.json; do
        if [[ -e "$dest/$name" ]];then cmp "$src/$name" "$dest/$name";else cp "$src/$name" "$dest/$name";fi
    done
    if [[ -d "$src/fixtures" && ! -e "$dest/fixtures" ]];then ln -s "$(readlink -f "$src/fixtures")" "$dest/fixtures";fi
}
for release in "$previous" "$candidate";do
    if [[ "$release" == "$previous" ]];then a=rooms-legacy; b=rooms-independent;else a=audit-legacy; b=audit-prepared;fi
    install_input "$prior_work" "$root/$a-$release"
    install_input "$driver/evaluation/university" "$root/$b-$release"
    install_input "$driver/evaluation/audit_split" "$root/audit-fresh-$release"
done
phase waiting-for-earlier-serial-capture
while systemctl --user is-active --quiet cwnu-2026-full-legacy-qualification;do sleep 20;done
test "$(wc -l < "$prior_work/responses.jsonl")" -eq 3443
phase capturing-first-attempts
touch "$state/started-capture"
if [[ -n "$additional" ]];then
    PYTHONPATH="$driver" "$PYTHON" "$coordinator/capture.py" "$root" "$previous" "$candidate" \
        http://127.0.0.1:19865 http://127.0.0.1:19866 --fixture-root "$driver" --additional "$additional"
else
    "$PYTHON" -m evaluation.audit_split.capture "$root" "$previous" "$candidate" http://127.0.0.1:19865 http://127.0.0.1:19866
fi
phase reviewing-sealed-answers
before_legacy=$root/rooms-legacy-$previous;before_500=$root/rooms-independent-$previous
before_1000=$root/audit-fresh-$previous
after_legacy=$root/audit-legacy-$candidate;after_500=$root/audit-prepared-$candidate
after_1000=$root/audit-fresh-$candidate
if [[ ! -s "$before_500/report/summary.json" ]];then
    bash evaluation/university/qualify_results.sh "$before_legacy" "$before_500" "$root/releases/$previous"
fi
if [[ ! -s "$after_500/report/summary.json" ]];then
    PRIOR_LEGACY="$before_legacy" PRIOR_INDEPENDENT="$before_500" bash evaluation/university/qualify_results.sh "$after_legacy" "$after_500" "$root/releases/$candidate"
fi
for release in "$previous" "$candidate";do
    run=$root/audit-fresh-$release
    if [[ ! -s "$run/report/summary.json" ]];then
        if [[ "$release" == "$candidate" ]];then
            cp "$before_1000/cases.json" "$before_1000/grading-cases.json"
            "$PYTHON" -m evaluation.grounded_writer.reuse "$run" "$before_1000" --cases "$run/cases.json"
        fi
        bash evaluation/university/qualify_results.sh --independent "$run" "$root/releases/$release"
    fi
done
for lane in legacy prepared fresh;do
    case "$lane" in legacy) old=$before_legacy;new=$after_legacy;; prepared) old=$before_500;new=$after_500;; fresh) old=$before_1000;new=$after_1000;;esac
    "$PYTHON" -m evaluation.university.compare_releases "$old" "$new" "$new/report/paired-comparison.json"
done
"$PYTHON" -m evaluation.audit_split.summarize "$root" "$previous" "$candidate" "$state/report"
"$PYTHON" "$coordinator/workbook_report.py" "$root" "$previous" "$candidate" "$state/report"
if [[ -n "$additional" ]];then
    phase reviewing-additional-answers
    bash "$additional/run.sh" grade "$demo" "$driver" "$previous" "$candidate" "$additional"
fi
phase paired-report-ready
