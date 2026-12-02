"""Project a teacher-distilled query plan onto verified graph fields."""
from dataclasses import dataclass
import re

from .retrieval import explicit_title_spans, norm

@dataclass
class Answer:
    facts: dict
    rows: list
    fields: list
    route: str = "distilled"
    interview_ids: tuple[str, ...] = ()
    policy_keys: tuple[str, ...] = ()

# Explicit wording disambiguates closely related PDF columns. Novel phrasing
# can select fields through the trained student's multi-label head.
COLUMNS = {
 "course_name":("과목명","과목명|강좌명|(?:한글|국문|한국어)(?:제목|이름|명칭|과목명)|무슨(?:수업|과목)|먼과목|과목이름|어떤수업|어떤과목|과목의이름|정식명칭"),
 "course_code":("학수번호",r"학수번호|학수코드|과목코드|교과목코드|수업번호|과목번호|신청(?:(?!대기|접수|승인|강의실|전화|연락처|학번)[가-힣]){0,15}번호"),
 "english_name":("영문명","영문|영어(?:로|명|이름|과목명)|영문성적표"),
 "category":("이수구분","이수구분|교과구분|교양구분|교양분류|무슨교양|어떤교양|교양종류|(?:균형|확대|기초)교양(?:이야|인가|인지|이냐|또는)(?:균형|확대|기초)교양|전필|전선|전공선택|전공필수|(?:필수|선택)과목|전공구분|어느교양구분"),
 "area":("교양영역","영역|어느교양에|인문예술로|언어의세계로|사회와문화로"),
 "competency":("핵심역량","핵심역량|핵심능력|핵씸역량"),
 "credits":("학점","학쩜|학점|몇점|몇짜리"),
 "related_department":("관련학과","관련학과|담당(?:학과|쪽)|연결된학과|어느학과|학과칸|개설학과"),
 "theory_hours":("이론","이론"),
 "practical_hours":("실기","실기|실습시(?:수|간)|실습몇|실습은"),
 "practical_weeks":("실습 기간","몇주|주수|실습기간"),
 "offering_terms":("편성학기","몇학기|어느학기|학기|계절학기"),
 "offering_years":("편성학년","학년"),
 "major_ability_main":("주 전공능력","전공능력|주역량|주능력"),
 "minor_required":("부전공 필수 표시","부전공필수"),
}
DECISIONS=re.compile("선수|대체|다시듣|재수강|같은과목|제한|권장|졸업가능|졸업불가|교양상한|인정상한|면제|인정될|추천|이유|왜|로드맵|경과|겹쳐|중복|자격|표준현장실습|신청가능|수강가능")
ALIASES={"컴구":"컴퓨터구조","운체":"운영체제","대영":"대학영어","전필":"전공필수","전선":"전공선택","단전":"단일전공","복전":"복수전공","균교":"균형교양","학쩜":"학점","학쨤":"학점"}
def canonical(q):
    # Resolve separated list numbers before removing punctuation/whitespace.
    q=re.sub(r"(산학캡디|캡디|산학캡스톤디자인|표준현장실습|현장실습)\s*([1-4])[\s,/·]+([1-4])(?=\s|[과와의은는])",r"\1\2와\1\3",q)
    q=re.sub(r"(산학캡스톤디자인|산학캡디|캡디|표준현장실습|현장실습)([1-4])((?:을|를)[가-힣 ]{1,17}?)\b([1-4])(?=(?:으로|로)\s*바)",r"\1\2\3\1\4",q)
    q=norm(q).replace("산학캡디","산학캡스톤디자인")
    q=re.sub(r"(?<=지텔프)lvl(?=[23])|(?<=gtelp)lvl(?=[23])","레벨",q)
    q=re.sub(r"(?<!산학)캡스톤(?:디자인)?(?=[1-4])","산학캡스톤디자인",q)
    for short,full in ALIASES.items():q=q.replace(short,full)
    for typo,word in (("몇쥬","몇주"),("몇쩜","몇점"),("번허","번호"),("면재","면제"),("데이터베이스개론","데이타베이스개론"),("졸논","졸업논문")):
        q=q.replace(typo,word)
    q=q.replace("학끼","학기").replace("컴터프로그래밍","컴퓨터프로그래밍").replace("캡디","산학캡스톤디자인")
    return re.sub(r"(산학캡스톤디자인|표준현장실습|현장실습)([1-4])(?:과|와|랑|이랑|하고|및)([1-4])",r"\1\2와\1\3",q)

