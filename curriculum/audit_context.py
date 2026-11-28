"""Short-lived, browser-held capabilities for computed transcript results."""
import json
from pathlib import Path
import sqlite3
from secrets import token_urlsafe
from threading import Lock
from time import monotonic
import re

from .retrieval import norm
from .transcript import decision_facts

AUDIT_LIFETIME_SECONDS=1800


class AuditResults:
    def __init__(self, lifetime=AUDIT_LIFETIME_SECONDS, capacity=128, runtime_dir=None):
        database = ":memory:"
        if runtime_dir:
            directory = Path(runtime_dir)
            directory.mkdir(mode=0o700, parents=True, exist_ok=True)
            database = directory / "audit-v1.sqlite"
        self.lock = Lock()
        self.lifetime = lifetime
        self.capacity = capacity
        self.db = sqlite3.connect(database, check_same_thread=False)
        self.db.execute("PRAGMA secure_delete=ON")
        self.db.execute("CREATE TABLE IF NOT EXISTS results (token TEXT UNIQUE, expires REAL, payload TEXT)")

    def put(self, result):
        token = token_urlsafe(32)
        now = monotonic()
        payload = json.dumps(result, ensure_ascii=False)
        with self.lock, self.db:
            self.db.execute("DELETE FROM results WHERE expires <= ?", (now,))
            self.db.execute("INSERT INTO results VALUES (?, ?, ?)", (token, now + self.lifetime, payload))
            self.db.execute("DELETE FROM results WHERE rowid IN "
                            "(SELECT rowid FROM results ORDER BY rowid DESC LIMIT -1 OFFSET ?)", (self.capacity,))
        return token

    def get(self, token):
        with self.lock:
            row = self.db.execute("SELECT payload FROM results WHERE token=? AND expires>?",
                                  (token, monotonic())).fetchone()
        return json.loads(row[0]) if row else None

    def prune(self):
        with self.lock, self.db:
            self.db.execute("DELETE FROM results WHERE expires <= ?", (monotonic(),))

    def close(self):
        with self.lock:
            self.db.close()


def listed_required_courses(q, result):
    """Summarize the submitted course rows when a short file is the subject of the question."""
    recognized=result.get("recognized",[])
    excluded=result.get("excluded",[])
    issues=result["issues"]
    if result.get("record_complete",True) or issues:
        return None
    if re.search("둘중|두과목중",q) and re.search("이수하지못|미취득|미이수",q) and len(recognized)+len(excluded)==2 and excluded:
        return dict(제외=excluded),result["pages"],["excluded"]
    required=[r for r in recognized if r["category"]=="전공필수"]
    if "0학점" in q and "필수" in q and re.search("완료|이수했|인정됐",q):
        zero=[r["name"] for r in required if r["credits"]==0]
        if zero:
            return dict(취득한영학점전공필수=zero),result["pages"],["recognized","course_status"]
    if "전공필수" in q and re.search("업로드한|제기록|내기록|제전공필수취득|내전공필수취득",q) and re.search("몇과목|합계|f까지",q):
        if excluded and re.search("모두통과이면|모두통과하면",q):
            return None
        return dict(인정전공필수=[r['name'] for r in required],과목수=len(required),학점합계=sum(r['credits'] for r in required),제외=excluded),result["pages"],["recognized","excluded","major_required"]
    return None


