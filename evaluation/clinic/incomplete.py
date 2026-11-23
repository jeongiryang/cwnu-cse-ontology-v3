"""Identify auditable incomplete answers without treating style, citations, or verbosity as errors."""
import re
from .review import correct
from evaluation.student_field.assess import visible,compact,judged


def inspect(q,r):
    o=q.get("oracle")
    if not o:return None
    group=q["group"];s=visible(r["text"])
    def partial(msg,stage="질의 연산"):
        return judged("S",msg,stage)
    def wrong(msg,stage="질의 연산"):
        return judged("F",msg,stage)
    if o['type']=="selection":
        # A named selection followed by source rows is a complete answer even when it lists rejected candidates later.
        head=s.split(". ")[0].strip(" .")
        if all(any(compact(n)==compact(p) for n in o['include']+o['exclude']) for p in head.split(", ")):
            chosen={compact(n) for n in head.split(", ")}
            if chosen=={compact(n) for n in o['include']}:return correct("직접 고른 후보 전부가 원문 조건에 맞는다. 뒤에는 판단 근거를 제시했다.")
            return wrong("후보를 골랐지만 조건을 함께 적용하지 않아 선택 집합이 다르다.","복합 조건 적용")
        if re.match(r"^.+? — (?:이론|학점|교양영역|편성학기)",s) and "입니다" not in s:
            return partial("과목별 원문 칸을 제시했으나 학생이 요구한 조건에 맞는 후보를 추리지 않았다.","후보 선택")
    if group=="두 과목의 취득학점과 주당 수업량" and "합계는" in s and not re.search("시수|시간",s):
        return partial("두 과목의 학점은 더했으나 주당 이론·실기 합계를 생략했다.")
    if group=="실기시간 예산" and " — 실기" in s and "남" not in s:
        return partial("각 과목 실기시수만 표시하고 학생의 주당 한도에서 차감하지 않았다.")
    if group=="수강 취소 후 장바구니":
        if " — 학점" in s and "취소" not in s:return partial("과목 학점만 표시하고 철회 과목을 제외한 소계를 내지 않았다.")
        if "의 합계는" in s and not re.search("제외|취소|철회",s):
            m=re.search(r"=\s*(\d+)\s*학점",s)
            if m and int(m[1])!=o['amount']:return wrong("철회한 과목까지 전부 더해 남은 학점이 달라졌다.","취소 과목 식별")
    if group=="교양영역 중복" and "의 합계는" in s and not "영역" in s:return wrong("겹치는 영역 이름 대신 과목 학점을 더했다.","집계 대상 선택")
    if group=="취득학점 대비 시간표" and not re.search(r"차이|초과|같습|동일|더\s*(?:길|많|걸)",s):
        if "과목의 학점" in s or "이론" in s:return partial("취득학점 또는 수업시간까지만 제시하고 두 수치의 차이를 계산하지 않았다.")
    if group=="성적표 일부 과목 소계":
        if "인정에서 제외된 과목" in s or re.search(r"\) 인정학점은 \d+학점",s):
            return partial("한 과목의 상태나 학점만 반환하고 질문한 과목들의 실제 인정학점 소계를 내지 않았다.","성적표 대상·합산")
        if re.search("합계는|인정학점 소계는",s):
            nums=re.findall(r"(\d+)학점",s)
            if nums and int(nums[-1])!=o["amount"]:return wrong("실제 이수한 두 행의 소계와 다른 값을 냈다. 공개 편성 학점 또는 다른 과목을 합산했다.","성적표 대상·합산")
    if group=="교양 상한에 걸친 추가 이수":
        if "과목의 학점은" in s:return partial("새 과목의 편성학점만 제시하고 교양 상한 적용 후 추가 산입분을 구하지 않았다.","기존 학점·상한 결합")
        if "일반 기준으로" in s:return partial("기존 누계의 상한만 적용하고 추가 이수 후 인정학점 차이를 구하지 않았다.","기존 학점·상한 결합")
    if group=="경과조치에서 남은 학점" and re.fullmatch(r"\d{4} 교육과정은 .+?학점입니다[.!]?",s):
        return partial("맞는 연도별 기준은 조회했으나 이미 이수한 학점을 차감하지 않았다.","규정 적용·차감")
    if group=="영어시험 점수 여유":
        if re.search("점 부족|점 미달",s) and not re.search("가정|예상|올리|오르|목표",s):
            return wrong("입력한 모의점수만 비교해 목표 상승분을 더한 뒤의 부족 점수가 달라졌다.","시험점수 가정 적용")
        if s=="해당 세부 사항은 조회한 원문에서 확인할 수 없습니다.":return wrong("점수 기준과 학생의 가정으로 계산할 수 있었지만 결론을 출력하지 않았다.","생성·출력 검증")
    if group=="전공 변경 상담":
        if "43과목, 144학점" in s:return wrong("개별 전공유형 부족분에 학과 전체 편성과목 총계를 반환했다.","표·열 선택")
        if s=="해당 세부 사항은 조회한 원문에서 확인할 수 없습니다.":return wrong("두 전공유형의 기준이 있지만 사용자에게 계산 결과가 전달되지 않았다.","생성·출력 검증")
    if group=="성적표에서 인정한 과목 수":
        if "해당 3개" in s and "데이터가 없습니다" in s:return wrong("엑셀이 제출됐는데 개인 이수 데이터가 없다고 응답했다.","성적표 문맥 연결")
        if "제공된 PDF의 이수요건 판정은" in s:return wrong("제시한 일부 과목의 인정 개수 대신 전체 졸업판정으로 응답했다.","성적표 범위")
        if re.search("인정학점 (합계는|인정)|인정학점은|인정에서 제외된",s):
            return partial("일부 행의 인정학점 또는 제외 상태만 보이고 요청한 인정 과목 수는 세지 않았다.","성적표 행 개수")
    return None
