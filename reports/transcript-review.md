# 성적표 첫 실행

실제 웹 업로드 API로 열 개의 가상 엑셀을 제출했다. 전체 판정과 지정된 항목의 인정·부족 학점, 빠진 과목·영역, 확인 요청을 기대값과 비교했다. 실제 학생 개인정보가 포함된 성적표나 학교 포털 원본 양식의 결과는 이 수치에 포함되지 않는다.

| 문항 | 조건 | 기대 | 실제 | 지정 항목 |
|---|---|---|---|---|
| [XLS-01](../evaluation/transcripts/XLS-01.xlsx) | 130학점, 0학점 필수 두 과목 포함 | 충족 | 충족 | 일치 |
| [XLS-02](../evaluation/transcripts/XLS-02.xlsx) | 졸업논문 누락, 총학점은 여전히 130 | 미충족 | 미충족 | 일치 |
| [XLS-03](../evaluation/transcripts/XLS-03.xlsx) | 균형교양 12학점이지만 자연 영역을 인문 과목으로 바꿈 | 미충족 | 미충족 | 일치 |
| [XLS-04](../evaluation/transcripts/XLS-04.xlsx) | 졸업 잔여 1학점 부족, 129학점 | 미충족 | 미충족 | 일치 |
| [XLS-05](../evaluation/transcripts/XLS-05.xlsx) | 코드 GEA8617만 추가 제출한 불명확한 행 | 확인 필요 | 확인 필요 | 일치 |
| [XLS-06](../evaluation/transcripts/XLS-06.xlsx) | 알고리즘 F, 필수 이수·학점 부족 | 미충족 | 미충족 | 일치 |
| [XLS-07](../evaluation/transcripts/XLS-07.xlsx) | 성적 칸이 없는 일부 이수 완료 과목 목록 | 확인 필요 | 확인 필요 | 일치 |
| [XLS-08](../evaluation/transcripts/XLS-08.xlsx) | 대학영어 면제, 보충 교양 2학점 미이수 | 미충족 | 미충족 | 일치 |
| [XLS-09](../evaluation/transcripts/XLS-09.xlsx) | 2025 적용 교육과정의 개인 판정 요청 | 확인 필요 | 확인 필요 | 일치 |
| [XLS-10](../evaluation/transcripts/XLS-10.xlsx) | 알고리즘 통과 기록이 두 행, 최종 인정 행 불명 | 확인 필요 | 확인 필요 | 일치 |

[항목별 실제 판정, 파싱 행과 PDF 쪽수](excel-first.jsonl) · [고정한 기대값](../evaluation/transcripts/cases.json)
