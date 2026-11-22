# 교육과정 조교 응답 증류

연구실 A6000에서 Qwen2.5-0.5B-Instruct와 학습한 LoRA·분류 헤드를 한 번 실행해 질문 의도와 필요한 열을 구한다. 수치와 학사 사실은 현재 PDF 그래프 또는 사용자가 올린 성적표 판정에서 읽는다. 학습에 쓴 모범답안과 동일한 일반 질문은 원답과 출처를 제공하고, 단순 조회에서는 검증된 문장에서 과목·열의 값만 교체할 수 있다. 복합 질문에는 기존 시연 모델 Qwen 27B가 조회 결과와 관련 모범답안을 받아 한국어로 답한다.

교사는 팀원이 제공한 교육과정 챗봇이다. 106개 공개 학사 질문을 한 번에 하나씩 보냈다. 19쪽 PDF, 교수 기준, 조교 원답과 대조해 받아들인 98개를 원문 그대로 사용했다. 84개는 학습, 14개는 모델 선택용으로 분리했다. 기준만 안내한 답, 여러 줄의 목록, 예외를 덧붙인 답도 그대로 남겼다. 제외 사유는 교사 서비스의 단일전공 전용 범위 6개, 원자료에 값이 있는데도 없다고 한 2개다. 개인 성적표는 교사에게 전송하지 않았다.

학습은 RTX 4070 Ti에서 수행했다. 응답 토큰의 교차엔트로피, 의도 분류와 다중 열 분류를 함께 최적화했다. 마지막 8개 층 Q·V 프로젝션의 랭크 8 LoRA와 두 분류 헤드의 199,958개 파라미터를 갱신했다. 개발 손실이 최소인 에포크를 선택했다. 평가 질문·교수 기대답·조교 평가문항을 학습 예제로 복사하지 않았다. 교사 질문과 평가 질문은 같은 교육과정을 대상으로 하므로 일부 제도와 사실은 공유한다.

## 재현

프로젝트 루트에서 실행한다. 수집은 사용자에게 제공된 교사 앱의 정상 질문 API를 사용한다. 교사 스냅샷과 답변 서명이 다르면 저장된 판독을 재사용할 수 없다.

```sh
python -m evaluation.distillation.curate
python -m lab.distilled.train reports/distillation/verified.json /path/to/pinned-qwen-base lab/distilled/artifact
python -m evaluation.distillation.publish_evidence
CUDA_VISIBLE_DEVICES=0 python -m lab.distilled.serve /path/to/pinned-qwen-base lab/distilled/artifact --port 19792
```

베이스 모델과 리비전, 데이터 분할, 학습 곡선 및 어댑터 SHA-256은 [학습 기록](artifact/training.json)에 있다. 학습 환경은 PyTorch 2.9.1, Transformers 4.57.3이다. 서빙에는 PyTorch·Transformers·safetensors·FastAPI·Uvicorn이 필요하다. 기존 27B 서버는 그대로 사용한다. 앱에서 `V3_DISTILLED_PLANNER`를 0.5B 서비스 주소로 설정한다. 기본 주소는 `http://127.0.0.1:19792`다. 비워 두면 소형 모델과 모범답안 경로가 꺼진다. 모델이 일시적으로 응답하지 않으면 원자료 조회와 27B로 계속 응답한다.

[교사 최초 응답](../../reports/distillation/teacher.jsonl) · [답변별 채택 근거](../../reports/distillation/teacher-review.json) · [검증된 학습·개발 데이터](../../reports/distillation/verified.json)
