#!/usr/bin/env bash
# One private comparison only. A source-reviewed successor can be selected before its first request.
set -euo pipefail
umask 077
demo=$1; driver=$2; tools=$3; fallback=$4
coordinator=$(cd "$(dirname "$0")/../.." && pwd)
root=$demo/private/university-2026
study=$root/audit-split-paired
assets=$study/campus-breadth
frozen=a38889cbee4aa19a17962972451c120c8fde25df
python=$demo/runtime/web-venv/bin/python
exec 8>"$assets/campaign.lock"; flock -n 8
(cd "$assets" && sha256sum -c bank.sha256)
phase() { echo "$1" > "$assets/phase.pending"; mv "$assets/phase.pending" "$assets/phase"; }
phase waiting-for-original-first-attempt-report
while [[ ! -s "$study/internal-report/delivery.json" ]]; do sleep 30; done
phase verifying-original-historical-answers
bash "$tools/evaluation/internal_followup/qualify_private_candidate.sh" "$demo" "$driver" "$frozen" history "$tools"
if [[ -s "$assets/active-historical-candidate" ]]; then
    fixed=$(cat "$assets/active-historical-candidate")
elif [[ -f "$assets/started-candidate" ]]; then
    fixed=$(cat "$assets/started-candidate")
else
    fixed=$fallback
    if [[ -s "$assets/paired-public-baseline" ]]; then fixed=$(cat "$assets/paired-public-baseline")
    elif [[ -s "$assets/reviewed-candidate" ]]; then fixed=$(cat "$assets/reviewed-candidate"); fi
    [[ "$fixed" =~ ^[0-9a-f]{40}$ && -f "$root/releases/$fixed/curriculum/audit_scope.py" ]]
    printf '%s\n' "$fixed" > "$assets/started.pending"; mv "$assets/started.pending" "$assets/started-candidate"
fi
cd "$tools"
await_review() {
    local status successor
    recheck=0
    while true; do
        status=0
        "$python" -m evaluation.campus_breadth.history_status "$assets" "$fixed" "$@" || status=$?
        if [[ $status == 0 && ${1:-} == --independent && -s "$assets/observed-course-source" ]]; then
            local catalog_source catalog_baseline
            catalog_source=$(cat "$assets/observed-course-source")
            catalog_baseline=$(cat "$assets/paired-public-baseline")
            (cd "$coordinator" && "$python" -m evaluation.campus_breadth.course_assessment check \
                "$catalog_source/holdout-$catalog_baseline-$fixed" --build "$fixed") || status=$?
        fi
        if [[ $status == 0 ]]; then return; fi
        if [[ $status != 3 ]]; then exit "$status"; fi
        successor=$fixed
        if [[ -s "$assets/reviewed-candidate" ]]; then successor=$(cat "$assets/reviewed-candidate"); fi
        if [[ "$successor" != "$fixed" ]]; then fixed=$successor; recheck=1; return; fi
        sleep 30
    done
}
compare_public_pair() {
    (cd "$coordinator" && "$python" -m evaluation.campus_breadth.compare_successors "$root" "$assets" "$(cat "$assets/paired-public-baseline")" "$fixed")
}
while true; do
    [[ "$fixed" =~ ^[0-9a-f]{40}$ && -f "$root/releases/$fixed/curriculum/audit_scope.py" ]]
    printf '%s\n' "$fixed" > "$assets/active.pending"; mv "$assets/active.pending" "$assets/active-historical-candidate"
    phase retesting-all-historical-questions-first
    bash "$tools/evaluation/internal_followup/qualify_private_candidate.sh" "$demo" "$driver" "$fixed" matched "$tools"
    phase reporting-historical-results
    receipt=$assets/history-comparison-$fixed/delivery.json
    if [[ ! -s "$receipt" ]]; then
        "$python" -m evaluation.campus_breadth.compare "$assets" "$frozen" "$fixed" --history-only
        "$python" -m evaluation.campus_breadth.delivery pack "$assets" "$frozen" "$fixed" --history-only
    fi
    test -s "$receipt"
    if ! cmp -s "$receipt" "$assets/historical-finished/delivery.json"; then
        mkdir -p "$assets/historical-finished"
        cp "$receipt" "$assets/historical-finished/delivery.pending"
        mv "$assets/historical-finished/delivery.pending" "$assets/historical-finished/delivery.json"
    fi
    if [[ -s "$assets/paired-public-baseline" && "$fixed" == "$(cat "$assets/paired-public-baseline")" ]]; then
        phase completed-public-baseline-awaiting-reviewed-successor
        while [[ ! -s "$assets/reviewed-candidate" || "$fixed" == "$(cat "$assets/reviewed-candidate")" ]]; do sleep 20; done
        fixed=$(cat "$assets/reviewed-candidate")
        continue
    fi
    phase resolving-historical-findings-before-unseen
    if [[ -s "$assets/paired-public-baseline" ]]; then
        compare_public_pair
    fi
    await_review
    if [[ $recheck == 1 ]]; then continue; fi
    if [[ -s "$assets/paired-public-baseline" && -s "$assets/history-comparison-$fixed/source-review.json" ]]; then
        compare_public_pair
    fi
    if [[ ! -s "$assets/first-independent-candidate" ]]; then
        printf '%s\n' "$fixed" > "$assets/first-independent.pending"
        mv "$assets/first-independent.pending" "$assets/first-independent-candidate"
    fi
    phase running-separate-independent-questions
    for build in "$frozen" "$fixed"; do
        bash "$tools/evaluation/internal_followup/qualify_private_candidate.sh" "$demo" "$driver" "$build" breadth "$tools"
    done
    if [[ ! -s "$assets/comparison-$fixed/delivery.json" ]]; then
        phase comparing-same-student-conditions
        "$python" -m evaluation.campus_breadth.compare "$assets" "$frozen" "$fixed"
        phase preserving-earlier-independent-comparison
        "$python" -m evaluation.campus_breadth.deferred finish "$root" "$assets"
        "$python" -m evaluation.campus_breadth.delivery pack "$assets" "$frozen" "$fixed"
    fi
    phase resolving-independent-findings
    if [[ -s "$assets/observed-course-source" ]]; then
        phase testing-separate-course-holdout
        bash "$coordinator/evaluation/campus_breadth/qualify_courses.sh" "$demo" "$assets" "$fixed"
        phase resolving-independent-findings
    fi
    await_review --independent
    if [[ $recheck == 1 ]]; then continue; fi
    "$python" -m evaluation.campus_breadth.history_status "$assets" "$fixed" --close
    break
done
phase complete
