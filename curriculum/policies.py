"""Resolve the applicability of published interview policies before projecting PDF columns."""
import json
import re
from functools import lru_cache
from pathlib import Path

from .distilled import Answer, canonical, course_rows


@lru_cache(maxsize=1)
def interview_index():
    path = Path(__file__).resolve().parents[1] / "data" / "interview-policies.json"
    return {item["id"]: item for item in json.loads(path.read_text(encoding="utf8"))}


def cited(keys, rows=(), prefix="", fields=()):
    policies = [interview_index()[key] for key in keys]
    body = " ".join(filter(None, [prefix, *(p["text"] for p in policies)]))
    return Answer(body, list(rows), list(fields), route="policy",
                  interview_ids=tuple(dict.fromkeys(ref for p in policies for ref in p["references"])))


def applicability(knowledge, question):
    # Interview headings can supply the subject without being the operation the student asks for.
    q = canonical(question)
    explicit = re.sub(r"^\s*\[[^\]]+\]\s*", "", question)
    ask = canonical(explicit.rsplit(" / ", 1)[-1])
    rules = knowledge.rules
    transitions = [r for r in rules if r["kind"] == "TransitionProvision"]
    exceptions = [r for r in rules if r["kind"] == "RequirementException" and "편입" in r["text"]]
    curriculum = bool(re.search("교육과정|학번|졸업요건|졸업기준|적용과정|커리큘럼", q))
    if "복학" in q and "재입학" in q and re.search("과정|연도|학번",ask):
        return cited(["returning","readmission"])
    if re.search("전과|편입",q) and "3학년" in q and re.search("적용|누가|사례",q):
        extra=interview_index()["cohort"]
        referral=re.search(r"(20\d{2})년에\s*3학년",extra["text"])
        if referral and referral[1] in q and re.search("신입|1학년|처음들어",q):
            return cited(["cohort"],prefix="제시한 경우에는 3학년으로 전과·편입하는 학생이 해당합니다.")
    if re.search("없어진|폐지|사라진",q) and "전공필수" in q and re.search("대체|다른수업|다른과목",q):
        return cited(["replacements","required_substitution"])
    if "상담" in q and re.search("횟수|몇번|매학기",q) and re.search(r"(?:2026|26학번)|현재",q) and not re.search(r"20(?:0\d|1\d|2[0-4])",q):
        return cited(["counseling"])
    if "직장" in q and re.search("일반컴공|컴공일반|일반컴퓨터공학",q) and "교양" in q and not re.search(r"20(?:0\d|1\d|2[0-5])",q):
        track=next(r for r in rules if r["kind"]=="CurriculumTrack" and r["degree_track"]=="단일전공")
        return cited(["exceptions"],[track],f"2026 과정 일반 컴퓨터공학과의 교양 최소는 {track['general_total_credits']}학점입니다.")
    # A student's graduation cohort and the term used to look up an offering are separate scopes.
    term_table = re.search("편성표|개설표|과목표|개설목록|수강목록", ask)
    attending = re.search("이수|수강|듣|들으|들을|수업|개설", ask)
    if (term_table and attending and re.search("어느학기|어떤학기|이번학기|수강학기|예전학번|이전학번|과거학번",ask)
            and (re.search("학번|복학|입학|교육과정적용",ask) or not course_rows(knowledge,explicit))):
        return cited(["enrollment"])
    if re.search("재입학",q) and re.search("과정|학번|졸업요건",ask):
        return cited(["readmission"])
    if curriculum:
        if re.search("복학|복학생", ask) and not re.search("수강신청일|등록금", ask):
            return cited(["returning"])
        if "재입학" in q or re.search("선택적용|골라|바꿀|변경.*선택|선택.*교육과정", q):
            return cited(["readmission"])
        if "확정" in ask or "최종본" in ask:
            return cited(["final"])
        if re.search("전과|편입", q) and re.search("적용|같은|졸업요건|어느.*과정", ask):
            return cited(["returning","cohort"], exceptions,
                         "편입생은 교양 이수 의무가 없습니다. 개인 판정에는 편입 연도와 학년을 확인해야 합니다." if "편입" in q else "")
        if re.search("이전|기존|예전|옛|과거", q) and "과목" in ask and re.search("이수|수강|들을", ask):
            return cited(["enrollment"])
        if "재학생" in ask and re.search("적용|바뀌|전환", ask):
            return cited(["continuing","readmission"])
        if re.search("적용대상|누구에게적용|누가적용|누가대상", ask) and "2026" in q:
            return cited(["cohort"])
        if re.search("2025|25학번",q) and re.search("졸업요건|졸업기준|전체요건",ask):
            return cited(["continuing"], transitions,
                         "이 2026 발췌본으로는 2025학번의 전체 졸업요건을 확정할 수 없습니다. 2025 적용 교육과정을 확인해야 합니다.")
    if re.search("폐지|폐강|없어진|사라진", q) and re.search("대체|동일교과", q):
        return cited(["replacements"])
    if all(word in ask for word in ("대체","경과","예외")):
        return cited(["separate"], transitions)
    if "2026" in q and "경과조치" in ask and not re.search("과목|이전|기존|다른학번",ask):
        return cited(["transitions"], transitions)
    if re.search("소급",ask) and "2026" in ask and re.search("기존|이전|옛",ask):
        return cited(["transitions"], transitions)
    if re.search("중복|재수강|다시수강|재이수|동일교과", ask) and re.search("재수강|동일교과|재이수|다시수강",ask):
        return cited(["required_retake"] if "전공필수" in q else ["retake"])
    if "부전공" in q and (re.search("필수표시|부전공필수|부전공별도표시|컴퓨터공학부전공|부전공학생|부전공하는",q) or "※" in question) and "로드맵" not in q:
        flagged = [c for c in knowledge.courses if c.get("minor_required")]
        if re.search("단일전공|대체|의무|반드시|모두|전부|별도의미|꼭",ask) and not re.search("표시가있는지|표시여부",ask):
            return cited(["minor"], flagged)
        if re.search("목록|이름|코드|번호|세과목|3개|어떤과목|어느과목",ask) and not course_rows(knowledge,explicit.rsplit(" / ",1)[-1]):
            return Answer(", ".join(f"{c['course_name']}({c['course_code']})" for c in flagged)+"에 부전공 필수 표시가 있습니다.",
                          flagged, ["minor_required","course_name","course_code"],route="policy")
    if re.search("대체|대신|바꿔이수|바꾸어이수", ask) and ("전공필수" in q or "졸업논문" in q or ("필수" in ask and not re.search("부전공|교양|선수",ask))):
        required = [c for c in course_rows(knowledge,question) if c["category"]=="전공필수"]
        if required or "전공필수" in q:
            rows = course_rows(knowledge,question)
            description = ", ".join(f"{c['course_name']}({c['category']})" for c in rows if c["category"].startswith("전공"))
            if len(rows)>1 and len(required)==len(rows):
                description+=" — 각각 이수해야 합니다"
            return cited(["required_substitution"], rows, (description+". " if description else "")+"PDF에서 이 과목 간 대체 승인 근거를 확인할 수 없습니다.")
    if ("심층상담" in q or "cda0088" in q) and re.search("몇번|몇회|몇차례|한번|횟수|매학기|학기마다|최소.*번|회이상",ask) and not re.search(r"20(?:0\d|1\d|20)|경과|소급",ask):
        rows=[c for c in knowledge.courses if c["course_name"]=="심층상담"]
        return cited(["counseling"],rows,"심층상담은 0학점 전공필수입니다.")
    if re.search("교양잔여|남은교양", q) and re.search("확대|균형|기초교양|어느영역|어떤영역|어느교양|영역제한",ask):
        return cited(["general_residual"],[r for r in rules if r["kind"]=="RequirementCreditGroup" and "확대교양" in r["name"]])
    if re.search("졸업잔여|졸업.*남은학점", q) and re.search("자유선택|어떤영역|중복|두번|무슨과목|이미센.*동시|동시에잡",ask):
        return cited(["graduation_residual"])
    if "교양" in q and re.search("계약학과|야간학과|성인학습자관련학과|재직자관련학과",ask) and re.search("최소|면제|제외|의무|영역|상한",ask) and "상한" not in ask:
        minimum = next(r for r in rules if r["kind"]=="RequirementException" and "26학점" in r["text"])
        body = minimum["text"].strip("* ").removesuffix("이수")+"이수해야 합니다."
        body += " " + exceptions[0]["text"].strip("* ") + "."
        return Answer(body,[minimum]+exceptions,["minimum","area_exception"],route="policy")
    if "편입" in q and re.search("교양|네영역|4영역|네개영역",q) and re.search("면제|예외|제외|의무|안들|적용|채워",ask):
        regular = re.search("일반(?:학생|신입생|입학생)|신입생|신입학|일반입학|정상입학", ask)
        if regular and "균형" in ask:
            areas = [r for r in rules if r["kind"] == "Requirement" and r.get("category") == "균형교양"]
            names = ", ".join(r["area"] for r in areas)
            return Answer(f"편입생은 교양 이수 의무가 없습니다. 일반 신입생은 균형교양 {len(areas)}개 영역({names})에서 각각 1과목 이상 이수해야 합니다.",
                          exceptions + areas, ["area", "method"], route="policy",
                          interview_ids=tuple(dict.fromkeys(interview_index()["exceptions"]["references"] + interview_index()["balanced"]["references"])))
        return cited(["exceptions"],exceptions)
    if re.search("겹쳐|겹치|중복|동시|양쪽|둘다|두영역",ask):
        areas=[r for r in rules if r["kind"]=="Requirement" and r.get("category")=="균형교양"]
        mentioned=[r for r in areas if canonical(r["area"]) in ask]
        evidence=[c for c in course_rows(knowledge,explicit) if c.get("category")=="균형교양"]
        single=re.search("한과목|한수업|같은과목|같은수업|한강의|하나의과목|한번",ask) or len(evidence)==1
        if single and ("균형" in q or len(mentioned)>=2) and not re.search("학점.*부족|합계|영역마다.*씩",ask):
            named=" ".join(f"{c['course_name']}({c['course_code']})의 편성 영역은 {c['area']}입니다." for c in evidence)
            body="한 과목은 편성된 한 영역에서만 인정됩니다. 두 영역을 채우려면 각 영역의 과목을 따로 이수해야 합니다."
            if re.search("몇영역|몇개영역|몇가지영역",ask):
                body+=f" 균형교양은 {len(areas)}개 영역에서 각각 한 과목 이상 이수해야 합니다."
            return Answer(" ".join(filter(None,(body,named))),areas+evidence,["area","method"],route="policy",
                          interview_ids=tuple(interview_index()["balanced"]["references"]))
    if re.search("균형교양|균형.*영역|균형을네영역",q) and re.search("두영역|동시|한과목이|3학점이아니|1학점|2학점짜리",ask) and not re.search("씩|부족|합계",ask):
        groups=[r for r in rules if r["kind"]=="RequirementCreditGroup" and r["name"].startswith("균형교양")]
        return cited(["balanced"],groups,"영역 이수와 전체 학점 조건은 별개입니다. 균형교양은 합계 "+str(groups[0]["credits"])+"학점 이상이어야 합니다." if groups else "")
    return None
