"""Resolve handbook programmes and institution-wide rules in their own source tables."""
from collections import Counter, defaultdict
from difflib import SequenceMatcher
from math import log1p
import json
import re
import unicodedata

from .university_graph import CODE, course_title, norm
from .source_passages import SourcePassages
from .table_lookup import matched_goal_attributes
from .handbook_provisions import HandbookProvisions
from .certification_scores import column_guidance, score_column_question, score_comparison


MODULES = "다전공 및 모듈형 교육과정"
TEACHING = "교직 과정"
DEGREE = "졸업"
GENERAL = "교육과정 개요"
LIBERAL = "교양 교육과정"
OPEN = "자율전공학부"
OPTIONS = "선택 이수 과정"
EDUCATION_LABELS = ("교육목적", "교육목표", "인재상")
DEFINITION_HEADING = re.compile(r"(?m)^[ \t]*[▪◦•][ \t]*(교육\s*목적|교육\s*목표|인\s*재\s*상)[ \t]*[:：]?[ \t]*$")


def course_date_decisions(question, titles, rule):
    """Apply the two printed cutoffs to an unambiguous completion date."""
    names=titles.split()
    bounds=list(re.finditer(r"((?:19|20)\d{2})(?:\s*-\s*([12])\s*학기|학년도)\s*(까지|부터)",rule))
    dates=set(re.findall(r"(?<!\d)((?:19|20)\d{2})(?:\s*-\s*([12])\s*학기|\s*(?:학년도|년)(?:\s*([12])\s*학기)?)",question))
    if len(names)!=2 or len(bounds)!=2 or [b[3] for b in bounds]!=["까지","부터"] or len(dates)!=1:
        return []
    if names[1] not in rule[bounds[1].end():] or not re.search(r"들[은었]|이수|수강|마친",question):
        return []
    year,short_term,long_term=dates.pop()
    term=short_term or long_term
    first,last=(int(year),int(term or 1)),(int(year),int(term or 2))
    dates_text=year+"년"+(" "+term+"학기" if term else "")
    decisions=[]
    for name,bound in zip(names,bounds):
        through=bound[3]=="까지"
        cutoff=(int(bound[1]),int(bound[2] or (2 if through else 1)))
        if through and first<=cutoff<last or not through and first<cutoff<=last:
            return []
        accepted=last<=cutoff if through else first>=cutoff
        decisions.append({"교과목":name,"시기 기준":bound[0],"이수한 시기":dates_text,"시기 기준 충족":accepted})
    return decisions


def education_statements(row):
    """Read printed field/value pairs and labelled paragraphs without swallowing the next topic."""
    text = row["text"]
    if row["kind"] == "표머리":
        cells = text.split(" | ")
        if len(cells) == 2 and norm(cells[0]) in EDUCATION_LABELS and len(cells[1].split()) > 2:
            yield norm(cells[0]), cells[1].strip()
    elif row["kind"] == "본문":
        for heading in DEFINITION_HEADING.finditer(text):
            after = text[heading.end():].strip()
            paragraph = re.split(r"\n[ \t]*(?:[▪◦•]|\d+(?:[-.]\d+)*[.)][ \t]+)", after, maxsplit=1)[0]
            if paragraph:
                yield norm(heading[1]), " ".join(paragraph.split())

CHAPTER_CUES = {
    DEGREE: r"졸업(?:자격)?인증|필수인증|선택인증|실용인증|비교과.{0,25}(?:인증|마일리지|대회형|교육형|참여시간)|글로벌의사소통인증|논문.{0,10}대체|(?:논문|학점)외에.{0,10}통과|졸업(?:최종|마지막)학기.{0,12}논문|한국어능력.{0,16}졸업|(?:delf|jlpt|jpt).{0,45}(?:기준|대체|미달)|대학정보공시.{0,12}교과목|개편.{0,28}영역별졸업|주전공최소.{0,15}심화전공",
    TEACHING: r"교직(?:과정|이수|상담|표시)|교과교육영역|교원자격|교사자격|표시과목|기본이수(?:과목|영역)",
    OPTIONS: r"국제처.{0,10}(?:학기|연수|교과)|해외어학연수|군사학|학군사관후보생|청년해외인턴|취업전략센터|문화예술교육사|사회복지사.{0,3}급|평생교육사",
    OPEN: r"사림아너스|(?:자율전공|자전).{0,24}(?:배정|정원|탐색|제한|필수과목|입문목록)|(?:배정|정원).{0,20}자율전공|(?:인문|사회)계열.{0,35}배정인원",
    MODULES: r"마이크로디그리|나노디그리|모듈형교육|(?:복수|부)전공(?:학과|신청|선발|포기|필수지정)|부전공.{0,15}(?:지정한도|필수로.{0,6}학점|부전공중|전부선택)|자동으로복수전공|(?:전공필수|전필).{0,25}(?:다른쪽|한쪽)전필",
    GENERAL: r"재입학.{0,35}(?:학년|교육과정|영역별)|(?:원격(?:수업|학점)|온라인으로).{0,30}(?:승인|학점|상한)|(?:학점|승인).{0,15}원격수업|학수번호.{0,20}(?:자리|영문자|일련번호)|(?:숫자|로마자|아라비아).{0,24}(?:표기|허용)|교육과정.{0,14}(?:개편회의|편성절차)|동일과목.{0,30}타학과|입학뒤.{0,25}교육과정",
    LIBERAL: r"교양(?:교육과정)?(?:교육목적|교육목표|의목적)|교양교육.{0,12}인재",
}
TOPIC = {chapter: re.compile(pattern) for chapter, pattern in CHAPTER_CUES.items()}


def attendance_without_result(question, provisions):
    if len(provisions)!=1 or not re.search(r"응시.{0,4}만.{0,5}확인|응시.{0,9}결과.{0,4}(?:미확인|모르)",norm(question)):
        return None
    cohorts=re.findall(r"(?<!\d)(\d{4}|\d{2})\s*학번",question)
    source=provisions[0]["원문"]
    counts=re.search(r"(\d+)\s*회\s*실시\s*\((\d{4})\s*(?:년\s*)?이전\s*입학자는\s*(\d+)\s*회",source)
    outcome=re.search(r"(적격\s*통과|합격)\s*필수",source)
    if len(cohorts)!=1 or not counts or not outcome:return None
    year=int(cohorts[0])+(2000 if len(cohorts[0])==2 else 0)
    if year==int(counts[2]):return None
    number=counts[3] if year<int(counts[2]) else counts[1]
    facts={"학생의 입학년도":year,"총 실시 횟수":number+"회","요구한 결과":outcome[1],
           "응시한 회차의 결과":"미확인","추가로 필요한 횟수":"결과 확인 전 미확정","해당 조항":source}
    if re.search(r"재학\s*중",source):facts["이수 시기"]="재학 중"
    if "복학" in question and "복학자" in source:facts["질문에서 밝힌 적용 대상"]="복학자"
    return facts


