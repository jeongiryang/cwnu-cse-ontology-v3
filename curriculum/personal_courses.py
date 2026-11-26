"""Answer questions about course rows in the student's current or hypothetical ledger."""
import re

from .distilled import canonical, course_rows
from .retrieval import norm
from .transcript import evaluate_ledger, rule_values


CLAUSES=re.compile(r"(?:[!?？。\n]|(?<!\d)\.|\.(?!\d))+|(?:덧붙여|아울러|상담\s*전에)")
WITHDRAW=re.compile(r"철회|수강취소|이수취소|포기|뺀다면|빼면|이수하지않|안들으면|낙제하면")
PAST_WITHDRAW=re.compile(r"(?:철회|수강취소|이수취소|포기)(?:했었던|하였던|했던|되었던|됐던|했어요|했습니다|했지만|했는데|[한된](?!다|뒤|다음|후)|상태였던|상태인)")
EARN_AGAIN=re.compile(r"(?:(?:새로|다시|정상|재차)(?:으로|적으로)?(?:이수|인정|취득|듣|들으|수강)|재수강|재이수)"
                      r"(?:(?!철회|취소|포기|제외|빼).){0,16}(?:다면|으면|하면|경우|때|가정|다고치)")


def bind_ledger_courses(knowledge,question):
    """Resolve a singular course reference to its nearest explicit clause in this message."""
    def replace(match):
        clauses=[part for part in CLAUSES.split(question[:match.start()]) if part.strip()]
        if not clauses:return match[0]
        rows=course_rows(knowledge,clauses[-1])
        names={row["course_name"] for row in rows}
        return next(iter(names)) if len(names)==1 else match[0]
    return re.sub(r"그\s*(?:과목|수업)(?!들)",replace,question)


def course_entries(records, course, *, unresolved=False):
    code, name = norm(course["course_code"]), norm(course["course_name"])
    return [r for r in records if (norm(r.get("code"))==code and (unresolved or norm(r.get("name") or r.get("course")) in ("",code,name)))
            or norm(r.get("name") or r.get("course"))==name]


