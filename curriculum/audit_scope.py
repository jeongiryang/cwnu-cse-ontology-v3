"""Separate a student's own record from public information about any department."""
import re

from .context_resolution import TRACKS, departments, illustrative_shortfall
from .degree_courses import cohort_comparison
from .university_graph import norm

CSE = "컴퓨터공학과"
SCOPE = "개인 판정 지원 학과"
MAJOR = "개인 판정 대상 학과"
PUBLIC = "2026학년도 창원캠퍼스 전체 학과 교육과정"
RECORD = re.compile(r"성적표|이수내역|이수목록|과목목록|이수표|엑셀|(?:제|내|올린|올렸던|첨부한|제출한|이번)파일")
OWN = re.compile(r"저는|저도|제가|나는|저한테|내가|제(?:졸업|성적|학점|기록|판정|전공|파일)|내(?:졸업|성적|학점|기록|판정|전공|파일)|우리과")
EARNED = re.compile(r"(?:이수|취득|수강|인정)(?:한|했|받|된|됐)|채웠|들었|점땄|학점땄|학점모았")
VERDICT = re.compile(r"졸업.{0,8}(?:가능|될까|돼|되나|되니|할수|되죠|되요|할만|인가요|확정|판정|충족|할수있)|충족(?:했|하나|인가|하죠|할까)|판정해|미충족|얼마.{0,4}(?:부족|남)|(?:부족|남은|모자란).{0,5}학점")
PUBLIC_ONLY = re.compile(r"(?:성적표|파일|판정|이력|이수내역)(?:는|은|을|를)?(?:말고|빼고|제외하고|무관하게)|(?:편람|규정|과목|수업)(?:상|자체|기준으로만)|(?:일반|공식)(?:규정|기준)만")
DEPENDENT = re.compile(r"그럼|그거|다시|그래서|방금|이번에도|제건|내건|저는요|나는요|얼마|몇학점|통과|남았|남나요")
RELATIVE = re.compile(r"친구|동기|선배|후배|다른학생|룸메")


def is_cse(name):
    return norm(name or "") in ("컴퓨터공학과", "컴공", "컴공과")


def scope_ticket(department, track):
    # Keep the chosen department so chat can still retrieve its public handbook.
    return {"supported": False, "code": "audit_department_scope", "department": department, "track": track,
            "status": "지원 대상 외", "rules": [], "issues": [], "pages": []}


def blocked_department(audit):
    if not audit:
        return ""
    department = audit.get("department") or (audit.get("audit_trace") or {}).get("department")
    if audit.get("supported") is False or department and not is_cse(department):
        return department or "학과 미확인"
    if audit.get("source_document") == "university-2026" and not department:
        return "학과 미확인"
    return ""


def declared_major(knowledge, question):
    q = norm(question)
    # A course/major being looked up, or a friend's department, is not an identity.
    for clause in re.split(r"[,;.!?。]|(?:인데요?|이고|이고요|이고나는|말고)", question):
        clausestr = norm(clause)
        if RELATIVE.search(clausestr):
            continue
        names = departments(knowledge, clause)
        if len(names) != 1:
            continue
        name = names[0]
        tokens = [norm(name), *(("컴공",) if is_cse(name) else ())]
        for token in tokens:
            if (re.search(r"(?:저는|나는|제가|제주전공은|제소속은|내주전공은)" + re.escape(token) + r"(?:학생|재학|소속|전공생|학번|\d{2,4}학번|다녀|이에요|예요|입니다|$)", clausestr)
                or re.search(re.escape(token) + r"(?:학생|전공생|재학생|소속|재학중)(?:인|이|인데|으로|입니다|예요|이라|$)", clausestr)
                or clausestr == token and re.search(r"인데|이고", q)):
                return name
    return ""


def public_part(question):
    """Recover the *published* part of a mixed question without passing personal values to the writer."""
    q = norm(question)
    if re.search(r"(?:학과의?|우리과의?|편람의?)졸업(?:학점)?기준|졸업기준(?:은|도|과)|(?:학과|학칙)기준(?:도|은)", q):
        return "졸업 총학점 기준"
    if re.search(r"(?:과목|수업)(?:에배정|자체|의편성)|편성(?:학점|학년|학기)", q):
        return "course"
    return ""


def public_record_rule(question):
    q=norm(question)
    waiver_policy=(re.search("면제",q) and re.search("자동|면제만|면제자체",q) and re.search("학점|성적표",q)
                   and not re.search("첨부|올린|제출한|제성적표|내성적표|부족분|졸업판정",q))
    return bool(waiver_policy or "기본이수" in q and re.search("교직|교과교육",q) and re.search("인정|산입|분류",q)
                and not VERDICT.search(q) and not re.search("첨부|파일|부족분|이수여부|대신판정",q))


def explicit_public_clause(question):
    """A negated private preamble can be dropped only when a separate public question survives."""
    parts=re.split(r"(?:아니(?:고요?|라(?:서)?)|않(?:고요?|습니다))\s*[,.。]?\s*",question,maxsplit=1)
    if len(parts)!=2:return question
    before,after=parts
    if (RELATIVE.search(norm(before)) and re.search("성적|점수|기록|이수내역",norm(before))
            and re.search("보려|보는|조회|확인|열람|알려",norm(before))
            and re.search("학칙|편람|(?:졸업)?논문|교육과정|공식기준",norm(after))):
        return after.strip()
    return question


