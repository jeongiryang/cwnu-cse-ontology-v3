"""Match registration questions to the requested property in published handbook rows."""
import re

from .university_graph import norm


TOPIC = re.compile(r"수강(?:신청|변경|정정|취소)")
CALENDAR = re.compile(r"기간|일정|날짜|언제|며칠|마감|몇월|몇일|시작일|종료일|마지막날|첫날|[월화수목금토일]요일")
DATE = re.compile(r"\d{1,2}\s*월\s*\d{1,2}\s*일|\d{1,2}\s*[./-]\s*\d{1,2}\s*(?:[.(~부터]|까지|일)")
STEPS = re.compile(r"절차|방법|어디서|어디에서|사이트|어떻게신청")
RULE_TOPICS = {
    "원격수업": r"원격|온라인|사이버수업|비대면수업",
    "동일과목": r"동일과목|중복|같은과목|재수강",
    "대체과목": r"대체(?:과목|교과|수강)|(?:과목|교과목)대체",
    "졸업논문": r"졸업논문|최종학기",
    "수업연한초과": r"수업연한(?:을|이)?(?:초과|넘|지나)",
}
GENERAL = re.compile(r"(?:수강(?:신청|정정|변경|취소))(?:은|이|에대해|관련|규정|알려|가르쳐|줘|주세요|요|뭐야|어때|[?!.,])*")


def registration_field(question):
    q = norm(question)
    if not TOPIC.search(q) or re.search(r"신청(?:용)?번호|대행|대신(?:해|하|처리)|학수번호", q):
        return None
    if CALENDAR.search(q) and not re.search("몇학년|편성학기|실습기간", q):
        return "학기별 신청 일정"
    if STEPS.search(q):
        return "신청 절차"
    if GENERAL.fullmatch(q):
        return "편람의 수강 규정"
    if any(re.search(words, q) for words in RULE_TOPICS.values()):
        return "질문한 수강 규정"
    return None


def lookup(question, history):
    field = registration_field(question)
    if field:
        return question, field
    # A bare field refers to the immediately preceding registration turn only.
    if history and re.fullmatch(r"(?:그럼|그)?(?:기간|일정|날짜|언제|방법|절차)(?:은|는|이야|요|알려줘|[?!.])*", norm(question)):
        previous = history[-1].get("resolved") or history[-1]["q"]
        if topic := TOPIC.search(norm(previous)):
            resolved = topic[0] + " " + question
            return resolved, registration_field(resolved)
    return None


def source_ids(units):
    return [key for key, row in units.items() if TOPIC.search(norm(row["text"]))]


def plan(university, question, field, departments):
    q = norm(question)
    operation = TOPIC.search(q)[0]
    if operation == "수강변경":
        operations = ("수강변경", "수강정정")
    elif operation == "수강정정":
        operations = ("수강정정", "수강변경")
    else:
        operations = (operation,)
    keys = []
    for key in university.registration_ids:
        row = university.units[key]
        text = norm(row["text"])
        if not any(op in text for op in operations) or row["department"] and row["department"] not in departments:
            continue
        if field == "학기별 신청 일정":
            # A course's offering semester, credit limit or thesis deadline is not an application date.
            if not any(re.search(op + r".{0,22}(?:기간|일정|시작|마감|일시).{0,24}(?:" + DATE.pattern + ")", line.replace(" ", ""))
                       for line in row["text"].splitlines() for op in operations if DATE.search(line)):
                continue
        elif field == "신청 절차":
            if not any(re.search(op + r".{0,12}(?:절차|방법|접속|로그인)", text) for op in operations):
                continue
        else:
            requested = [name for name, words in RULE_TOPICS.items() if re.search(words, q)]
            if requested and not any(word in text for word in requested):
                continue
            if not requested and row["kind"] != "본문":
                continue
        keys.append(key)
    substitutions = []
    if field == "질문한 수강 규정" and "논문" in q and re.search("대체|대신", q):
        pages = {university.units[key]["page"] for key in keys if "졸업논문" in norm(university.units[key]["text"])}
        for page in sorted(pages):
            substitutions.extend(university.thesis_options.get(page, ()))
    return {"op":"registration", "subjects":departments, "field":field, "ids":list(dict.fromkeys([*keys,*substitutions])),
            "substitution_ids":substitutions}


def packet(plan, rows):
    if options:=plan.get("substitution_ids"):
        required = " ".join(row["text"] for row in rows if row["id"] not in options)
        course = re.search(r"반드시\s*([가-힣A-Za-z0-9]+?)(?:을|를)\s*수강신청",required)
        minimum = re.search(r"수업연한\s*초과자는\s*(?:반드시\s*)?(\d+)\s*학점\s*이상",required)
        alternatives = [row["text"] for row in rows if row["id"] in options]
        if course and minimum and alternatives:
            return {"제출 방법과 수강신청 의무":{"수강신청이 의무인 교과목":course[1],
                     "수강신청 시기":"졸업 최종학기" if "졸업최종학기" in norm(required) else "",
                     "수업연한 초과자 최소 신청학점":minimum[1]+"학점",
                     "제출·심사 방법에 한정되는 대체 규정":alternatives}}, rows
    if plan["field"]=="편람의 수강 규정" and rows:
        topics=[]
        for row in rows:
            title=row["text"].splitlines()[0]
            title=re.sub(r"^(?:[가-힣]\.|※|•)\s*","",title)
            topics.append({"원본PDF면":row["page"],"편람 소제목":title})
        return {"수강 규정 조회":{"요청 항목":plan["field"], "확인한 주제":topics}},rows
    return {"수강 규정 조회":{"요청 항목":plan["field"],
            "확인한 규정":[{"원본PDF면":r["page"], "규정":r["text"]} for r in rows]}}, rows
