# 테스트 질문·실제 답변 이력

실행 기록 139묶음, 보관 행 23220개. 실제 답변 본문이 있는 행은 20761개입니다. 엑셀 판정과 선행 대화는 각각 별도 행입니다.

같은 질문을 다시 실행한 경우 버전·시각별로 보존합니다. 빈 답변과 전송 오류도 남깁니다. 원문, 근거, 파일 판정, 팀원 대기시간 및 알려진 모델 버전은 측정된 경우에만 기록합니다.

특정 문항의 질문·실제 답변·판정은 저장소에서 다음 명령으로 최근 실행부터 조회할 수 있습니다.

~~~sh
python -m evaluation.qa_history find 자료구조 --limit 5
~~~

새 테스트의 원본 JSONL을 보관한 뒤 `python -m evaluation.qa_history build`를 실행하면 새 시도를 추가합니다. 기존 시도의 질문 또는 실제 답변이 바뀌면 병합을 멈춥니다.

| 원본 실행 | 질문·파일 판정 등 보관 행 | 답변 본문 |
|---|---:|---:|
| [benchmark630/control-panel.jsonl](../benchmark630/control-panel.jsonl) | 54 | 48 |
| [benchmark630/control-single.jsonl](../benchmark630/control-single.jsonl) | 705 | 630 |
| [benchmark630/roles-panel.jsonl](../benchmark630/roles-panel.jsonl) | 54 | 48 |
| [benchmark630/roles-single.jsonl](../benchmark630/roles-single.jsonl) | 705 | 630 |
| [benchmark630/three-way/hybrid-panel.jsonl](../benchmark630/three-way/hybrid-panel.jsonl) | 54 | 48 |
| [benchmark630/three-way/hybrid-single.jsonl](../benchmark630/three-way/hybrid-single.jsonl) | 705 | 628 |
| [common-retest/baseline-630.jsonl](../common-retest/baseline-630.jsonl) | 705 | 630 |
| [common-retest/baseline-common.jsonl](../common-retest/baseline-common.jsonl) | 44 | 40 |
| [common-retest/baseline-confirmation.jsonl](../common-retest/baseline-confirmation.jsonl) | 16 | 16 |
| [common-retest/baseline-fresh.jsonl](../common-retest/baseline-fresh.jsonl) | 42 | 40 |
| [common-retest/baseline-independent.jsonl](../common-retest/baseline-independent.jsonl) | 520 | 500 |
| [common-retest/baseline-sealed.jsonl](../common-retest/baseline-sealed.jsonl) | 42 | 40 |
| [common-retest/baseline-unseen.jsonl](../common-retest/baseline-unseen.jsonl) | 12 | 12 |
| [common-retest/candidate-630.jsonl](../common-retest/candidate-630.jsonl) | 705 | 630 |
| [common-retest/candidate-common.jsonl](../common-retest/candidate-common.jsonl) | 44 | 40 |
| [common-retest/candidate-fresh.jsonl](../common-retest/candidate-fresh.jsonl) | 42 | 40 |
| [common-retest/candidate-independent.jsonl](../common-retest/candidate-independent.jsonl) | 520 | 500 |
| [common-retest/final-630.jsonl](../common-retest/final-630.jsonl) | 705 | 630 |
| [common-retest/final-common.jsonl](../common-retest/final-common.jsonl) | 44 | 40 |
| [common-retest/final-fresh.jsonl](../common-retest/final-fresh.jsonl) | 42 | 40 |
| [common-retest/final-independent.jsonl](../common-retest/final-independent.jsonl) | 520 | 500 |
| [common-retest/final-sealed.jsonl](../common-retest/final-sealed.jsonl) | 42 | 40 |
| [common-retest/release-630.jsonl](../common-retest/release-630.jsonl) | 705 | 630 |
| [common-retest/release-common.jsonl](../common-retest/release-common.jsonl) | 44 | 40 |
| [common-retest/release-confirmation.jsonl](../common-retest/release-confirmation.jsonl) | 16 | 16 |
| [common-retest/release-fresh.jsonl](../common-retest/release-fresh.jsonl) | 42 | 40 |
| [common-retest/release-independent.jsonl](../common-retest/release-independent.jsonl) | 520 | 500 |
| [common-retest/release-sealed.jsonl](../common-retest/release-sealed.jsonl) | 42 | 40 |
| [common-retest/verified-630.jsonl](../common-retest/verified-630.jsonl) | 705 | 630 |
| [common-retest/verified-common.jsonl](../common-retest/verified-common.jsonl) | 44 | 40 |
| [common-retest/verified-confirmation.jsonl](../common-retest/verified-confirmation.jsonl) | 16 | 16 |
| [common-retest/verified-fresh.jsonl](../common-retest/verified-fresh.jsonl) | 42 | 40 |
| [common-retest/verified-independent.jsonl](../common-retest/verified-independent.jsonl) | 520 | 500 |
| [common-retest/verified-sealed.jsonl](../common-retest/verified-sealed.jsonl) | 42 | 40 |
| [common-retest/verified-unseen.jsonl](../common-retest/verified-unseen.jsonl) | 12 | 12 |
| [control-c1-r2.jsonl](../control-c1-r2.jsonl) | 8 | 8 |
| [control-c1-r3.jsonl](../control-c1-r3.jsonl) | 8 | 8 |
| [control-c4-r1.jsonl](../control-c4-r1.jsonl) | 8 | 8 |
| [control-c4-r2.jsonl](../control-c4-r2.jsonl) | 8 | 8 |
| [control-c4-r3.jsonl](../control-c4-r3.jsonl) | 8 | 8 |
| [control-first.jsonl](../control-first.jsonl) | 90 | 90 |
| [distillation/base-630.jsonl](../distillation/base-630.jsonl) | 705 | 630 |
| [distillation/base-blind.jsonl](../distillation/base-blind.jsonl) | 26 | 24 |
| [distillation/base-final6.jsonl](../distillation/base-final6.jsonl) | 7 | 6 |
| [distillation/base-holdout.jsonl](../distillation/base-holdout.jsonl) | 47 | 40 |
| [distillation/release-630.jsonl](../distillation/release-630.jsonl) | 705 | 630 |
| [distillation/release-blind.jsonl](../distillation/release-blind.jsonl) | 26 | 24 |
| [distillation/release-final6.jsonl](../distillation/release-final6.jsonl) | 7 | 6 |
| [distillation/release-holdout.jsonl](../distillation/release-holdout.jsonl) | 47 | 40 |
| [distillation/releaseRules-blind.jsonl](../distillation/releaseRules-blind.jsonl) | 26 | 24 |
| [distillation/rules-blind.jsonl](../distillation/rules-blind.jsonl) | 26 | 22 |
| [distillation/student-630.jsonl](../distillation/student-630.jsonl) | 705 | 422 |
| [distillation/student-blind.jsonl](../distillation/student-blind.jsonl) | 26 | 22 |
| [distillation/student-holdout.jsonl](../distillation/student-holdout.jsonl) | 47 | 35 |
| [distillation/style-screen.jsonl](../distillation/style-screen.jsonl) | 1 | 1 |
| [distillation/teacher-holdout.jsonl](../distillation/teacher-holdout.jsonl) | 27 | 27 |
| [distillation/teacher-screen-preflight.jsonl](../distillation/teacher-screen-preflight.jsonl) | 1 | 0 |
| [distillation/teacher.jsonl](../distillation/teacher.jsonl) | 106 | 106 |
| [excel-first.jsonl](../excel-first.jsonl) | 10 | 0 |
| [legacy-first.jsonl](../legacy-first.jsonl) | 26 | 20 |
| [policy-compare/after-630.jsonl](../policy-compare/after-630.jsonl) | 705 | 630 |
| [policy-compare/after-holdout.jsonl](../policy-compare/after-holdout.jsonl) | 44 | 40 |
| [policy-compare/before-630.jsonl](../policy-compare/before-630.jsonl) | 705 | 630 |
| [policy-compare/before-holdout.jsonl](../policy-compare/before-holdout.jsonl) | 44 | 40 |
| [policy-compare/teacher-holdout.jsonl](../policy-compare/teacher-holdout.jsonl) | 36 | 36 |
| [roles-c1-r2.jsonl](../roles-c1-r2.jsonl) | 8 | 8 |
| [roles-c1-r3.jsonl](../roles-c1-r3.jsonl) | 8 | 8 |
| [roles-c4-r1.jsonl](../roles-c4-r1.jsonl) | 8 | 8 |
| [roles-c4-r2.jsonl](../roles-c4-r2.jsonl) | 8 | 8 |
| [roles-c4-r3.jsonl](../roles-c4-r3.jsonl) | 8 | 8 |
| [roles-first.jsonl](../roles-first.jsonl) | 90 | 90 |
| [structured27/after-630.jsonl](../structured27/after-630.jsonl) | 705 | 492 |
| [structured27/after-new.jsonl](../structured27/after-new.jsonl) | 44 | 36 |
| [structured27/after-recovery.jsonl](../structured27/after-recovery.jsonl) | 140 | 137 |
| [structured27/before-630.jsonl](../structured27/before-630.jsonl) | 705 | 625 |
| [structured27/before-new.jsonl](../structured27/before-new.jsonl) | 44 | 36 |
| [structured27/before-recovery.jsonl](../structured27/before-recovery.jsonl) | 5 | 5 |
| [student-field/deployment-smoke.jsonl](../student-field/deployment-smoke.jsonl) | 3 | 2 |
| [student-field/final-100.jsonl](../student-field/final-100.jsonl) | 120 | 100 |
| [student-field/final-20.jsonl](../student-field/final-20.jsonl) | 24 | 20 |
| [student-field/final-50.jsonl](../student-field/final-50.jsonl) | 60 | 50 |
| [student-field/final-500.jsonl](../student-field/final-500.jsonl) | 545 | 500 |
| [student-field/final-630.jsonl](../student-field/final-630.jsonl) | 705 | 630 |
| [student-field/final-bounds.jsonl](../student-field/final-bounds.jsonl) | 26 | 26 |
| [student-field/final-common.jsonl](../student-field/final-common.jsonl) | 44 | 40 |
| [student-field/final-noise.jsonl](../student-field/final-noise.jsonl) | 56 | 56 |
| [student-field/final-repeat.jsonl](../student-field/final-repeat.jsonl) | 24 | 24 |
| [student-field/final-terms.jsonl](../student-field/final-terms.jsonl) | 12 | 12 |
| [student-field/frozen-500.jsonl](../student-field/frozen-500.jsonl) | 545 | 500 |
| [student-field/frozen-bounds.jsonl](../student-field/frozen-bounds.jsonl) | 26 | 26 |
| [student-field/frozen-noise.jsonl](../student-field/frozen-noise.jsonl) | 56 | 56 |
| [student-field/frozen-repeat.jsonl](../student-field/frozen-repeat.jsonl) | 24 | 24 |
| [student-field/frozen-terms.jsonl](../student-field/frozen-terms.jsonl) | 12 | 12 |
| [student-field/promoted-100.jsonl](../student-field/promoted-100.jsonl) | 120 | 100 |
| [student-field/promoted-20.jsonl](../student-field/promoted-20.jsonl) | 24 | 20 |
| [student-field/promoted-50.jsonl](../student-field/promoted-50.jsonl) | 60 | 50 |
| [student-field/promoted-500.jsonl](../student-field/promoted-500.jsonl) | 545 | 500 |
| [student-field/promoted-6.jsonl](../student-field/promoted-6.jsonl) | 6 | 6 |
| [student-field/promoted-630.jsonl](../student-field/promoted-630.jsonl) | 705 | 630 |
| [student-field/promoted-8.jsonl](../student-field/promoted-8.jsonl) | 8 | 8 |
| [student-field/promoted-bounds.jsonl](../student-field/promoted-bounds.jsonl) | 26 | 26 |
| [student-field/promoted-common.jsonl](../student-field/promoted-common.jsonl) | 44 | 40 |
| [student-field/promoted-noise.jsonl](../student-field/promoted-noise.jsonl) | 56 | 56 |
| [student-field/promoted-repeat.jsonl](../student-field/promoted-repeat.jsonl) | 24 | 24 |
| [student-field/promoted-terms.jsonl](../student-field/promoted-terms.jsonl) | 12 | 12 |
| [student-field/release-100.jsonl](../student-field/release-100.jsonl) | 120 | 100 |
| [student-field/release-50.jsonl](../student-field/release-50.jsonl) | 60 | 50 |
| [student-field/release-500.jsonl](../student-field/release-500.jsonl) | 545 | 500 |
| [student-field/release-630.jsonl](../student-field/release-630.jsonl) | 705 | 630 |
| [student-field/release-bounds.jsonl](../student-field/release-bounds.jsonl) | 26 | 26 |
| [student-field/release-common.jsonl](../student-field/release-common.jsonl) | 44 | 40 |
| [student-field/release-noise.jsonl](../student-field/release-noise.jsonl) | 56 | 56 |
| [student-field/release-repeat.jsonl](../student-field/release-repeat.jsonl) | 24 | 24 |
| [student-field/release-terms.jsonl](../student-field/release-terms.jsonl) | 12 | 12 |
| [student-field/teacher-ambiguity-train.jsonl](../student-field/teacher-ambiguity-train.jsonl) | 12 | 12 |
| [student-field/teacher-ambiguity48.jsonl](../student-field/teacher-ambiguity48.jsonl) | 56 | 56 |
| [student-field/teacher-common36.jsonl](../student-field/teacher-common36.jsonl) | 36 | 36 |
| [student-field/teacher-current.jsonl](../student-field/teacher-current.jsonl) | 43 | 43 |
| [student-field/teacher-personal-labeled.jsonl](../student-field/teacher-personal-labeled.jsonl) | 16 | 16 |
| [student-field/teacher-personal-table.jsonl](../student-field/teacher-personal-table.jsonl) | 16 | 16 |
| [student-field/teacher-timing24.jsonl](../student-field/teacher-timing24.jsonl) | 24 | 24 |
| [student-field/trial-100.jsonl](../student-field/trial-100.jsonl) | 120 | 100 |
| [student-field/trial-500.jsonl](../student-field/trial-500.jsonl) | 545 | 500 |
| [student-field/trial-bounds.jsonl](../student-field/trial-bounds.jsonl) | 26 | 26 |
| [student-field/trial-noise.jsonl](../student-field/trial-noise.jsonl) | 56 | 56 |
| [student-field/trial-repeat.jsonl](../student-field/trial-repeat.jsonl) | 24 | 24 |
| [student-field/trial-terms.jsonl](../student-field/trial-terms.jsonl) | 12 | 12 |
| [student-field/verified-100.jsonl](../student-field/verified-100.jsonl) | 120 | 100 |
| [student-field/verified-20.jsonl](../student-field/verified-20.jsonl) | 24 | 20 |
| [student-field/verified-50.jsonl](../student-field/verified-50.jsonl) | 60 | 50 |
| [student-field/verified-500.jsonl](../student-field/verified-500.jsonl) | 545 | 500 |
| [student-field/verified-630.jsonl](../student-field/verified-630.jsonl) | 705 | 630 |
| [student-field/verified-8.jsonl](../student-field/verified-8.jsonl) | 8 | 8 |
| [student-field/verified-bounds.jsonl](../student-field/verified-bounds.jsonl) | 26 | 26 |
| [student-field/verified-common.jsonl](../student-field/verified-common.jsonl) | 44 | 40 |
| [student-field/verified-noise.jsonl](../student-field/verified-noise.jsonl) | 56 | 56 |
| [student-field/verified-repeat.jsonl](../student-field/verified-repeat.jsonl) | 24 | 24 |
| [student-field/verified-terms.jsonl](../student-field/verified-terms.jsonl) | 12 | 12 |
| [rc12-historical-professor.json](../rc12-historical-professor.json) | 26 | 26 |
