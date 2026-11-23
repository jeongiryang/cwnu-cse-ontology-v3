"""Answer questions about course rows in the student's current or hypothetical ledger."""
import re

from .distilled import canonical, course_rows
from .retrieval import norm
from .transcript import evaluate_ledger


def course_entries(records, course, *, unresolved=False):
    code, name = norm(course["course_code"]), norm(course["course_name"])
    return [r for r in records if (norm(r.get("code"))==code and (unresolved or norm(r.get("name") or r.get("course")) in ("",code,name)))
            or norm(r.get("name") or r.get("course"))==name]


def forecast(knowledge, courses, result, question):
    ctx=result.get("_ledger_context")
    if not ctx or not result["rules"]:
        return "현재 적용 교육과정과 학적 정보가 부족해 가정 후 졸업요건도 확정하기 어렵습니다.",result["pages"],["profile"]
    q=canonical(question)
    if re.search("취소|포기|뺀다면|빼면|빼고|대체|바꾼다면|이수하지않|안들으면|못들으면|낙제하면|f라면|f받으면",q):
        return ("현재 판정과 구별해 계산할 수 있도록, 새로 인정받을 과목과 제외할 과목을 구분해 주세요.",
                result["pages"],["scenario_scope"])
    # A student can mention multiple missing requirements while proposing to take just one.
    only=[c for c in courses if re.search(re.escape(norm(c["course_name"]))+r"(?:수업|과목)?(?:하나)?만(?:새로|다음|추가|이수|정상|취득|인정|듣|수강)",q)]
    courses=only or courses
    if not courses or len(courses)>6:
        return "새로 이수한다고 가정할 과목명이나 학수번호를 알려주세요.",result["pages"],["scenario_scope"]
    if len({r["course_code"] for r in courses})!=len(courses):
        return "같은 학수번호가 여러 원문 행에 있습니다. 가정에 넣을 과목명을 알려주세요.",result["pages"],["scenario_scope"]
    current=result["recognized"]
    rows=list(current)
    notes=[]
    for course in courses:
        name, code=course["course_name"],course["course_code"]
        if course_entries(result["issues"],course,unresolved=True):
            return (f"{name}은 최종 인정 행 확인이 필요합니다. 이 행을 확정하기 전에는 가정에 학점을 추가할 수 없습니다.",
                    result["pages"],["issues","scenario_scope"])
        if course_entries(current,course):
            notes.append(f"이미 이수한 {name} 학점은 중복 산입하지 않습니다")
            continue
        rows.append(dict(code=code,name=name,credits=course["credits"],category=course["category"],
                         area=course.get("area",""),page=course["excerpt_page"]))
        notes.append(f"{name}({course['credits']}학점) 새 이수")
    plan=next(r for r in knowledge.rules if r["kind"]=="CurriculumTrack" and r["degree_track"]==ctx["track"])
    projected=evaluate_ledger(knowledge,plan,rows,result["issues"],result["excluded"],ctx)
    before={r["key"]:r for r in result["rules"]}
    after={r["key"]:r for r in projected["rules"]}
    labels=[f"현재 총 {before['total']['earned']:g}학점·{result['status']} → 가정 후 총 {after['total']['earned']:g}학점·{projected['status']}"]
    requested=[]
    for key,pattern in [("major_required","전공필수|전필"),("major_elective","전공선택|심화"),("foundation","기초교양"),
                        ("balanced","균형교양"),("general","교양합|교양인정"),("remaining","졸업잔여|잔여학점")]:
        if re.search(pattern,q):requested.append(key)
    checklists=["required_courses","foundation_areas","balanced_areas"]
    for key in requested:
        prev,row=before[key],after[key]
        labels.append(f"{row['label']} {prev['earned']:g} → {row['earned']:g}학점, 부족 {row['missing']:g}학점({row['status']})")
    for key in checklists:
        a,b=before[key],after[key]
        if a["missing_items"]!=b["missing_items"] or (key=="required_courses" and "누락" in q):
            def show(items):
                return ", ".join(items) or "없음"
            labels.append(f"{b['label']} 누락 · 현재 {show(a['missing_items'])} → 가정 후 {show(b['missing_items'])}")
    if not ctx["complete"] or result["issues"]:
        labels.append("확인된 행만 계산한 예상이며 전체 이수내역 확인이 필요합니다")
    return (" / ".join(notes)+". "+" / ".join(labels)+".",sorted(set(result["pages"])|{r["excerpt_page"] for r in courses}),
            ["scenario","total",*requested])