def compare_completed_training(question, provisions):
    if len(provisions)!=1 or not re.search(r"각각|모두|둘\s*다|각자",question):return []
    counts=re.findall(r"(?<![\d가-힣])(\d+|한|두|세|네)\s*(?:번|회)",question)
    if len(counts)!=1:return []
    amount=int(counts[0]) if counts[0].isdecimal() else {"한":1,"두":2,"세":3,"네":4}[counts[0]]
    source=provisions[0]["원문"]
    since=re.search(r"(\d{4})\s*(?:년)?\s*입학자부터",source)
    if since:
        years=re.findall(r"(?<!\d)(\d{2}|\d{4})\s*학번",question)
        if len(years)!=1 or int(years[0])+(2000 if len(years[0])==2 else 0)<int(since[1]):return []
    checked=[]
    for group,minimum in re.findall(r"(?m)^\s*[∙•▪]\s*(.+?)\s+(\d+)\s*회\s*이상\s*이수\s*$",source):
        labels=[w for w in re.split(r"\s+및\s+|\s+|[,·]",group) if len(w)>1 and w in question]
        for label in labels:
            checked.append({"대상":label,"최소 이수 횟수":int(minimum),"질문에서 밝힌 이수 횟수":amount,
                            "앞으로 필요한 횟수":max(0,int(minimum)-amount)})
    return checked if len(checked)>1 else []


COURSE_COLUMNS = {"과목명": "과목", "교과목명": "과목", "학수번호": "학수번호",
                  "개설학과": "개설학과", "이수구분": "이수구분", "학점": "편성학점",
                  "표시과목":"표시과목","관련학과또는학부":"관련학과 또는 학부",
                  "개설학기": "개설학기", "이수학기": "개설학기","이론":"이론시수","실기":"실기시수"}
PROGRAM_ROWS = """MATCH (p:UniversityPage)-[:HAS_TABLE]->(t)-[:HAS_ROW]->(h:UniversityEvidence {row:0})
WHERE p.chapter IN $chapters AND h.text CONTAINS '학수번호'
MATCH (t)-[:HAS_ROW]->(r:UniversityEvidence)-[:STARTS_CELL]->(c:UniversityCell)
WHERE r.row>0
OPTIONAL MATCH (t)-[:HAS_ROW]->(sub:UniversityEvidence {row:1})
RETURN r.id AS id,r.page AS page,r.chapter AS chapter,r.department AS department,r.values AS headers,h.values AS first_header,sub.values AS second_header,
collect([c.c0,c.text]) AS cells"""

THESIS_ROWS = """MATCH (p:UniversityPage {chapter:$chapter})-[:HAS_EVIDENCE]->(r)-[:STARTS_CELL]->(c:UniversityCell)
WHERE r.kind='표행' AND replace(r.text,' ','') CONTAINS '졸업논문대체요건='
RETURN r.id AS id,r.values AS headers,collect([c.c0,c.text]) AS cells"""

OVERVIEW_ROWS = """MATCH (t)-[:HAS_ROW]->(h:UniversityEvidence)-[:STARTS_CELL]->(heading:UniversityCell)
WHERE replace(heading.text,' ','')='교과목개요'
MATCH (t)-[:HAS_ROW]->(r:UniversityEvidence)-[:STARTS_CELL]->(c:UniversityCell)
WHERE r.row=h.row+1
RETURN DISTINCT r.id AS id,r.department AS department,c.text AS body"""


def overview_entries(body):
    for block in re.split(r"(?m)^\s*▪\s*",body)[1:]:
        fields=re.split(r"\s*[:：]\s*|\n",block.strip(),maxsplit=1)
        if len(fields)!=2:
            continue
        heading,description=fields
        # Bracketed labels and footnotes start a different part of the printed cell.
        description=re.split(r"(?m)^\s*(?:\[|[*]|-\s+)",description,maxsplit=1)[0].strip()
        if not heading or not description:
            continue
        heading=unicodedata.normalize("NFKC",heading.strip())
        parts=re.fullmatch(r"(.+?)([IVX]+|\d+)((?:\s*,\s*(?:[IVX]+|\d+))+)",heading)
        names=[parts[1]+p for p in re.findall(r"[IVX]+|\d+",parts[2]+parts[3])] if parts else [heading]
        for name in names:
            yield name," ".join(description.split())


def tokens(text):
    words = re.findall(r"[가-힣]+|[a-z0-9]+", norm(text))
    return {word[i:i+n] for word in words for n in (2, 3, 4) for i in range(len(word)-n+1)}


def values(row):
    return {norm(k): v for k, v in json.loads(row)}


def offerings(headers, cells, first_header, second_header, page_text=""):
    """Preserve line position within vertically merged cells, including zero-credit rows."""
    columns = {}
    layers=zip(json.loads(headers),json.loads(first_header),json.loads(second_header or first_header),strict=True)
    for i, ((label, fallback), (_, printed),(_, sub)) in enumerate(layers):
        field = COURSE_COLUMNS.get(norm(printed)) or COURSE_COLUMNS.get(norm(label)) or COURSE_COLUMNS.get(norm(sub))
        if field:
            columns[field] = [" ".join(v.split()) for v in cells.get(i, fallback).splitlines()]
    codes = columns.get("학수번호", [])
    if not codes or not all(CODE.fullmatch(code) for code in codes):
        return
    titles=columns.get("과목",[])
    # One wrapped title shifts all subsequent offsets in a vertically merged cell.
    # Recover the printed pair only when the same contiguous title belongs to this cell.
    recover={}
    if page_text and titles and len(titles)!=len(codes):
        candidates={course_title("".join(titles[start:end])) for start in range(len(titles))
                    for end in range(start+1,min(start+4,len(titles))+1)}
        for line in page_text.splitlines():
            pair=re.search(r"(?<![A-Za-z0-9])("+CODE.pattern+r")\s+(.+?)\s+(?=\d+(?:\.\d+)?(?:\s|$))",line)
            if pair and pair[1] in codes and course_title(pair[2]) in candidates:
                recover.setdefault(pair[1],set()).add(pair[2].strip())
    for i, code in enumerate(codes):
        facts = {k: vs[i] for k, vs in columns.items() if len(vs) == len(codes) and vs[i]}
        if len(recover.get(code,()))==1:
            facts["과목"]=next(iter(recover[code]))
        for shared in ("이수구분", "개설학과"):
            vs = columns.get(shared, [])
            if len(vs) == 1 and vs[0]:
                facts[shared] = vs[0]
        for shared in ("표시과목","관련학과 또는 학부"):
            if printed_scope:=" ".join(columns.get(shared,())).strip():
                facts[shared]=printed_scope
        if "과목" in facts:
            yield code, facts