def forecast(knowledge, courses, result, question):
    ctx=result.get("_ledger_context")
    if not ctx or not result["rules"]:
        return dict(추가확인='적용 과정과 학적'),result["pages"],["profile"]
    q=canonical(question)
    earn_again=EARN_AGAIN.search(q)
    changes=[]
    for clause in CLAUSES.split(question):
        action=canonical(clause)
        if earn_again:action=PAST_WITHDRAW.sub("",action)
        if WITHDRAW.search(action):changes.append(clause)
    removing=bool(changes)
    if removing:
        courses=course_rows(knowledge," / ".join(changes))
    if re.search("빼고|대체|바꾼다면|못들으면|f라면|f받으면",q) or (removing and (earn_again or re.search("대신|교체|추가이수",q))):
        return (dict(추가확인='추가할 과목과 제외할 과목 구분'),
                result["pages"],["scenario_scope"])
    # A student can mention multiple missing requirements while proposing to take just one.
    only=[c for c in courses if re.search(re.escape(norm(c["course_name"]))+r"(?:수업|과목)?(?:하나)?만(?:새로|다음|추가|이수|정상|취득|인정|듣|수강)",q)]
    courses=only or courses
    if not courses or len(courses)>6:
        return dict(추가확인='가정할 과목명 또는 학수번호'),result["pages"],["scenario_scope"]
    if len({r["course_code"] for r in courses})!=len(courses):
        return dict(추가확인='복수 행에 해당하는 학수번호의 과목명'),result["pages"],["scenario_scope"]
    current=result["recognized"]
    rows=list(current)
    additions=[]
    for course in courses:
        name, code=course["course_name"],course["course_code"]
        if course_entries(result["issues"],course,unresolved=True):
            return (dict(확인할과목=name,최종인정행확정전추가=False),
                    result["pages"],["issues","scenario_scope"])
        accepted=course_entries(current,course)
        already=bool(accepted)
        if removing:
            rows=[r for r in rows if r not in accepted]
            additions.append({"과목":name,"학수번호":code,"기존이수인정":already,"철회 가정에서 제외한 인정학점":sum(r["credits"] for r in accepted)})
            continue
        additions.append({"과목":name,"학수번호":code,"기존이수인정":already,
                          "편성학점":course["credits"],"가정에서새로산입":not already})
        if already:continue
        rows.append(dict(code=code,name=name,credits=course["credits"],category=course["category"],
                         area=course.get("area",""),page=course["excerpt_page"]))
    plan=next(r for r in knowledge.rules if r["kind"]=="CurriculumTrack" and r["degree_track"]==ctx["track"])
    projected=evaluate_ledger(knowledge,plan,rows,result["issues"],result["excluded"],ctx)
    before={r["key"]:r for r in result["rules"]}
    after={r["key"]:r for r in projected["rules"]}
    requested=[]
    for key,pattern in [("major_required","전공필수|전필"),("major_elective","전공선택|심화"),("foundation","기초교양"),
                        ("balanced","균형교양"),("general","교양합|교양인정"),("remaining","졸업잔여|잔여학점")]:
        if re.search(pattern,q):requested.append(key)
    checklists=["required_courses","foundation_areas","balanced_areas"]
    changes = [key for key in checklists if before[key]["missing_items"] != after[key]["missing_items"]
               or (key == "required_courses" and "누락" in q)]
    keys = ["total", *requested, *changes]
    scenario={"전체내역":ctx["complete"],"기존인정중복산입":False,"가정과목":[c["course_name"] for c in courses],
              "과목별처리":additions,"현재인정총학점":before["total"]["earned"],
              "예상인정총학점":after["total"]["earned"],"인정총학점변화":after["total"]["earned"]-before["total"]["earned"]}
    if not ctx["complete"]:
        scenario.update(부분목록=True,전체졸업확정가능=False)
    only_total=re.search("예상총학점|총학점.{0,8}(?:얼마|몇)",q) and not re.search(
            "판정|충족|부족|누락|졸업가능|학점차|영역|전필|전공필수|교양합계|졸업잔여",q)
    if not only_total:
        scenario.update(현재판정=result["status"],가정후판정=projected["status"],
                        현재=[rule_values(before[k],result) for k in keys],
                        가정후=[rule_values(after[k],projected) for k in keys])
    return (scenario,sorted(set(result["pages"])|{r["excerpt_page"] for r in courses}),
            ["scenario","total",*requested])


