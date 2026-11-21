# 가상 엑셀 25개

각 파일에 대해 같은 내용의 질문을 세 표현으로, 두 구성에서 각각 실행했다. 엑셀 판정의 정확도는 제출 직후의 판정표를 기준으로 한다. 채팅 정확도는 그 뒤 보낸 질문의 답을 기준으로 한다. 채팅 요청에는 질문 문자열만 들어가며 업로드 결과나 파일 ID는 전달되지 않는다.

| 파일 | 입력 시나리오 | 기대 판정 | 27B 판정표 통과/3 | 4B 판정표 통과/3 |
|---|---|---|---:|---:|
| [XLS-01](../../evaluation/transcripts/XLS-01.xlsx) | 130학점, 0학점 필수 두 과목 포함 | 충족 | 3/3 | 3/3 |
| [XLS-02](../../evaluation/transcripts/XLS-02.xlsx) | 졸업논문 누락, 총학점은 여전히 130 | 미충족 | 3/3 | 3/3 |
| [XLS-03](../../evaluation/transcripts/XLS-03.xlsx) | 균형교양 12학점이지만 자연 영역을 인문 과목으로 바꿈 | 미충족 | 3/3 | 3/3 |
| [XLS-04](../../evaluation/transcripts/XLS-04.xlsx) | 졸업 잔여 1학점 부족, 129학점 | 미충족 | 3/3 | 3/3 |
| [XLS-05](../../evaluation/transcripts/XLS-05.xlsx) | 코드 GEA8617만 추가 제출한 불명확한 행 | 확인 필요 | 3/3 | 3/3 |
| [XLS-06](../../evaluation/transcripts/XLS-06.xlsx) | 알고리즘 F, 필수 이수·학점 부족 | 미충족 | 3/3 | 3/3 |
| [XLS-07](../../evaluation/transcripts/XLS-07.xlsx) | 성적 칸이 없는 일부 이수 완료 과목 목록 | 확인 필요 | 3/3 | 3/3 |
| [XLS-08](../../evaluation/transcripts/XLS-08.xlsx) | 대학영어 면제, 보충 교양 2학점 미이수 | 미충족 | 3/3 | 3/3 |
| [XLS-09](../../evaluation/transcripts/XLS-09.xlsx) | 2025 적용 교육과정의 개인 판정 요청 | 확인 필요 | 3/3 | 3/3 |
| [XLS-10](../../evaluation/transcripts/XLS-10.xlsx) | 알고리즘 통과 기록이 두 행, 최종 인정 행 불명 | 확인 필요 | 3/3 | 3/3 |
| [XLS-11](../../evaluation/benchmark630/sheets/XLS-11.xlsx) | 0학점 심층상담 누락 | 미충족 | 3/3 | 3/3 |
| [XLS-12](../../evaluation/benchmark630/sheets/XLS-12.xlsx) | 0학점 전필 두 과목 누락 | 미충족 | 3/3 | 3/3 |
| [XLS-13](../../evaluation/benchmark630/sheets/XLS-13.xlsx) | 운영체제를 수강 철회 | 미충족 | 3/3 | 3/3 |
| [XLS-14](../../evaluation/benchmark630/sheets/XLS-14.xlsx) | 자료구조 제외된 전공선택 학점 | 미충족 | 3/3 | 3/3 |
| [XLS-15](../../evaluation/benchmark630/sheets/XLS-15.xlsx) | 자유선택 인정 두 행 누락 | 미충족 | 3/3 | 3/3 |
| [XLS-16](../../evaluation/benchmark630/sheets/XLS-16.xlsx) | 과학기술글쓰기 누락 | 미충족 | 3/3 | 3/3 |
| [XLS-17](../../evaluation/benchmark630/sheets/XLS-17.xlsx) | 대학생활의설계 누락 | 미충족 | 3/3 | 3/3 |
| [XLS-18](../../evaluation/benchmark630/sheets/XLS-18.xlsx) | 면제 없이 대학영어 누락 | 미충족 | 3/3 | 3/3 |
| [XLS-19](../../evaluation/benchmark630/sheets/XLS-19.xlsx) | 대학영어 면제와 다른 교양 2학점 보충 | 충족 | 3/3 | 3/3 |
| [XLS-20](../../evaluation/benchmark630/sheets/XLS-20.xlsx) | 전공 이수목록 2과목 | 확인 필요 | 3/3 | 3/3 |
| [XLS-21](../../evaluation/benchmark630/sheets/XLS-21.xlsx) | 2017 적용과정 입력 | 확인 필요 | 3/3 | 3/3 |
| [XLS-22](../../evaluation/benchmark630/sheets/XLS-22.xlsx) | 현장 편입 이력 | 확인 필요 | 3/3 | 3/3 |
| [XLS-23](../../evaluation/benchmark630/sheets/XLS-23.xlsx) | 외부과목 공식 잔여 인정구분 누락 | 확인 필요 | 3/3 | 3/3 |
| [XLS-24](../../evaluation/benchmark630/sheets/XLS-24.xlsx) | 전공필수 성적 아직 수강중 | 미충족 | 3/3 | 3/3 |
| [XLS-25](../../evaluation/benchmark630/sheets/XLS-25.xlsx) | 한글 열 별칭과 다른 열 순서 | 충족 | 3/3 | 3/3 |
