# 컴퓨터공학과 교육과정 온톨로지

국립창원대학교 2026학년도 교육과정 발췌본 19쪽에서 Neo4j 그래프를 재현하는 산학협력과제입니다. 원문 단위 6,468개에 발췌본 쪽수, 인쇄 쪽수, 전체 교육과정 쪽수와 출처 관계가 있습니다. 원문 PDF와 압축 그래프를 이 비공개 저장소에 포함했습니다.

학생은 Cloudflare 공개 주소에서 한국어 답변을 실시간으로 받고 성적표를 업로드할 수 있습니다. 성적표를 올린 뒤 같은 대화에서 30분간 인정학점·부족분·누락 과목을 이어 물을 수 있습니다. 아래 북마크는 터널이 재시작되면 새 주소를 가리킵니다. [공개 시연 챗봇](https://jeongiryang.github.io/cwnu-handbook-demo/cloudflare.html) · [운영 및 복구](ops/demo/README.md) · [이전 시연 검증](reports/public-demo/README.md)

이 브랜치의 후보는 지식그래프에서 조회한 요건과 성적표에서 계산한 인정학점을 바탕으로 LLM이 최종 한국어 답변을 생성해 스트리밍합니다. [기존 3,443가지 입력에서 공개판과 생성 후보를 비교한 결과](reports/grounded-writer/README.md)

표에서 필요한 행·열·적용 연도를 찾은 뒤 요청한 비교·합산·부족분을 계산해 스트리밍합니다. 학과지정·학과권장 표현은 같은 권장 과목으로 연결되며 과거 경과조치는 적용 교육과정에 맞게 조회합니다. [추가 500문항·성적표·기존 1,130문항 평가](reports/clinic/README.md) · [직전 1인 사용자 500문항 평가](reports/solo/README.md) · [이전 동시접속 평가](reports/performance/README.md) · [학생 질문·엑셀·공통 질문 평가](reports/student-field/README.md) · [증류와 평가의 전체 질문·실제 답변](reports/qa-history/README.md)

11월 시연 Qwen 27B가 복합 질문의 의도·Cypher·한국어 답변을 처리합니다. 검증한 팀원 문답으로 학습한 0.5B가 조회를 보조합니다. 두 모델의 추론은 연구실 RTX A6000 서버에서 실행합니다. 학점과 판정은 PDF 지식그래프·조교 규정·제출한 이수내역에서 확인합니다. [학습 구성](lab/distilled/README.md) · [팀원 문항별 채택 근거](reports/student-field/teacher-decisions.md)

복학·재입학, 재수강, 대체 인정, 심층상담처럼 PDF만으로 정할 수 없는 기준은 [조교 인터뷰의 출처가 붙은 규정](data/interview-policies.json)에서 조회합니다. 답변은 근거에 따라 PDF 쪽수와 조교 인터뷰를 표시합니다.

## 그래프 사용

Python 3.12 이상을 사용합니다. 저장소 디렉터리에서 다음 순서로 실행합니다.

```sh
python -m pip install -r requirements.txt
python -m curriculum build --report reports/coverage.json
```

전용 Neo4j 비밀번호를 환경 변수 `NEO4J_PASSWORD`에 설정한 뒤 실행합니다.

```sh
docker compose up -d
python -m curriculum load --report reports/database.json
python -m curriculum verify
```

기본 Bolt 주소는 `bolt://127.0.0.1:19787`이며 Neo4j Browser는 `http://127.0.0.1:19747`에서 열립니다. 기존 독립 인스턴스는 `NEO4J_URI`, `NEO4J_USER`, `NEO4J_DATABASE`를 설정하거나 `--config`로 uri, username, password, database를 담은 로컬 JSON 파일을 지정합니다. 다른 그래프가 있는 대상에는 로더가 쓰기를 거부합니다. 같은 그래프를 다시 적재하면 기존 노드와 관계를 검증합니다.

## 원문과 의미 조회

질문에서 쓰는 표현은 `CurriculumQueryTerm`에서 찾을 수 있습니다. 다음 조회는 해당 표현이 가리키는 권장 과목과 과거 이수 의무 해제 조항을 원문 쪽수와 함께 반환합니다.

```cypher
MATCH (term:CurriculumQueryTerm {project: 'cwnu-cse-ontology-v3'})-[link]->(source:CurriculumLiteral)
WHERE '학과지정교과목' IN term.aliases
RETURN type(link) AS relation, source.name AS name, source.excerpt_page AS page,
       source.curriculum_year_from AS first_year, source.curriculum_year_to AS last_year
ORDER BY page, name
```

```cypher
MATCH (:CurriculumQueryTerm {id: 'program-course-obligations'})-[r:PROGRAM_COURSE_RULE]->(c:CourseOffering {course_code: 'CDA0008'})
RETURN c.course_name, r.single_category, r.minor_marked, c.excerpt_page
```

```cypher
MATCH (:CurriculumQueryTerm {id: 'english-exemption-scales'})-[s:EXEMPTION_SCORE]->(n:Exemption {test: 'G-TELP'})
RETURN s.level AS level, s.minimum_score AS minimum_score, n.excerpt_page AS page ORDER BY level
```

```cypher
MATCH (:CurriculumQueryTerm {id: 'restricted-enrollment'})-[r:RESTRICTED_OFFERING]->(n:CourseRestriction)
RETURN n.course_code, r.department, r.credits, r.contact_hours, n.excerpt_page ORDER BY n.course_code
```

```cypher
MATCH (c:CourseOffering {course_code: 'CDA0027'})-[:GROUNDED_IN]->(row:TableRow)
RETURN c.course_name, c.credits, c.category, row.excerpt_page, row.printed_page, row.text
```

```cypher
MATCH (p:RoadmapPlacement)-[:GROUNDED_IN]->(cell:TableCell)
RETURN p.year, p.term, p.name, cell.text, cell.excerpt_page ORDER BY p.year, p.term, p.name
```

원문 PDF의 SHA-256과 페이지별 대응은 `reports/coverage.json`에 있고, 실제 DB의 전체 속성·관계 대조 결과는 `reports/database.json`에 있습니다. 교양 편성 282행, 전공 편성 43행, 연계 행렬 57셀, 로드맵 배치 36개와 공란 18칸을 보존합니다. 과목코드 GEA8617은 PDF에 서로 다른 두 과목으로 인쇄되어 행 단위 식별자를 사용합니다.

표 판독과 각주 해석에는 이전 산학협력과제의 `academic_assistant/curriculum_literal.py` 중 PDF 전사·검증 로직을 재사용했습니다. 이 버전의 빌더 입력은 `sources/curriculum-2026.pdf` 한 건입니다.

## 질문과 성적표

시연 설정으로 실행하는 명령은 `python -m uvicorn evaluation.rc12_app:app --host 127.0.0.1 --port 19927`입니다. 연구실 27B의 Ollama 주소는 `V3_OLLAMA`, 학습한 0.5B 주소는 `V3_DISTILLED_PLANNER`로 지정합니다. 웹 화면에서 질문과 엑셀 업로드를 사용할 수 있습니다. 각 답변의 원문 링크는 발췌본의 해당 쪽으로 이동합니다. `/api/chat`은 SSE로 본문 조각을 전송합니다. `/api/audit`는 이수내역을 메모리에서 읽고 항목별 인정·부족 학점, 미확인 행, 근거 쪽수를 돌려줍니다. 저장소의 평가용 성적표는 모두 가상 이수내역입니다.

별도 역할 모델 실험은 `curriculum.web:app`으로 실행하고 LLM 세 역할에 연구실 서버 주소를 지정합니다. `V3_MODELS`를 `lab/roles.example.json`의 형식으로 설정합니다. 기본값은 11월 2일 시연 모델을 사용하는 단일 모델 대조군이며, `V3_OLLAMA`가 Ollama 주소입니다. `lab/models.json`은 모델 리비전을, `lab/serve_model.py`는 GPU 번호·메모리 예산·포트를 명시해 해당 모델을 로컬 주소로 띄우는 방법을 담습니다. 운영자는 사용 가능한 GPU 번호를 지정합니다. Neo4j 연결은 CLI와 같은 환경 변수를 쓰거나 `V3_NEO4J_CONFIG`에 로컬 설정 파일 경로를 지정합니다.

엑셀은 `.xlsx`로 제출합니다. 학수번호 또는 과목명이 필요하고, 성적표 모드에서는 취득학점과 이수 여부 또는 성적도 필요합니다. 이수 완료 목록 모드에서는 PDF 편성학점을 사용합니다. 일부 이력, 중복·불명확한 행, 다른 적용연도는 결과에 표시됩니다. 출력은 이 PDF로 확인되는 교육과정 요건을 대상으로 합니다.

## 재현 평가

[교수·조교 및 표·예외 조회 수정 결과](reports/policy-compare/README.md)에서 전후 630문항, 신규 40문항, 팀원과 동일한 36문항의 정확도와 응답 시간을 비교합니다. [수정 후 문항별 보고서](reports/policy-compare/remaining.md)

[팀원 답변을 반영한 시연 버전의 정확도·응답 시간](reports/distillation/release.md)에서 기존 630문항과 별도 신규 70문항의 결과를 비교할 수 있습니다. [문항별 실제 답변과 남은 원인](reports/distillation/release-remaining.md) · [정답을 포함한 전체 화면 응답](reports/distillation/release-items.md) · [실행 오류 보완 전 최초 결과](reports/distillation/README.md) · [평가 조건](evaluation/distillation/README.md)

같은 27B로 성적표 연결, 표·예외 조회, 출력 검증을 적용하기 전후를 비교했습니다. [기존 630문항과 연결 오류 보완 측정](reports/structured27/recovery.md) · [신규 독립 36문항](reports/structured27/independent.md) · [남은 문항별 실제 답변·근거·실패 단계](reports/structured27/remaining.md)

[27B 단독 · 27B 추론과 4B 출력 · 기존 4B 분담의 3종 실측](reports/benchmark630/three-way/README.md)에서 같은 630문항의 정확도, 첫 본문 및 완료 시간, 각 문항의 세 답변을 비교할 수 있습니다.

[630문항 비교 평가](reports/benchmark630/README.md)는 아래 초기 90문항에 같은 뜻의 학생 질문·PDF 조회·가상 성적표·보안 질문 540개를 더해 실시했습니다. [가상 엑셀 25개](reports/benchmark630/excel.md)와 [문항별 오답 판독](reports/benchmark630/issues.md)을 함께 제공합니다.

교수 문항 26개, 조교 인터뷰 44개, 독립 문항 20개를 평가합니다. 학사 사실은 [원문 PDF](sources/curriculum-2026.pdf), 교수 문항의 정답은 [교수 벤치마크 원본](evaluation/professor-public-dev.yaml)의 해당 ID에 있는 `expected`, 조교 문항의 정답은 [인터뷰 기록](evaluation/questions.json)의 원질문과 `interview_answer`를 대조합니다. 독립 문항은 PDF로 채점합니다. 평가자가 작성한 기대 문구보다 원자료가 우선합니다. 원자료끼리 결론이 다르면 양쪽 근거를 문항별로 기록해 사용자에게 보고합니다.

질문에서 요청한 사실과 정답지의 필수 조건이 정확하면 짧은 답도 정답입니다. 묻지 않은 보충 설명을 채점 요건으로 추가하지 않습니다. 답변이 스스로 결론을 뒤집으면 그 차이를 기록합니다. 기존 최초 평가 보고서는 당시 기준으로 작성한 기록입니다.

```sh
python -m evaluation.graph reports/graph-pages-new.json
python -m evaluation.run chat --url http://127.0.0.1:19927 --output reports/chat-new.jsonl
python -m evaluation.run excel --url http://127.0.0.1:19927 --output reports/excel-new.jsonl
```

각 실행은 새 보고서 경로를 받습니다. 최초 응답, 생성한 쿼리, 조회 근거, 본문 첫 조각 및 완료 시간과 오류가 기록됩니다. 평가 중 수정이나 재시도 없이 배치를 마치고 원문 표현·누락·범위·실행 오류를 문항별로 검토합니다.

[문항별 결과와 원문 근거](reports/README.md) · [11월 시연 모델과 응답 시간 비교](reports/model-timing.md)

기존 실험의 19883 포트는 같은 `evaluation.rc12_app:app`을 별도 포트에서 실행한 측정용 주소입니다.