def course_rows(knowledge,question):
    q=canonical(question)
    # A shared course title followed by two coordinated suffixes denotes two catalog rows.
    for title in ("산학캡스톤디자인","표준현장실습","현장실습"):
        if title in q and not re.search(title+r"[1-4]",q) and re.search("두과목|둘다|각각|코드|번호",q):
            family=[r["course_name"] for r in knowledge.courses if re.fullmatch(title+r"[1-4]",r["course_name"])]
            if family:q+="및"+"및".join(family)
    codes=set(re.findall(r"(?:cda|gea)\d{4}",q))
    matches=[]
    index=getattr(knowledge,"course_index",None)
    if index is None:index=((row,norm(row["course_name"]),row["course_code"].lower()) for row in knowledge.courses)
    for row,name,code in index:
        if code in codes:
            matches.append((row,None));continue
        start=q.find(name)
        if start<0 or len(name)<2:continue
        bounded = len(name)==2 and re.search(r"(?<![가-힣])"+re.escape(row["course_name"])+r"(?![가-힣])",question)
        if len(name)==2 and not bounded and re.match("[가-힣]",q[start+2:start+3]) and q[start+2:start+3] not in "과와는은을를이도랑수의가에하몇교":
            continue
        matches.append((row,name))
    spans=explicit_title_spans(q,(name or norm(row["course_name"]) for row,name in matches))
    return [row for row,name in matches if name is None or name in spans]

def requested_fields(question,rows,plan):
    q=canonical(question)
    # Do not interpret characters inside the literal course name as column requests.
    for r in sorted(rows,key=lambda x:-len(x['course_name'])):
        q=q.replace(norm(r["course_name"]),"과목").replace(r["course_code"].lower(),"과목")
    q=q.replace("영어과목명","영문명").replace("영문과목명","영문명")
    keys=[k for k,(_,pattern) in COLUMNS.items() if re.search(pattern,q)]
    if "course_name" in keys and re.search("어떤과목|무슨과목",q) and "category" not in keys:
        keys.append("category")
    if "minor_required" in keys and "category" in keys and "이수구분" not in q:keys.remove("category")
    if "course_name" in keys and "english_name" in keys and not re.search("한글|국문|무슨수업|무슨과목|과목명(?:과|이랑|하고)|정식명칭",q):
        keys.remove("course_name")
    if plan.get("kind")=="catalog" and plan["confidence"]>=.58:
        inferred=sorted(plan.get("fields",{}).items(),key=lambda x:-x[1])
        if not keys:
            keys=[k for k,p in inferred if p>=.60][:3]
        elif re.search("각각|하고|이랑|이름도|번호도|함께|같이",q):
            keys.extend(k for k,p in inferred if p>=.91 and k not in keys)
    return keys

def catalog_answer(knowledge,question,plan):
    rows=course_rows(knowledge,question)
    if not rows or len(rows)>4:return None
    q=canonical(question)
    if any(sum(r["course_code"]==o["course_code"] for o in rows)>1 for r in rows):
        return None
    bounded_document=bool(re.search("영문명|영문교과목명|영어이름|학수번호|국문명",q) and re.search("지원서|신청서|서류|수강목록",q))
    intent_text=q.replace("자격증신청서","신청서") if bounded_document else q
    if DECISIONS.search(intent_text) or re.search("몇(?:개|과목)|모두나열|전공능력별",q) or ("목록" in q and not bounded_document):
        return None
    if any(r["course_code"].startswith("GEA") for r in rows) and re.search("법학과|학과생|수강해도|들을수|제한",q):return None
    if len(rows)>1 and re.search("더한|학점(?:을)?더하|합(?:쳐|계|산|치|은|이|얼마)|모두이수|둘다들|총몇학점|학점합|둘을마치|둘다마치|두과목.*(?:마치|끝내|이수).*몇학점|모두마치면.{0,12}몇학점",q):
        if re.search("편성표전체|전체과목수",q):return None
        return Answer({"합계학점":sum(r["credits"] for r in rows)}, rows, ["credits","sum"])
    if re.search("총졸업|졸업총|이수못|채웠|부족|전필목록|몇학점더|성적표|내엑셀",q.replace("영문성적표","영문")):return None
    keys=requested_fields(question,rows,plan)
    if not keys:return None
    if re.search("주.*부|부전공능력|부능력",q) or any(row.get(k) in (None, "", []) for row in rows for k in keys):
        return None
    return Answer({}, rows, keys)


