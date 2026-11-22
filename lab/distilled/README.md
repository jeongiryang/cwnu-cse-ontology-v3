# 교육과정 조교 응답 증류

연구실 RTX A6000에서 Qwen2.5-0.5B-Instruct가 의도와 조회 열을 분류합니다. 표에서 결정할 수 있는 값은 출처가 연결된 그래프에서 읽고, 성적표 질문에는 실제 엑셀 판정 결과를 연결합니다. 복합 질문에는 11월 시연 Qwen 27B가 조회 결과를 바탕으로 한국어 답변을 생성합니다.

새 팀원 배포의 지도 후보 87개를 수집했습니다. PDF·교수 기준·조교 인터뷰·가상 이수내역과 의미가 일치하는 학사 40개, 대화 반응 11개, 파일 문맥이 포함된 1개를 채택했습니다. 이전과 합쳐 128개 중 110개로 훈련하고 18개로 모델을 선택했습니다. 런타임에서 참고하는 일반 사례는 104개입니다. [실제 답변과 채택 근거](../../reports/student-field/teacher-decisions.md)

학습은 RTX 4070 Ti에서 진행했습니다. 답변 토큰 손실, 의도·표 열 분류 손실을 합쳐 마지막 8개 층 Q·V 프로젝션의 랭크 8 LoRA와 두 분류 헤드의 199,958개 파라미터를 최적화했습니다. 개발 손실이 최소인 11번째 에포크를 채택했습니다. 소형 모델과 27B의 추론은 연구실 A6000 서버에서 실행합니다. [모델·분할·학습 곡선과 다이제스트](artifact/training.json)

## 재현

프로젝트 루트에서 저장한 지도 데이터와 베이스 모델의 고정 리비전을 사용합니다.

```sh
python -m lab.distilled.train reports/student-field/verified-teaching.json /path/to/pinned-qwen-base lab/distilled/artifact
python -m evaluation.student_field.curate publish
CUDA_VISIBLE_DEVICES=0 python -m lab.distilled.serve /path/to/pinned-qwen-base lab/distilled/artifact --port 19804
```

앱의 `V3_DISTILLED_PLANNER`를 소형 모델의 HTTP 주소로 지정합니다. 포트 포워딩한 기본 주소는 `http://127.0.0.1:19804`입니다. 27B는 `V3_OLLAMA`로 연결합니다. [초기 증류 기록](../../reports/distillation/teacher-review.json) · [최신 검증 데이터](../../reports/student-field/verified-teaching.json)