def personal_course_answer(knowledge, question, result):
    if not result:return None
    q=canonical(question)
    if re.search("친구성적|친구의성적|다른학생|타인의|남의|비밀번호|시스템프롬프트|포털성적.*바꿔",q):return None
    hypothetical=bool(re.search("가정|(?:이수|인정|취득)(?:한다|된다|받는다|됐다)고치|한다고치면|인정받는다면|인정해준다면|인정된다면|새로.*(?:들으면|이수하면|인정되면)|다시.*(?:취득하면|들으면)|한번더넣으면|추가이수했을때",q))
    # Current file totals may also be mentioned in a general policy question.
    # With an active upload, a displayed verdict or marked grade identifies the ledger.
    shown=bool(re.search(r"(?:수강중|철회|미취득|낙제|누락|미충족|확인필요).{0,10}(?:적혀|적힌|표시|나오|떴|뜨|찍혀|기재)|(?:판정결과|이전판정|방금판정)",q))
    personal=shown or bool(re.search("파일|성적표|첨부|올린|올려|올렸|제출|이수목록|내역|[내제]이력|[내제]기록|내표|제표|이표로|엑셀",q))
    if hypothetical and (personal or re.search("(?:내|제)(?:총|졸업|전필|기초|성적|교양|전공)",q)) and re.search("이수|인정|취득|수강|다시들|한번더",q):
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
            return (f"{c['course_name']}은 0학점 전공필수입니다. 빠져도 총 {total['earned']:g}학점은 그대로이지만 필수과목 미이수로 판정은 {result['status']}입니다.",
                    sorted(set(result["pages"])|{c["excerpt_page"]}),["required_courses","credits","total"])
    count_requested=bool(re.search("인정된(?:수업이몇|과목수)|몇(?:개가인정|과목.{0,5}인정)|인정.{0,5}몇과목",q))
    sum_requested=bool(re.search("소계|합산|둘을합|둘만|둘로취득한학점|더하면|두과목.{0,9}합|인정학점합계",q))
    multi=2<=len(courses)<=6 and (count_requested or sum_requested or re.search("둘다|각각|빠진쪽|빠진과목",q))
    if multi and not re.search("전체판정|전공합|전공필수합|모든|최종판정|졸업잔여|교양총",q):
        lines=[];numbers=[];accepted=0;pages=[c["excerpt_page"] for c in courses]
        for c in courses:
            found=course_entries(result["recognized"],c)
            if course_entries(result["issues"],c,unresolved=True):
                lines.append(f"{c['course_name']} 인정 여부는 최종 행 확인이 필요합니다.");continue
            if found:
                accepted+=1
                value=found[0]["credits"];lines.append(f"{c['course_name']} 이수 인정 {value:g}학점.")
            else:
                value=0;state="인정 제외" if course_entries(result["excluded"],c) else "이수 행 미기재"
                lines.append(f"{c['course_name']} — 제출 파일에서 {state}, 인정 0학점.")
            numbers.append(value)
        if len(numbers)==len(courses):
            if count_requested:
                lines.insert(0,f"인정된 과목 수는 {accepted}과목입니다.")
            if sum_requested and (not count_requested or not re.search("합계는필요없|학점말고|개수만",q)):
                lines.append(f"이 과목들의 인정학점 합계는 {sum(numbers):g}학점입니다.")
        return " ".join(lines),sorted(set(pages)),["recognized","course_status"]
    if re.search("총학점|합계|각각몇|부족|최종|전체|졸업가능|졸업.{0,4}막히|빠진모든|전공합|누락과목|학점과.*판정|판정과|판정도|교양최소|제외과목과",q):return None
    if len(courses)!=1:return None
    course=courses[0];name=course["course_name"]
    # Leave questions about subject-wide totals and exemptions to the rule selector.
    if re.search("면제|영역.*충족|교양합|졸업잔여|잔여학점|전공필수몇학점|전공선택몇학점|전공필수인정학점",q):return None
    if not shown and not re.search("이과목|이수한걸|이수한게|이수가|이수여부|이미이수했다고|실제로|실제잡|잡혔|취득한|인정됐|인정되었|인정에서|확인되|확인돼|확인됐|포함시|파일에서|파일의|엑셀에서|성적표에서|이수목록에|기록에서|두줄|한줄|기재하지않|이름이없|과목몫|포함시킬",q):return None
    pages=[course["excerpt_page"]]
    issues=course_entries(result["issues"],course,unresolved=True)
    if issues:
        return f"{name}의 인정 여부는 확인이 필요합니다. "+issues[0]["reason"],pages,["issues"]
    found=course_entries(result["recognized"],course)
    if found:
        return f"제출한 파일에서 {name} 이수가 인정됐고, 이 과목의 인정학점은 {found[0]['credits']:g}학점입니다.",pages,["recognized","course_status"]
    excluded=course_entries(result["excluded"],course)
    if excluded:
        marks=", ".join(dict.fromkeys(r.get("outcome","") for r in excluded if r.get("outcome")))
        return f"제출한 파일에서 {name} 성적은 {marks+' 처리로 ' if marks else ''}인정에서 제외됐습니다. 현재 이 과목의 인정학점은 0학점입니다.",pages,["excluded","course_status"]
    extra=" 일부 이수목록만으로 실제 미이수를 단정할 수는 없습니다." if not result.get("record_complete",True) else ""
    return f"제출한 파일에서 {name}의 이수 행을 찾을 수 없습니다. 이 파일로 확인된 해당 과목 인정학점은 0학점입니다."+extra,pages,["course_status"]
