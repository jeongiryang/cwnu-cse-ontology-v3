#!/usr/bin/env bash
# One private comparison only. A source-reviewed successor can be selected before its first request.
set -euo pipefail
umask 077
demo=$1; driver=$2; tools=$3; fallback=$4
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
if [[ -f "$assets/started-candidate" ]]; then
    fixed=$(cat "$assets/started-candidate")
else
    fixed=$fallback
    if [[ -s "$assets/reviewed-candidate" ]]; then fixed=$(cat "$assets/reviewed-candidate"); fi
    [[ "$fixed" =~ ^[0-9a-f]{40}$ && -f "$root/releases/$fixed/curriculum/audit_scope.py" ]]
    printf '%s\n' "$fixed" > "$assets/started.pending"; mv "$assets/started.pending" "$assets/started-candidate"
fi
phase retesting-all-historical-questions-first
bash "$tools/evaluation/internal_followup/qualify_private_candidate.sh" "$demo" "$driver" "$fixed" matched "$tools"
cd "$tools"
phase reporting-historical-results
"$python" -m evaluation.campus_breadth.compare "$assets" "$frozen" "$fixed" --history-only
"$python" -m evaluation.campus_breadth.delivery pack "$assets" "$frozen" "$fixed" --history-only
test -s "$assets/historical-finished/delivery.json"
phase running-separate-unseen-questions
for build in "$frozen" "$fixed"; do
    bash "$tools/evaluation/internal_followup/qualify_private_candidate.sh" "$demo" "$driver" "$build" breadth "$tools"
done
phase comparing-same-student-conditions
cd "$tools"
"$python" -m evaluation.campus_breadth.compare "$assets" "$frozen" "$fixed"
"$python" -m evaluation.campus_breadth.delivery pack "$assets" "$frozen" "$fixed"
phase complete