class HandbookSections:
    def __init__(self, knowledge, units, scopes):
        self.units = units
        self.scopes = scopes
        self.provisions = HandbookProvisions(units)
        self.guides = defaultdict(dict)
        self.catalog = defaultdict(dict)
        self.course_rows = defaultdict(list)
        self.course_titles_by_code = defaultdict(set)
        self.course_program_labels = {}
        self.course_titles_start = defaultdict(list)
        self.aliases = {}
        self.overlap_rules = []
        self.overviews = defaultdict(list)
        self.theses = defaultdict(list)
        self.internship_periods = {}
        self.foreign_requirements=[]
        self.education_fields = defaultdict(lambda: defaultdict(list))
        self.goal_labels = defaultdict(list)
        self.liberal_definitions = {}
        self.activity_rounding = {}
        self.counted_teaching_rules = defaultdict(list)
        self.thesis_transition={}
        self.language_score_sources=[]
        self.entities = {norm(s["title"]) for s in scopes if s["kind"] in ("학과","단과대학","자율전공학부")}
        self.postings = defaultdict(lambda: defaultdict(list))
        self.sizes = Counter()
        for key, row in units.items():
            chapter = row["chapter"]
            if chapter == TEACHING and row["kind"] == "본문":
                heading, _, body = row["text"].partition("\n")
                title = re.match(r"^[가-힣][.]\s*([^（(]+)", heading)
                if title and re.search(r"\d+\s*회", body):
                    name = norm(re.sub(r"\s+(?:실시|시행|이수)$", "", title[1].strip()))
                    if len(name) >= 3:
                        self.counted_teaching_rules[name].append(key)
            if chapter==LIBERAL and row["kind"]=="본문":
                header,_,body=row["text"].partition("\n")
                category=re.fullmatch(r"[가-힣]\.\s*(.+교양)",header.strip())
                fields=re.findall(r"(?ms)^[▪◦•]\s*(개념|목표)\s*[:：]\s*(.+?)(?=\n[▪◦•<]|\Z)",body)
                if category and fields:self.liberal_definitions[key]=(category[1],dict(fields))
            if chapter==DEGREE and row["kind"]=="본문":
                text=norm(row["text"])
                rate=re.search(r"활동시간(\d+)시간1일최대(\d+)시간을마일리지(\d+)점",text)
                rounding=re.search(r"잔여시간이(\d+)분이상(\d+)시간미만.{0,24}마일리지(\d+)점",text)
                if rate and rounding:self.activity_rounding[key]=(tuple(map(int,rate.groups())),tuple(map(int,rounding.groups())))
            if row["kind"] == "표행":
                heading, _, label = row["text"].split(" | ",1)[0].partition("=")
                if "대학교육목표" in norm(heading) and "(" in label:
                    self.goal_labels[label.strip()].append(key)
            if chapter in (GENERAL, LIBERAL):
                for label, _ in education_statements(row):
                    self.education_fields[chapter][label].append(key)
            if chapter not in TOPIC or row["kind"] == "표머리":
                continue
            self.sizes[chapter] += 1
            if chapter == DEGREE:
                text = norm(row["text"])
                period=re.search(r"입학년도의?졸업논문대체요건기준부터(20\d{2})학년도졸업논문대체요건기준중어느하나만충족",text)
                if period:self.thesis_transition[key]=int(period[1])
                if ("학과학생인증기준" in text and "해당외국어공인점수" in text
                        or "학과학생인증기준" in text and "toeic" in text and "비고" in text):
                    self.language_score_sources.append(key)
            for word in tokens((row["caption"] or "") + " " + row["text"]):
                self.postings[chapter][word].append(key)
            if chapter == DEGREE and row.get("section_values"):
                fields = values(row["section_values"])
                rule = fields.get("인증기준", "")
                if "현장실습" in fields.get("교과목", "") and "까지" in rule and "부터" in rule:
                    self.internship_periods[key] = rule
            if chapter == MODULES and row.get("section_values"):
                cols = values(row["section_values"])
                for field in ("마이크로디그리명", "나노디그리명"):
                    title, number = cols.get(field), cols.get("연번", "")
                    if title and number.isdecimal():
                        printed = re.search(r"(마이크로디그리|나노디그리)\s*개설\s*과정", row.get("caption") or "")
                        program = (printed[1] if printed else field[:-1], number)
                        self.guides[program].update(id=key, title=title)
                        self.aliases[norm(title)] = program
            if chapter == MODULES and row["kind"]=="본문" and "동일교과목중복인정" in norm(row["text"]) and re.search("md|모듈형",norm(row["text"])):
                self.overlap_rules.append(key)
            if chapter==DEGREE and row["kind"]=="본문" and re.search("외국인유학생은필수인증|한국어능력시험topik|학과자체기준에외국인",norm(row["text"])):
                self.foreign_requirements.append(key)
        with knowledge.session() as session:
            for row in session.run(OVERVIEW_ROWS):
                for name,body in overview_entries(row["body"]):
                    self.overviews[(row["department"] or "",name)].append((row["id"],body))
            for r in session.run(THESIS_ROWS,chapter=DEGREE):
                physical=dict(r["cells"])
                cols={norm(h):physical.get(i,v) for i,(h,v) in enumerate(json.loads(r["headers"]))}
                names=(cols.get("학과") or cols.get("학과전공") or "").splitlines()
                text=cols.get("졸업논문대체요건","")
                entries=[v.strip() for v in re.split(r"(?m)\n(?=①|해당\s*사항\s*없음)",text) if v.strip()]
                if len(names)==len(entries):
                    for name,entry in zip(names,entries):
                        self.theses[norm(name)].append((r["id"],entry))
            page_rows = [(r["page"],r["chapter"],r["text"]) for r in session.run(
                "MATCH (p:UniversityPage) WHERE p.chapter IN $chapters RETURN p.physical AS page,p.chapter AS chapter,p.text AS text",
                chapters=list(TOPIC))]
            self.passages = SourcePassages(page_rows,scopes)
            pages = {page:text for page,chapter,text in page_rows if chapter in (MODULES,TEACHING,OPEN,OPTIONS)}
            boundaries = {p: self.boundaries(body) for p,body in pages.items()}
            previous=("",0,None)
            for page,chapter,body in sorted(page_rows):
                if page not in pages:continue
                if chapter==OPTIONS:
                    boundaries[page]=[(m.start(),(OPTIONS,m[1].strip())) for m in re.finditer(r"(?m)^\s*❚\s*([^\n]+)",body)]
                if previous[:2]==(chapter,page-1) and previous[2] is not None:
                    boundaries[page].insert(0,(-1,previous[2]))
                previous=chapter,page,boundaries[page][-1][1] if boundaries[page] else None
            tables = defaultdict(list)
            for record in session.run(PROGRAM_ROWS, chapters=[MODULES, TEACHING, OPEN, OPTIONS]):
                table = record["id"].rsplit(":r",1)[0]
                for code,facts in offerings(record["headers"],dict(record["cells"]),record["first_header"],record["second_header"],pages[record["page"]]):
                    title=course_title(facts["과목"])
                    self.course_rows[title].append((record["id"],code,facts))
                    self.course_titles_by_code[code].add(title)
                    if record["chapter"]==OPTIONS:
                        body=pages[record["page"]]
                        labels={name for m in re.finditer(r"(?<![A-Z0-9])"+code+r"(?![A-Z0-9])",body)
                                if (name:=next((v[1] for offset,v in reversed(boundaries[record["page"]]) if offset<m.start()),""))}
                        if len(labels)==1:self.course_program_labels[record["id"],code]=labels.pop()
                    else:
                        tables[(record["page"],table,record["chapter"])].append((record["id"],code,facts))
            for (page,table,chapter), courses in tables.items():
                program=(TEACHING,"")
                if chapter == OPEN:
                    department=units[courses[0][0]]["department"]
                    if not department:continue
                    program=(OPEN,department)
                elif chapter != TEACHING:
                    candidates=[]
                    for code in {c for _,c,_ in courses}:
                        positions=re.finditer(r"(?<![A-Z0-9])"+code+r"(?![A-Z0-9])",pages[page])
                        labels={label for hit in positions if (label:=next((v for off,v in reversed(boundaries[page]) if off<hit.start()),None))}
                        if labels:candidates.append(labels)
                    common=set.intersection(*candidates) if candidates else set()
                    if len(common)!=1:
                        # Identical course codes can recur in consecutive programmes. The
                        # printed table and programme headings have the same vertical order.
                        same_page=sorted((t for p,t,ch in tables if p==page and ch==chapter),
                                         key=lambda t:int(t.rsplit(":t",1)[1]))
                        ordered=list(dict.fromkeys(v for _,v in boundaries[page]))
                        if len(ordered)!=len(same_page) or ordered[same_page.index(table)] not in common:
                            continue
                        program=ordered[same_page.index(table)]
                    else:program=next(iter(common))
                for rid,code,facts in courses:
                    self.catalog[program].setdefault(code, []).append((rid, facts))
                    label=self.guides.get(program,{}).get("title") or program[1]
                    if label:self.course_program_labels[rid,code]=label
        for title in self.course_rows:
            if len(title)>=2:self.course_titles_start[title[:2]].append(title)

    def category_definition_plan(self, q):
        if "교양" not in q or not re.search("구분|종류|어느.{0,4}교양|어떤.{0,4}교양|무슨.{0,4}교양|어느영역|어떤영역",q):
            return None
        matches=[]
        for key,(title,fields) in self.liberal_definitions.items():
            for label,meaning in fields.items():
                meaningful=re.sub("교육영역|교육목표|교양|교육과정|함양|기르고싶|능력"," ",q)
                source=re.sub("교육영역|교육목표|교양|교육과정|함양|능력"," ",norm(meaning))
                shared=[meaningful[b.a:b.a+b.size].strip() for b in SequenceMatcher(None,meaningful,source,autojunk=False).get_matching_blocks()]
                blocks=[len(term) for term in shared if len(term)>=2 and term not in {"하는","한다","위한","위해","에서","대한","되는","으로","교육"}]
                if len(blocks)>=2 and max(blocks)>=3:matches.append((sum(blocks),key,title,label))
        matches.sort(reverse=True)
        if not matches:return None
        score,key,title,label=matches[0]
        if any(s>=score-1 and t!=title for s,_,t,_ in matches[1:]):return None
        return {"op":"liberal_definition","ids":[key],"subjects":[],"label":label}

    def activity_score_plan(self, question):
        q=norm(question)
        if not re.search("마일리지|환산점수",q) or not re.search("교육형|프로그램|활동",q):return None
        durations=re.finditer(r"(?:(\d+)\s*시간(?:\s*(?:(\d+)\s*분|(반)))?|(\d+)\s*분)",question)
        periods=[]
        for duration in durations:
            hours,minutes,half,minutes_only=duration.groups()
            if minutes_only:
                periods.append(divmod(int(minutes_only),60))
            elif minutes is None or int(minutes)<60:
                periods.append((int(hours),30 if half else int(minutes or 0)))
            else:
                return None
        if not periods:return None
        if len(periods)>1 and not re.search("독립|다른날|서로다른일자",q):return None
        if re.search("총합|합산|같은날|대회형|수상|상한점|가산|여러날",q):return None
        for key,((hours,day_cap,points),(minimum,upper,extra)) in self.activity_rounding.items():
            if hours<=0 or upper!=hours or (any(h>day_cap for h,m in periods) and not re.search("하루|1일|당일|다른날",q)):
                continue
            return {"op":"activity_score","subjects":[],"ids":[key],"periods":periods}
        return None

    def goal_attribute_plan(self, q, subjects):
        if not re.search("인재상|대학교육목표|대학목표",q) or re.search("매트릭스|기호|관계강도|연계성|표식",q):
            return None
        ids = {}
        for label,keys in self.goal_labels.items():
            pairs = list(matched_goal_attributes(label,q))
            if not pairs:
                continue
            eligible = [k for k in keys if not subjects or self.units[k]["department"] in subjects]
            if eligible:
                key = min(eligible,key=lambda k:(self.units[k]["page"],k))
                for attribute,title in pairs:
                    ids.setdefault((norm(attribute),norm(title)),key)
        if ids:
            return {"op":"goal_attributes","ids":list(dict.fromkeys(ids.values())),"subjects":subjects,"question":q}
        return None

    def boundaries(self, text):
        labels = []
        for m in re.finditer(r"(?m)^\s*(?:(\d{1,3})\s+([^\n]+)|❚\s*([^\n]+))", text):
            if m[3]:
                name = m[3].strip()
                if ("전공" in name or "과정" in name) and len(name) <= 65:
                    key = ("연계·융합 과정", name)
                    self.aliases[norm(name)] = key
                    labels.append((m.start(), key))
                continue
            for kind in ("마이크로디그리", "나노디그리"):
                key = (kind, m[1])
                guide = self.guides.get(key)
                if not guide:
                    continue
                title = norm(guide["title"]).split("（")[0]
                printed = norm(m[2])
                # Some line-wrapped titles continue on the next printed line.
                heading = printed[:len(title)+5]
                if len(title)>=2 and (title[:min(6,len(title))] in heading
                        or len(title)>=7 and len(tokens(title)&tokens(heading))>=len(tokens(title))*.5):
                    labels.append((m.start(), key))
                    break
        return labels

    def named_program(self, q):
        ordinal = re.search(r"(마이크로디그리|나노디그리)(\d+)번", q)
        matches = sorted((name for name in self.aliases if len(name) >= 2 and name in q), key=len, reverse=True)
        alternatives = {self.aliases[m] for m in matches if not any(m != n and m in n for n in matches)}
        if ordinal:
            key = ordinal.groups()
            return key if key in self.guides and (not alternatives or alternatives == {key}) else None
        if len(alternatives) != 1:return None
        key = next(iter(alternatives))
        if key[0] in ("마이크로디그리","나노디그리") and not (
                re.search("마이크로디그리|나노디그리|md|nd|주관학과|개설연도",q)
                or any(name+"과정" in q for name in matches)):
            return None
        return key

    def program_plan(self, question, q):
        if overview := self.overview_plan(question):
            return overview
        program = self.named_program(q)
        if not program and TOPIC[TEACHING].search(q):
            program = (TEACHING, "")
        if not program and TOPIC[OPEN].search(q):
            named=[k for k in self.catalog if k[0]==OPEN and norm(k[1]).removesuffix("학부") in q]
            if len(named)==1:program=named[0]
        if not program:
            return None
        catalog = self.catalog.get(program, {})
        explicit_codes = list(dict.fromkeys(re.findall(r"(?<![A-Z0-9])[A-Z]{2,6}\d{3,5}(?![A-Z0-9])", question.upper())))
        codes = explicit_codes
        if not codes:
            names = {norm(f["과목"]) for offers in catalog.values() for _, f in offers if norm(f["과목"]) in q}
            # Students often give a common course title once and list its numbered parts.
            compact=re.sub(r"\s+","",question.casefold())
            for offers in catalog.values():
                for _,f in offers:
                    name=norm(f["과목"])
                    part=re.fullmatch(r"(.+?)([ⅰ-ⅹ]+|\d+)",name)
                    if part:
                        series=re.search(re.escape(part[1])+r"([ⅰ-ⅹ\d]+(?:[·∙ㆍ‧,/및과와]+[ⅰ-ⅹ\d]+)+)",compact)
                        if series and part[2] in re.findall(r"[ⅰ-ⅹ]+|\d+",series[1]):names.add(name)
            if program[0] == TEACHING:
                # Ignore title punctuation but keep word boundaries (중 국어 is not 중국어).
                printed_text=re.sub(r"[·ㆍ._()\-]","",question.casefold())
                literal = {n for n in names if re.search(r"(?<![가-힣])"+re.escape(n), printed_text)}
                if literal:names=literal
            names = {n for n in names if not any(n != m and n in m for m in names)}
            codes = [code for code, offers in catalog.items() if any(norm(f["과목"]) in names for _, f in offers)]
        title = self.guides.get(program, {}).get("title", program[1] or program[0])
        if (not re.search(r"[A-Z]{2,6}\d{3,5}",question.upper()) and codes
                and all(norm(f["과목"])==norm(title) for c in codes for _,f in catalog[c])
                and re.search("주관|개설연도|담당학과|몇학점짜리|개설됐",q)):
            codes=[]
        if codes and all(c in catalog for c in codes):
            records = [(key, facts) for c in codes for key, facts in catalog[c]]
            if program[0]==TEACHING:
                # A shared title can occur under distinct teaching certificates with different semesters.
                scope_text=q
                for course in sorted({norm(f["과목"]) for _,f in records},key=len,reverse=True):
                    scope_text=scope_text.replace(course,"")
                scoped=[(k,f) for k,f in records if f.get("표시과목") and norm(f["표시과목"]) in scope_text]
                if scoped:
                    scoped_codes={f["학수번호"] for _,f in scoped}
                    if set(explicit_codes)<=scoped_codes and {f["과목"] for _,f in records}=={f["과목"] for _,f in scoped}:
                        records=scoped
                        codes=[c for c in codes if c in scoped_codes]
            return {"op": "program_offerings", "subjects": [], "program": title,
                    "ids": list(dict.fromkeys(key for key, _ in records)), "codes": codes,
                    "program_key": program, "sum": bool(re.search("합계|합쳐|합산|합하면|학점과합|합을|더하면|더한학점", q))}
        if not codes and program in self.guides and re.search("학점|주관|개설|담당학과|기준|책임교수", q):
            overlap=self.overlap_rules if re.search("중복|두번|겹쳐|겹치|양쪽|두쪽",q) else []
            plan={"op":"program_guide","subjects":[],"program":title,"ids":[self.guides[program]["id"],*overlap]}
            earned=re.search(r"(?:인정받은|이수한|취득한)(?:게|학점은|학점이)?(\d{1,2})학점",q)
            if earned and re.search("더필요|부족|남",q):plan["stated_credits"]=int(earned[1])
            return plan
        return None

    def overview_plan(self, question):
        q=norm(unicodedata.normalize("NFKC",question))
        if not re.search(r"개요|내용|취지|무슨수업|어떤수업|어떤활동|뭘배우|무엇을배우|뭐배워|무슨활동|합숙|견학|어느과목|수업목적|교과목소개",q):
            return None
        named={d for d in self.entities if d in q}
        matches=[(d,name,entries) for (d,name),entries in self.overviews.items()
                 if norm(name) in q and (not named or any(x in norm(d) for x in named))]
        matches=[item for item in matches if not any(item[1]!=other[1] and norm(item[1]) in norm(other[1]) for other in matches)]
        if not matches or len({d for d,_,_ in matches})!=1:
            return None
        department=matches[0][0]
        names={norm(name) for _,name,_ in matches}
        offerings=[(key,facts) for group in self.catalog.get((OPEN,department),{}).values() for key,facts in group
                   if norm(unicodedata.normalize("NFKC",facts["과목"])) in names]
        overview=[(key,name,body) for _,name,entries in matches for key,body in entries]
        return {"op":"program_descriptions","subjects":[department],"descriptions":overview,
                "offerings":offerings,"ids":list(dict.fromkeys([k for k,_,_ in overview]+[k for k,_ in offerings]))}

    def counted_teaching_ids(self, question):
        q = norm(question)
        if not re.search(r"횟수|몇회|몇번|응시|통과|적격|이수했|채웠|더받아", q):
            return []
        if re.search(r"학점|학수번호|과목명|성적표|전체요건|다른요건|그밖|외에", q):
            return []
        return list(dict.fromkeys(key for title, ids in self.counted_teaching_rules.items()
                                  if title in q or title.startswith("교직") and title[2:] in q
                                  for key in ids))

    def rule_chapter(self, question):
        q = norm(question)
        if self.counted_teaching_ids(question):
            return TEACHING
        if any(label in q for label in EDUCATION_LABELS):
            if "교양" in q:
                return LIBERAL
            if re.search("대학(?:의|전체의?|차원의?)?(?:교육목적|교육목표|인재상)|(?:학교|본교)(?:의|전체의?)?(?:교육목적|교육목표|인재상)", q):
                return GENERAL
        if score_column_question(question) and "논문" not in q and "면제" not in q:
            return DEGREE
        if ("산학협력인증" in q or "비교과" in q and "마일리지" in q or "교육형활동" in q and "환산" in q
                or "논문" in q and "인증" in q and "졸업확정" in q):return DEGREE
        if ("교과교육" in q and "기본이수" in q or "교직" in q and "교육봉사" in q):return TEACHING
        if "입학" in q and "개편" in q and "영역별이수학점" in q:return GENERAL
        return next((ch for ch, match in TOPIC.items() if match.search(q)), None)

    def rules(self, question, chapter):
        q = norm(question)
        if (chapter == DEGREE and "산학협력인증" in q and "현장실습" in q
                and re.search(r"시점|언제|(?:19|20)\d{2}년|언제부터|몇년도", q) and len(self.internship_periods) == 1):
            return {"op":"chapter_rule","subjects":[],"chapter":chapter,"question":question,
                    "internship_periods":True,"ids":list(self.internship_periods)}
        if chapter == MODULES and re.search("마이크로디그리|나노디그리", q) and "학점" in q:
            programs = [guide for key,guide in self.guides.items() if key[0] in ("마이크로디그리","나노디그리")
                        and guide.get("id") and norm(guide["title"]) in q]
            if len(programs)==2 and re.search("비교|차이|가벼|적은|부담|어느|각각",q) and not re.search("과목|주관|연도|교수|중복|인정",q):
                return {"op":"chapter_rule","subjects":[],"chapter":chapter,"question":question,
                        "compare_program_credits":True,"ids":[g["id"] for g in programs]}
        if chapter == TEACHING and (ids := self.counted_teaching_ids(question)):
            return {"op":"chapter_rule", "subjects":[], "chapter":chapter, "question":question,
                    "ids":ids, "counted_teaching_rules":True}
        requested = [label for label in EDUCATION_LABELS if label in q]
        if requested and "목적및목표" in q and "교육목표" not in requested:
            requested.append("교육목표")
        if (requested and chapter in (GENERAL, LIBERAL) and not any(n in q for n in self.entities)
                and not re.search("핵심역량|이수학점|학수번호|편성학기|균형교양|기초교양|확대교양", q)):
            fields = self.education_fields[chapter]
            if all(len(fields[label]) == 1 for label in requested):
                return {"op":"chapter_rule","subjects":[],"chapter":chapter,"question":question,
                        "education_labels":requested,"ids":list(dict.fromkeys(fields[label][0] for label in requested))}
        foreign_language = (chapter == DEGREE and "외국인" in q
                            and re.search("topik|한국어능력|한국어인증|선택인증", q))
        if (foreign_language and self.foreign_requirements
                and not re.search("학번|학년도|편입|이전|이후|내국인|국내학생|논문|토익|toeic|토플|toefl|장학|비교과인증", q)
                and not any(name in q for name in self.entities)):
            return {"op":"chapter_rule","subjects":[],"chapter":chapter,"question":question,
                    "ids":list(self.foreign_requirements),"foreign_language_only":True}
        if chapter==DEGREE and "논문" in q and "대체" in q:
            named=[]
            for name in self.theses:
                abbr=re.fullmatch(r"[가-힣]+어([가-힣]{2})학과",name)
                if name in q or abbr and abbr[1]+"과" in q:named.append(name)
            if named and all(len(self.theses[n])==1 for n in named):
                return {"op":"thesis_rules","subjects":named,
                        "ids":list(dict.fromkeys(self.theses[n][0][0] for n in named))}
            if (not named and self.thesis_transition and re.search("입학|변경|바뀌|바뀐|경과|개정",q)
                    and re.search("둘다|모두|하나|어느.{0,6}기준|적용.{0,6}(?:연도|기준)",q)):
                return {"op":"chapter_rule","subjects":[],"chapter":chapter,"question":question,
                        "ids":list(self.thesis_transition),"thesis_transition":True}
        scopes = [s for s in self.scopes if s["chapter"] == chapter and s["kind"] in ("주제", "자율전공학부") and s["title"]!=chapter
                  and norm(s["title"]) in q]
        if chapter == DEGREE and (score_column_question(question) or re.search("인증|마일리지|한국어능력|글로벌의사소통|delf|jlpt|jpt",q)):
            subsection="졸업 논문" if "논문" in q else "졸업인증제"
            scopes=[s for s in self.scopes if s["chapter"]==chapter and s["title"]==subsection]
        if chapter == OPEN and "사림아너스" in q:
            scopes=[s for s in self.scopes if s["chapter"]==chapter and "사림아너스" in s["title"]]
        # A college mentioned inside an exception is a table key, not a chapter filter.
        if scopes:
            longest = max(len(norm(s["title"])) for s in scopes)
            scopes = [s for s in scopes if len(norm(s["title"])) == longest]
        scores = Counter()
        index = self.postings[chapter]
        # A choice between two admission curricula needs the provision that names
        # the student's status and the original curriculum in the same clause.
        if (chapter==GENERAL and "교육과정" in q and re.search("첫입학|최초입학|입학당시|원래입학",q)
                and not re.search("교양|선수|학점|졸업인증|논문",q)):
            roles=[role for role in ("재입학","편입","복학","전과") if role in q]
            if len(roles)==1:
                clauses=[]
                for key in index.get(roles[0],()):
                    row=self.units[key]
                    body=norm(row["text"])
                    if (row["kind"]=="본문" and roles[0] in body and "교육과정" in body
                            and re.search("최초입학|입학당시|원래입학",body)):
                        clauses.append(key)
                if len(clauses)==1:
                    return {"op":"chapter_rule","subjects":[],"chapter":chapter,"question":question,
                            "ids":clauses,"curriculum_choice_clause":True}
        for word in sorted(tokens(question)):
            matches = index.get(word, ())
            if not matches:
                continue
            weight = len(word) * log1p(self.sizes[chapter]/len(matches))
            for key in matches:
                if not scopes or any(s["start"] <= self.units[key]["page"] <= s["end"] for s in scopes):
                    scores[key] += weight
        entities=[name for name in self.entities if len(name)>=3 and name in q]
        evidence=[]
        for name in sorted(entities,key=lambda n:(-len(n),n)):
            matching=[key for key in scores if name in norm(self.units[key]["text"])]
            if matching:evidence.append(max(matching,key=scores.get))
        ids=list(dict.fromkeys([*evidence,*(key for key,_ in scores.most_common(6))]))[:7]
        if chapter == DEGREE and score_column_question(question) and "논문" not in q:
            ids = list(dict.fromkeys([*ids, *self.language_score_sources]))
        if foreign_language:
            ids=list(dict.fromkeys([*self.foreign_requirements,*ids]))
        if ids:
            return {"op": "chapter_rule", "subjects": [], "chapter": chapter, "ids": ids,"question":question,
                    "passage_ranges":[(s["start"],s["end"]) for s in scopes]}
        return None

    def include_exception_headings(self, keys):
        """Keep the governing sentence when a numbered list of exceptions spans graph nodes."""
        result=[]
        for key in keys:
            prefix,sep,index=key.rpartition(":b")
            body=self.units.get(key,{}).get("text","").lstrip()
            if sep and index.isdecimal() and body and "①"<=body[0]<="⑳":
                cursor=int(index)-1
                marker=ord(body[0])-1
                while marker>=ord("①") and cursor>0:
                    previous=self.units.get(f"{prefix}:b{cursor}",{}).get("text","").lstrip()
                    if not previous.startswith(chr(marker)):break
                    cursor-=1
                    marker-=1
                if marker<ord("①"):
                    heading=f"{prefix}:b{cursor}"
                    caption=self.units.get(heading,{}).get("text","")
                    if re.search(r"(?:제외|예외)",caption) and (body[0] in caption or re.search("다음|아래|각 호",caption)):
                        result.append(heading)
            result.append(key)
        return list(dict.fromkeys(result))

    def related_passages(self, plan, rows):
        question=plan.get("question","")
        if not question or not rows:
            return []
        chapter=plan["chapter"]
        known=" ".join(r["text"] for r in rows)
        named=[]
        if chapter==OPEN:
            for group in self.scopes:
                if group["chapter"]!=chapter or group["kind"]!="자율전공학부":
                    continue
                name=group["title"].split()[0].removesuffix("학부")
                if name and name in question:
                    named.append((name,(group["start"],group["end"])))
            for name,_ in named:
                question=question.replace(name,"")
        if not named:
            return self.passages.search(chapter,question,plan.get("passage_ranges",[]),known=known)
        hits=[]
        for _,area in named:
            hits.extend(self.passages.search(chapter,question,[area],limit=2,known=known))
        for rank,hit in enumerate(hits):
            hit["rank"]=rank
        return hits

    def recover(self, question, earlier=()):
        """Require independent, uncommon terms from the question in the same source row."""
        if not re.search("편람|원표|규정|기준|이수|인정|과정|인증|선발|자격", question):
            return None
        words = [w.casefold() for w in re.findall(r"[가-힣a-zA-Z]{4,}", question)]
        if len(words) < 2:return None
        previous = norm(" ".join(r.get("text","") for r in earlier))
        best = {}
        for word in words:
            for token in {word[i:i+4] for i in range(len(word)-3)}:
                if token in previous:continue
                hits = [(ch, keys[token]) for ch, keys in self.postings.items() if token in keys]
                count = sum(len(ids) for _,ids in hits)
                if not 0<count<=8:continue
                for chapter, ids in hits:
                    for key in ids:
                        best.setdefault((chapter,key),set()).add(word)
        supported = sorted(((-len(clues),chapter,key) for (chapter,key),clues in best.items() if len(clues)>=2))
        if not supported:return None
        weight,chapter,_ = supported[0]
        if any(ch!=chapter and score==weight for score,ch,_ in supported):return None
        keys = [key for score,ch,key in supported if ch==chapter and score==weight]
        if len(keys)>4:return None
        return {"op":"chapter_rule","chapter":chapter,"subjects":[],"ids":keys,
                "lookup_basis":"independent_source_terms"}

    def packet(self, plan, rows, departments=()):
        if plan.get("direct_degree_conditions"):
            return {"학점 외 졸업 통과 조건":[row["text"] for row in rows]}
        if plan.get("internship_periods"):
            packet={"현장실습 인정 시기":[self.internship_periods[row["id"]] for row in rows]}
            if len(rows)==1:
                cells=values(rows[0].get("values") or "[]")
                decisions=course_date_decisions(plan.get("question",""),cells.get("교과목",""),packet["현장실습 인정 시기"][0])
                if decisions:packet["교과목별 이수시기 대조"]=decisions
            return packet
        if plan.get("compare_program_credits"):
            credits = {}
            for row in rows:
                fields=values(row.get("values") or "[]")
                name=fields.get("마이크로디그리명") or fields.get("나노디그리명")
                amount=re.fullmatch(r"(\d+)\s*(?:학점)?",str(fields.get("이수학점","")).strip())
                if name and amount:credits[name]=int(amount[1])
            if len(credits)==2:
                return {"두 과정의 이수학점":{"과정별 이수학점":credits,"차이":max(credits.values())-min(credits.values())}}
        if plan["op"]=="program_descriptions":
            present={r["id"]:r["page"] for r in rows}
            packet={"학부":plan["subjects"][0],"교과목 개요":[{"과목":name,"내용":body,"PDF면":present[key]}
                      for key,name,body in plan["descriptions"] if key in present]}
            if offerings:=[facts for key,facts in plan["offerings"] if key in present]:
                packet["같은 과목의 편성표"]=offerings
            return packet
        if plan["op"]=="thesis_rules":
            ids={r["id"] for r in rows}
            return {"학과별 졸업논문 대체 요건":{n:self.theses[n][0][1] for n in plan["subjects"] if self.theses[n][0][0] in ids},
                    "조회한 표의 항목":"졸업논문 대체 요건"}
        if plan["op"] == "program_guide":
            guide={"과정 개설 원표":[dict(json.loads(r["values"])) for r in rows if r.get("values")]}
            if rules:=[r["text"] for r in rows if r["kind"]=="본문"]:guide["함께 적용할 규정"]=rules
            if "stated_credits" in plan and len(guide["과정 개설 원표"])==1:
                minimum=guide["과정 개설 원표"][0].get("이수학점","")
                if minimum.isdecimal():
                    guide["학생 제시 이수학점"]=plan["stated_credits"]
                    guide["추가 필요학점"]=max(0,int(minimum)-plan["stated_credits"])
            return guide
        if plan["op"] == "program_offerings":
            present = {r["id"] for r in rows}
            catalog = self.catalog[tuple(plan["program_key"])]
            records = []
            for code in plan["codes"]:
                for key, facts in catalog[code]:
                    if key in present and facts not in records:
                        records.append(facts)
            data = {"과정명": plan["program"], "과정 교육과정표의 과목별 행": records}
            if plan["sum"] and len(records) == len(plan["codes"]) and len(records)>1 and all(r.get("편성학점", "").isdecimal() for r in records):
                data["편성학점 합계"] = sum(int(r["편성학점"]) for r in records)
            return data
        if plan.get("counted_teaching_rules") and rows:
            provisions=[{"원문":r["text"],"원본PDF면":r["page"]} for r in rows]
            packet={"횟수와 이수 결과를 명시한 조항":provisions}
            if facts:=attendance_without_result(plan["question"],provisions):
                packet["응시·결과 확인 상태와 총 횟수"]=facts
            if comparison:=compare_completed_training(plan["question"],provisions):
                packet["대상별 이수 횟수 계산"]=comparison
            return packet
        if requested := plan.get("education_labels"):
            return {"조회한 장":plan["chapter"],"질문한 교육 항목":[
                {"항목":label,"원문":value,"PDF면":r["page"]} for r in rows
                for label,value in education_statements(r) if label in requested]}
        if plan.get("curriculum_choice_clause") and rows:
            return {"해당 학적의 교육과정 적용 조항":[{"PDF면":r["page"],"원문":r["text"]} for r in rows]}
        packet={"조회한 장": plan["chapter"], "해당 장의 원문과 규정 표": [
            {"PDF면": r["page"], "표제": r.get("caption", ""), "근거": r["text"]} for r in rows]}
        if plan["chapter"]==DEGREE and "question" in plan:
            if plan.get("thesis_transition"):
                years={self.thesis_transition[r["id"]] for r in rows if r["id"] in self.thesis_transition}
                if len(years)==1:
                    packet["졸업논문 대체기준의 적용 기간"]={"시작":"학생의 입학년도","마지막 학년도":years.pop(),
                                                      "기간 중 필요한 기준":"그 사이 어느 하나의 대체기준 충족"}
            exam=exam_thresholds(plan["question"],rows)
            if exam:packet["조회한 공인시험의 적용 기준"]=exam
            comparison = score_comparison(plan["question"], rows, departments)
            if comparison:
                packet["외국어 인증 원표의 학과별 점수 판정"] = comparison
            elif "자학과" in norm(plan["question"]) and "타학과" in norm(plan["question"]):
                if rule:=column_guidance(rows,self.language_score_sources):
                    packet["외국어 전공과 인증 열 선택에 관한 단서"] = rule
            if "외국인" in plan["question"] and (conditions:=[r["text"] for r in rows if r["id"] in self.foreign_requirements]):
                packet["외국인 유학생의 필수인증 및 학과 자체 기준"]=conditions
                q=norm(plan["question"])
                if ((plan.get("foreign_language_only") or re.search("topik|한국어능력",q) and re.search("선택인증|필수인증|인증요건",q))
                        and not re.search("학번|학년도|비교|편입|이전|이후",q)):
                    text=" ".join(" ".join(v.split()) for v in conditions)
                    applies=re.search(r"외국인\s*유학생은\s*필수인증\s*\([^)]+\)\s*만\s*적용",text)
                    exam=re.search(r"한국어능력시험\s*\(TOPIK\)\s*(\d+)\s*급\s*이상",text,re.I)
                    local=re.search(r"학과\s*자체\s*기준[^.]{0,125}?경우\s*해당\s*학과\s*기준을\s*따름",text)
                    if applies and exam and local:
                        criteria={"적용 인증":applies[0],"공통 시험 기준":exam[0],
                                  "최소 등급":int(exam[1]),"학과별 적용 조건":local[0]}
                        criteria["선택인증 의무"]=False
                        if re.search(r"대체\s*이수\s*요건\s*없",text):
                            criteria["다른 인증으로 대체 가능"]=False
                        levels={int(v) for v in re.findall(r"(?:topik|한국어능력시험)(?:성적|등급)?(?:은|는|이|가)?(\d+)급",q)}
                        if len(levels)==1:
                            stated=levels.pop()
                            criteria["학생이 제시한 TOPIK 등급"]=stated
                            criteria["제시한 등급의 공통 최소 기준 충족"]=stated>=criteria["최소 등급"]
                        packet["유학생 인증 판정 조항"]=criteria
        q=norm(plan.get("question",""))
        if rows and re.search("전부|모두|의무|필수|반드시|꼭|들어야|이수해야",q):
            recommendations=[]
            for r in rows:
                for line in r["text"].splitlines():
                    if re.search(r"(?:최소|이상|이하|중).{0,45}(?:이수|수강)\s*(?:하기를?\s*)?권장",line):
                        recommendations.append({"원문":line.strip(),"쪽":r["page"]})
            if recommendations:packet["의무 여부를 물은 이수 권장 조항"]=recommendations
        return packet


def exam_thresholds(question, rows):
    q=norm(question)
    score=re.search(r"(\d{2,3})\s*점",question)
    groups={}
    for r in rows:
        if not r.get("values"):continue
        for label,text in json.loads(r["values"]):
            if not ("학과" in label and "인증" in label):continue
            entries=[]
            for bullet in re.split(r"[⋅∙•]",text):
                # Exam names may themselves contain a level, as in G-TELP Level 3.
                m=re.match(r"([A-Za-z][A-Za-z -]*(?:Level\s*\d+)?)\s*[:：]?\s*(\d+)\s*(?:점)?(?:\s|$)",bullet.strip(),re.I)
                if m and norm(m[1].strip()) in q:
                    entries.append((m[1].strip(),int(m[2])))
            if not entries:continue
            name,minimum=max(entries,key=lambda pair:len(pair[0]))
            data={"시험":name,"기준 점수":minimum}
            if score:
                points=int(score[1]);data.update(제시한_점수=points,부족한_점수=max(0,minimum-points),충족=points>=minimum)
            groups[label]=data
    return groups if len(groups)>=2 else {}
