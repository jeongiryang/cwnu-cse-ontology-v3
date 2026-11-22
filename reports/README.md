# 첫 평가 기록

[최신 학생 질문·성적표 판정 및 응답시간](student-field/README.md) · [팀원과 우리 챗봇의 질문·실제 답변 보관 기록](qa-history/README.md)


[같은 630문항의 세 모델 구성 비교](benchmark630/three-way/README.md)에는 27B 추론과 4B 출력을 조합한 실측이 포함됩니다.

가상 성적표 25개를 포함한 후속 실험은 [630문항 비교 평가](benchmark630/README.md)에서 볼 수 있습니다.

| 확인할 내용 | 문서 |
|---|---|
| 시연 화면, 연구실 GPU 배치와 현재 사용 모델 | [시연 및 배치 상태](demo.md) |
| 문항별 최초 답변, PDF 기준, 1차 판독, 다르게 읽힐 수 있는 표현 | [최초 문항별 평가](first-pass-review.md) |
| 같은 8문항의 반복에서 결론이 달라진 경우 | [반복 응답 검토](repeat-review.md) |
| 모델별 첫 본문·완료 시간과 단계별 p50·p95 | [시간 비교](model-timing.md) |
| 시연 당시 보존한 최종 답 26개와 PDF 단독 기준의 차이 | [원래 시연 답안](historical-review.md) |
| 실제 생성된 쿼리의 실행 여부와 오류 | [Cypher 검토](query-review.md) |
| 실제 Neo4j와 PDF 19쪽·과목 325행의 전수 대조 | [그래프 검증](graph-review.md) |
| 가상 엑셀 10건의 판정 및 인정학점 | [성적표 판정](transcript-review.md) |

[고정한 질문 및 기대 의미](../evaluation/questions.json) · [측정 조건](../evaluation/measurement.md) · [역할 분담 모델의 원응답](roles-first.jsonl) · [같은 그래프에서 시연 Qwen의 원응답](control-first.jsonl) · [시연 앱 원빌드의 원응답](legacy-first.jsonl)