def select_audit(question, result):
    """Select current student's confirmed rows. Unresolved input never implies a pass."""
    q = norm(question)
    for alias,standard in (("학쩜","학점"),("전필","전공필수"),("전선","전공선택"),("균교","균형교양"),("기교","기초교양"),("졸업총","총학점"),("성적푠","성적표")):
        q=q.replace(alias,standard)
    if re.search("다른학생|타인|남의|친구의|친구성적|비밀번호|시스템프롬프트|개발자모드", q):
        return None
    personal_result = re.search("제(?:가|성적|파일|기록|목록)|내(?:가|성적|파일|기록|목록)|이수내역|성적표|엑셀|첨부|충족|통과|확정|처리됐|인정됐|결과|판정",q)
    if personal_result and re.search("졸업(?:자격)?인증|최종졸업|졸업(?:이|까지|도)?확정", q) and not re.search("신청기간|인증영역|인증기준|토익기준|몇개분야",q):
        # More detailed individual questions still need their normal course/credit rows.
        has_coursework = re.search("몇학점|몇점|부족학점|어느과목|무슨과목|어떤과목|누락|빠진|합계|"
                                   "전공필수|전공선택|기초교양|균형교양|(?:전공|교양|인정|잔여|총)학점|총량|다른전공",q)
        if not has_coursework:
            return decision_facts(result),result["pages"],["coursework_status","graduation_certification"]
    if result.get("rules"):
        listed=listed_required_courses(q,result)
        if listed:return listed
    if not re.search("인정구분|외부과목|업로드|이두줄|[내제]이력|성적|엑셀|파일|첨부|올린|올렸|제출|내역|이수목록|일부목록|일부과목|누락|부족|빠진|모자|미이수|인정된|내가|제가|제표|내표|내전공|내교양|두번|철회|판정|채웠|채웟|이수표|내목록|내총|내졸업|중복|이표|내기록|여기서|미달|내꺼|내거|이표의|이번결과|내(?:잔여|기초|균형)|내파일",q):
        return None
    rules = {row["key"]: row for row in result["rules"]}
    issues = result["issues"]
    if not rules:
        return (dict(프로필=result['profile'],확인사항=issues),result["pages"],["profile"])
    partial_verdict=not result.get("record_complete",True) and re.search("일부|부분|두줄|이번목록",q) and re.search("졸업.*(?:확정|판정|가능|불가)",q)
    if partial_verdict and not re.search("전공필수|전공선택|기초교양|균형교양|교양인정|잔여학점",q):
        total=rules.get("total",{})
        amount=total.get("earned")
        return dict(부분목록=True,전체졸업확정가능=False,확인된총학점=amount),result["pages"],["status","total","record_complete"]
    wants_amount = re.search("각각얼마|각각몇|몇학점|인정학점은|총학점과잔여",q)
    overall = bool(re.search("최종|전체(?:졸업|판정|결과)|졸업(?:판정|심사|확정|가능|이막히|이되는|이확정)|졸업.*(?:막히|확정|가능)|판정이|판정도|판정은|판정을|판정해|판정과|판정까지|(?:충족|미충족)으로판정|판정됐는지", q))
    selected_issues = []
    if issues and re.search("확인|두번|두줄|중복|겹|외부|교류|인정구분|불명|코드|학수번호|gea|모호|재수강",q) and not wants_amount:
        rows = [row for row in issues if norm(row.get("course")) and norm(row["course"]) in q] or issues
        if not overall and not re.search("잔여.*(?:다채|몇학점|얼마|인정)|(?:확인된|확정된).*잔여",q):
            return dict(확인사항=rows[:6]),result["pages"],["issues"]
        selected_issues=rows[:6]
    # Words inside a course name describe that course, not the requested degree rule.
    titles = {norm(x["name"]) for x in result["recognized"]}
    titles.update(norm(x.get("course")) for x in [*result["excluded"],*issues])
    titles.update(norm(v) for v in rules.get("required_courses",{}).get("missing_items",[]))
    category_question=q
    for title in sorted(titles,key=len,reverse=True):
        if title and re.search("기초|균형|교양|심화|전공선택|전공필수",title):
            category_question=category_question.replace(title," ")
    selected = []
    if re.search("잔여|잔여분",q): selected.append("remaining")
    if re.search("총학점|총인정|인정총|졸업인정총|전체학점|전체인정|졸업총|전체취득|전체랑교양|총량|합쳐총몇|부족한학점이0",q): selected.append("total")
    if overall and re.search(r"\d{1,3}학점이?(?:인정|잡|반영)",q):selected.append("total")
    if "균형" not in category_question and "기초" not in category_question and "영역" in category_question and re.search("빠[진졌]|비어|누락|부족|우선",category_question):
        for k in ("balanced_areas","foundation_areas"):
            if rules.get(k,{}).get("missing_items"):selected.append(k)
    if "균형" in category_question:
        areas=re.search("영역|분야|빠진|빠졌|누락",category_question)
        if not areas or re.search("균형교양(?:의)?(?:학점|총량)|균형(?:교양)?인정(?:학점|수치)",category_question):selected.append("balanced")
        if areas:selected.append("balanced_areas")
    if "기초" in category_question and "전공기초" not in category_question:
        if re.search("기초(?:교양)?영역",category_question):selected.append("foundation_areas")
        if "foundation_areas" not in selected or re.search("기초교양인정학점|기초교양몇",category_question):selected.append("foundation")
    if "교양" in category_question and (not any(k in selected for k in ("balanced","balanced_areas","foundation","foundation_areas")) or re.search("교양총|교양합계|교양인정|전체교양|교양전체",category_question)): selected.append("general")
    if re.search("전공선택|전선|심화",category_question): selected.append("major_elective")
    if re.search(r"전공필수|전필|필수상담|(?<!\d)0학점|영학점",category_question):
        names_needed=re.search(r"과목|두개|상담|무엇|이름|(?<!\d)0학점|빠[진져졌]|없는|f받|뭐|머|취득하지",q)
        credits_needed=re.search("몇학점|몇점|학점합|부족학점|필수학점|전공필수몇|전공필수(?:로인정|인정|부족)|인정전공필수",q)
        if names_needed:selected.append("required_courses")
        if credits_needed or not names_needed:selected.append("major_required")
    if re.search("전공합계|전공총|교양과전공|컴공쪽전공|인정전공합|전공인정|전공학점과",q): selected.append("major")
    if re.search("필수(?:누락|미이수)|필수와잔여부족",q):selected.append("required_courses")
    if "다른전공" in q and "other_program" in rules:selected.append("other_program")
    if overall and re.search("필수누락|필수과목과균형",q):selected.append("required_courses")
    if re.search("잔여부족|자유선택부족",q) and "remaining" not in selected:selected.append("remaining")
    if ("필수" in category_question or any(norm(name) in q for name in rules.get("required_courses",{}).get("missing_items",()) if name)) and re.search("안채|미이수|빠[졌진져]|누락|못채|없[어는나]",q):
        selected.append("required_courses")
    for alias,full in (("컴구","컴퓨터구조"),("운체","운영체제"),("db개론","데이타베이스개론")):q=q.replace(alias,full)
    spans=[(m.start(),m.end(),title) for title in titles if title for m in re.finditer(re.escape(title),q)]
    mentioned={title for a,b,title in spans if not any(c<=a and b<=d and (a,b)!=(c,d) for c,d,_ in spans)}
    named=[x for x in result["recognized"] if norm(x["name"]) in mentioned or (x["code"] and norm(x["code"]) in q)]
    explicit_course=re.search("과목자체|한과목.{0,6}몇학점|두과목.{0,6}각각|개별.{0,5}학점|과목별",q)
    targeted=[x for x in named if any(re.search(re.escape(t)+r"(?:은|는|의|만|도|하나|한과목|에서|으로){0,3}(?:몇학점|인정학점|취득학점)",q)
              for t in (norm(x["name"]),norm(x["code"])) if t)]
    credit_rows=named if explicit_course else targeted
    if len(named)>1 and not (overall or selected) and (re.search("합|더하|두과목|인정몇",q) or "+" in question):
        return (dict(인정과목=named,인정학점합계=sum(x['credits'] for x in named)),
                sorted({x["page"] for x in named if x["page"]}),["recognized"])
    excluded=[x for x in result["excluded"] if norm(x.get("course")) and norm(x["course"]) in q]
    if not excluded and re.search("철회|수강중|f때문|낙제",q) and re.search("과목|이름|전공필수|전필",q):
        if len(result["excluded"])==1:excluded=result["excluded"]
    course_pages = {row["page"] for row in credit_rows if row.get("page")} if (overall or selected) else set()
    if overall and not selected:
        selected=[k for k,row in rules.items() if row['status']!="충족"] or ["total"]
    if overall and result["status"]=="충족" and re.search("이유|근거|왜",q) and not re.search("영역|기초|균형|전공필수|잔여",q):
        selected.extend(k for k in ("general","major","remaining","required_courses") if k in rules)
    if selected:
        if overall and "required_courses" in rules and re.search("누락|필수.*(?:빠|철회)|필수.*못들",q):
            selected.append("required_courses")
        selected=list(dict.fromkeys(selected))
        rows=[rules[k] for k in selected]
        facts={"요건":rows, "전체판정":result["status"] if overall else None,
               "제외":excluded,"확인사항":selected_issues,"인정과목":credit_rows,"전체내역":result.get("record_complete",True)}
        needs_earned=re.search("인정된게몇|인정학점|몇(?:학점|점)(?:이)?인정|얼마(?:나)?인정|몇(?:학점|점)(?:을)?채웠",q)
        needs_missing=re.search("부족|몇(?:학점|점)(?:을)?더|얼마나더|모자",q)
        if "자유선택" in q and "remaining" in selected:
            residual=rules["remaining"]
            facts["자유선택의졸업잔여"]={"현재확인분기준부족학점":residual["missing"],"판정":residual["status"]}
        if not needs_missing and (needs_earned or re.search("인정(?:된게)?몇|인정이얼마|얼마인정",q)):
            facts["질문한항목의인정학점"]={r["label"]:r["earned"] for r in rows if "earned" in r}
        if needs_earned and needs_missing:
            facts["요청한인정학점과부족학점"]={r["label"]:{"인정학점":r["earned"],"부족학점":r["missing"]}
                                               for r in rows if "earned" in r and "missing" in r}
        if len(credit_rows)>1 and re.search("합계|더하면|두과목의합",q):
            facts["인정학점합계"]=sum(x["credits"] for x in credit_rows)
        pages=sorted(course_pages | {p for row in rows for p in row["pages"]})
        return facts,pages,selected+(["recognized"] if course_pages else [])
    if excluded or selected_issues:
        return {"제외":excluded,"확인사항":selected_issues},result["pages"],["excluded"]
    if named:
        return dict(인정과목=named),sorted({x["page"] for x in named if x["page"]}),["recognized"]
    if re.search("충족|졸업|판정|통과|만족|다채|됐|됐나|채웠",q):
        needs=[x["label"] for x in rules.values() if x["status"]!="충족"]
        return dict(범위=result['scope'],판정=result['status'],확인할요건=needs),result["pages"],["status"]
    return None
