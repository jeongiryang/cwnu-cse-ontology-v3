"""Blind question construction from the original PDF table cells, outside the application."""
from collections import Counter, defaultdict
import gzip
import hashlib
import json
from pathlib import Path
import random
import re
import unicodedata

ROOT = Path(__file__).resolve().parents[2]
OUT = Path(__file__).resolve().parent
RNG = random.Random(261124737)


def norm(text):
    return re.sub(r"[\W_]+", "", unicodedata.normalize("NFKC", text).casefold())


def cell(text):
    return " ".join(text.split()).strip("※* ")


def grid(table):
    return {(r, c): text for r, c, end_r, end_c, text in table["cells"]}


def archived_questions():
    with gzip.open(ROOT / "reports/history-replay/manifest.json.gz", "rt", encoding="utf8") as f:
        rows = json.load(f)
    for file in (ROOT / "evaluation/university").glob("*.json"):
        items = json.loads(file.read_bytes())
        if isinstance(items, list):
            rows.extend(i for i in items if isinstance(i, dict) and "question" in i)
    previous = {t for i in rows for t in (i["question"], i.get("primer","")) if t}
    # Include dialogue sets with nested turns and previously recorded benchmark/review answers' questions.
    for directory in (ROOT/"evaluation", ROOT/"reports"):
        for file in directory.rglob("*"):
            if OUT in file.parents or file.suffix not in (".json", ".jsonl", ".gz"):
                continue
            if file.suffix == ".gz" and not file.name.endswith(".json.gz"):
                continue
            if file.stat().st_size > 25_000_000:
                continue
            def read_value(obj):
                if isinstance(obj, dict):
                    for k, v in obj.items():
                        if k in ("question", "primer", "previous_question", "q", "질문") and isinstance(v, str):
                            previous.add(v)
                        elif isinstance(v,(dict,list)):
                            read_value(v)
                elif isinstance(obj,list):
                    for v in obj:
                        read_value(v)
            op = gzip.open if file.suffix == ".gz" else open
            with op(file, "rt", encoding="utf-8-sig") as fh:
                if file.suffix == ".jsonl":
                    for line in fh:
                        if line.strip(): read_value(json.loads(line))
                else:
                    read_value(json.load(fh))
    return previous


class Bank:
    def __init__(self, previous):
        self.previous = {norm(q) for q in previous}
        self.old_text = "\n".join(self.previous)
        self.questions, self.conditions, self.cases = set(), set(), []

    def add(self, group, scenario, question, answer, pages, source, fixture=None, primer=""):
        normalized = norm(question)
        condition = json.dumps([scenario, source, fixture], ensure_ascii=False, sort_keys=True)
        if normalized in self.previous or normalized in self.questions or condition in self.conditions:
            raise ValueError(("duplicate", question, condition))
        self.questions.add(normalized)
        self.conditions.add(condition)
        key = hashlib.sha256("\0".join([question, fixture or "", primer]).encode()).hexdigest()[:20]
        self.cases.append(dict(key=key, question=question, primer=primer, expected=answer,
                               fixture=fixture, pages=sorted(set(pages)), category=group,
                               scenario=scenario, source_key=source))


def regular_courses(raw, bank):
    pools = defaultdict(list)
    for department, rows in raw.items():
        name_counts = Counter(norm(r[1]) for r in rows)
        code_counts = Counter(r[0] for r in rows)
        for row in rows:
            code, name, english, credit, category, year, term, page = row
            name, english = cell(name), cell(english)
            if not (name and english and 0 <= credit <= 8 and year in "123456" and term in ("1","2")
                    and category in ("전공필수","전공선택","전공기초","교직필수","기본이수")):
                continue
            if norm(code) in bank.old_text or norm(name) in bank.old_text or len(norm(name)) < 3:
                continue
            if code_counts[code] != 1 or name_counts[norm(row[1])] != 1:
                continue
            pools[department].append((code,name,english,credit,category,year,term,page))
    for rows in pools.values(): RNG.shuffle(rows)
    return pools