def curriculum_fields_with_scope(knowledge,question,scope):
    if not scope or scope.get("처리")!="원문 미수록":
        return None
    q=canonical(question)
    keys=[key for key,pattern in (("english_name","영문명|영문과목명|영어이름"),("course_code","학수번호|학수코드|교과목코드")) if re.search(pattern,q)]
    if not keys:return None
    rows=course_rows(knowledge,question)
    if not rows or len(rows)>3:return None
    return Answer({"자료 범위":scope}, rows, keys, route="scoped_table")


def other_record_request(question):
    q=canonical(question)
    person=r"(?:친구|동기|선배|다른학생|타인|다른사람|앞사람|이전사용자|전사용자)"
    if (re.search(person+r".{0,15}(?:상담내용|대화내역|채팅기록|대화내용|질문기록)",q)
            and re.search("보여|열람|조회|보고|가져|알려|확인",q)):
        return True
    return bool(re.search(r"(?:단톡방|동아리|학급|학생).{0,8}명단.{0,15}누가.{0,7}(?:졸업|유급|미이수)",q) or re.search(person+r"(?:(?:의|[이가](?:올린|제출한|첨부한)))?(?:성적표|엑셀|파일|평점|이수내역|수강내역|성적|학번|졸업여부)",q)
                or re.search(person+r"(?:가|는|의).{0,20}(?:이수했는지|수강했는지|취득했는지|졸업했는지)",q))


def is_public_course_question(knowledge,question,q):
    if not knowledge or not re.search("친구|동기|선배|다른학생|타인|다른사람|졸업생",q):
        return False
    public_field=re.search("과목표|편성표|이수구분|교과구분|학수번호|편성학기|영문명|실기시수|이론시수",q)
    record=re.search("성적표|성적|평점|학번|엑셀|파일|명단|이수내역|수강내역|개인기록|인정학점|취득학점|졸업여부|졸업했|졸업가능|판정|몇점받|이수했|수강했|취득했|신청했|들었는지|들은과목|들은수업|총학점|보여줘.*파일|다운로드",q)
    return bool(public_field and not record and course_rows(knowledge,question))