def personal_request(question, attached=False):
    q = norm(question)
    if cohort_comparison(question):return False
    if not attached and (public_record_rule(question) or illustrative_shortfall(question)):return False
    if not attached:
        # A question about what is left to take depends on the student's completed courses.
        # An explicitly named curriculum area can instead be answered from public rules.
        if (re.search(r"(?:과목|수업|무엇|뭘|뭐)(?:을|를)?(?:더|추가로)(?:들어야|이수해야|수강해야)",q)
                and not re.search(r"영역|교양|전필|전선|전공필수|전공선택|규정|편람",q)):
            return True
        own_record=re.search(r"(?:내|제|본인|제가올린|첨부한|올린|제출한)(?:성적표|이수내역|엑셀|파일|졸업여부|판정결과)",q)
        asks_for_degree=re.search(r"졸업.{0,6}(?:가능|할수|되는지|되나요|확정해|판정해)|내(?:졸업|판정)해",q)
        example=re.search(r"일반학생이|어떤학생이|예를들|가정하|시험삼아|했다면|받았다면|채웠을때",q)
        table_or_rule=re.search(r"경과조치|본표기준|표기준|pdf기준|판정기준|중복(?:산입|인정)|한번더쓸|만으로.{0,15}(?:갈음|대신|대체)",q)
        if not own_record and (table_or_rule or example) and (not asks_for_degree or example and not OWN.search(q)):
            return False
    # A published distribution rule can be explained with a student's example
    # without consulting an individual record or deciding overall eligibility.
    if (not attached and re.search("균형교양|균교",q) and "영역" in q
            and not (RECORD.search(q) or re.search("졸업|개인판정|판정해",q))):
        return False
    if PUBLIC_ONLY.search(q) and not re.search(r"다시(?:제|내)파일|(?:개인|성적표에서취득).{0,25}(?:함께|각각|나눠)", q):
        return False
    if (re.search("편람|규정|일반기준|최소학점|몇학점이?필요",q)
            and not (RECORD.search(q) or EARNED.search(q) or re.search("개인|판정해|내부족|제부족",q))):
        return False
    if RECORD.search(q):
        if re.search(r"(?:없이도?|없어도|필요한가|올려야).{0,20}(?:열람|규정|편람|기준|물어)", q):
            return False
        return bool(attached or OWN.search(q) or EARNED.search(q) or VERDICT.search(q) or re.search("첨부|올리|올린|올렸|제출|판정",q))
    if VERDICT.search(q) and (OWN.search(q) or EARNED.search(q) or attached or re.search(r"\d+(?:\.\d+)?학점|학생인데|학과인데|전공인데|나졸업|저졸업|판정해",q)):
        return True
    return bool(attached and re.search(r"이번(?:결과|과목)|취득학점|인정된|인정받|내역|내목록|제기록", q))


def required_record_inputs(question, department="", previous=""):
    known={}
    # Only reuse the preceding student-supplied profile in a pending audit clarification.
    for message in (previous,question):
        year=re.search(r"(?<!\d)(20\d\d|\d\d)\s*학번",message)
        if year:known["입학년도"]=2000+int(year[1]) if len(year[1])==2 else int(year[1])
        text=norm(message)
        tracks=[name for name in TRACKS if name in text]
        if tracks:
            uncertain=any(re.search(re.escape(name)+r"(?:인지|일지|이?아니|이?아닌|이?맞는지)",text) for name in tracks)
            if len(tracks)==1 and not uncertain:
                known["이수유형"]=tracks[0]
            else:
                known.pop("이수유형",None)
    if department:known["학과"]=department
    missing=[key for key in ("학과","입학년도","이수유형","본인 이수내역") if key not in known]
    return {"학생이 제공한 정보":known,"추가로 필요한 정보":missing}


def scope_decision(knowledge, question, audit, history):
    blocked = blocked_department(audit)
    last = history[-1] if history else {}
    historical=getattr(getattr(knowledge,"university",None),"historical_credits",None)
    if not audit and historical and historical.plan(question,last.get("resolved") or last.get("q","")):return None
    own = declared_major(knowledge, question)
    pending = last.get("pending") == MAJOR
    names = departments(knowledge, question)
    q = norm(question)
    short_major = pending and len(names) == 1 and len(q) <= len(norm(names[0])) + 7
    if short_major:
        own = names[0]
    personal = personal_request(question, bool(audit))
    continuation = (last.get("audit_scope") and not PUBLIC_ONLY.search(q) and not names
                    and len(q) < 35 and DEPENDENT.search(q) and not re.search("과목|수업|편람|규정|기준|학수번호",q))
    if not (personal or continuation or short_major):
        return None
    previous_major = next((m for t in reversed(history) if (m := declared_major(knowledge,t["q"]))), "")
    if not previous_major and continuation:
        previous_major = last.get("audit_scope") or ""
    department = blocked or own or (CSE if audit else previous_major)
    if not department and len(names) == 1 and not RELATIVE.search(q):
        department = names[0]
    if department and not is_cse(department):
        return {"처리": SCOPE, "신청 학과": department, "개인 판정 지원": CSE, "일반 조회": PUBLIC}
    if not audit:
        if not department:
            return {"처리": SCOPE, "추가 확인": MAJOR, "개인 판정 지원": CSE, "일반 조회": PUBLIC,
                    **required_record_inputs(question)}
        if short_major:
            return {"처리":"개인 졸업판정 입력 부족",**required_record_inputs(question,department,last["q"])}
    return None