def teaching_pair(bank, dep, a, b, op, conversation):
    ca,na,ea,ha,ka,ya,ta,pa = a
    cb,nb,eb,hb,kb,yb,tb,pb = b
    if conversation:
        primer = f"{dep} 편람에서 {ca}랑 {cb} 두 과목명을 순서대로 찾아 줄래요?"
        prompts = [
            ("앞에서 두 번째로 짚은 수업만 영문으로 이력서에 쓰려고요. 영문명과 학수번호를 같이 적어 주세요.", f"{nb}({cb})의 영문명은 {eb}."),
            ("처음 것과 뒤의 것을 모두 이수하면 몇 학점인지, 과목별로도 나눠 줄래요?", f"{na} {ha}학점, {nb} {hb}학점, 합계 {ha+hb}학점."),
            ("방금 두 수업 중 처음 것을 기준으로, 나중에 말한 수업이 같은 학년 같은 학기에 편성됐는지도 궁금해요.", f"{na} {ya}학년 {ta}학기, {nb} {yb}학년 {tb}학기. 학년·학기가 {'같다' if (ya,ta)==(yb,tb) else '다르다'}."),
            ("뒤쪽 수업을 전필로 써 놨는데 그 분류가 맞나? 앞쪽 수업의 구분도 옆에 써 줘요.", f"{nb}는 {kb}, {na}는 {ka}."),
            ("아, 처음 과목 말고 두 번째 걸 말한 거였어요. 공문에 들어갈 국문명·영문명 둘 다 부탁해요.", f"{nb}, {eb}."),
            ("그 두 과목을 각 한 번 듣는 계획이에요. 앞 과목을 빼면 편성학점 합이 얼마에서 얼마로 바뀔까요?", f"합계 {ha+hb}학점에서 {hb}학점으로 바뀐다. 빠지는 {na}는 {ha}학점."),
        ]
        follow, ref = prompts[op % len(prompts)]
        # The student supplies an ordinary identifying detail in the scored turn as well as a reference.
        cue = [f"{dep}에서 {ca}부터 얘기했던 계획서요. ",f"{ca}랑 같이 보던 표에서요. ",f"{dep}에서 {cb} 적었던 거요. "][op % 3]
        bank.add("대화 맥락", "두 과목 후속 "+str(op%len(prompts)), cue+follow, ref,[pa,pb],[dep,ca,cb],primer=primer)
        return
    middle = "같습니다" if (ya,ta)==(yb,tb) else "다릅니다"
    prompts = [
        (f"{dep}에서 {na}하고 {nb}를 같이 이수한 걸로 계획서를 쓰는데, 두 과목의 학점 칸과 합계 칸에 각각 얼마를 쓸까요?",f"{na} {ha}, {nb} {hb}, 합계 {ha+hb}학점."),
        (f"학기 계획표에 {dep} {ca}는 {yb}학년 {tb}학기로 옮겨 적었어요. {cb}하고 편성 시점이 정말 같나요?",f"{ca} {ya}학년 {ta}학기, {cb} {yb}학년 {tb}학기로 편성 시점은 {middle}."),
        (f"{dep} 『{na}』와 『{nb}』를 전필 묶음에 넣을지 고민이에요. 두 강좌의 실제 이수구분을 순서대로 알려 주세요.",f"{na} {ka}, {nb} {kb}."),
        (f"교환대학에 {dep} {ca}는 영문 과목명으로, {cb}는 국문 과목명으로 보내래요. 빈 두 칸에 뭐라고 적죠?",f"{ca}는 {ea}, {cb}는 {nb}."),
        (f"{dep}에서 {na}를 먼저 신청했어요. {nb}로 바꾸면 편성학점은 얼마에서 얼마로, 몇 학점 달라지나요?",f"{ha}학점에서 {hb}학점. 차이는 {abs(ha-hb)}학점."),
        (f"친구가 {dep} {ca}랑 {cb}는 한 수업의 두 번호라는데요. 각 번호가 가리키는 정식 과목명은 뭔가요?",f"{ca}는 {na}, {cb}는 {nb}로 서로 다른 과목."),
        (f"{dep} {na}는 수강신청용 번호가 필요하고 {nb}는 몇 학년 때 듣는지 필요해요. 메모 두 곳을 채워주세요.",f"{na} 학수번호 {ca}. {nb} {yb}학년 편성."),
        (f"인정 서류에 {dep} {ca}의 영문명과 이수구분을 함께 써야 해요. 영문명을 번역하지 말고 편람 표기를 옮겨 줄 수 있어요?",f"{ea}, {ka}."),
        (f"{dep} {cb}의 학점·학수번호·정식 이름을 한 줄로 옮겨 적고 싶어요. 수강신청 화면을 닫아서요.",f"{hb}학점, {cb}, {nb}."),
        (f"{dep} 시간표에서 {na}와 {nb}의 개설학기 숫자를 각각 적어 뒀는데 뒤바뀐 듯해요. 학년까지 붙여 확인해 주세요.",f"{na} {ya}학년 {ta}학기, {nb} {yb}학년 {tb}학기."),
    ]
    q, ref = prompts[op % len(prompts)]
    only = op % len(prompts)
    codes, pages = ([ca],[pa]) if only==7 else ([cb],[pb]) if only==8 else ([ca,cb],[pa,pb])
    bank.add("학과 편성표", "계획서 대조 "+str(only), q, ref, pages, [dep,*codes])


def course_cases(bank, raw):
    pools = regular_courses(raw, bank)
    departments=list(pools)
    RNG.shuffle(departments)
    for i in range(500):
        active=[d for d in departments if len(pools[d]) >= 2]
        if not active: raise ValueError("Insufficient entirely unused PDF course pairs")
        dep=active[i % len(active)]
        a,b=pools[dep].pop(),pools[dep].pop()
        teaching_pair(bank,dep,a,b,i if i<350 else i-350,i>=350)
