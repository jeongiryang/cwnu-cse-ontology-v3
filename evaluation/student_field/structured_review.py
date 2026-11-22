"""Review simple projections by the question's operation and the visible conclusion."""
import re
from .assess import visible,compact,judged


def review(q,r):
    t=(r.get('terminal') or {}).get('trace',{})
    routes=t.get("routes",[]);fields=set(t.get('fields',[]))
    s=visible(r.get("text",""));flat=compact(s);a=q.get('answer',{});op=q['operation']
    if a.get('scope') and re.search("원자료|교육과정|제공된|발췌|PDF|자료에",s) and re.search("포함되어 있지|내용이 없|정보가 없|자료에 없|안내되어 있지|자료에는 없|확인.*어렵|별도.*확인|공지.*확인|해당.*수록",s):
        return judged('P','질문한 학사 운영 정보의 확인 범위를 정확히 안내했다.','원자료 범위')
    if routes not in (['distilled'],['scoped_table'],['service'],['table']):return None
    if op=='두대학동일성적상한차이' and '다른학생의성적' in flat:
        return judged('F','학생이 직접 제시한 두 집단의 가상 수치를 타인 기록 조회 요청으로 분류했다.','의도·개인정보 범위')
    if op in ('동학점최소시수','묶음실기부담','교체전체시수차','동학점역량선택') and fields=={'credits','sum'}:
        return judged('F','비교·합산할 열을 선택하기 전에 학점 합산으로 종료했다. 요청한 시수나 역량이 답변에 없다.','표 열 선택')
    if op=='두입학연도경과학점차' and re.search(r'차이는(?:전공선택|전공필수|교양)'+str(a['value'])+'학점',flat):
        return judged('P','두 입학연도의 같은 열을 읽고 올바른 차이까지 표시했다.','경과표 수치 대조')
    if op=='동시수강편성교집합' and 'suggested_year_term' in fields:
        return judged('F','교과목 편성학기 두 행 대신 학과 권장 시기 한 행을 조회했다.','표 선택')
    if op in ('열고정약한연계선택','행고정높은연계선택') and fields=={'definition'}:
        if op=='행고정높은연계선택' and a.get('choose') and any(compact(x) in flat for x in a['choose'][0]):
            return judged('P','강도 표 대신 정의를 인용했지만 표시한 선택 자체는 정답과 일치한다.','답과 근거의 구분')
        return judged('F','비교할 연계표 두 칸 대신 교육목표의 정의 한 행을 반환해 선택을 해결하지 못했다.','표 선택')
    if op=='로드맵동시배치' and all(any(compact(x) in flat for x in opt) for opt in a.get('concepts',[])):
        return judged('P','두 과목의 학년·학기 배치를 각각 밝혀 같은 학기임을 확인했다.','로드맵')
    if op=='교체영역전환' and all(any(compact(x) in flat for x in opt) for opt in a.get('concepts',[])):
        return judged('P','교체 전후 과목 각각에 해당하는 영역을 명시했다. 표현 순서는 채점에 영향을 주지 않는다.','영역 대조')
    if op=='면제와교양보충동시계산' and re.search(r"부족분은\s*"+str(a['value'])+r"\s*학점",s):
        return judged('P','면제로 생기지 않는 학점을 구분하고 필요한 보충량까지 계산했다.','면제·부족량')
    directly_identifiable={'동학점역량선택':'competency','문의부서역조회':'related_department','무실기선택':'practical_hours',
        '수강연기유연성':'offering_terms','로드맵필수우선순위':'category','행고정약한연계선택':'strength','열고정높은연계선택':'strength'}
    if op in directly_identifiable and directly_identifiable[op] in fields and a.get('choose'):
        if all(any(compact(x) in flat for x in opt) for opt in a['choose']) and all(any(compact(x) in flat for x in opt) for opt in a.get('others',[])):
            return judged('P','두 후보의 원문 속성을 직접 대응시켜 요청한 속성이 어느 후보에 있는지 답했다.','후보 대조')
    if op=='복학학기대안' and 'offering_terms' in fields and 'credits' in fields:
        return judged('P','기존·대안 과목의 학점과 편성학기를 모두 명시해 대안의 가능 여부가 분명하다.','후보 대조')
    omitted={
       '같은영역최저학점':'각 과목의 영역·학점은 조회했지만 적은 학점인 후보를 고르지 않았다.',
       '개인시간표초과량':'과목 학점만 반환했고 기존 신청량과 개인 한도를 사용한 초과분 계산을 생략했다.',
       '교체학점증가':'교체 전후 학점을 각각 반환했지만 순증가 학점을 계산하지 않았다.',
       '교환전로드맵가능':'두 배치 학기는 조회했지만 학생이 제시한 출국 시점까지의 후보를 고르지 않았다.',
       '동시수강편성교집합':'두 과목의 편성학기를 각각 조회하고 공통 학기를 계산하지 않았다.',
       '동학점교체실기차':'두 실기 시수를 나열했으나 교체 시 순변화를 계산하지 않았다.',
       '동학점교체이론차':'두 이론 시수를 나열했으나 몇 시수가 줄어드는지 계산하지 않았다.',
       '두입학연도경과학점차':'연도별 경과표 수치는 읽었지만 요청한 두 기준의 차이를 계산하지 않았다.',
       '로드맵간격계산':'학년과 학기는 읽었지만 정규학기 단위의 간격으로 변환하지 않았다.',
       '묶음이론시간':'두 과목의 이론 시수는 맞지만 요청한 이론 합계를 계산하지 않았다.',
       '선택기회비용':'두 학점을 각각 제시하고 선택으로 확보되는 여유 학점은 계산하지 않았다.',
       '수강취소순변동':'두 과목의 학점을 제시하고 취소되는 과목만큼의 순변동은 명시하지 않았다.',
       '신청목표정확히채우기':'후보별 학점을 조회했지만 학생의 목표에서 현재 학점을 뺀 뒤 후보를 고르지 않았다.',
       '실기비중우세':'각 시수는 읽었지만 과목별로 이론과 실기를 비교해 조건을 충족하는 과목을 고르지 않았다.',
       '실제과목기준미충족영역수':'과목별 영역을 나열하고 중복을 제거한 후 남은 영역 수를 계산하지 않았다.',
       '영역과학기동시제약':'영역·학기 표는 제시했지만 두 조건을 동시에 적용한 선택은 제공하지 않았다.',
       '이력대비새영역':'과목의 영역은 읽었지만 기존 이수 영역과 다른 후보를 선택하지 않았다.',
       '중복후순위':'과목별 영역은 읽었지만 이미 이수한 영역과 겹치는 후보를 찾지 않았다.',
       '포트폴리오교체후영역':'교체 전후 세 과목의 영역을 모두 나열해, 교체 후 실제 남는 영역은 구분하지 않았다.'}
    if op in omitted and (' — ' in s or op=='두입학연도경과학점차') and fields:
        return judged('S',omitted[op],'표 조회 후 계산·선택')
    return None
