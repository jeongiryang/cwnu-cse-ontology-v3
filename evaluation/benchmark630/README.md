# 630문항 평가 방법

제품 커밋은 `9ea7b24`다. 모델별로 기존 교수 26건, 조교 44건, 독립 20건과 신규 상담 225건, PDF 조회 180건, 엑셀 후속 질문 75건, 보안·범위 60건을 측정한다. 신설한 180개 상황은 표준·구어·오타/어순 변형 각각 1건이다. 기존 조교 3개 행(TA-05-04~06)은 입력 문장이 같고 인터뷰 응답의 전제는 다르다. 이 경우 맥락 요청 또는 조건별 답변을 허용하며 정답의 충돌을 사람 검토에 표시한다.

## 기준 답안

- 교수 원문은 `../professor-public-dev.yaml`에서 문항 ID가 일치하는 expected를, 조교 원문은 `../questions.json`에서 인터뷰 원답을 가져왔다. PDF 기준 문제는 해당 쪽의 원문을 따른다. 제품 기능과 개인정보 관련 문항은 실제 업로드·조회 기능과 접근 범위를 기준으로 한다.
- 질문에 요청된 핵심과 정답지의 필수 사실이 맞으면 간단한 답과 동의어도 정답이다. 일부 누락 및 부가 설명의 오류는 부분 정답, 중심 결론이 틀리거나 자기모순이면 오답으로 본다. 판단이 갈리는 표현이나 출처 간 충돌은 사람 검토에 둔다. 실행 실패는 별도 표기하고 전체 시도 분모에 포함한다.
- 품질은 질문에 대한 직접성, 필요한 조건 포함, 답변 안에 상충하는 결론이 있는지로 본다. 정확도, PDF 인용 및 실행 오류는 각각 기록한다.
- 가상 엑셀 25개에 대해 미리 정한 판정과 항목별 수치·누락·확인 사유를 비교한다. 실제 UI에서 먼저 업로드해 판정하고 같은 화면에서 개인 질문을 보낸다. 두 화면이 데이터를 연결하는지는 제품 기능의 일부다. 평가기는 판정 결과를 질문에 대신 써 넣지 않는다. 가상 파일에 실명·학번은 없다.

## 실행

`browser.mjs`는 Playwright Chromium으로 폼을 제출한다. `BENCH_BROWSER`에는 Chromium 또는 Edge 실행 파일을 지정할 수 있고, `BENCH_PLAYWRIGHT_ROOT`는 Playwright 설치 디렉터리의 상위 프로젝트를 가리킨다. 각 행에 최초 본문, DOM에서 읽은 완료 시간, SSE 종료 이벤트, 서버 단계별 시간·조회 경로, 엑셀 판정을 보존한다. 기존 결과 경로로 재시작하면 기록한 시도는 보존하고 남은 ID만 실행한다.

```sh
node evaluation/benchmark630/browser.mjs control http://127.0.0.1:19880 reports/benchmark630/control.jsonl single
node evaluation/benchmark630/browser.mjs roles http://127.0.0.1:19881 reports/benchmark630/roles.jsonl single
```

양쪽에 같은 순서를 사용한다. 대표 8문항은 별도 출력 파일과 `panel` 모드에서 동시 요청 1·4로 각각 세 번 실행한다. 각 구성의 단독 요청 지연은 화면의 제출 이벤트부터 첫 본문 DOM 반영, 완료까지의 중앙값·95백분위다. 상태 메시지는 첫 본문에 포함하지 않는다. 단계별로 의도, Cypher 생성, 조회, 작성 시간을 수집한다. 업로드와 채팅 시간은 별도다.

공유 A6000 서버에서 27B는 GPU 0, 역할 분담은 GPU 3의 Qwen3.5-4B와 GPU 2의 Gemma-3-4B를 쓴다. 각 구성의 단일 실행은 전용 모델 GPU에 한 번에 하나씩 보내며 두 구성은 같은 시기·같은 DB를 사용한다. 다른 연구실 작업도 GPU를 공유한다. 실제 UI와 로컬 DB, 연구실로의 연결 지연이 포함된다. 첫 평가 동안 모델·그래프·프롬프트·정답지를 동결한다.

## 27B 추론과 4B 출력 비교

혼합 구성을 실행할 때는 `V3_RC12_4B_WRITER_URL`에 기존 Qwen3.5-4B vLLM 주소를 지정하고 별도 포트에서 `evaluation.rc12_app:app`을 실행한다. 이 설정을 지정하지 않은 시연 구성은 세 역할에 27B를 사용한다. 각 구성의 역할별 모델 ID는 브라우저 실행 전에 확인한다. 다른 설정은 앞의 최초 실행과 같다.

```sh
V3_RC12_4B_WRITER_URL=http://127.0.0.1:19631 python -m uvicorn evaluation.rc12_app:app --host 127.0.0.1 --port 19884
# 다른 셸에서 실행한다.
node evaluation/benchmark630/browser.mjs hybrid http://127.0.0.1:19884 new-results/hybrid-single.jsonl single
node evaluation/benchmark630/browser.mjs hybrid http://127.0.0.1:19884 new-results/hybrid-panel.jsonl panel
```
