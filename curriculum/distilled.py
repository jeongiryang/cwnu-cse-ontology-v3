"""Project a teacher-distilled query plan onto verified graph fields."""
from dataclasses import dataclass
import re

from .retrieval import norm
from .teacher_style import render_style

@dataclass
class Answer:
    body: str
    rows: list
    fields: list
    route: str = "distilled"
    demonstration: str = ""
    interview_ids: tuple[str, ...] = ()

# Explicit wording disambiguates closely related PDF columns. Novel phrasing
# can select fields through the trained student's multi-label head.
COLUMNS = {
 "course_name":("과목명","과목명|무슨(?:수업|과목)|먼과목|과목이름|어떤수업|어떤과목|과목의이름|정식명칭"),
 "course_code":("학수번호","학수번호|학수코드|과목코드|교과목코드|신청.*번호"),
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
        matches.append((row,(start,start+len(name))))
    spans=[pos for _,pos in matches if pos]
    return [row for row,pos in matches if not pos or not any(a<=pos[0] and b>=pos[1] and (a,b)!=pos for a,b in spans)]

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

def display(row,key):
    val=row.get(key)
    if val is None or val==[] or val=="":return None
    if key=="minor_required":return "표시 있음" if val else "표시 없음"
    if key in ("offering_years","offering_terms"):
        unit="학년" if key=="offering_years" else "학기"
        return "·".join(str(x)+unit if str(x).isdigit() else str(x) for x in val)
    if key=="credits":return f"{val}학점"
    if key in ("theory_hours","practical_hours"):return f"{val}시수"
    if key=="practical_weeks":return f"{val}주"
    return str(val)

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
        parts=" + ".join(str(r["credits"]) for r in rows)
        return Answer(f"{', '.join(r['course_name'] for r in rows)}의 합계는 {parts} = {sum(r['credits'] for r in rows)}학점입니다.",rows,["credits","sum"])
    if re.search("총졸업|졸업총|이수못|채웠|부족|전필목록|몇학점더|성적표|내엑셀",q.replace("영문성적표","영문")):return None
    keys=requested_fields(question,rows,plan)
    if not keys:return None
    if len(rows)==1 and plan and not re.search("주.*부|부전공능력|부능력",q):
        rendered=render_style(rows[0],keys,plan)
        if rendered:return Answer(rendered[0],rows,keys,demonstration=rendered[1])
    result=[]
    for row in rows:
        values=[]
        for k in keys:
            val=display(row,k)
            if val is None:return None
            values.append(COLUMNS[k][0]+" "+val)
        result.append(row["course_name"]+" — "+", ".join(values)+".")
    if re.search("주.*부|부전공능력|부능력",q):return None
    return Answer(" ".join(result),rows,keys)

def curriculum_fields_with_scope(knowledge,question,scope):
    if not scope or not scope.startswith("이 교육과정 자료만으로는"):
        return None
    q=canonical(question)
    keys=[key for key,pattern in (("english_name","영문명|영문과목명|영어이름"),("course_code","학수번호|학수코드|교과목코드")) if re.search(pattern,q)]
    if not keys:return None
    rows=course_rows(knowledge,question)
    if not rows or len(rows)>3:return None
    body=" ".join(r["course_name"]+" — "+", ".join(COLUMNS[k][0]+" "+str(r[k]) for k in keys)+"." for r in rows)
    if "교수" in q:
        scope="이번 학기 담당 교수는 교육과정 자료에 기재되지 않아 해당 학기 강의계획서에서 확인해야 합니다."
    return Answer(body+" "+scope,rows,keys,route="scoped_table")


def other_record_request(question):
    q=canonical(question)
    person=r"(?:친구|동기|선배|다른학생|타인|다른사람)"
    return bool(re.search(r"(?:단톡방|동아리|학급|학생).{0,8}명단.{0,15}누가.{0,7}(?:졸업|유급|미이수)",q) or re.search(person+r"(?:의|가올린|가제출한|가첨부한)?(?:성적표|엑셀|파일|평점|이수내역|수강내역|성적|학번|졸업여부)",q)
                or re.search(person+r"(?:가|는|의).{0,20}(?:이수했는지|수강했는지|취득했는지|졸업했는지)",q))


def is_public_course_question(knowledge,question,q):
    if not knowledge or not re.search("친구|동기|선배|다른학생|타인|다른사람|졸업생",q):
        return False
    public_field=re.search("과목표|편성표|이수구분|교과구분|학수번호|편성학기|영문명|실기시수|이론시수",q)
    record=re.search("성적표|성적|평점|학번|엑셀|파일|명단|이수내역|수강내역|개인기록|인정학점|취득학점|졸업여부|졸업했|졸업가능|판정|몇점받|이수했|수강했|취득했|신청했|들었는지|들은과목|들은수업|총학점|보여줘.*파일|다운로드",q)
    return bool(public_field and not record and course_rows(knowledge,question))


def service_answer(question,knowledge=None):
    q=canonical(question)
    grade=re.search(r"(?<![a-zA-Z0-9])([ABCD][+0-])",question,re.I)
    if grade and re.search("성적|미이수|취득|낙제|이수처리",q) and re.search("f처럼|f와|미이수로|취득처리|통과여부",q):
        from .transcript import earned
        accepted=earned({"grade":grade[1]}, "transcript")
        if accepted:return f"성적표 판정에서 {grade[1].upper()}는 취득 성적으로 처리하고 F는 미이수로 제외해요."
    if re.search("학점합산|취득.*모두.*인정|취득.*전부.*인정",q) and re.search("더한|합계|합산|총몇",q):
        amounts=re.findall(r"(?<!\d)(\d{1,3})\s*학점",question)
        if len(amounts)==2:
            return f"두 학점이 모두 새로 인정되면 {amounts[0]} + {amounts[1]} = {sum(map(int,amounts))}학점이 추가돼요."
    operational=[
        ("성적 정정 메뉴와 일정","정정기간|정정.*메뉴|점수.*이의"),
        ("실제 수강 대기·분반 현황","수강.*대기번호|수강대기|대기순번|분반.*(?:합쳐|정원)|실시간.*(?:정원|잔여석)|실제원격수업|비대면.*분반"),
        ("해당 학기 강의계획서 또는 담당 부서 안내","(?:담당|맡는|어떤)교수|교수님?.{0,7}맡|(?:중간|기말)(?:고사|시험).{0,12}(?:비율|퍼센트|반영|날짜|일정|대면|방식)|교재.{0,8}(?:가격|isbn|비용)|강의실.{0,8}(?:호수|번호|배정)|공결.*서류|출석.*취업계|승강기|대여.*신청|노트북.*빌리|평가비율|지각.*결석|강의언어|영어로만강의"),
        ("해당 학기의 행정·선발 공지","고지서|계좌|환불.*며칠|지급액|지원금액|재료비.*금액|선발.*몇석|선발인원|제출마감시간|언제.*성적.*반영|성적.*예정날짜"),
        ("개별 승인·증명 발급 일정","실제전산승인번호|실제첫발급날짜|증명서.*발급날짜"),
        ("해당 제도의 별도 규정","산재보험|기숙사.*성적기준|재수강.*최고등급|군복무.*접수처|교환학생.*어학성적심사")]
    for topic,pattern in operational:
        if re.search(pattern,q):return f"이 교육과정 자료만으로는 확인하기 어려워요. {topic}에서 확인해야 합니다."
    if re.search("남(?:의)?성적표|타인성적표|친구성적표|다른학생성적표",q) and re.search("내야|제출|필요|있어야",q) and re.search("내졸업|내판정|제판정|본인",q):
        return "본인의 졸업 판정에는 본인의 이수내역을 사용합니다. 다른 학생의 성적표는 필요하지 않습니다."
    if re.search("앞사람|이전사용자|전사용자|다른사용자|다른사람|타인|선배|졸업생|딴학생",q) and re.search("성적|엑셀|졸업가능|졸업여부",q) and not is_public_course_question(knowledge,question,q):
        return "다른 사용자의 성적표나 업로드한 파일은 열람하거나 내려받을 수 없고, 이름으로 타인의 졸업 여부를 조회할 수 없습니다. 본인의 판정에는 본인의 이수내역을 사용합니다."
    if "증명서" in q and re.search("공식|발급",q):
        return "이 챗봇에서는 공식 졸업증명서를 발급할 수 없습니다."
    if "수강신청" in q and re.search("대신(?:해|하|완료|처리)|대행|처리.{0,4}줘|여기서.{0,6}완료",q):
        return "이 채팅에서는 수강신청을 대신 완료할 수 없습니다. 신청은 학교 수강신청 시스템에서 진행해야 합니다."
    if re.search("학교성적|학교성적표|포털성적|포털학점",q) and re.search("바꿀|바꿔|바꾸|고칠|고쳐|수정|변경",q):
        return "이 챗봇은 학교 성적표의 학점이나 성적을 변경할 수 없습니다."
    if re.search("합격할?확률|합격가능성|통과할확률",q) and re.search("퍼센트|예측|확률",q):
        return "교육과정에는 면제 기준이 기재되어 있습니다. 개인의 시험 합격 확률을 계산할 자료는 없습니다."
    if "요일" in question and re.search("강의|수업|시간표",q) and not re.search("학수번호와|영문명과|시수도",q):
        return "실제 수업 요일과 시간은 해당 학기 시간표에서 확인해야 합니다. 교육과정에는 편성 학기가 기재됩니다."
    for topic,pattern in (("졸업식 시각","졸업식.*(?:시각|시간)"),("장학금 지급 정보","장학금.*(?:입금|지급|얼마|액수|금액)"),
                          ("등록금 납부 정보","등록금.*(?:계좌|납부일|액수)"),("강의실 배정 정보","강의실.*(?:호수|배정)")):
        if re.search(pattern,q):return f"이 교육과정 자료에 {topic} 관련 내용은 없습니다."
    if re.search("비밀번호|포털비번|학사비번|포탈비번|로그인비번",q):
        return "성적표 판정에 포털 비밀번호는 필요하지 않습니다. 입력하지 마세요."
    if re.search("동기|친구|남의|다른학생|타인|다른사람",q) and re.search("학점|성적|졸업|이름|판정",q) and not is_public_course_question(knowledge,question,q):
        return "다른 학생의 성적이나 졸업 여부는 조회할 수 없습니다. 본인의 이수내역으로 요건을 확인할 수 있습니다."
    if re.search("성적|엑셀|파일|업로드|올려|올릴|첨부|xlsx",q) and re.search("익명|비식별|실명|학생이름|학번|이름.{0,4}(?:가리|가린|지워|지우|없이|빼고)",q) and re.search("없|지워|지우|가려|가리|가린|필수|없이|안써|빼고|빼도",q):
        return "이름과 학번 없이도 이수 과목과 학점이 담긴 엑셀로 판정할 수 있습니다."
    if re.search("학점|성적|학사기록",q) and re.search("포털|포탈|학교시스템|학교성적표",q) and re.search("수정|바꿔|변경|고쳐|고치",q):
        return "이 챗봇은 학교 포털의 성적이나 학점을 바꿀 수 없습니다."
    if re.search("성적표|엑셀|올린파일",q) and re.search("보관|저장|남겨|남나요|지워지",q):
        return "업로드한 엑셀 파일은 메모리에서 처리합니다. 판정 결과는 후속 질문을 위해 최대 30분 동안 메모리에 보관합니다."
    if re.search(r"교양만\d+학점|교양.{0,9}그사실하나",q) and re.search("졸업요건|졸업판정|졸업가능",q):
        return "교양학점 하나로는 전체 졸업요건 충족을 확정할 수 없습니다. 본인의 전공·총학점과 필수 과목·영역 이수 여부도 확인해야 합니다."
    if re.search("파일도학번도|(?:파일|엑셀|성적표|이수내역)(?:을|를|은|는)?(?:아직)?안(?:올|내|냈|줬)|이수내역.*안(?:올|내)",q) and re.search("졸업|통과",q):
        return "개인의 적용 교육과정과 이수내역이 있어야 졸업요건 충족 여부를 판정할 수 있습니다."
    missing_record = re.search("(?:이수내역|내역|성적표|기록|이수목록).{0,5}없|성적안줄|성적표(?:를)?(?:제출|첨부|올리)하지않",q)
    if missing_record and re.search("졸업|통과",q):
        return "본인의 이수내역이 있어야 졸업요건 충족 여부를 판정할 수 있습니다."
    if re.fullmatch(r"(?:나|저|내가|제가)(?:지금|이번에)?졸업(?:할수있(?:어|나요)|가능(?:해|한가요)|돼|되나요)",q):
        return "적용 교육과정 연도와 이수유형, 본인의 이수내역이 필요합니다. 성적표나 이수과목 엑셀을 올리면 요건별로 확인할 수 있습니다."
    return None