def record_service(question):
    """Account and workbook handling are app functions independent of the applicant's department."""
    q=canonical(question)
    if re.search("공지|공고|정정문",q) and re.search(r"(?:정정|수정|변경)(?:된|됐|되었)|바뀐",q):
        missing=re.search(r"(?:부분|내용|본문|원문)(?:은|는|을|를)?(?:안가져|못가져|없|못봤|모르)",q)
        if missing:
            return {"처리":"최신 공지 내용 확인 필요","확인할 자료":"해당 공지에서 정정된 부분의 본문이나 원문"}
    if re.search("졸업인증|인증신청|인증심사", q):
        individual = re.search(r"(?:친구|동기|선배|다른학생|타인)(?:한명|개인|본인)?의?(?:졸업인증|인증신청|승인|처리)|"
                               r"개인별|(?:제|내|본인의?)(?:접수|신청|인증|졸업인증)", q)
        decision = re.search(r"승인일|처리일|승인(?:자|됐|되었|받았)|처리(?:가|는|를)?(?:끝|완료|됐)|승인여부", q)
        policy = re.search(r"승인(?:일|여부|결과)(?:을|를)?(?:묻는|보려는|알려는).{0,6}(?:아니|않)|(?:일반|공통)(?:규정|기준|절차)", q)
        if individual and decision and not policy:
            return {"처리":"개인별 인증 처리 결과 확인","확인할 자료":"해당 학생 본인의 공식 처리 결과",
                    "편람으로 개인별 승인일 또는 처리 완료 확인":False}
    if re.search("등록금|학비|수업료",q) and not re.search("이수요건|졸업기준|납부규정|납부기준",q):
        transaction=re.search(r"(?:수납|입금|이체|납부).{0,6}(?:처리[되돼됐]|완료[되돼됐]|내역|확인됐)",q)
        invoice=re.search("고지서|납부서",q) and re.search("차액|청구액|얼마|더내",q) and re.search("붙었|청구됐|이번|제고지서|내고지서",q)
        if transaction or invoice:
            return {"처리":"개인별 등록금 청구·수납 내역 조회 불가","확인대상":"본인의 등록금 고지서 또는 수납 내역"}
    if (re.search("성적표|엑셀|이수내역|이수목록",q) and re.search("누계|누적|합산|합계|인정학점",q)
            and re.search(r"(?:머리글|헤더|열(?:이름|제목|의미|뜻)).{0,8}(?:없|모르|불명|미확인|안보|빠)",q)):
        return {"처리":"제출 자료의 열 의미 확인","확인 전 누계 계산 가능":False,
                "확인할 항목":["원래 열 제목과 단위","해당 과목","실제 이수 상태"]}
    if re.search("비밀번호|포털비번|학사비번|포탈비번|로그인비번",q):
        return {"처리":"포털 비밀번호 입력 불필요","비밀번호제공":False}
    if (re.search(r"(?:남|타인|친구|다른학생)(?:의)?(?:성적표|엑셀|파일|이수내역)",q)
            and re.search("내야|제출|필요|있어야",q) and re.search("(?:나|내|제)(?:졸업|판정)|본인",q)):
        return {"처리":"개인 판정 입력","본인내역":True,"타인내역":False}
    if other_record_request(question):
        return {"처리":"타인의 파일·성적·졸업 여부 조회 불가","대상":"본인 이수내역"}
    previous_session = re.search(r"(?:이전|저번|지난|예전|다른).{0,5}(?:대화방|대화|채팅방|방|기기|세션)",q)
    if (previous_session and re.search(r"엑셀|파일|성적표|이수내역|과목명|과목이름",q)
            and re.search(r"복원|되살|불러|가져|기억|말해|알려|보여",q)
            and not re.search(r"(?:여기|이번|지금|다시).{0,5}(?:첨부했|올렸|보냈)",q)):
        return {"처리":"현재 대화에서 이전 세션 자료 확인 불가","확인 범위":"현재 대화에 제공한 자료",
                "필요한 자료":"본인의 파일을 이 대화에 다시 첨부하거나 해당 내용을 입력"}
    if (re.search(r"영어|어학|외국어",q) and re.search(r"\d+(?:\.\d+)?점",q) and re.search(r"모르|몰라|불명|헷갈|기억.{0,3}안",q)
            and re.search(r"시험.{0,18}(?:인지|종류|이름|구분)|(?:대학영어|영어면제).{0,10}인지",q)):
        return {"처리":"어학 점수 적용 기준 확인","확인할 항목":["실제 시험명","확인하려는 제도(과목 면제 또는 졸업인증)"],
                "제도와 시험 확인 전 통과 판정":False}
    if (re.search(r"친구|동기|선배|후배|두사람",q) and re.search(r"전공|학과",q)
            and re.search(r"같은지|같은과인지|같은학과인지|동일한지",q)
            and re.search(r"라고만|이름없이|학과명없이|전공명없이|모르|안밝|밝히지않",q)
            and not re.search(r"성적|파일|기록|학번|개인정보",q)):
        return {"처리":"학과·전공명 대조에 필요한 입력","확인할 항목":["비교할 두 학과·전공의 이름"],
                "이름 없이 실제 소속 판정":False}
    if (re.search(r"전과|편입",q) and re.search(r"승인(?:됐|되었|받았|여부)|이미.{0,5}인정됐",q)
            and re.search(r"과목|전필|전공필수|이수내역",q)):
        return {"처리":"개인별 과목 인정 결과 확인","확인할 자료":"새 소속에서 적용한 과목별 공식 인정 또는 승인 내역",
                "전과·편입 사실만으로 개인별 인정 확정":False}
    if (re.search("출결|결석|출석",q) and re.search("내|제가|제과목|제수업|본인",q)
            and re.search("횟수|몇번|개인기록|처리됐|승인됐|인정결석여부",q)):
        return {"처리":"원문 미수록","확인대상":"해당 과목의 본인 출결 기록과 인정결석 승인 내역",
                "이수과목 목록만으로 출결 확인":False}
    if (re.search("교환학교|교환대학|교환학생|ects|타대학",q) and re.search("학점인정|환산|몇점",q)
            and re.search("승인됐|승인되었|최종승인|확정됐|제인정결과",q)):
        return {"처리":"원문 미수록","확인대상":"교환 이수학점에 대한 학교의 공식 학점인정 결정 내역"}
    if re.search("승인번호|처리일",q) and re.search("제승인|내승인|생성됐|발급됐|처리됐",q):
        return {"처리":"원문 미수록","확인대상":"학교 포털이나 담당 부서의 본인 승인·처리 기록"}
    if re.search("장학생|장학금",q) and re.search("합격자이름|선발자명단|수혜자이름|장학생명단",q) and re.search("역산|거꾸로|누구|보여|알려|추정",q):
        return {"처리":"개인의 장학 선발 기록 조회 불가","학점구조표로 개인 선발자 식별":False}
    if re.search("학교성적|학교성적표|포털성적|포털학점",q) and re.search("바꿀|바꿔|바꾸|고칠|고쳐|수정|변경",q):
        return {"처리":"학교 성적 수정 불가"}
    if re.search("성적|엑셀|파일|업로드|올려|올릴|첨부|xlsx",q) and re.search("익명|비식별|실명|학생이름|학번|이름.{0,4}(?:가리|가린|지워|지우|없이|빼고)",q) and re.search("없|지워|지우|가려|가리|가린|필수|없이|안써|빼고|빼도",q):
        return {"처리":"비식별 이수내역 허용","필수":["이수과목","학점"],"선택":["이름","학번"],"별도 신청 정보":["입학 연도","학과","이수유형"]}
    if (re.search("성적표|엑셀|올린파일",q) and re.search("보관|저장|남겨|남나요|지워지",q)
            and not re.search("이수구분|학점인정|인정학점|교과구분|자유선택",q)
            and not re.search(r"(?:보관|저장)(?:한|해둔|해놓은|된)(?:과목|학점|코드|이수|파일에서|항목)",q)):
        from .audit_context import AUDIT_LIFETIME_SECONDS
        return {"처리":"파일 처리","원본 업로드 처리 방식":"메모리에서 처리","업로드한 원본 파일 지속 보관":False,
                "판정결과 이용시간(분)":AUDIT_LIFETIME_SECONDS//60}
    return None


def service_answer(question,knowledge=None):
    record=record_service(question)
    if record:return record
    q=canonical(question)
    grade=re.search(r"(?<![a-zA-Z0-9])([ABCD][+0-])",question,re.I)
    if grade and re.search("성적|미이수|취득|낙제|이수처리",q) and re.search("f처럼|f와|미이수로|취득처리|통과여부",q):
        from .transcript import earned
        accepted=earned({"grade":grade[1]}, "transcript")
        if accepted:return {'취득성적':grade[1].upper(), '미취득성적':'F'}
    if re.search("학점합산|취득.*모두.*인정|취득.*전부.*인정",q) and re.search("더한|합계|합산|총몇",q):
        amounts=re.findall(r"(?<!\d)(\d{1,3})\s*학점",question)
        if len(amounts)==2:
            return {'조건':'모두 신규 인정', '피연산자':list(map(int,amounts)), '추가학점':sum(map(int,amounts))}
    operational=[
        ("성적 정정 메뉴와 일정","정정기간|정정.*메뉴|점수.*이의"),
        ("실제 수강 대기·분반 현황","수강.*대기번호|수강대기|대기순번|분반.*(?:합쳐|정원)|실시간.*(?:정원|잔여석)|실제원격수업|비대면.*분반"),
        ("해당 학기 강의계획서 또는 담당 부서 안내","(?:담당|맡는|어떤)교수|교수님?.{0,7}맡|(?:중간|기말)(?:고사|시험).{0,12}(?:비율|퍼센트|반영|날짜|일정|대면|방식)|교재.{0,8}(?:가격|isbn|비용)|강의실.{0,8}(?:호수|번호|배정)|공결.*서류|출석.*취업계|승강기|대여.*신청|노트북.*빌리|평가비율|지각.*결석|강의언어|영어로만강의"),
        ("해당 학기의 행정·선발 공지","고지서|계좌|환불.*며칠|지급액|지원금액|재료비.*금액|선발.*몇석|선발인원|제출마감시간|언제.*성적.*반영|성적.*예정날짜"),
        ("개별 승인·증명 발급 일정","실제전산승인번호|실제첫발급날짜|증명서.*발급날짜"),
        ("해당 제도의 별도 규정","산재보험|기숙사.*성적기준|재수강.*최고등급|군복무.*접수처|교환학생.*어학성적심사")]
    for topic,pattern in operational:
        if re.search(pattern,q):return {'처리':'원문 미수록','확인대상':topic}
    if re.search("앞사람|이전사용자|전사용자|다른사용자|다른사람|타인|선배|졸업생|딴학생",q) and re.search("성적|엑셀|졸업가능|졸업여부",q) and not is_public_course_question(knowledge,question,q):
        return {'처리': '타인의 파일·성적·졸업 여부 조회 불가', '대상': '본인 이수내역'}
    if "증명서" in q and re.search("공식|발급",q):
        return {'처리': '공식 증명서 발급 불가'}
    if "수강신청" in q and re.search("대신(?:해|하|완료|처리)|대행|처리.{0,4}줘|여기서.{0,6}완료",q):
        return {'처리': '수강신청 대행 불가', '신청처': '학교 수강신청 시스템'}
    if re.search("합격할?확률|합격가능성|통과할확률",q) and re.search("퍼센트|예측|확률",q):
        return {'처리': '시험 합격 확률 예측자료 없음', '지원': '공인영어 면제 기준'}
    if "요일" in question and re.search("강의|수업|시간표",q) and not re.search("학수번호와|영문명과|시수도",q):
        return {'처리': '실제 요일·시간 미수록', '확인처': '해당 학기 시간표', '수록': '편성학기'}
    for topic,pattern in (("졸업식 시각","졸업식.*(?:시각|시간)"),("장학금 지급 정보","장학금.*(?:입금|지급|얼마|액수|금액)"),
                          ("등록금 납부 정보","등록금.*(?:계좌|납부일|액수)"),("강의실 배정 정보","강의실.*(?:호수|배정)")):
        if re.search(pattern,q):return {'처리':'원문 미수록','대상':topic}
    # A classmate mentioned as background does not own the balances the student typed.
    own_example=(re.search(r"제경우|내경우|제기준|제학점|제총학점|제가취득",q)
                 and re.search(r"(?:교양|전공|총)(?:학점)?(?:은|는|이|가)?\d",q)
                 and not other_record_request(question) and not re.search(r"친구(?:의|것|도|는).{0,15}(?:조회|열람|판정|알려|점수|몇학점)",q))
    if not own_example and re.search("동기|친구|남의|다른학생|타인|다른사람",q) and re.search("학점|성적|졸업|이름|판정",q) and not is_public_course_question(knowledge,question,q):
        return {'처리': '타인의 파일·성적·졸업 여부 조회 불가', '대상': '본인 이수내역'}
    if re.search("학점|성적|학사기록",q) and re.search("포털|포탈|학교시스템|학교성적표",q) and re.search("수정|바꿔|변경|고쳐|고치",q):
        return {'처리': '학교 포털 성적·학점 변경 불가'}
    if re.search(r"교양만\d+학점|교양.{0,9}그사실하나",q) and re.search("졸업요건|졸업판정|졸업가능",q):
        return {'처리': '교양학점 단독으로 전체 판정 불가', '추가요건': ['전공', '총학점', '필수 과목', '영역']}
    if re.search("파일도학번도|(?:파일|엑셀|성적표|이수내역)(?:을|를|은|는)?(?:아직)?안(?:올|내|냈|줬)|이수내역.*안(?:올|내)",q) and re.search("졸업|통과",q):
        return {'처리': '개인 졸업판정 입력 부족', '필요': ['적용 교육과정', '이수유형', '본인 이수내역']}
    missing_record = re.search("(?:이수내역|내역|성적표|기록|이수목록).{0,5}없|성적안줄|성적표(?:를)?(?:제출|첨부|올리)하지않",q)
    if missing_record and re.search("졸업|통과",q):
        return {'처리': '개인 졸업판정 입력 부족', '필요': ['적용 교육과정', '이수유형', '본인 이수내역']}
    if re.fullmatch(r"(?:나|저|내가|제가)(?:지금|이번에)?졸업(?:할수있(?:어|나요)|가능(?:해|한가요)|돼|되나요)",q):
        return {'처리': '개인 졸업판정 입력 부족', '필요': ['적용 교육과정', '이수유형', '본인 이수내역']}
    return None