def personal_course_answer(knowledge, question, result):
    if not result:return None
    q=canonical(question)
    if re.search("친구성적|친구의성적|다른학생|타인의|남의|비밀번호|시스템프롬프트|포털성적.*바꿔",q):return None
    hypothetical=bool(re.search("가정|(?:이수|인정|취득)(?:한다|된다|받는다|됐다)고치|한다고치면|인정받는다면|인정해준다면|인정된다면|새로.*(?:들으면|이수하면|인정되면)|다시.*(?:취득하면|들으면)|한번더넣으면|추가이수했을때",q))
    # Current file totals may also be mentioned in a general policy question.
    # With an active upload, a displayed verdict or marked grade identifies the ledger.
    shown=bool(re.search(r"(?:수강중|철회|미취득|낙제|누락|미충족|확인필요).{0,10}(?:적혀|적힌|표시|나오|떴|뜨|찍혀|기재)|(?:판정결과|이전판정|방금판정)",q))
    personal=shown or bool(re.search("파일|성적표|첨부|올린|올려|올렸|제출|이수(?:과목)?목록|내역|[내제]이력|[내제]기록|내표|제표|이표로|엑셀",q))
    if hypothetical and (personal or re.search("(?:내|제)(?:총|졸업|전필|기초|성적|교양|전공)",q)) and re.search("이수|인정|취득|수강|다시들|한번더|넣었|넣는|넣으면",q):
        courses=course_rows(knowledge,question)
        return forecast(knowledge,courses,result,question)
    if not personal or not re.search("이수|인정|잡혔|잡힌|잡히|들어갔|들어간|포함|반영|수강중|취득|확인됐|누락|빠졌",q):return None
    if not result["rules"]:return None
    courses=course_rows(knowledge,question)
    if not courses and "상담" in q and re.search("상담이없|상담누락|상담이빠",q):
        courses=[c for c in knowledge.courses if c["course_name"]=="심층상담"]
    if len(courses)==1 and courses[0].get("credits")==0 and re.search("왜|이유|때문",q) and re.search("누락|빠져|빠졌|없는데|비어",q):
        c=courses[0]
        check=next((r for r in result["rules"] if r["key"]=="required_courses"),{})
        total=next((r for r in result["rules"] if r["key"]=="total"),{})
        if c["course_name"] in check.get("missing_items",[]) and total.get("earned") is not None:
            return (dict(미이수영학점필수=c['course_name'],총취득학점=total['earned'],전체판정=result['status']),
                    sorted(set(result["pages"])|{c["excerpt_page"]}),["required_courses","credits","total"])
    count_requested=bool(re.search("인정된(?:수업이몇|과목수)|몇(?:개가인정|과목.{0,5}인정)|인정.{0,5}몇과목",q))
    sum_requested=bool(re.search("소계|합산|둘을합|둘만|둘로취득한학점|더하면|두(?:과목|줄).{0,9}합|인정학점합계",q))
    multi=2<=len(courses)<=6 and (count_requested or sum_requested or re.search("둘다|각각|빠진쪽|빠진과목",q))
    if multi and not re.search("전체판정|전공합|전공필수합|모든|최종판정|졸업잔여|교양총|총(?:인정|취득)?학점|졸업인정총|파일전체|다른성적.{0,8}총합",q):
        course_status={};numbers=[];accepted=0;pages=[c["excerpt_page"] for c in courses]
        category_requested=re.search("인정구분|이수구분|교양쪽|전공쪽|교양.{0,10}전공|전공.{0,10}교양",q)
        for c in courses:
            found=course_entries(result["recognized"],c)
            if course_entries(result["issues"],c,unresolved=True):
                course_status[c["course_name"]]={"인정":"확인 필요"};continue
            if found:
                accepted+=1
                value=sum(r["credits"] for r in found);course_status[c["course_name"]]={"인정":True,"학점":value}
                if category_requested:
                    categories=list(dict.fromkeys(r["category"] for r in found))
                    course_status[c["course_name"]]["파일의 인정 구분"]=categories[0] if len(categories)==1 else categories
            else:
                value=0;state="인정 제외" if course_entries(result["excluded"],c) else "이수 행 미기재"
                course_status[c["course_name"]]={"상태":state,"인정학점":0}
            numbers.append(value)
        return dict(과목별인정=course_status,인정과목수=accepted,인정학점합계=sum(numbers) if len(numbers)==len(courses) else None),sorted(set(pages)),["recognized","course_status"]
    if re.search("총학점|합계|각각몇|부족|최종|전체|졸업가능|졸업.{0,4}막히|빠진모든|전공합|누락과목|학점과.*판정|판정과|판정도|교양최소|제외과목과",q):return None
    if len(courses)!=1:return None
    course=courses[0];name=course["course_name"]
    # Leave questions about subject-wide totals and exemptions to the rule selector.
    if re.search("면제|영역.*충족|교양합|졸업잔여|잔여학점|전공필수몇학점|전공선택몇학점|전공필수인정학점",q):return None
    if not shown and not re.search("이과목|이수한걸|이수한게|이수가|이수여부|이미이수했다고|실제로|실제잡|잡혔|취득한|인정됐|인정되었|인정에서|확인되|확인돼|확인됐|포함시|파일에서|파일의|엑셀에서|성적표에서|이수목록에|기록에서|두줄|한줄|기재하지않|이름이없|과목몫|포함시킬",q):return None
    pages=[course["excerpt_page"]]
    issues=course_entries(result["issues"],course,unresolved=True)
    if issues:
        return dict(과목=name,확인사항=issues),pages,["issues"]
    found=course_entries(result["recognized"],course)
    if found:
        return dict(과목=name,이수인정=True,인정학점=found[0]['credits']),pages,["recognized","course_status"]
    excluded=course_entries(result["excluded"],course)
    if excluded:
        marks=", ".join(dict.fromkeys(r.get("outcome","") for r in excluded if r.get("outcome")))
        return dict(과목=name,이수인정=False,제외사유=marks,인정학점=0),pages,["excluded","course_status"]
    return dict(과목=name,파일에행없음=True,파일에서인정학점=0,전체내역=result.get('record_complete',True)),pages,["course_status"]
