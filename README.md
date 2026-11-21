# 컴퓨터공학과 교육과정 온톨로지

국립창원대학교 2026학년도 교육과정 발췌본 19쪽에서 Neo4j 그래프를 재현하는 산학협력과제입니다. 원문 단위 6,468개에 발췌본 쪽수, 인쇄 쪽수, 전체 교육과정 쪽수와 출처 관계가 있습니다. 원문 PDF와 압축 그래프를 이 비공개 저장소에 포함했습니다.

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
