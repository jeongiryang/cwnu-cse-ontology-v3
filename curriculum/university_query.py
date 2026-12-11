"""Resolve a student's department, course and rule against the published handbook graph."""
from collections import Counter, defaultdict
from math import log
import json
import re

from .retrieval import explicit_title_spans
from .distilled import COLUMNS
from .offering_scope import MERGED_COURSE_CODES, field_value, joined_competencies, labelled_value, merged_offering_fields, registration_notes, scope_columns, scoped_writer_values, stated_duration, student_year, year_placement
from .roadmap_cells import offering_index, placement_packet, placement_request
from .department_rules import DepartmentRules, packet as department_rule_packet, rule_kind

from .context_resolution import TRACKS, course_threshold_question, credit_field, departments, illustrative_shortfall, repeated_credit_change
from .degree_courses import catalogue_categories, checklist_question, checklist_sources, checklist_packet, cohort_comparison, cohort_policy, college_fields, general_rule_source, required_credit_condition, credit_filtered_required
from .department_tables import DepartmentTables, catalogue_size, table_packet
from .degree_courses import RECOMMENDATION, recommendation_row, recommended_course_plan, recommended_course_values, recommended_rows
from .degree_courses import asks_collective_obligation, collective_obligation_plan, collective_obligation_packet, minor_mark_plan, minor_mark_packet
from .degree_courses import department_track_rows, foundation_and_waiver, foundation_waiver_packet, general_course_requirements
from .policy_calculations import general_credit_amount, marginal_general_course, restricted_offerings

from .query_trace import run
from .field_labels import exclusively_requested_columns
from . import graduation_overview, registration
from .department_names import DepartmentNames
from .study_sessions import index_sessions, study_session
from .historical_credits import HistoricalCredits, historical_packet
from .handbook_sections import HandbookSections
from .handbook_provisions import policy_subject
from .table_lookup import matched_goal_attributes
from .source_passages import read_source_passages
from .university_graph import DEPARTMENTS, DOC, LAYOUT_VERSION, ORIGINAL_SHA256, course_title, norm, printed_course_fields

COURSE_FIELDS={"학수번호":"code","과목명":"name","이수구분":"category","영문명":"english",
               "학점":"credits","학년":"year","편성학기":"term","영역":"area",
               "핵심역량":"competency","관련학과":"related_department"}
HOUR_FIELDS={"이론시수":"theory_hours","실기시수":"practical_hours","실습기간(주)":"practical_weeks"}
COURSE_OBLIGATION=re.compile(
    r"(?:꼭|반드시|필히)(?:들|수강|이수|통과)|(?:이수|수강|통과)해야(?:하|해|되|돼|만)|들어야(?:하|해|되|돼|만)"
    r"|(?:안들어|듣지않아|이수하지않아|수강하지않아|빼)도(?:되|돼)|필수(?:인가|예요|에요|죠|야|인지|맞)"
    r"|(?:생략|누락)(?:해도|하면).{0,12}(?:되|돼|전필|이수|졸업)")
TRACK_FIELDS={"졸업총학점":"total","교양합계":"general","전공합계":"major","졸업잔여학점":"remaining",
              "기초교양":"foundation","균형교양":"balanced","확대교양":"expanded","교양잔여":"general_remaining",
              "전공필수":"major_required","전공선택":"major_elective","심화전공":"advanced"}
EXPLICIT_FIELDS={"code":COLUMNS["course_code"][1]+r"|코드|(?<![a-z])(?:course)?code(?![a-z])|(?:알파벳|영문자).{0,14}숫자","name":COLUMNS["course_name"][1],
                 "category":r"이수구분|전공구분|교과(?:목)?구분|교양(?:구분|분류|종류)|(?:무슨|어떤)교양(?!영역)|전필|전선|필수인지|선택인지|필수야|필수과목",
                 "english":r"영문(?!자.{0,14}숫자)|영어이름|영어명|영어.{0,14}(?:수업명|강좌명|과목명|제목|표기)|(?:course)?title.{0,8}english","credits":r"학점|몇점|몇단위|수업단위|(?<![a-z])credits?(?![a-z])","year":r"학년|언제(?:들|수강|이수|배치)",
                 "term":r"학기|언제(?:들|수강|이수|배치|개설)","area":r"영역","theory_hours":r"이론|강의시간","practical_hours":r"실기|실습(?:수업|시간|시수|칸|란|에배정|하는쪽)|실습.{0,15}(?:몇시수|몇시간)",
                 "practical_weeks":r"실기|실습(?:시간|시수|기간)|몇주|주수","competency":r"핵심역량",
                 "related_department":r"관련학과|담당학과|학과칸|(?:어느|어떤|무슨)학과(?:로|라고)(?:적|나|기재|표기|분류|되)|연결된학과"}
COURSE_ID_PARTS=re.compile(r"(?:영문자|영문접두(?:부|사)?|알파벳|영어글자|문자접두사).{0,20}(?:일련번호|숫자)|(?:숫자|일련번호).{0,14}(?:접두부|접두사|영문자|알파벳)")
EXCLUDED_ENGLISH_TITLE=re.compile(r"(?:영문|영어)(?:과목|교과목)?(?:명|이름|표기)?(?:이|을|가|은)?(?:아니라|말고|빼고|제외)")
LIVE_REGISTRATION={"폐강 확정 여부","분반의 현재 수강 가능 인원"}
TOPICS={"교직 과정":r"교직|교사자격|교원자격|교육실습|응급처치|교원양성",
        "다전공 및 모듈형 교육과정":r"모듈형|소단위전공|마이크로디그리|usg|복수전공신청|융합부전공",
        "선택 이수 과정":r"평생교육사|사회복지사|문화예술교육사|군사학|국제처교과|취업전략센터|drive부트",
        "졸업":r"졸업인증제|졸업자격인증|산학협력인증|외국어인증|졸업논문유형",
        "교육과정 개요":r"대학인재상|학수번호부여|교육과정편성절차|개정계획|교과목구분코드",
        "자율전공학부":r"자율전공학부|사림아너스|학부대학"}
CODE_FIND=re.compile(r"(?<![a-z0-9])([a-z]{2,6})\s*[- ]?\s*(\d{3,5})(?![a-z0-9])",re.I)
PAGE=re.compile(r"(?<!\d)(\d{1,3})\s*(?:쪽|페이지|p(?:age)?\b)",re.I)
FETCH="""UNWIND $ids AS id MATCH (p:UniversityPage)-[:HAS_EVIDENCE]->(u:UniversityEvidence {id:id})
RETURN properties(u) AS r,p.physical AS page,p.printed AS printed"""
PAGE_FETCH="""MATCH (d:UniversityDoc {id:$doc})-[:HAS_CHAPTER]->(:UniversityChapter)-[:HAS_PAGE]->(p:UniversityPage {physical:$page})
RETURN p.id AS id,p.physical AS page,p.printed AS printed,p.text AS text,p.image_text AS image_text"""
LOAD="""MATCH (p:UniversityPage)-[:HAS_EVIDENCE]->(u:UniversityEvidence)
RETURN u.id AS id,u.kind AS kind,u.page AS page,u.chapter AS chapter,u.department AS department,
u.college AS college,u.code AS code,u.name AS name,u.track AS track,u.caption AS caption,u.text AS text,
u.total AS total,u.general AS general,u.major AS major,u.remaining AS remaining,u.major_required AS major_required,u.balanced AS balanced,u.credits AS credits,u.category AS category,
u.area AS area,u.english AS english,u.year AS year,u.term AS term,
u.theory_hours AS theory_hours,u.practical_hours AS practical_hours,
CASE WHEN u.kind='교과목' THEN u.values END AS course_cells,
CASE WHEN u.kind='표행' AND u.chapter='전공 교육과정' THEN u.values END AS table_cells,
CASE WHEN u.kind='표행' AND u.chapter IN ['다전공 및 모듈형 교육과정','졸업'] THEN u.values END AS section_values"""


def track_values(row):
    values={label:row[field] for label,field in TRACK_FIELDS.items() if field in row}
    # Some colleges group an entire major under a three-level header. Other tracks have
    # multiple named subtotals, which must keep their original headings.
    original=json.loads(row["values"])
    labels={"전공/심화전공/계":"전공합계","전공/소계":"전공합계","교양/소계":"교양합계","졸업학점":"졸업총학점"}
    for heading,raw in original:
        label=labels.get(norm(heading))
        tokens=raw.split()
        if label and label not in values and tokens and len(set(tokens))==1 and tokens[0].isdigit():
            values[label]=int(tokens[0])
    if "전공합계" not in values:
        values["원표의전공별소계"]={k:v for k,v in original if "전공" in k and "계" in k.split("/")[-1] and v}
    return values


def grams(text):
    words=re.findall(r"[가-힣]{2,}|[a-zA-Z]{2,}|\d+",text.lower())
    return {g for w in words for g in ([w]+[w[i:i+2] for i in range(len(w)-1)])}


def requested_course_fields(text,areas):
    fields=[key for key,pattern in EXPLICIT_FIELDS.items() if re.search(pattern,text)]
    if "area" not in fields and any(re.search(re.escape(area)+r"(?:으?로|에|인지|맞|인가|쪽|이야|야|이니)",text) for area in areas):
        fields.append("area")
    return fields


def catalogue_columns(question, remainder, areas):
    """Interpret catalogue headings after removing printed course and department names."""
    identifier=COURSE_ID_PARTS.search(remainder)
    headings=COURSE_ID_PARTS.sub("학수번호",remainder) if identifier else remainder
    fields=requested_course_fields(headings,areas)
    if ("coursetitle" in headings and re.search(r"해외|영어권|영문|english",headings)
            and not re.search(r"국문|한글|한국어",headings) and "english" not in fields):
        fields.append("english")
    equivalents={
        "name":r"(?:국문|한글|우리말|한국어|한국말).{0,12}(?:교과|과목|수업|강좌|이름|명칭|제목|읽|부르)|(?:국문|한글)명",
        "credits":r"크레(?:딧|디트)|(?:과목|교과목|이수|신청|인정|취득(?:예정)?)단위",
        "year":r"(?:년차|연차)|편성(?:시점|시기)|이수시기",
        "term":r"편성(?:시점|시기)|이수시기|전반기|후반기",
        "category":r"이수(?:종류|분류)|분류(?:가|는|명|란|칸)|필수.{0,16}선택|선택.{0,16}필수|전공.{0,10}(?:의무|고르는)|의무.{0,12}전공",
        "code":r"(?:검색|식별|전산|고유)(?:용)?(?:id|값|번호)|(?:검색창|수강검색).{0,12}번호|(?:문자|영어|알파벳).{0,12}숫자",
        "theory_hours":r"(?:강의|설명)(?:형|식|중심|위주|분|시간)|듣는수업|(?:강의|이론)(?:로|으로)배정(?:된|한)(?:시간|시수)",
        "practical_hours":r"(?:실제|직접).{0,6}연습|연습(?:시간|이주)|현장에서하는수업시간",
    }
    for key,pattern in equivalents.items():
        if re.search(pattern,remainder) and key not in fields:fields.append(key)
    if re.search(r"(?:듣는|수강하는|이수하는)(?:시기|시점)",remainder):
        fields.extend(k for k in ("year","term") if k not in fields)
    # Preserve Latin word boundaries even when spaces disappear in normalized Korean text.
    for key,pattern in (("code",r"(?<![a-z])(?:course[ /_-]*)?code(?![a-z])"),
                        ("credits",r"(?<![a-z])credits?(?![a-z])"),
                        ("category",r"(?<![a-z])(?:elective|required)(?![a-z])"),
                        ("theory_hours",r"(?<![a-z])lecture\s*hours?"),
                        ("practical_hours",r"(?<![a-z])(?:laboratory|practice|lab)\s*hours?")):
        if re.search(pattern,question,re.I|re.ASCII) and key not in fields:fields.append(key)
    if "name" in fields and EXCLUDED_ENGLISH_TITLE.search(remainder):
        fields=[key for key in fields if key!="english"]
    if (CODE_FIND.search(question) and re.search(r"(?:어떤|무슨)(?:교과목|과목|강좌)",remainder)
            and "category" not in fields):
        fields.append("category")
    if len(fields)>1 and re.search(r"학점(?:수|칸|란)?(?:은|는|을)?(?:됐|되었|필요없|제외|말고|빼고)",remainder):
        fields=[key for key in fields if key!="credits"]
    if re.search(r"(?:두(?:종류|가지|열|칸)|양쪽).{0,10}시수|시수.{0,10}(?:두종류|두가지|두칸)",remainder):
        fields.extend(key for key in ("theory_hours","practical_hours") if key not in fields)
    if not re.search(r"몇주|주수|기간|주동안",remainder) and "practical_weeks" in fields:
        fields.remove("practical_weeks")
    return fields


def titles_requested_by_code(question, offerings):
    mentions = list(CODE_FIND.finditer(question))
    if len(mentions)<2 or re.search(r"학점|학기|학년|시수|이수구분|필수|기간|비교|맞는지",question):
        return {}
    requested = {}
    for i, mention in enumerate(mentions):
        stop = mentions[i+1].start() if i+1<len(mentions) else len(question)
        clause = norm(question[mention.end():stop])
        language = re.match(r"(?:은|는|이|가|를|을|의|[:：])?(영문|영어|english|국문|한글|한국어|korean)"
                            r"(?:강좌|교과목|과목|course)?(?:이름|명칭|명|제목|name|title)",clause)
        if not language:
            return {}
        code = mention[1].upper()+mention[2]
        field = "영문명" if language[1] in ("영문","영어","english") else "과목명"
        values = {r[field] for r in offerings if r.get("학수번호")==code and r.get(field)}
        if code in requested or len(values)!=1:
            return {}
        requested[code] = {field:values.pop()}
    return requested if len({next(iter(r)) for r in requested.values()})>1 else {}


def other_major_recognition(question):
    q=norm(question)
    return bool(re.search("다른학과|타학과|다른전공|타전공",q)
                and re.search("주전공|본인학과|우리학과|저희학과",q)
                and re.search("자동|그대로|[이그]표|편성표만|보장",q) and "인정" in q
                and not re.search("복수전공|공동개설|동일과목지정",q))


def compare_course_hours(question,rows):
    """Compare only the named courses' printed numeric columns, never weekly hours with weeks."""
    q=norm(question)
    if not rows or not re.search("시수|실기|이론",q):return None
    def number(value):return isinstance(value,(float,int)) and not isinstance(value,bool)
    if len(rows)==1:
        row=rows[0]
        if not number(row.get("편성학점")) or not re.search("같|비교|더커|어느쪽|다른",q):return None
        if re.search("이론.{0,4}실기.{0,5}합|전체시수|총시수",q):field="주당 전체시수"
        elif "실기" in q and "이론" not in q:field="실기시수"
        else:return None
        if not number(hours:=row.get(field)):return None
        credits=row["편성학점"]
        return {"과목":row["과목명"],field:f"{hours:g}시수","편성학점":f"{credits:g}학점",
                "수치 비교":("같음" if hours==credits else f"{field}가 큼" if hours>credits else "편성학점이 큼")}
    if len(rows)!=2 or len({r.get("과목명") for r in rows})!=2:return None
    if any(norm(r["과목명"]) not in q for r in rows):return None
    ordered=sorted(rows,key=lambda r:q.index(norm(r["과목명"])))
    field=next((term for term in ("이론시수","실기시수") if term in q),None)
    if not field or not all(number(r.get(field)) for r in ordered):return None
    values={r["과목명"]:r[field] for r in ordered}
    data={"비교한 항목":field,"과목별 값":{name:f"{n:g}시수" for name,n in values.items()}}
    if (match:=re.search(field+r"(?:가|이|는|은)?(\d+(?:\.\d+)?)(?:인|인것|시수인|인수업)",q)):
        data["요청한 시수"]=f"{float(match[1]):g}시수"
        data["요청 수치에 해당하는 과목"]=[name for name,n in values.items() if n==float(match[1])]
        return data
    if re.search("바꾸|바꿀|변경|대신",q) and re.search("늘|줄|그대로|증가|감소|변화|달라",q):
        first,second=values.values()
        data["나중 과목으로 바꾼 "+field+" 변화"]="같음" if first==second else ("늘어남" if second>first else "줄어듦")
        return data
    return None


def named_page_rows(question, rows):
    q=norm(question)
    matches=[]
    for row in rows:
        pairs=json.loads(row["values"])
        subjects=[v for k,v in pairs if re.fullmatch("학과(?:전공)?명?|전공명?|학부명?",norm(k)) and len(norm(v))>=2 and norm(v) in q]
        labels=[k for k,v in pairs if len(norm(k))>=2 and norm(k) in q and v and v not in subjects]
        if subjects and labels:
            matches.append((row,{"행":subjects,"요청한 열":{k:v for k,v in pairs if k in labels}}))
    return matches


def certification_categories(groups, clause):
    selected = {}
    for group in groups:
        labels = group.split()
        aliases = [re.sub(r"(디자인|교육)$", "", name) for name in labels]
        if any(norm(name) in clause for name in labels+aliases if len(name) >= 2):
            selected[group] = max((name for name in labels if norm(name) in clause), key=len, default=group)
    return selected


def certification_packet(plan,rows):
    q=norm(plan["question"])
    data={};groups={}
    for row in rows:
        if row["kind"]=="본문":
            rule=row["text"].split("예시",1)[0].strip()
            limit=re.search(r"구분별\s*최대\s*(\d+)\s*개",rule)
            if limit:
                data["구분별 상한 규정"]=rule
                data["같은 교과목 구분에서 인정 가능한 최대 과목 수"]=int(limit[1])
            continue
        fields={norm(k):v for k,v in json.loads(row["values"])}
        if minimum:=fields.get("산학협력인증"):data["영역 전체 인증 이수기준"]=minimum
        if name:=fields.get("교과목"):
            groups[name]={k:fields[k] for k in ("인정방법","인증기준") if fields.get(k)}
    if plan.get("disclosure"):
        clauses = [name+" · "+columns["인증기준"] for name,columns in groups.items() if columns.get("인증기준")]
        return {"질문의 대상과 일치한 편람 조항":{"질문한 규정":"산학협력인증 공시 인정 기준","편람에서 확인한 조항":clauses}}
    asked=certification_categories(groups,q)
    if asked:
        data["학생이 제시한 교과목 구분"]={k:groups[k] for k in asked}
        data["서로 다른 제시 구분 수"]=len(asked)
        minimum=re.search(r"교과목\s*(\d+)\s*(?:개|과목)\s*이상",data.get("영역 전체 인증 이수기준",""))
        cap=data.get("같은 교과목 구분에서 인정 가능한 최대 과목 수")
        parts=re.split(r"것과|경우와|경우랑|안과|(?:대안|조합)(?:과|이랑)(?=.+조합)|vs",q)
        if minimum and cap==1 and len(parts)==2 and all(groups_:=[certification_categories(groups,part) for part in parts]):
            data["제시한 조합별 인정 결과"]=[{"학생이 고른 과목의 구분":list(m.values()),"인정 가능한 과목 수":len(m),
                   "최소 필요 과목 수":int(minimum[1]),"같은 구분의 상한":f"{cap}개","제시 조합의 과목수 요건 충족":len(m)>=int(minimum[1])} for m in groups_]
        elif (minimum and cap==1 and re.search("조합|충족|채우|채웠|둘|두종류|두실습|중복|같이|한과목씩",q)
                and not re.search(r"것과|경우와|경우를비교|대조해|두조합",q)):
            data["각 구분에서 인정 과목 한 개씩 이수할 때"]={"인정 가능한 과목 수":len(asked),
                "최소 필요 과목 수":int(minimum[1]),"제시 조합의 과목수 요건 충족":len(asked)>=int(minimum[1])}
            data["질문에서 언급한 구분 명칭"]=list(asked.values())
    else:data["구분별 인정 기준"]=groups
    return {"산학협력 인증 교과목 인정기준":data}


def foundation_area_names(question, areas):
    """Resolve a single mistyped syllable only when one printed area fits the mention."""
    text = norm(question)
    matched = {area for area in areas if area in text}
    words = re.findall(r"[가-힣a-z0-9]+", question.casefold())
    for start in range(len(words)):
        phrase = "".join(words[start:start+4])
        candidates = set()
        for area in areas:
            if len(area) < 5 or len(phrase) < len(area):
                continue
            prefix = phrase[:len(area)]
            if prefix == area:
                candidates = {area}
                break
            if sum(a != b for a, b in zip(prefix, area)) == 1:
                candidates.add(area)
        if len(candidates) == 1:
            matched.update(candidates)
    return [area for area in areas if area in matched]


class UniversityKnowledge:
    def __init__(self,knowledge):
        self.knowledge=knowledge
        self.edition=ORIGINAL_SHA256
        with knowledge.session() as session:
            ready=session.run("MATCH (d:UniversityDoc {id:$id,sha256:$sha,version:$version,ready:true}) RETURN d.id",
                              id=DOC,sha=ORIGINAL_SHA256,version=LAYOUT_VERSION).peek()
            if not ready:raise ValueError("Verified full curriculum graph required")
            self.scopes=[r["s"] for r in session.run("MATCH (s:UniversityScope) RETURN properties(s) AS s ORDER BY s.start")]
            self.department_names=DepartmentNames(self.scopes)
            self.units={r["id"]:r.data() for r in session.run(LOAD)}
            self.registration_ids=registration.source_ids(self.units)
            self.graduation_rules, self.thesis_options=graduation_overview.rule_sources(self.units)
            merged=list(session.run(MERGED_COURSE_CODES))
            self.competency_fragments=joined_competencies(merged)
            self.offering_fragments=merged_offering_fields(merged)
            self.roadmap_revision,self.roadmap_offerings=offering_index(session)
            self.department_rules = DepartmentRules(session, self.scopes)
            section_pages={r["page"]:norm(r["text"]) for r in session.run(
                "MATCH (p:UniversityPage) WHERE p.text CONTAINS '주문식' RETURN p.physical AS page, p.text AS text")}
        self.corrected_categories=set()
        for key,row in self.units.items():
            cells=row.pop("course_cells",None)
            if cells:
                fields=printed_course_fields(json.loads(cells))
                if "category" in fields and norm(fields["category"])!=norm(row.get("category") or ""):
                    self.corrected_categories.add(key)
                row.update(fields)
        for key,(value,_) in self.competency_fragments.items():
            self.units[key]["competency"]=value
        for key,fields in self.offering_fragments.items():
            self.units[key].update({name:value for name,(value,_) in fields.items()})
        self.category_fragments=catalogue_categories(self.units)
        for k,(category,_) in self.category_fragments.items():self.units[k]["category"]=category
        self.by_code=defaultdict(list);self.by_name=defaultdict(list);self.by_dept=defaultdict(list)
        self.postings=defaultdict(list);self.scope_alias=[]
        self.contents_lines=defaultdict(list)
        for key,row in self.units.items():
            if "목차" not in row["chapter"] or row["kind"]!="본문":continue
            for line in row["text"].splitlines():
                match=re.search(r"^\s*(.+?)\s*[·…․.]{2,}[\s·…․.]*(\d+)\s*$",line)
                if match:self.contents_lines[int(match[2])].append((norm(match[1]),key))
        for s in self.scopes:
            if s["kind"] in DEPARTMENTS or s["kind"]=="단과대학":
                variants={s["title"],re.sub(r"\([^()]*\)","",s["title"]).strip()}
                if s["title"]=="컴퓨터공학과":self.scope_alias.append(("컴공",s))
                if " " in s["title"]:variants.add(s["title"].split()[-1].split("(")[0])
                for v in variants:
                    if len(norm(v))>=3:self.scope_alias.append((norm(v),s))
        self.scope_alias.sort(key=lambda x:len(x[0]),reverse=True)
        self.name_start=defaultdict(list)
        self.general_rules=[]
        self.integrated_major_rules=[]
        self.repeat_rules=[]
        self.cohort_rules=[]
        self.foundation_offerings=[]
        self.recommendation_headings={}
        self.liberal_areas=set()
        self.eligibility_notes=defaultdict(list)
        self.track_total_examples=defaultdict(dict)
        self.college_fields={}
        for k,r in self.units.items():
            if (r["department"] and r["kind"]=="본문"
                    and re.fullmatch(r"(?:\d+[.)]?)?학과권장교과목",norm(r["text"]))):
                self.recommendation_headings.setdefault(r["department"],k)
            if (r["kind"]=="본문" and "통합학부" in r["text"] and "융합전공" in r["text"]
                    and "주트랙" in r["text"] and "선택" in r["text"]):
                self.integrated_major_rules.append(k)
            if r["department"] and r["kind"] in ("표행","본문") and re.search(r"(?:신청|수강)\s*가능",r["text"]):
                for name in registration_notes(r["text"]):
                    self.eligibility_notes[name].append(k)
            if r["kind"]=="학점구조" and r.get("department") and isinstance(r.get("total"),(int,float)):
                self.track_total_examples[r["track"]].setdefault(r["total"],k)
            if r["kind"]=="교과목":
                self.by_code[r["code"]].append(k)
                if r["chapter"]=="교양 교육과정" and r.get("area"):
                    self.liberal_areas.add(norm(r["area"]))
                title=r["name"].rstrip(" ※*†‡")
                # A parenthesized Latin subtitle can be omitted when asking for the Korean course.
                bare=re.sub(r"\s*\([A-Za-z][A-Za-z\d\s./&-]*\)$","",title)
                for name in {norm(r["name"]),course_title(title),norm(bare)}-{""}:
                    self.by_name[name].append(k)
            if general_rule_source(r):self.general_rules.append(k)
            if (r["kind"]=="본문" and r["chapter"]=="교육과정 개요"
                    and "재수강으로간주" in norm(r["text"]) and "성적은삭제" in norm(r["text"])):
                self.repeat_rules.append(k)
            if r["kind"]=="본문" and r["chapter"]=="교육과정 개요" and re.search("입학년도를기준으로적용|졸업학점및영역별이수학점은입학시",norm(r["text"])):
                self.cohort_rules.append(k)
            for college,field in college_fields(r):self.college_fields[college]=(field,k)
            if r["kind"]=="교과목" and r["chapter"]=="교양 교육과정" and norm(r.get("category") or "")=="기초교양":
                self.foundation_offerings.append(k)
            if r["department"]:self.by_dept[r["department"]].append(k)
            if r["kind"]!="표머리":
                for g in grams(r["text"][:1500]+" "+(r["caption"] or "")):self.postings[g].append(k)
        self.foundation_rule_ids=[k for k in self.general_rules if self.units[k]["kind"]=="본문" or
                                  "구분=기초교양" in norm(self.units[k]["text"])]
        waiver_pages={self.units[k]["page"] for k in self.foundation_rule_ids
                      if self.units[k]["kind"]=="본문" and "이수면제" in norm(self.units[k]["text"])}
        self.waiver_score_ids=[k for k,r in self.units.items() if r["page"] in waiver_pages and r["kind"]=="표행"
                              and "구분=영어" in norm(r["text"]) and "성적점수=" in norm(r["text"])]
        self.session_profiles,self.session_labels=index_sessions(self.units,self.by_dept)
        self.department_tables=DepartmentTables(self.units,self.session_labels,section_pages)
        self.historical_credits=HistoricalCredits(self.units)
        self.handbook=HandbookSections(knowledge,self.units,self.scopes)
        certification_tables={r["page"] for r in self.units.values() if "산학협력인증이수교과목" in norm(r["caption"])}
        self.certification_limits=[
            k for k,r in self.units.items() if r["chapter"]=="졸업" and (
                r["page"] in certification_tables and ("구분별최대" in norm(r["text"]) or r["kind"]=="표행" and "인정방법=" in r["text"])
                or r["kind"]=="표행" and "산학협력인증=교과목" in norm(r["text"]))]
        self.disclosed_certification = {}
        for key in self.certification_limits:
            row = self.units[key]
            if row["kind"] != "표행":continue
            fields = dict(item.split("=",1) for item in row["text"].split(" | ") if "=" in item)
            if "대학정보공시" in norm(fields.get("인증기준","")) and (name:=fields.get("교과목")):
                self.disclosed_certification.setdefault(name,[]).append(key)
        scope_names={alias for alias,_ in self.scope_alias}
        self.course_conjunctions=defaultdict(list)
        for name in self.by_name:
            # A course followed by the Korean conjunction 과 can end in an unrelated department name.
            joined=name+"과"
            for i in range(1,len(name)-1):
                if joined[i:] in scope_names:
                    self.course_conjunctions[joined[i:]].append(joined)
            if len(name)>=3:self.name_start[name[:2]].append(name)
        short=[re.escape(name) for name in sorted(self.by_name) if len(name)==2]
        self.short_titles=re.compile(r"(?<![가-힣\w])("+"|".join(short)+r")(?=(?:은|는|이|가|을|를|랑|와|과|의|도)?(?:[^가-힣\w]|$))")
        self.old_codes={c["course_code"] for c in knowledge.courses}
        self.old_names={norm(c["course_name"]) for c in knowledge.courses}

    def bind_course_columns(self,row):
        if row.get("kind")=="교과목":
            indexed=self.units[row["id"]]
            row.update({k:indexed[k] for k in ("year","term","category","competency","related_department") if indexed.get(k)
                        and (k!="category" or row["id"] not in self.category_fragments)})
            row.update({name:value for name,(value,_) in self.offering_fragments.get(row["id"],{}).items()})
        return row

    def offering_source_ids(self, ids):
        return list(dict.fromkeys(k for ident in ids for k in
                    (ident,*(s for _,sources in self.offering_fragments.get(ident,{}).values() for s in sources))))

    def scopes_in(self,q):
        matches=[];spans=[]
        for v,s in self.scope_alias:
            start=q.find(v)
            collisions=self.course_conjunctions.get(v)
            while start>=0 and collisions and any(q.endswith(title,0,start+len(v)) for title in collisions):
                start=q.find(v,start+len(v))
            if start<0 or any(a<=start and start+len(v)<=b for a,b in spans):continue
            matches.append(s);spans.append((start,start+len(v)))
        shift=study_session(q)
        if shift:
            profiles={dep:name for name,(dep,kind) in self.session_profiles.items() if kind==shift}
            matches=[{**s,"title":profiles[s["title"]]} if s["title"] in profiles else s for s in matches]
        return matches

    def named_courses(self,text):
        q=norm(text);matches=set()
        if (len(q)<=3 or re.search(r"['\"‘“『「]|학수번호|코드|학점|편성|이수구분|분류|영문명|학기|시수",text)):
            matches.update(m[1] for m in self.short_titles.finditer(text.casefold()))
        for i in range(len(q)-1):
            for name in self.name_start.get(q[i:i+2],()):
                if q.startswith(name,i):matches.add(name)
        # A department may contain a separate course title. Count that course only
        # when the question names it outside the department (or supplies its code).
        if matches:
            scopes=[norm(s["title"]) for s in self.scopes_in(q) if s["kind"] in DEPARTMENTS]
            inner={name for name in matches if any(name in dep for dep in scopes)}
            if inner:
                stripped=q
                for dep in sorted(scopes,key=len,reverse=True):stripped=stripped.replace(dep," "*len(dep))
                matches.difference_update(name for name in inner if name not in stripped)
                q=stripped
        found=list(explicit_title_spans(q,matches))
        for title in found.copy():
            series=re.fullmatch(r"(.+?)\d{1,2}",title)
            if not series:continue
            other=re.search(re.escape(title)+r"(?:과|와|이?랑|하고|및)(\d{1,2})(?=중|중에|두과목|중에서|은|는|의|$)",q)
            if other:
                expanded=series[1]+other[1]
                if expanded in self.by_name and expanded not in found:found.append(expanded)
        return found

    def course_evidence(self,text,departments,*,include_common=True):
        codes=[a.upper()+b for a,b in CODE_FIND.findall(text)]
        keys=[k for c in codes for k in self.by_code.get(c,())]
        keys.extend(k for name in self.named_courses(text) for k in self.by_name[name])
        return list(dict.fromkeys(k for k in keys if (not departments or self.units[k]["department"] in departments or self.session_labels.get(k) in departments
                    or include_common and self.units[k]["chapter"]=="교양 교육과정" and not self.units[k]["department"])
                    and self.units[k]["chapter"] in ("전공 교육과정","교양 교육과정")))

    def primary_course_rows(self, ids):
        """Prefer a course's own catalogue over repeats in departmental advice tables."""
        if len(ids)<2:return ids
        primary={self.units[key]["code"] for key in ids if not recommendation_row(self.units[key])}
        return [key for key in ids if self.units[key]["code"] not in primary or not recommendation_row(self.units[key])]

    def campus_degree_policy(self, question):
        """Use campus regulations when the requested criterion does not depend on a department."""
        q = norm(question)
        if (not PAGE.search(question) and self.recommendation_headings
                and re.search(r"(?:지정|권장)(?:교양(?:교과목|과목)?|교과목)",q)
                and re.search(r"뭔|뭐야|무엇|뜻|의미|정의|무슨(?:말|뜻)",q)
                and not re.search(r"학번|경과|대체|면제|성적표",q)):
            subjects=departments(self.knowledge,question)
            ids=[self.recommendation_headings[d] for d in subjects if d in self.recommendation_headings]
            if not subjects:
                ids=[min(self.recommendation_headings.values(),key=lambda key:self.units[key]["page"])]
            if ids:
                return {"op":"recommendation_meaning","subjects":subjects,"ids":ids}
        if PAGE.search(question) or re.search(r"성적표|이수내역|엑셀|개인판정|대체과목|대체요건|과목목록|과목이름",q):
            return None
        if "졸업" in q and re.search(r"학점(?:이외|외|말고|제외|빼고)",q) and self.graduation_rules:
            return {"op":"chapter_rule","subjects":[],"chapter":"졸업","question":question,"ids":self.graduation_rules,"direct_degree_conditions":True}
        if ("외국인" in q and re.search("topik|한국어능력",q) and re.search("공통|하한|최소",q)
                and not departments(self.knowledge,question)):
            return self.handbook.rules(question,"졸업")
        if ("부전공" in q and "학점" in q and "필수" in q and re.search(r"규정|공통|지정.{0,6}(?:상한|최대)",q)
                and not departments(self.knowledge,question)):
            return self.handbook.rules(question,"다전공 및 모듈형 교육과정")
        return None

    def named_course_comparison(self, question):
        """Bind a complete ordered set of printed offerings before comparing their columns."""
        if PAGE.search(question):return None
        titles=self.named_courses(question)
        if not 2<=len(titles)<=6 or CODE_FIND.search(question):return None
        wording=norm(question)
        for title in titles:wording=wording.replace(title," ")
        if (not re.search("각각|두(?:개|줄|수업|과목|강좌)|짝지|같은|서로|합계|합산|앞과목|뒤과목|원래순서",wording)
                or re.search("성적표|재수강|대체|전환|승인|면제|상한|미이수|요건|선수|선발|인증|폐지|담당교수|실시간|잔여석|경과|주차|소계에서|제외|수강제한|겹치|겹칠|겹친|교집합|동시에들",wording)):
            return None
        fields=catalogue_columns(question,wording,self.liberal_areas)
        if not fields:return None
        subjects=departments(self.knowledge,question)
        candidates=set(self.course_evidence(question,subjects))
        ids=[]
        for title in titles:
            group=[k for k in self.by_name[title] if k in candidates]
            if len(group)!=1 or group[0] in ids:return None
            row=self.units[group[0]]
            if any(row.get(field) in (None,"") for field in fields):return None
            ids.append(group[0])
        total="credits" in fields and bool(re.search(r"합(?:계|산|쳐|하면|을|도|이)|더하면",wording))
        return {"op":"courses","subjects":subjects,"ids":ids,"fields":fields,
                "ordered_catalogue":True,"credit_sum":total}

    def single_course_attributes(self, question):
        """Bind requested catalogue columns only when the printed course and offering are unique."""
        if PAGE.search(question) or self.current_offering(question):
            return None
        titles = self.named_courses(question)
        codes = {a.upper()+b for a,b in CODE_FIND.findall(question)}
        if len(titles)>1 or len(codes)>1 or not (titles or codes):
            return None
        q = norm(question)
        for title in titles:
            q = q.replace(title, " ")
        subjects = departments(self.knowledge, question)
        for subject in subjects:
            q = q.replace(norm(subject), " ")
        # A form or an explicitly deferred personal decision can frame a catalogue lookup.
        q=re.sub(r"교환학생(?=(?:용)?(?:지원서|신청서|양식))", "", q)
        q=re.sub(r"(?:개인)?졸업(?:요건|판정)(?:은|는|을|과는)?(?:나중에|추후에|별개로|제외하고|말고)", "", q)
        if (re.search(r"면제|졸업(?:요건|인증|가능|판정)|학점(?:부족|상한)|남은학점|몇학점(?:부족|남)|요건|재이수|재수강|"
                      r"선수|수강제한|폐지|변경|대체|동일과목|중복|부전공|복수전공|교직|자격|인정(?:여부|조건)|"
                      r"외국인|교환학생|교양영역|편성규모|과목수|담당교수|출석|분반|잔여석|선발|시험|"
                      r"선수과목|이수완료|제가이수|이수했|첨부|업로드|올린|교체|두과목|두강좌|이번학기|승인|"
                      r"로드맵|이수체계도|핵심역량|전공능력|페이지|몇쪽|목차|개설학과|주관학과|교양원|학번별", q)
                or COURSE_OBLIGATION.search(q) or re.search(r"(?:19|20)\d\d학번",q)):
            return None
        if re.search(r"성적표|이수내역|엑셀",q) and not re.search(r"책의|편람|편성표|교과과정|(?:교?과목|이수)단위|영문.{0,8}(?:이름|명칭|제목)",q):
            return None
        if (re.search(r"비교|합산|합쳐|차이|총학점|최소학점",q) and not COURSE_ID_PARTS.search(q)
                and not re.search(r"보탤|보태|이론.{0,5}실[기습]|실[기습].{0,5}이론",q)):
            return None
        if "졸업학점" in q and not re.search(r"보태|보탤|더해|더하|추가|얻|취득|쌓|보탬",q):
            return None
        ids = self.course_evidence(question, subjects)
        if not subjects and not RECOMMENDATION.search(q):
            ids=self.primary_course_rows(ids)
        if len(ids)!=1:
            return None
        row = self.units[ids[0]]
        if codes and row.get("code") not in codes:
            return None
        fields = catalogue_columns(question,q.replace("학점교류","교류"),self.liberal_areas)
        for field, pattern in (
            ("english",r"(?:영문|영어).{0,20}(?:과목명|교과목명|강좌명|명칭|이름|제목|표기)|영어(?:로|목록)|english(?:course)?(?:name|title|명)"),
            ("category",r"(?:편성|전공|공식|책의|과목의)분류|분류명|필수.{0,10}선택|선택.{0,10}필수"),
            ("code",r"식별(?:번호|자|코드)|고유번호|과목번호|수강검색용번호"),
            ("theory_hours",r"강의식|이론|강의.{0,9}실[기습]|실[기습].{0,9}강의|lecturehours"),
            ("practical_hours",r"실기|실습|labhours"),
        ):
            if field=="english" and "name" in fields and EXCLUDED_ENGLISH_TITLE.search(q):continue
            if re.search(pattern,q) and field not in fields:
                fields.append(field)
        if re.search(r"(?:표준|권장|편성|이수|수강)시기|배정타이밍",q):
            fields += [k for k in ("year","term") if k not in fields]
        if not fields:
            if re.search(r"계획서|양식|신청서|편성표|과목표|확인서|표의|입력칸|식별|단위|검색창|지도상담|이수시기",q):
                return {"op":"courses","subjects":subjects,"ids":ids,"fields":[],"read_printed_row":True}
            return None
        if any(row.get(k) in (None,"") for k in fields):return None
        plan={"op":"courses","subjects":subjects,"ids":ids,"fields":fields}
        if (codes and fields==["name"] and re.search(r"국문|우리말|한글|한국어",q)
                or fields==["code"] and COURSE_ID_PARTS.search(q)):
            plan["bound_catalogue_field"]=True
        return plan

    def current_offering(self,question,subjects=()):
        q=norm(question)
        live=[name for name,pattern in (
            ("담당 교수",r"(?:담당|맡는|어떤)교수|교수님?.{0,5}맡|누가(?:강의|수업)(?:하|해|을맡)"),
            ("강의실 배정",r"강의실.{0,6}(?:위치|호수|번호|배정|어디)"),
            ("시험 평가 방식",r"(?:중간|기말)(?:고사|시험).{0,8}(?:비율|퍼센트|반영|날짜|일정|대면|방식)|평가비율"),
            ("폐강 확정 여부",r"폐강(?:이|으로)?(?:확정|결정|됐|되었|인가요)|(?:이번주|오늘|이번학기|현재).{0,12}폐강(?:여부|인지|된분반)"),
            ("분반의 현재 수강 가능 인원",r"(?:이번학기|현재|지금|실시간).{0,12}(?:분반정원|잔여석|남은자리|빈자리)"))
              if re.search(pattern,q)]
        if "담당 교수" in live and re.search(r"팀티칭|공동강의|여러(?:전공|학과|명의?교수)|한(?:전공|학과|명의?교수).{0,10}(?:교수|만)",q) and not re.search(r"성함|이름|연락처|누구|이번학기",q):
            live.remove("담당 교수")
        if not live or re.search("책임교수|주임교수|지도교수|원본.{0,5}쪽",q):return None
        names=self.named_courses(question)
        codes=CODE_FIND.findall(question)
        availability=bool(LIVE_REGISTRATION.intersection(live))
        if availability and re.search(r"폐강(?:의|이되는)?(?:기준|조건|절차)|환불|대체과목",q):return None
        if not names and not codes and not availability:return None
        rest=q
        for name in names:rest=rest.replace(name," ")
        # The date of an administrative event is not the course placement or practice period.
        rest=re.sub(r"(?:이번|지난|다음|해당|현재|올|다가오는)(?:정규)?(?:학기|주)","",rest)
        fields=requested_course_fields(rest,self.liberal_areas)
        if "practical_weeks" in fields and not re.search(r"실습기간|몇주|주수|주차",rest):
            fields.remove("practical_weeks")
        scope=departments(self.knowledge,question) or list(subjects)
        ids=self.course_evidence(question,scope) if fields and (names or codes) else []
        return {"op":"current_offering","subjects":scope,"ids":ids,"fields":fields,"current":live,
                "question":question}

    def foundation_list_plan(self, question, subjects=()):
        q = norm(question)
        if (not re.search(r"과목(?:명|이름|목록)|교과목명|무슨(?:수업|과목)|어떤(?:수업|과목)|뭐(?:를|가)?들어", q)
                or PAGE.search(question) or re.search(r"면제|인증|대체|이수했|이수한|성적표", q)):
            return None
        offerings = [self.units[k] for k in self.foundation_offerings]
        areas = list(dict.fromkeys(norm(r["area"]) for r in offerings if r.get("area")))
        matched = foundation_area_names(question, areas)
        if not matched:
            return None
        scope = departments(self.knowledge, question) or list(subjects)
        field = ""
        ids = [r["id"] for r in offerings if norm(r["area"]) in matched]
        ids.extend(k for k in self.foundation_rule_ids if self.units[k]["kind"]=="표행"
                   and any(a in norm(self.units[k]["text"]) for a in matched))
        if len(scope)==1:
            _,_,tracks = department_track_rows(self,q,scope[0])
            if tracks:
                field,source = self.college_fields.get(tracks[0]["college"],("",None))
                if source:ids.append(source)
        return {"op":"foundation_list","subjects":scope,"areas":matched,"field":field,
                "ids":list(dict.fromkeys(ids))}

    def foundation_waiver_plan(self,question,subjects=()):
        if not foundation_and_waiver(question) or not self.waiver_score_ids or PAGE.search(question):return None
        scope=departments(self.knowledge,question) or list(subjects)
        if len(scope)>1:return None
        ids=[*self.foundation_rule_ids,*self.foundation_offerings,*self.waiver_score_ids]
        field=""
        if scope:
            _,_,selected=department_track_rows(self,norm(question),scope[0])
            if len(selected)==1:
                track,=selected
                ids.append(track["id"])
                field,source=self.college_fields.get(track["college"],("",None))
                if source:ids.append(source)
        return {"op":"foundation_waiver","subjects":scope,"ids":list(dict.fromkeys(ids)),
                "details":bool(re.search("전체|전부|모두|목록|과목명|이름",norm(question))),
                "field":field,"score_ids":self.waiver_score_ids}

    def program_identity_plan(self,question,names,codes):
        index=self.handbook
        code=(codes[0][0].upper()+codes[0][1]) if codes else ""
        alternatives=index.course_titles_by_code.get(code,()) if code else ()
        printed=norm(question)
        if (code and alternatives and code in self.by_code and not names and
                not re.search("모듈|디그리|과정별|융합전공|연계전공|동일과목|모든편성|전체목록|개설구분별",printed)):
            # A multi-line program table is a secondary listing. Prefer the matching
            # catalogue identifier for questions about the canonical offering itself.
            direct=self.single_course_attributes(question)
            if direct:return direct
        if not code:
            if names and names[0] not in index.course_rows:return None
            if not names or any(mark in question for mark in ("(","（")):
                matches=set(names)
                for pos in range(len(printed)-1):
                    matches.update(n for n in index.course_titles_start.get(printed[pos:pos+2],())
                                   if printed.startswith(n,pos) and (len(n)>2 or n==printed))
                names=list(explicit_title_spans(printed,matches))
                if len(names)!=1:return None
        if code and names and names[0] not in alternatives:return None
        title=names[0] if names else next(iter(alternatives)) if len(alternatives)==1 else ""
        program=[(rid,c) for rid,c,_ in index.course_rows.get(title,()) if not code or c==code]
        if not program:return None
        q=norm(question).replace(title,"")
        fields=[key for key,pattern in EXPLICIT_FIELDS.items() if re.search(pattern,q)]
        regular=[k for k in self.by_name.get(title,()) if self.units[k]["chapter"] in ("전공 교육과정","교양 교육과정")
                 and (not code or self.units[k]["code"]==code)]
        if regular and ("code" not in fields or {c for _,c in program}<={self.units[k]["code"] for k in regular}):return None
        if not fields and not code and q.strip(" ?!.,"):return None
        if re.search("졸업|부족|면제|성적표|수강신청기간|모집",q):return None
        return {"op":"program_course_identity","subjects":[],"ids":list(dict.fromkeys([*regular,*(r for r,_ in program)])),
                "regular_rows":regular,"title":title,"code":code,"fields":fields or ["name","code","credits"],
                "complete_list":bool(re.search("전부|전체|모든|모두|학과별로|각학과",q)),
                "count_codes":bool(re.search("몇(?:개|종|가지)|총수|개수",q))}

    def catalog_lookup(self,question,subjects=()):
        """Bind a named course before reusing a previous turn's subject or evidence."""
        if plan:=self.foundation_waiver_plan(question,subjects):return plan
        if plan:=self.foundation_list_plan(question,subjects):return plan
        if live:=self.current_offering(question,subjects):return live
        if RECOMMENDATION.search(norm(question)):
            if PAGE.search(question):return None
            return recommended_course_plan(self,question,departments(self.knowledge,question) or subjects)
        names=self.named_courses(question)
        codes=CODE_FIND.findall(question)
        if (names or codes) and other_major_recognition(question):
            offering_scopes=[s for s in departments(self.knowledge,question)
                             if re.search(re.escape(norm(s))+r"(?:의|편람|교육과정|에서(?:개설|편성|운영))",norm(question))]
            ids=self.course_evidence(question,offering_scopes,include_common=False)
            if codes:
                stated={a.upper()+b for a,b in codes}
                ids=[key for key in ids if self.units[key]["code"] in stated]
            offerings={(self.units[key].get("department"),self.units[key].get("name"),self.units[key].get("credits")) for key in ids}
            if len(offerings)==1:
                return {"op":"courses","subjects":offering_scopes,"ids":ids,"fields":["name","credits","category"],
                        "home_recognition":True}
        if (not subjects and len(names)<=1 and len(codes)<=1 and not departments(self.knowledge,question)
                and (extra:=self.program_identity_plan(question,names,codes))):
            return extra
        # A shortened title next to a credit value can identify a catalogue course.
        # Only expand a unique printed title; the normal lookup still checks every offering.
        if not names and not codes and re.search("전필|전선|전공\\s*(?:필수|선택)|이수구분",question):
            short=re.search(r"(?<![가-힣])([가-힣]{2,12}?)(?:은|는|이|가)?\s+(?=\d+(?:\.\d+)?\s*학점)",question)
            if short and short[1] not in {"과목","교과목","수업","교양","전공","필수","선택","전필","전선","학점","총점","영역","이수","학기"}:
                matches=[title for title in self.by_name if title.endswith(short[1]) and len(title)>len(short[1])]
                if len(matches)==1:
                    question=question[:short.start(1)]+matches[0]+question[short.end(1):]
                    names=matches
        if not names and not codes:return None
        if len(set((a.upper(),b) for a,b in codes))>1:return None
        rest=norm(question)
        if "부전공" in rest and re.search("단일전공|주전공|본전공",rest):
            scope=departments(self.knowledge,question) or list(subjects)
            if plan:=minor_mark_plan(self,question,scope,[a.upper()+b for a,b in codes]):return plan
        if restricted_offerings(self.knowledge,rest):return None
        for name in names:rest=rest.replace(name," ")
        rest=rest.replace("학쩜","학점")
        if (len(names)>1 and re.search("하계|동계|여름|겨울|계절",rest) and re.search("표기|편성학기|학기",rest)
                and re.search("나눠|나누|비교|각각|중|구분",rest)
                and not re.search("주수|몇주|오래|학점|시수|학년",rest)):
            scope=departments(self.knowledge,question) or list(subjects)
            ids=self.course_evidence(question,scope)
            if all(any(key in self.by_name[name] for key in ids) for name in names):
                return {"op":"term_comparison","subjects":scope,"ids":ids,"names":names}
        if len(names)<=1 and placement_request(rest):
            scope=departments(self.knowledge,question) or list(subjects)
            ids=self.course_evidence(question,scope)
            if self.roadmap_offerings.intersection(ids) and len({course_title(self.units[k]["name"]) for k in ids})==1:
                requested=[key for key,pattern in (("학년","학년"),("학기","학기"),("로드맵의 전공능력 열","능력|어느열")) if re.search(pattern,rest)]
                return {"op":"roadmap_cells","ids":ids,"subjects":scope,"requested":requested or ["학년","학기","로드맵의 전공능력 열"],
                        "all_departments":bool(re.search("전부|모든학과|학과별로모두|전체목록",rest))}
        fields=catalogue_columns(question,rest,self.liberal_areas)
        current_year=student_year(rest)
        if current_year:
            if "year" not in fields:fields.append("year")
            if re.search("학기|계절|방학|언제",rest) and "term" not in fields:fields.append("term")
        if (len(names)==1 and not codes and names[0] in self.eligibility_notes
                and set(fields)<={"year","term"} and re.search("신청|수강|들을수",rest)
                and re.search("학년|학기|새내기|방학",rest) and not re.search("기간|대기|취소|교환|선수|전부|모든학과",rest)):
            scope=departments(self.knowledge,question) or list(subjects)
            notes=[k for k in self.eligibility_notes[names[0]] if not scope or self.units[k]["department"] in scope]
            if notes and len(scope)<=1:
                covered={self.units[k]["department"] for k in notes}
                offered={self.units[k]["department"] for k in self.by_name[names[0]] if self.units[k]["department"]}
                return {"op":"course_scope","subjects":scope,"ids":self.course_evidence(question,scope),
                        "fields":fields or ["year","term"],"question":question,"student_year":current_year,
                        "eligibility_ids":notes,"eligibility_title":names[0],
                        "confirm_department":not scope and bool(offered-covered)}
        if (len(names)==len(codes)==1 and set(fields)<={"name","code"}
                and re.search(EXPLICIT_FIELDS["code"],rest)
                and re.search(r"맞|확인|검토|옮|일치|메모|틀|다른|달라|다른가|번호인지|코드인지",rest)):
            explicit=departments(self.knowledge,question)
            scope=explicit or list(subjects)
            code=codes[0][0].upper()+codes[0][1]
            named=set(self.by_name[names[0]])
            by_title=[k for k in self.course_evidence(question,scope) if k in named]
            by_code=[k for k in self.by_code.get(code,()) if self.units[k]["chapter"] in ("전공 교육과정","교양 교육과정")]
            if by_title:
                overlap=set(by_code).intersection(by_title)
                if overlap:
                    by_title=[k for k in by_title if k in overlap]
                    by_code=by_title
                return {"op":"course_identity","subjects":scope,"ids":list(dict.fromkeys([*by_title,*by_code])),
                        "title_ids":by_title,"code_ids":by_code,"entered_code":code}
        categories=set(re.findall("전공필수|전공선택|기초교양|균형교양|확대교양|전필|전선",rest))
        if len(categories)>1 and "category" not in fields:fields.append("category")
        stated_category=bool(categories)
        verify_offering=bool(stated_category and re.search("옮|입력|기입|적었|적어|써주|썼|맞|구분",rest))
        if verify_offering and "category" not in fields:fields.append("category")
        obligation=bool(COURSE_OBLIGATION.search(rest))
        if obligation and re.search(r"둘(?:을|다|모두)|두(?:과목|개)(?:을|를)?(?:다|모두)",rest):return None
        if obligation and "category" not in fields:fields.append("category")
        title_only=bool(names and not codes and re.fullmatch(r"\s*(?:요|이요|이요\?|[?!.,。])*\s*",rest))
        if title_only:fields=["category","credits"]
        scope_text=rest.replace("각각","") if len(names)+len(codes)==1 and len(fields)>1 else rest
        if len(names)+len(codes)==1 and fields and re.search("과목표|편성표|복사|기입|정리",scope_text):
            # A document the student is transcribing into is not the requested data source.
            scope_text=re.sub(r"(?:이수내역|성적표)(?:을|를|에|의)?(?=정리|입력|기입|옮|적)", "",scope_text)
        if not fields or re.search("면제|부족|중복|비교|차이|합계|합쳐|합산|각각|시수|몇시간|대체|인정|졸업인증|졸업요건|졸업학점|성적표|이수내역|수강제한|선수|재수강|재이수|전환|추천|권장|폐지|변경|두번|예외|근거|개설학과|주관|성적|부전공",scope_text):return None
        if "졸업" in rest and not obligation:return None
        explicit=departments(self.knowledge,question)
        subjects=explicit or list(subjects)
        own_offerings=bool(explicit and re.search("개설|편성한|학과의|전공과목",rest))
        ids=self.course_evidence(question,subjects,include_common=not own_offerings)
        if not ids and subjects and not explicit:ids=self.course_evidence(question,())
        if not subjects and not obligation and not verify_offering and not RECOMMENDATION.search(rest):
            ids=self.primary_course_rows(ids)
        if codes:
            exact={a.upper()+b for a,b in codes}
            ids=[k for k in ids if self.units[k]["code"] in exact]
        if "교양" in rest and "전공과교양" not in rest and not verify_offering:
            ids=[k for k in ids if self.units[k]["chapter"]=="교양 교육과정"]
        elif subjects:
            local=[k for k in ids if self.units[k]["department"] in subjects or self.session_labels.get(k) in subjects]
            if local:ids=local
        if not ids:return None
        if (len(names)>1 and "practical_weeks" in fields and re.search("오래|더긴|긴쪽|짧은|장기",rest)):
            season="동계" if re.search("동계|겨울",rest) else "하계" if re.search("하계|여름",rest) else ""
            return {"op":"course_duration_compare","subjects":subjects,"ids":ids,"names":names,"season":season,
                    "fields":fields,"shortest":bool(re.search("짧은|짧게|더짧",rest))}
        if len({self.units[k]["code"] for k in ids})!=1:
            if len(names)!=1 or codes or re.search("학과별|비교|각각|모두|차이|전부",rest):return None
            offers=[self.units[k] for k in ids]
            if len({r["department"] or "공통 교양" for r in offers})<2:return None
            if fields==["credits"] and len({r.get("credits") for r in offers})==1:
                # A referenced course's printed credit is distinct from the effect of taking it again.
                refers_to_course=re.search(r"(?:그|해당|이)(?:교과목|과목|수업)|표에적힌",rest)
                if not refers_to_course or repeated_credit_change(question):return None
            return {"op":"course_scope","subjects":[],"ids":ids,"fields":fields,"verify_offering":verify_offering,
                    "course_obligation":obligation,"student_year":current_year,"question":question}
        only_columns=bool(fields and exclusively_requested_columns(rest))
        plan={"op":"courses","subjects":subjects,"ids":ids,"fields":fields,
              "bound_catalogue_field":(len(fields)==1 or only_columns) and not obligation,
              "title_only":title_only,"verify_offering":verify_offering}
        if obligation:
            plan["course_obligation"]=True
            areas={norm(self.units[k].get("area") or "") for k in ids if self.units[k]["chapter"]=="교양 교육과정"} - {""}
            if areas:
                plan["obligation_rules"]=[k for k in self.general_rules if self.units[k]["kind"]=="본문" or
                    (area:=re.search(r"(?:^|\|)\s*영역\s*=\s*(?:\d+\.)?\s*([^|]+)",self.units[k]["text"])) and norm(area[1]) in areas]
        return plan

    def catalogue_value_choice(self, question):
        q=norm(question)
        if not re.search("골라|고르|고를|어느쪽|어떤쪽|해당하는수업|해당하는과목",q):
            return None
        fields=[k for k in ("related_department","competency") if re.search(EXPLICIT_FIELDS[k],q)]
        if len(fields)!=1:return None
        names=self.named_courses(question)
        if len(names)<2:return None
        focus=q
        for title in sorted(names,key=len,reverse=True):focus=focus.replace(title," ")
        if any(re.search(pat,focus) for k,pat in EXPLICIT_FIELDS.items() if k not in (fields[0],"name")):
            return None
        field=fields[0]
        candidates=list(dict.fromkeys(k for title in names for k in self.by_name[title]))
        targets={norm(self.units[k][field]) for k in candidates if self.units[k].get(field) and norm(self.units[k][field]) in focus}
        if len(targets)!=1:return None
        target=targets.pop()
        subjects=departments(self.knowledge,focus.replace(target," "))
        if subjects:
            candidates=[k for k in candidates if (self.session_labels.get(k,self.units[k]["department"]) in subjects or
                        self.units[k]["chapter"]=="교양 교육과정")]
        if not all(any(k in self.by_name[name] for k in candidates) for name in names):return None
        return {"op":"catalogue_value_choice","subjects":subjects,"ids":candidates,"fields":[field],"target":target}

    def catalogue_size_and_requirement(self,question):
        q=norm(question)
        if not re.search("능력별|전공능력",q) or not re.search("전공합계|주전공계|전공이수학점",q):return None
        count=re.search(r"(\d+)\s*(?:개\s*)?과목\D{0,9}(\d+(?:\.\d+)?)\s*학점",question)
        tracks=[track for track in TRACKS if track in q]
        if not count or len(tracks)!=1:return None
        stated=(int(count[1]),float(count[2]))
        scopes=departments(self.knowledge,question)
        matches=[]
        for department,entries in self.department_tables.rows.items():
            for key,kind,_,_,session,_ in entries:
                offering=session or department
                if kind!="전공능력별 편성 규모" or scopes and offering not in scopes:continue
                if catalogue_size(self.units[key])==stated:matches.append((key,offering))
        if len(matches)!=1:return None
        key,school=matches[0]
        plan=self.track_options([school],"major",tracks)
        if not plan or len(plan["ids"])!=1:return None
        return {**plan,"op":"catalogue_size_and_requirement","table_id":key,
                "ids":[key,*plan["ids"]],"scope_from_printed_totals":not scopes}

    def track_options(self, subjects, field, tracks):
        if len(subjects)!=1 or field not in TRACK_FIELDS.values():return None
        department=subjects[0]
        parent=self.session_profiles.get(department,(department,None))[0]
        ids=[key for key in self.by_dept.get(parent,()) if self.units[key]["kind"]=="학점구조"
             and self.units[key].get("track") in tracks and
             (department not in self.session_profiles or self.session_labels.get(key)==department)]
        if not ids:return None
        return {"op":"track_options","subjects":subjects,"ids":ids,"field":field}

    def ordered_course_plan(self,question,previous,subjects):
        q=norm(question)
        if not re.search(r"앞(?:쪽|과목|수업|에서|의것)|뒤(?:쪽|의것)|첫(?:째|번째)|처음(?:것|과목)|두번째|나중에말한|그두과목",q):
            return None
        prior=list(dict.fromkeys(a.upper()+b for a,b in CODE_FIND.findall(previous)))
        current={a.upper()+b for a,b in CODE_FIND.findall(question)}
        sum_hours=(re.search("합|더하|더한",q) and re.search("시수|시간",q) and re.search("이론|실기|실습",q))
        if len(prior)==len(current)==1 and not current.intersection(prior) and sum_hours and re.search("앞(?:에서|의)?(?:수업|과목)",q):
            prior.extend(current)
        if len(prior)!=2 or not current<=set(prior):return None
        ids=[]
        for code in prior:
            offers=[k for k in self.course_evidence(code,subjects) if self.units[k]["code"]==code]
            if not offers:return None
            ids.extend(offers)
        omit=None
        if re.search("빼면|제외하면|제외했|뺀다면",q):
            if re.search("앞(?:쪽|의)?과목|첫(?:째|번째)|처음(?:것|과목)",q):omit=0
            elif re.search("뒤(?:쪽|의)?과목|두번째|나중에말한",q):omit=1
        additional=[k for k in ("competency","related_department") if re.search(EXPLICIT_FIELDS[k],q)]
        sums=[h for h in ("이론시수","실기시수") if h[:2] in q] if sum_hours else []
        return {"op":"ordered_courses","subjects":subjects,"ids":ids,"codes":prior,"omit":omit,"additional_columns":additional,
                **({"sum_hours":sums} if sums else {})}

    def policy_section(self,question):
        q=norm(question)
        for department in departments(self.knowledge,question):q=q.replace(norm(department),"")
        if not re.search("신청|자격|편입|추천|허용|선발|졸업논문|논문평가|포기|중복인정",q):return None
        subjects=[s for s in self.scopes if s["kind"]=="주제" and norm(s["title"]) in q
                  and s["chapter"]=="다전공 및 모듈형 교육과정"]
        if not subjects and re.search("제[12]전공",q):
            subjects=[s for s in self.scopes if s["title"]=="복수전공" and s["kind"]=="주제"]
        if len(subjects)!=1:return None
        scope=subjects[0]
        terms=[w for w in ("편입","졸업논문","포기","중복","면제","추천","신청","선발","이수학기") if w in q]
        ranked=[]
        for key,r in self.units.items():
            if not scope["start"]<=r["page"]<=scope["end"] or r["kind"]!="본문":continue
            body=norm(r["text"])
            hits=sum(1 for w in terms if w in body)
            if hits:ranked.append((hits,key))
        if not ranked:return None
        ranked.sort(key=lambda pair:(-pair[0],pair[1]))
        role=[name for word,name in (("편입","편입생"),("유학생","유학생"),("외국인","외국인"),("신입생","신입생")) if word in q]
        plan={"op":"policy","section":scope["title"],"subjects":[],"applicants":role,"ids":[k for _,k in ranked[:4]]}
        # A multiple-major application may be the background to a question
        # about earning credit twice for the same completed subject.
        duplicate=re.search("두번|두배|이중|중복|한번더|두차례",q)
        repeated=re.search(r"재수강|재이수|(?:같은|동일)(?:교과목|과목|수업).{0,10}다시(?:이수|수강|들)",q)
        if self.repeat_rules and repeated and duplicate and "학점" in q and not re.search("소급|지정되기전|나중에지정",q):
            plan["ids"]=list(dict.fromkeys([*plan["ids"],*self.repeat_rules]))
            plan["repeat_rule_ids"]=self.repeat_rules
            amounts=[float(v) for v in re.findall(r"(?<![\d.])(\d+(?:\.\d+)?)\s*학점",question)]
            if len(amounts)>=2 and amounts[0]==amounts[1]:
                plan["equal_attempt_credits"]=amounts[0]
        return plan

    def department_location(self,question,subjects=()):
        q=norm(question)
        if not (re.search("첫(?:페이지|쪽|면)|시작(?:페이지|쪽|면)|어느(?:페이지|쪽|면)에서시작",q)
                or "목차" in q and re.search("pdf|뷰어|물리|인쇄|쪽수|몇면|몇쪽",q)):
            return None
        named=departments(self.knowledge,question) or list(subjects)
        scopes=[s for s in self.scopes if s["kind"] in DEPARTMENTS and s["title"] in named]
        if len(scopes)!=1:return None
        return {"op":"department_location","subjects":named,"scope_id":scopes[0]["id"]}

    def select(self,question,previous=""):
        q=norm(question)
        if location:=self.department_location(question):return location
        historic=self.historical_credits.plan(question,previous)
        page=PAGE.search(question)
        if page and "발췌" not in q and (int(page[1])>19 or re.search("전체편람|원본pdf|전체pdf|인쇄쪽|인쇄면|책자",q)):
            physical=int(page[1])+(8 if re.search("인쇄|책자",q) else 0)
            if historic and all(self.units[k]["page"]==physical for k in historic["ids"]):return historic
            subjects=departments(self.knowledge,question)
            if rule_kind(question) and (rule := self.department_rules.plan(question, subjects, physical)):
                return rule
            if (rec:=recommended_course_plan(self,question,subjects,page=physical)) and "fields" in rec:
                return {"op":"page","page":physical,"question":question,"recommended":rec}
            if len(subjects)==1:
                table=self.department_tables.select(question,subjects[0],self.session_profiles,physical_page=physical)
                if table:return table
            return {"op":"page","page":physical,"question":question}
        if historic:return historic
        if common:=self.campus_degree_policy(question):return common
        if graduation_overview.is_overview(question):
            subjects=departments(self.knowledge,question)
            if plan:=graduation_overview.overview_plan(self,question,subjects,TRACKS):return plan
        if topic:=policy_subject(question):
            if provision:=self.handbook.provisions.plan(topic,question,departments(self.knowledge,question)):return provision
        if (self.integrated_major_rules and re.search("통합학부|주트랙|부트랙",q) and "융합전공" in q
                and re.search("선택|의무|추가|이수해야|꼭|전과|편입|트랙제",q)):
            return {"op":"integrated_major_rule","subjects":[],"ids":self.integrated_major_rules,"question":question}
        if plan:=self.foundation_waiver_plan(question):return plan
        if plan:=self.foundation_list_plan(question):return plan
        if choice:=self.catalogue_value_choice(question):return choice
        if comparison:=self.catalogue_size_and_requirement(question):return comparison
        if live:=self.current_offering(question):return live
        if example:=illustrative_shortfall(question):
            track,field,amount=example
            comparison=self.track_options(departments(self.knowledge,question),field,[track])
            if comparison:return {**comparison,"op":"illustrative_shortfall","stated":amount}
        if not page and RECOMMENDATION.search(q):
            if rec:=recommended_course_plan(self,question,departments(self.knowledge,question)):return rec
        if "공시" in q and "산학협력인증" in q and not re.search("조합|중복|합산|과목수|몇과목|학점",q):
            names = certification_categories(self.disclosed_certification,q)
            if names:
                ids = [key for name in names for key in self.disclosed_certification[name]]
                return {"op":"certification_limit","subjects":[],"ids":ids,"question":question,"disclosure":True}
        if ("산학협력인증" in q and re.search("구분|분야|서로다른|중복|두과목|한과목씩|두종류|조합|두실습",q) and self.certification_limits):
            return {"op":"certification_limit","subjects":[],"ids":self.certification_limits,"question":question}
        if specific:=self.handbook.program_plan(question,q):
            # A program title may occur inside one course name. A single program's
            # offering table cannot establish values for the rest of a student's list.
            keep=True
            if (specific["op"] in ("program_offerings","program_descriptions")
                    and re.search("학점|시간|시수|이론|실기|실습",q)):
                names=self.named_courses(question)
                if len(names)>1:
                    outside_titles=q
                    for name in sorted(names,key=len,reverse=True):
                        outside_titles=outside_titles.replace(name," ")
                    covered={norm(name) for _,name,_ in specific.get("descriptions",())}
                    covered.update(norm(f["과목"]) for _,f in specific.get("offerings",()))
                    if specific.get("program_key"):
                        offerings=self.handbook.catalog[tuple(specific["program_key"])]
                        covered.update(norm(f["과목"]) for code in specific["codes"] for _,f in offerings.get(code,()))
                    keep=(set(names)<=covered or self.handbook.named_program(outside_titles) is not None
                          or bool(re.search("마이크로디그리|나노디그리|교직과정|교과목개요",outside_titles)))
                    if not keep:
                        subjects=departments(self.knowledge,outside_titles)
                        if all(n in self.old_names for n in names) and (not subjects or subjects==["컴퓨터공학과"]):
                            # Use the existing named-course calculation for the handbook excerpt.
                            return None
                        ids=self.course_evidence(question,subjects)
                        if all(any(k in self.by_name[n] for k in ids) for n in names):
                            fields=[f for f,pattern in EXPLICIT_FIELDS.items() if re.search(pattern,outside_titles)]
                            if re.search("시수|시간",outside_titles):
                                fields.extend(("theory_hours","practical_hours"))
                            return {"op":"courses","subjects":subjects,"ids":ids,
                                    "fields":list(dict.fromkeys(["name",*fields]))}
            if keep:return specific
        department_scope=departments(self.knowledge,question)
        if "부전공" in q:
            codes=[prefix.upper()+number for prefix,number in CODE_FIND.findall(question)]
            if group:=minor_mark_plan(self,question,department_scope,codes):return group
        if asks_collective_obligation(question):
            codes=list(dict.fromkeys(prefix.upper()+number for prefix,number in CODE_FIND.findall(question)))
            if (codes or not self.named_courses(question)) and (group:=collective_obligation_plan(self,question,department_scope,codes)):
                return group
        if rule_kind(question) and (rule := self.department_rules.plan(question, department_scope)):
            return rule
        if course_threshold_question(question) and self.cohort_rules:
            courses=self.course_evidence(question,department_scope)
            if courses:
                types=[t for t in TRACKS if t in q]
                tracks=[k for d in department_scope for k in self.by_dept[d] if self.units[k]["kind"]=="학점구조"
                        and (not types or self.units[k]["track"] in types)]
                years=re.findall(r"(?<!\d)(\d{2}|\d{4})(?:학번|학년도)",q)
                example_only=not department_scope and len(types)==1
                if example_only:tracks=list(self.track_total_examples.get(types[0],{}).values())
                if any(y not in ("26","2026") for y in years):tracks=[]
                return {"op":"course_threshold","subjects":department_scope,"example_only":example_only,"ids":[*courses,*tracks,*self.cohort_rules]}
        if restricted_offerings(self.knowledge,q):return None
        if (len(department_scope)==1 and re.search("(?:학과|학부)(?:의|가|에서)?(?:지정|권장)",q)
                and not re.search("이전|경과|소급|전공필수|전필",q)):
            if department_scope==["컴퓨터공학과"]:return None
            ids=recommended_rows(self,department_scope[0])
            if ids:return {"op":"recommendations","subjects":department_scope,"ids":ids}
        if len(department_scope)==1:
            stats=self.department_tables.select(question,department_scope[0],self.session_profiles)
            if stats:return stats
            condition=required_credit_condition(question)
            if condition and not self.named_courses(question) and not CODE_FIND.search(question):
                return {"op":"required","subjects":department_scope,"credit_condition":condition}
        if (marginal_general_course(q) and department_scope in ([],["컴퓨터공학과"]) and
                any(name in self.old_names for name in self.named_courses(question))):
            return None
        if mapping:=self.handbook.goal_attribute_plan(q,department_scope):return mapping
        if definition:=self.handbook.category_definition_plan(q):return definition
        if score:=self.handbook.activity_score_plan(question):return score
        chapter=self.handbook.rule_chapter(question)
        if cohort_comparison(question) and self.cohort_rules and not (chapter=="졸업" and "인증" in q):
            subjects=departments(self.knowledge,question)
            local=[k for d in subjects for k in self.by_dept[d] if self.units[k]["kind"]=="표행"
                   and "경과조치=" in norm(self.units[k]["text"]) and any(word in norm(self.units[k]["text"]) for word in ("입학","적용연도","학번"))]
            return {"op":"cohort","subjects":subjects,"ids":[*self.cohort_rules,*local]}
        if checklist_question(question):
            subjects=departments(self.knowledge,question)
            if len(subjects)==1:
                plan=checklist_sources(self,question,subjects[0])
                if plan:return plan
        if re.search("전공필수|전필",q) and re.search("무슨|어떤|목록|과목명|과목.{0,3}알려|과목.{0,2}전부|전부.{0,4}과목",q):
            subjects=departments(self.knowledge,question)
            if (len(subjects)==1 and not CODE_FIND.search(question) and not self.named_courses(question)
                    and not re.search("부전공|비교|중에서|선수|이수한|학년|학기|시수|제외|학점이상|학점인|추천|권장|전공선택|전선",q)):
                return {"op":"required","subjects":subjects,"fields":["name","credits"]}
        lookup=self.catalog_lookup(question)
        if lookup and lookup.get("home_recognition"):return lookup
        if lookup and lookup.get("bound_catalogue_field") and lookup.get("fields")==["category"] and not chapter:
            return lookup
        if lookup and not chapter and (lookup["op"] in ("course_scope","course_identity","course_duration_compare","term_comparison","roadmap_cells","program_course_identity") or lookup.get("title_only") or lookup.get("course_obligation")
                or lookup.get("verify_offering") or all(self.units[k]["chapter"]=="교양 교육과정" for k in lookup["ids"])):
            return lookup
        if "표지" in q and re.search("편람|교육과정|캠퍼스|책자|표지에",q) and not self.named_courses(question) and not CODE_FIND.search(question):
            return {"op":"page","page":1}
        if pair:=self.named_course_comparison(question):return pair
        if not page and (single:=self.single_course_attributes(question)):
            return single
        section=self.policy_section(question)
        if section:return section
        if chapter and (section:=self.handbook.rules(question,chapter)):return section
        if general_credit_amount(question) is not None and not self.named_courses(question):return None
        if repeated_credit_change(question):
            targets=departments(self.knowledge,question)
            ids=self.course_evidence(question,targets)
            if (ids and len({course_title(self.units[k]["name"]) for k in ids})==1
                    and all(self.units[k].get("credits")==0 for k in ids)):
                # A student's stated balance is distinct from a department's graduation threshold.
                student=re.search(r"(?:총(?:취득|이수)?학점(?:은|이|이요)?(?:지금|현재)|(?:지금|현재)(?:총(?:취득|이수)?학점|누적학점)(?:은|이)?)"
                                  r"(\d{1,3}(?:\.\d+)?)(?=학점|이고|인데|입니다|이에요|예요|[,!?。]|$)",re.sub(r"\s+","",question))
                return {"op":"zero_credit_repeat","subjects":targets,"ids":ids,"fields":["credits"],
                        "stated_credits":float(student[1]) if student else None}
        field=credit_field(question,self.knowledge)
        requested=departments(self.knowledge,question) if field else []
        if requested and re.search(r"(?:교?과목|강좌|수업)(?:자체|한개|하나|당)",q):
            # A course's own credits and its department's graduation minimum are different values.
            # Leave questions about both values on the existing comparison routes.
            if not re.search(r"최소|부족|두기준|전후|각각|차이|졸업가능|판정",q):
                offerings=self.course_evidence(question,requested)
                if offerings and len({self.units[key].get("code") for key in offerings})==1:
                    return {"op":"courses","subjects":requested,"ids":offerings,"fields":["credits"],
                            "bound_catalogue_field":True}
        if requested and not re.search("교과목|과목수|학수번호|기초교양과목|필수과목명|개설|이수한",q):
            tracks=graduation_overview.requested_tracks(q,TRACKS)
            if tracks and re.search("비교|차이|같은폭|어느쪽",q):
                for t in TRACKS:
                    if t not in tracks and re.search(re.escape(t.removesuffix("전공"))+r"(?:에서|로가면|표|유형|일때)",q):
                        tracks.append(t)
            rows=[k for dep in requested for k in self.by_dept[dep] if self.units[k]["kind"]=="학점구조"
                  and (not tracks or any(t in norm(self.units[k]["track"]) for t in tracks))]
            if rows:
                fields=[field]
                if re.search("졸업|학점구조|소계|합계",q):
                    wording=re.sub("|".join(TRACKS),"",q)
                    if re.search("교양.{0,5}전공|전공.{0,5}교양",wording):
                        fields=list(dict.fromkeys([field,"general","major"]))
                return {"op":"tracks","subjects":requested,"ids":rows,"fields":fields}
        if page and int(page[1])<=19 and not re.search("전체편람|원본pdf|전체pdf|인쇄|책자",q):return None
        codes=list(dict.fromkeys(a.upper()+b for a,b in CODE_FIND.findall(question)))
        names=self.named_courses(question)
        standalone=q
        for name in sorted(names,key=len,reverse=True):standalone=standalone.replace(name," ")
        scopes=[s for s in self.scopes_in(q) if norm(s["title"]) in standalone
                or not any(norm(s["title"]) in n and n!=norm(s["title"]) for n in names)]
        if not scopes and previous and re.search(r"그학과|그전공|그과목|그럼|거기|그수업",q):
            scopes=self.scopes_in(norm(previous))
            if not names and not codes:
                codes=[a.upper()+b for a,b in CODE_FIND.findall(previous)]
        topics=[chapter for chapter,pat in TOPICS.items() if re.search(pat,q)]
        if names and all(n in self.old_names for n in names) and (not scopes or re.search("관련학과|개설학과|교양교육원",q)):
            if not any(c not in self.old_codes for c in codes):return None
        if "교양" in q and re.search("상한|초과|최소|최저",q) and re.search("예술대|간호학과|야간학과",q) and not re.search("이수유형|전공필수|전공선택",q):
            if not [s for s in scopes if s["title"] not in ("간호학과","예술대학","컴퓨터공학과")]:return None
        if re.search("재수강|중복.{0,4}인정|두번",q) and not scopes and not codes:return None
        if not scopes and not codes and not topics and not re.search("학수번호|코드|몇학점|영문|이수구분|개설|편성학기|과목명|과목이름",q):return None
        if not scopes and not codes and set(names)<=set(("현장실습","캡스톤디자인")) and not topics:return None
        new_dept=[s for s in scopes if s["title"]!="컴퓨터공학과"]
        explicit=bool(re.search(r"전체편람|전체pdf|창원캠퍼스|대학전체|전체교육과정",q))
        if not (new_dept or topics or explicit or any(c in self.by_code and c not in self.old_codes for c in codes)
                or any(n not in self.old_names for n in names)):return None
        # A comparison of caps in the existing common passage is already grounded in its own table.
        if not topics and not explicit and not codes and not names and re.search("예술대|예대",q) and re.search("컴공|컴퓨터공학",q) and "교양" in q:return None
        depts=[s["title"] for s in scopes if s["kind"] in DEPARTMENTS]
        colleges=[s["title"] for s in scopes if s["kind"]=="단과대학"]
        result={"op":"search","subjects":depts,"colleges":colleges,"chapters":topics}
        candidates=[]
        for c in codes:candidates.extend(self.by_code.get(c,[]))
        for name in names:candidates.extend(self.by_name[name])
        if candidates:
            local=[k for k in dict.fromkeys(candidates) if not depts or self.units[k]["department"] in depts or self.session_labels.get(k) in depts]
            if depts and not local and any(c in self.by_code for c in codes):
                return dict(result,op="unmatched_course",ids=list(dict.fromkeys(candidates))[:6])
            if local:
                canonical_rows=[k for k in local if self.units[k]["chapter"] in ("전공 교육과정","교양 교육과정")]
                rows=canonical_rows or local
                fields=[k for k,p in EXPLICIT_FIELDS.items() if re.search(p,q)]
                if re.search("수업시간|총시수|주당몇시간|몇시간수업",q):
                    fields.extend(k for k in HOUR_FIELDS.values() if k not in fields)
                if codes and "name" not in fields:fields.insert(0,"name")
                return dict(result,op="courses",ids=rows[:48],fields=fields,credit_sum=bool(re.search('합계|합하면|합쳐|함께.{0,12}몇학점|모두.{0,8}몇학점',q)))
        if depts and re.search("학점|졸업요건|전공요건|이수요건",q) and not re.search("과목수|편성표|교직|이수과목|인증|논문|선수|경과(?:표|조치|규정)|소급|갈음",q):
            tracks=graduation_overview.requested_tracks(q,TRACKS)
            rows=[k for dep in depts for k in self.by_dept[dep] if self.units[k]["kind"]=="학점구조" and
                  (not tracks or any(t in norm(self.units[k]["track"]) for t in tracks))]
            if rows:return dict(result,op="tracks",ids=rows)
        if not codes and depts and re.search("전공필수|전필",q) and re.search("목록|과목명|무슨과목|어떤|몇과목|몇개",q):
            return dict(result,op="required")
        score=Counter()
        for token in grams(question):
            pool=self.postings.get(token,())
            weight=log(1+len(self.units)/(len(pool) or 1))
            for k in pool:
                r=self.units[k]
                if depts and r["department"] not in depts and self.session_labels.get(k) not in depts and not (topics and r["chapter"] in topics):continue
                if colleges and r["college"] not in colleges:continue
                if topics and r["chapter"] not in topics:continue
                score[k]+=weight
        return dict(result,ids=[k for k,_ in score.most_common(9)])

    def retrieve_checked(self,plan,question):
        """On a weak or incomplete read, retry once using the student's named source and columns."""
        from .citations import relevant_candidates, withdrawal_provisions

        packet,rows=self.retrieve(plan)
        if plan["op"] in ("search","chapter_rule") and (clauses:=withdrawal_provisions(question,rows)):
            return {"학적 변경에 따른 이수 처리 조항":[r["text"] for r in clauses]},clauses,None
        if plan["op"]=="courses" and (hours:=compare_course_hours(question,packet.get("요청 과목의 편성표 값",[]))):
            packet["과목표 시수 비교"]=hours
        printed=packet.get("2026창원캠퍼스편람",[])
        if plan["op"]=="courses" and len(printed)==1 and "같은 편성행의 확인 가능한 열" in packet:
            fields=plan.get("fields") or []
            simple={"code","name","english","category","credits","year","term"}
            wording=norm(question)
            # A student's reason for filling in a form does not change its requested columns.
            requested_wording=re.sub(r"(?:총점|시험점수)(?:을|를)?(?:맞추|채우|관리하|계산하)(?:기위해(?:서)?|려고|려면|려는데)", "", wording)
            complex_request=re.search(r"선수|이수의무|재이수|재수강|대체|폐지|인정|자격|부족|차이|합산|근거|예외|면제|총점|성적비율|강의실|담당교수",requested_wording)
            if (fields and set(fields)<=simple and not complex_request and
                    not any(plan.get(k) for k in ("verify_offering","course_obligation","home_recognition","student_year","credit_sum"))):
                cells=packet["같은 편성행의 확인 가능한 열"]
                requested={label:labelled_value(label,field_value(key,cells[label])) for label,key in COURSE_FIELDS.items()
                           if key in fields and label in cells}
                hint={}
                if "배점" in wording and not re.search("과제|시험|평가|중간|기말",wording) and "학점" in cells:
                    requested["학점"]=labelled_value("학점",cells["학점"])
                    hint["배점의 의미"]="편성학점일 경우의 수치이며, 성적 평가의 배점은 이 과목 편성행으로 확인할 수 없음"
                if (re.search(r"만빼(?:줘|주|달)",wording) and len(requested)>1
                        and (not exclusively_requested_columns(wording) or re.search("제외|삭제|나머지|남기",wording))):
                    hint["확인할 표현"]="지정한 열만 추출한다는 뜻이라면 그 값을 안내하고, 두 열을 제외하려는지 확인"
                if all(key in {COURSE_FIELDS[k] for k in requested} for key in fields):
                    packet["요청한 단일 편성행의 열"]={"조회한 과목":printed[0].get("과목명"),"조회한 학수번호":printed[0].get("학수번호"),"요청한 열":requested,**hint}

        if plan["op"]=="courses" and (requested_titles:=titles_requested_by_code(question,printed)):
            packet["학수번호별 요청 명칭"]=requested_titles
            rows=[r for r in rows if r.get("code") in requested_titles]
        q=norm(question)
        if plan["op"]=="courses" and (plan.get("home_recognition") or other_major_recognition(question)):
            offerings={(o.get("학과"),o.get("과목명"),o.get("학점")) for o in printed}
            if len(offerings)==1:
                offering_school,name,credits=offerings.pop()
                if offering_school and name and isinstance(credits,(int,float)):
                    packet["타 학과 편성표에서 확인한 범위"]={"개설 학과":offering_school,"교과목":name,
                            "개설 학과에서의 편성학점":f"{credits:g}학점","주전공에서의 자동 전필 인정":"개설 학과 편성표만으로 확인 불가"}
        if (plan["op"]=="tracks" and re.search("전공(?:소계|합계)",q) and "총학점" in q
                and not re.search("교양|잔여|심화|최소전공|부족",q) and len({v.get("이수유형") for v in printed})>=2):
            grouped=defaultdict(list)
            for v in printed:
                if all(v.get(k) is not None for k in ("학과","이수유형","전공합계","졸업총학점")):
                    grouped[v["이수유형"],v["전공합계"],v["졸업총학점"]].append(v["학과"])
            if sum(map(len,grouped.values()))==len(printed):
                packet["이수유형별 전공합계와 졸업총학점"]=[{"해당 학과와 과정":depts,"이수유형":track,"전공합계":f"{major:g}학점","졸업총학점":f"{total:g}학점"}
                                           for (track,major,total),depts in grouped.items()]
        if plan["op"]=="tracks" and len(packet.get("2026창원캠퍼스편람",[]))==1:
            q=norm(question);r=packet["2026창원캠퍼스편람"][0]
            keys=("전공합계","졸업잔여학점","졸업총학점","교양합계")
            if ("졸업잔여" in q and re.search("전공(?:소계|합계|계)",q)
                    and re.search("교양.{0,4}(?:제외|빼|뺀)",q) and all(isinstance(r.get(k),(int,float)) for k in keys)):
                major,rem,total,gen=(r[k] for k in keys)
                packet["학점구조 산술 대조"]={"학과":r["학과"],"이수유형":r["이수유형"],
                    "전공과 졸업잔여의 합":f"{major:g} + {rem:g} = {major+rem:g}",
                    "총학점에서 교양을 뺀 값":f"{total:g} − {gen:g} = {total-gen:g}",
                    "두 결과가 일치":major+rem==total-gen}
        if plan["op"]=="search" and not relevant_candidates(question,rows,set()):
            alternative=self.catalog_lookup(question,plan.get("subjects",())) or self.handbook.recover(question)
            if alternative and alternative.get("ids"):
                recovered,verified=self.retrieve(alternative)
                if verified:return recovered,verified,{"from":"search","op":alternative["op"],"basis":"question_subject"}
            return {"자료범위":"질문 대상에 일치하는 편람 근거 미확인"},[],{"from":"search","basis":"no_subject_match"}
        if plan["op"]!="courses" or not plan.get("fields"):
            return packet,rows,None
        columns={**{value:label for label,value in COURSE_FIELDS.items()},**{value:label for label,value in HOUR_FIELDS.items()}}
        asked=norm(question)
        requested={field for field in plan["fields"] if field in columns and
                   (re.search(EXPLICIT_FIELDS[field],asked) or field in HOUR_FIELDS.values() and field.endswith("_hours") and "시수" in asked)}
        # The lookup also fetches weeks for an hours question to distinguish different table
        # layouts. That auxiliary column is a requested answer only when the student asks for duration.
        if not re.search(r"기간|몇주|주수|주차|몇쥬",asked):requested.discard("practical_weeks")
        original=[self.units[key] for key in plan.get("ids",[]) if key in self.units and self.units[key]["kind"]=="교과목"]
        def offering(row):
            return row["code"],self.session_labels.get(row["id"],row["department"]) or "",row["chapter"]
        expected={offering(row) for row in original}
        def missing(records):
            present=defaultdict(set)
            for row in records:
                if row["kind"]=="교과목":
                    present[offering(row)].update(k for k in requested if row.get(k) not in (None,""))
            return {key:sorted(requested-present[key]) for key in sorted(expected) if requested-present[key]}
        absent=missing(rows)
        if not absent:return packet,rows,None
        alternatives=[k for code in {s[0] for s in absent} for k in self.by_code[code]
                      if k not in plan["ids"] and offering(self.units[k]) in absent]
        if alternatives:
            packet,rows=self.retrieve(dict(plan,ids=[*plan["ids"],*alternatives]))
            if hours:=compare_course_hours(question,packet.get("요청 과목의 편성표 값",[])):
                packet["과목표 시수 비교"]=hours
        remaining=missing(rows)
        before=sorted({k for gaps in absent.values() for k in gaps})
        after=sorted({k for gaps in remaining.values() for k in gaps})
        if remaining:
            packet["개설 구분별로 확인되지 않은 열"]=[
                {"학수번호":code,"개설 구분":dept or chapter,"열":[columns[k] for k in gaps]}
                for (code,dept,chapter),gaps in remaining.items()]
        return packet,rows,{"from":"courses","basis":"same_code_and_offering","missing_before":before,"missing_after":after}

    def retrieve(self,plan):
        op=plan["op"]
        if op=="current_offering":
            checked,rows=({},[])
            if plan["fields"] and plan["ids"]:
                checked,rows,_=self.retrieve_checked({**plan,"op":"courses"},plan["question"])
            availability=bool(LIVE_REGISTRATION.intersection(plan["current"]))
            office="해당 학기 수강신청 시스템 또는 학과 공지" if availability else "해당 학기 강의계획서 또는 학과"
            return {"학기별 강의정보 확인":{"실시간 확인이 필요한 항목":plan["current"],"확인처":office,
                    "함께 요청한 편람 편성 항목":checked.get("2026창원캠퍼스편람",[])}},rows
        with self.knowledge.session() as s:
            if op=="graduation_overview":
                return graduation_overview.read_overview(self,s,plan,track_values,FETCH)
            if op=="department_location":
                loc=run(s,"""MATCH (scope:UniversityScope {id:$id})-[:COVERS]->(p:UniversityPage)
                    WHERE p.physical=scope.start
                    RETURN scope.title AS title,p.id AS id,p.physical AS page,p.printed AS printed""",id=plan["scope_id"]).single()
                if not loc:return {},[]
                facts={"학과·전공":loc["title"],"PDF 뷰어의 첫 면":loc["page"]}
                refs=[{"id":loc["id"],"page":loc["page"]}]
                if loc["printed"] is not None:
                    facts["편람에 인쇄된 첫 쪽"]=loc["printed"]
                    keys=[key for name,key in self.contents_lines.get(loc["printed"],()) if name==norm(loc["title"])]
                    if keys:refs.extend(r.data() for r in run(s,"MATCH (u:UniversityEvidence) WHERE u.id IN $ids RETURN u.id AS id,u.page AS page",ids=keys))
                return {"교육과정 시작 위치":facts},refs
            if op=="catalogue_size_and_requirement":
                rows=[entry["r"] for entry in run(s,FETCH,ids=plan["ids"])]
                table=next((r for r in rows if r["id"]==plan["table_id"]),{})
                track=next((r for r in rows if r["kind"]=="학점구조"),{})
                sizes=catalogue_size(table)
                if not sizes or track.get("major") is None:return {"자료범위":"두 표의 대응 값 미확인"},[]
                return {"편성 총량과 이수 기준의 대조":{"해당 학과":plan["subjects"][0],"이수유형":track["track"],
                        "전체 편성과목 수":sizes[0],"편성학점 합계":sizes[1],"학생의 전공 이수 기준":track["major"],
                        "제시한 두 수치로 확인한 학과":plan["scope_from_printed_totals"]}},rows
            if op == "department_rules":
                return department_rule_packet(s, plan, self.department_rules.revision)
            if op=="roadmap_cells":
                return placement_packet(s,plan,self.roadmap_revision,self.units)
            if op=="page":
                p=run(s,PAGE_FETCH,doc=DOC,page=plan["page"]).single()
                data=[{"id":p["id"],"page":p["page"],"본문":'\n'.join(filter(None,(p['text'],p['image_text']))),"인쇄쪽":p["printed"]}] if p else []
                packet={"편람원문":data,"요청PDF면":plan["page"]}
                if p and (rec:=plan.get("recommended")):
                    rows=[r["r"] for r in run(s,FETCH,ids=rec["ids"])]
                    if rows:
                        packet["학과 권장 교과목에서 조회한 값"]=recommended_course_values(rows,rec["fields"],asks_obligation=rec["asks_obligation"])
                        return packet,[*data,*rows]
                if p and plan.get("question"):
                    table=run(s,"""MATCH (p:UniversityPage {id:$page})-[:HAS_EVIDENCE]->(r:UniversityEvidence {kind:'표행'})
                        RETURN r.id AS id,r.page AS page,r.values AS values ORDER BY r.id""",page=p["id"])
                    matched=named_page_rows(plan["question"],table)
                    if matched:
                        packet["지정한 면에서 확인한 표의 행과 열"]=[fields for _,fields in matched]
                        return packet,[*data,*({"id":r["id"],"page":r["page"]} for r,_ in matched)]
                return packet,data
            if op=="required":
                rows=[r["id"] for r in run(s,"""MATCH (s:UniversityScope)-[:COVERS]->(:UniversityPage)-[:HAS_EVIDENCE]->(u:UniversityEvidence {kind:'교과목'})
                    WHERE s.title IN $depts AND (replace(u.category,' ','')='전공필수' OR u.id IN $corrected)
                    RETURN DISTINCT u.id AS id ORDER BY id""",depts=[self.session_profiles.get(d,(d,None))[0] for d in plan["subjects"]],
                    corrected=sorted(self.corrected_categories)) if norm(self.units[r["id"]].get("category") or "")=="전공필수"]
                parent_depts={self.session_profiles.get(d,(d,None))[0] for d in plan["subjects"]}
                rows.extend(k for k,(cat,_) in self.category_fragments.items() if cat=="전공필수" and self.units[k]["department"] in parent_depts)
                if shifts:=set(plan["subjects"]) & self.session_profiles.keys():
                    rows=[k for k in rows if self.session_labels.get(k) in shifts or self.units[k]["department"] in plan["subjects"]]
            else:rows=plan.get("ids",[])
            if op=="policy" or op=="chapter_rule" and "passage_ranges" in plan:
                rows=self.handbook.include_exception_headings(rows)
            rows=list(dict.fromkeys(part for k in rows for part in self.category_fragments.get(k,(None,(k,)))[1]))
            rows=self.offering_source_ids(rows)
            campus_rules=[]
            if op=="course_scope" and plan.get("course_obligation") and not plan.get("subjects"):
                names={course_title(self.units[key].get("name") or "") for key in plan["ids"]} - {""}
                campus_rules=[key for key in self.graduation_rules
                              if any(name in norm(self.units[key]["text"]) for name in names)]
                rows=list(dict.fromkeys([*rows,*campus_rules]))
            if "competency" in plan.get("fields",()) or "competency" in plan.get("additional_columns",()):
                rows=list(dict.fromkeys(part for k in rows for part in (k,*self.competency_fragments.get(k,("",()))[1])))
            rule_ids=plan.get("obligation_rules",[])
            if op in ("tracks","track_options") and plan.get("scope_id"):
                statement="""MATCH (scope:UniversityScope {id:$scope})-[:COVERS]->(:UniversityPage)
                    -[:HAS_EVIDENCE]->(u:UniversityEvidence {kind:'학점구조'})
                    WHERE u.id IN $ids AND u.department=scope.title RETURN properties(u) AS r"""
                result={r["r"]["id"]:r["r"] for r in run(s,statement,scope=plan["scope_id"],ids=rows)}
                gaps=[key for key in rows if key not in result]
                if gaps:
                    # These IDs were bounded by the same graph scope's title and page range.
                    result.update({r["r"]["id"]:r["r"] for r in run(s,FETCH,ids=gaps)})
            else:
                result={r["r"]["id"]:r["r"] for r in run(s,FETCH,ids=[*rows,*rule_ids,*plan.get("eligibility_ids",())])}
            if op=="chapter_rule":
                actual=[result[k] for k in rows if k in result]
                packet=self.handbook.packet(plan,actual,departments(self.knowledge,plan.get("question","")))
                if set(packet)-{"의무 여부를 물은 이수 권장 조항"}=={"조회한 장","해당 장의 원문과 규정 표"}:
                    hits=self.handbook.related_passages(plan,actual)
                    if hits:
                        passages,pages=read_source_passages(s,hits)
                        packet["조회한 쪽의 본문 단락과 표 주석"]=passages
                        return packet,[*actual,*pages]
                return packet,actual
        for k,row in result.items():
            self.bind_course_columns(row)
            if k in self.category_fragments:
                category,parts=self.category_fragments[k]
                if all(part in result for part in parts):
                    if len(parts)==1 and row.get("category"):
                        row["printed_category"]=row["category"]
                    row["category"]=category
        actual=[result[k] for k in rows if k in result]
        if op=="catalogue_value_choice":
            field,=plan["fields"]
            label=next(label for label,column in COURSE_FIELDS.items() if column==field)
            matched=[r for r in actual if r["id"] in plan["ids"] and r.get(field) and norm(r[field])==plan["target"]]
            if not matched:return {"자료범위":"선택 조건을 충족하는 편성 행 미확인"},[]
            selected=list(dict.fromkeys(r["name"] for r in matched))
            support=set(self.offering_source_ids([r["id"] for r in matched]))
            if field=="competency":
                support.update(k for r in matched for k in self.competency_fragments.get(r["id"],("",()))[1])
            return {"후보 과목의 열 대조":{"편성표 열":label,"일치한 표기":matched[0][field],"해당 과목명":selected}},[r for r in actual if r["id"] in support]
        if op=="registration":
            return registration.packet(plan,actual)
        if op=="course_identity":
            def offerings(ids):
                found=[]
                for k in ids:
                    if k in result:
                        row=result[k]
                        item={"과목명":row["name"],"학수번호":row["code"],
                              "개설 구분":self.session_labels.get(k,row["department"]) or "공통 교양"}
                        if item not in found:found.append(item)
                return found
            return {"과목명과 기입한 학수번호 대조":{"입력한 번호":plan["entered_code"],
                    "과목명으로 조회":offerings(plan["title_ids"]),"번호로 조회":offerings(plan["code_ids"])}},actual
        if op=="course_threshold":
            courses=[{"과목":r["name"],"편성학점":r["credits"]} for r in actual if r["kind"]=="교과목" and r.get("credits") is not None]
            rules=[r["text"] for r in actual if r["kind"]=="본문" and "졸업학점" in r["text"]]
            facts={"교과목":courses,"적용 근거":rules,"개별 과목 이수로 바뀌는 졸업 기준 학점":0}
            if limits:=[{"학과":r["department"],"이수유형":r["track"],"졸업총학점":track_values(r)["졸업총학점"]}
                        for r in actual if r["kind"]=="학점구조" and "졸업총학점" in track_values(r)]:
                facts["학과를 밝히지 않은 경우의 학과별 예시" if plan.get("example_only") else "질문에 명시한 학과의 기준"]=limits
            return {"과목 취득학점과 교육과정 졸업 기준":facts},actual
        if op=="ordered_courses":
            ordered=[]
            columns={label:k for label,k in COURSE_FIELDS.items()
                     if k not in ("competency","related_department") or k in plan.get("additional_columns",())}
            columns.update({h:HOUR_FIELDS[h] for h in plan.get("sum_hours",())})
            for code in plan["codes"]:
                options=[]
                for row in actual:
                    if row.get("code")!=code:continue
                    entry={label:row[k] for label,k in columns.items() if row.get(k) not in (None,"")}
                    entry["개설 구분"]=self.session_labels.get(row["id"],row["department"]) or "공통 교양"
                    if not any(entry.keys()==v.keys() and all(norm(entry[k])==norm(v[k]) for k in entry) for v in options):
                        options.append(entry)
                ordered.append(options[0] if len(options)==1 else {"학수번호":code,"편성표의 서로 다른 행":options})
            facts={"대화에서 학생이 지정한 순서의 과목":ordered}
            if plan.get("sum_hours") and all(isinstance(r.get(h),(int,float)) for r in ordered for h in plan["sum_hours"]):
                facts["지정한 두 과목의 시수 합계"]={h:f'{sum(r[h] for r in ordered):g}시수' for h in plan["sum_hours"]}
            if all("학점" in row for row in ordered):
                total=sum(r["학점"] for r in ordered)
                facts["두 과목의 편성학점 합계"]=total
                if plan["omit"] is not None:
                    omitted=ordered[plan["omit"]]
                    facts["제외하는 과목"]=omitted["과목명"]
                    facts["제외 후 편성학점 합계"]=total-omitted["학점"]
            return facts,actual
        if op in ("program_guide","program_offerings","program_descriptions","thesis_rules"):
            return self.handbook.packet(plan,actual),actual
        if op=="minor_mark":return minor_mark_packet(plan,actual),actual
        if op=="collective_required":return collective_obligation_packet(plan,actual,track_values),actual
        if op=="required" and plan.get("credit_condition"):return credit_filtered_required(plan,actual)
        if op=="printed_provision":return self.handbook.provisions.packet(plan,actual)
        if op=="program_course_identity":
            by_id={row["id"]:row for row in actual}
            cols=COURSE_FIELDS|HOUR_FIELDS
            options=[]
            for k in plan["regular_rows"]:
                if k not in by_id:continue
                row=by_id[k]
                options.append({"개설 구분":self.session_labels.get(k,row.get("department")) or row["chapter"],
                                "과목":row["name"],"학수번호":row["code"],
                                **{label:row[key] for label,key in cols.items() if key in plan["fields"] and row.get(key) not in (None,"")}})
            regular_codes={r["학수번호"] for r in options}
            programs=[]
            keys={"name":"과목","code":"학수번호","credits":"편성학점","term":"개설학기","theory_hours":"이론시수","practical_hours":"실기시수","category":"이수구분"}
            for rid,code,fields in self.handbook.course_rows[plan["title"]]:
                if rid not in by_id or (plan["code"] and code!=plan["code"]):continue
                row=by_id[rid]
                item={"개설 구분":self.handbook.course_program_labels.get((rid,code)) or fields.get("개설학과") or row["chapter"],"과목":fields["과목"],"학수번호":code,
                      **{label:fields[keys[key]] for label,key in cols.items() if key in plan["fields"] and fields.get(keys.get(key))}}
                if item not in programs:programs.append(item)
            if not options and not programs:return {},[]
            all_codes=regular_codes|{r["학수번호"] for r in programs}
            show_all=plan["complete_list"]
            selected=programs if show_all else ([next((r for r in programs if r["학수번호"] not in regular_codes),programs[0])] if programs else [])
            facts={"요청한 열":[label for label,key in cols.items() if key in plan["fields"]],
                   "학과·교양 표에서 확인한 편성":options if show_all else options[:2],
                   "별도 과정 표에서 확인한 편성":selected,"개설 구분을 확인해야 학수번호가 특정됨":len(all_codes)>1}
            if plan["count_codes"]:facts["조회한 서로 다른 학수번호 수"]=len(all_codes)
            if not show_all and len(all_codes)>1:facts["제시 범위"]="확인한 편성 예시"
            if not show_all and not plan["count_codes"]:
                used={r["학수번호"] for r in facts["학과·교양 표에서 확인한 편성"]+selected}
                support={k for k in plan["regular_rows"] if k in by_id and by_id[k]["code"] in used}
                support.update(k for k,c,_ in self.handbook.course_rows[plan["title"]] if c in used)
                actual=[row for row in actual if row["id"] in support]
            return {"학과와 별도 과정의 편성 조회":facts},actual
        if op=="liberal_definition" and actual:
            category,fields=self.handbook.liberal_definitions[actual[0]["id"]]
            return {"교양 영역별 개념과 목표":{"해당 교양 구분":category,plan["label"]:fields[plan["label"]].strip()}},actual
        if op=="activity_score" and actual:
            (unit,day_cap,points),(minimum,_,extra)=self.handbook.activity_rounding[actual[0]["id"]]
            scores=[]
            for hours,minutes in plan["periods"]:
                credited=min(hours*60+minutes,day_cap*60)
                whole,rest=divmod(credited,60*unit)
                duration=" ".join(unit for unit in (f"{hours}시간" if hours or not minutes else "",f"{minutes}분" if minutes else "") if unit)
                scores.append({"활동 시간":duration,
                               "환산점수":f"{whole*points+(extra if rest>=minimum else 0)}점"})
            return {"활동별 마일리지 환산":{"각각 이수 조건을 충족할 때":scores,"잔여시간 가산 시작":f"{minimum}분",
                                      "일당 인정 상한":f"{day_cap}시간"}},actual
        if op=="goal_attributes":
            pairs={}
            for row in actual:
                label=row["text"].split(" | ",1)[0].partition("=")[2]
                pairs.update(matched_goal_attributes(label,plan["question"]))
            return {"대학 교육목표 표의 세부 특성과 인재상":pairs},actual
        if op=="department_table":return table_packet(plan,actual),actual
        if op=="integrated_major_rule":
            facts=[]
            for row in actual:
                lines=row["text"].splitlines()
                start=next((i for i,v in enumerate(lines) if "통합학부" in v and "융합전공" in v),None)
                if start is not None:
                    text=" ".join(lines[start:])
                    if "트랙" in plan["question"] and not re.search("전과|편입|예외|교직|ROTC",plan["question"],re.I):
                        rule=re.search(r"트랙으로\s*운영[^.]+부트랙[^.]+",text)
                        if rule:text=rule[0]
                    facts.append(text)
            return {"통합학부의 융합전공 이수 규정":facts},actual
        if op=="historical_credits":return historical_packet(plan,actual),actual
        if op in ("track_options","illustrative_shortfall"):
            label=next(k for k,v in TRACK_FIELDS.items() if v==plan["field"])
            options=[{"이수유형":r["track"],label:track_values(r).get(label)} for r in actual]
            if op=="illustrative_shortfall":
                for option in options:
                    if isinstance(option[label],(float,int)):
                        option["해당 항목 부족학점"]=max(0,option[label]-plan["stated"])
                return {"학과 기준과 가정값 대조":{"학과":plan["subjects"][0],"질문한 항목":label,
                        "질문자가 가정한 학점":plan["stated"],"편람 기준과 차이":options}},actual
            return {"적용할 이수유형 확인":{"학과":plan["subjects"][0],"항목":label,"원표의 이수유형별 학점":options}},actual
        if op=="certification_limit":
            return certification_packet(plan,actual),actual
        if op=="recommendation_meaning":
            return {"교과목 구분의 원표 예시":[{"표의 학과":r["department"],"표제":r["text"]} for r in actual],
                    "이 표의 성격":"학과에서 이수를 권장하는 교과목",
                    "권장표에 실린 사실만으로 졸업 필수 여부를 확정할 수 있음":False,
                    "개별 과목의 이수 의무를 확인할 자료":"소속 학과와 이수유형의 필수·영역별 규정"},actual
        if op=="recommendations":
            if "not_listed" in plan:
                table=recommended_course_values(actual,["교과목명","학수번호"])
                table["이 학과의 권장표에서 찾지 못한 과목"]=plan["not_listed"]
                return {"학과 권장 교과목에서 조회한 값":table},actual
            if "fields" in plan:
                values=recommended_course_values(actual,plan["fields"],asks_obligation=plan["asks_obligation"])
                groups=values["조회한 행"]
                if (not plan["subjects"] and not plan["asks_obligation"] and set(plan["fields"])=={"교과목명","이수학기"}
                        and len(groups)>1 and len({g["교과목명"] for g in groups})==1
                        and not re.search(r"학과별|각학과|모든|전부|전학과|모두|비교|목록",norm(plan.get("question","")))):
                    examples = [{**g,"표의 학과":g["표의 학과"][:1]} for g in groups[:2]]
                    values = {"표제":values["표제"],"조회한 행":examples,"확인할 항목":"학생이 질문한 학과"}
                    departments_used = {g["표의 학과"][0] for g in examples}
                    actual = [r for r in actual if r["department"] in departments_used]
                return {"학과 권장 교과목에서 조회한 값":values},actual
            return {"학과 권장 교과목 원표":{"학과":plan["subjects"],"표제와 편성 행":[r["caption"]+" / "+r["text"] for r in actual]}},actual
        if op=="degree_courses":return checklist_packet(plan,actual,track_values),actual
        if op=="foundation_waiver":return foundation_waiver_packet(plan,actual)
        if op=="foundation_list":
            areas,_ = general_course_requirements(actual,plan["field"])
            selected = {area:rule for area,rule in areas.items() if norm(area) in plan["areas"]}
            return {"질문한 기초교양 영역의 과목":selected},actual
        if op=="cohort":return cohort_policy(actual),actual
        if op=="course_duration_compare":
            facts={}
            ranges={}
            witnesses={}
            for name in plan["names"]:
                entries=[result[k] for k in plan["ids"] if k in result and k in self.by_name[name]]
                season=plan["season"]
                specified=[row for row in entries if not season or re.search("동계|겨울" if season=="동계" else "하계|여름",str(row.get("term","")))]
                values=scope_columns(specified or entries,HOUR_FIELDS,["practical_weeks"],self.session_labels)
                if season:values["요청한 계절이 명시된 행 존재"]=bool(specified)
                for row in specified or entries:
                    key=(name,row.get("term") if not season else season,row.get("practical_weeks"))
                    # Keep the graph row for each distinct duration, including source fragments of a merged cell.
                    if key not in witnesses:
                        witnesses[key]=[result[k] for k in self.offering_source_ids([row["id"]]) if k in result]
                display=entries[0]["name"].strip().rstrip("※*†‡").rstrip() if entries else name
                facts[display]=values
                weeks=[r["practical_weeks"] for r in (specified or entries) if isinstance(r.get("practical_weeks"),(int,float))]
                if weeks and (not season or specified):
                    ranges[display]=(min(weeks),max(weeks))
            packet={"과목별 실습 기간 비교":facts,"지정한 계절":plan["season"]}
            if len(ranges)==len(facts):
                for name,(low,high) in ranges.items():
                    other=[bounds for label,bounds in ranges.items() if label!=name]
                    if other and (high<min(lo for lo,_ in other) if plan["shortest"] else low>max(hi for _,hi in other)):
                        packet["비교 결과 과목"]=name
                        packet["비교 기준"]="가장 짧은 실습기간" if plan["shortest"] else "가장 긴 실습기간"
                        packet["비교에 사용한 범위"]="각 과목의 전체 실습 주수가 기재된 편성행"
            used={r["id"]:r for group in witnesses.values() for r in group}
            return packet,list(used.values())
        if op=="term_comparison":
            courses=[]
            for name in plan["names"]:
                entries=[row for row in actual if row["id"] in self.by_name[name]]
                if not entries:continue
                values=scope_columns(entries,{"편성학기":"term"},["term"],self.session_labels,example_limit=None)
                courses.append({"과목":entries[0]["name"],**scoped_writer_values(values)})
            return {"질문한 과목별 편성학기 표기":courses},actual
        if op=="course_scope":
            choices=[]
            offerings=[result[key] for key in plan["ids"] if key in result]
            for r in offerings:
                item={"개설 구분":self.session_labels.get(r["id"],r["department"]) or "공통 교양",
                      "과목":r["name"],"학수번호":r["code"]}
                if plan.get("verify_offering") or plan.get("course_obligation"):
                    item.update({label:r[key] for label,key in COURSE_FIELDS.items() if key in plan["fields"] and r.get(key) is not None})
                    if "이수구분" in item and r.get("printed_category"):
                        item["이수구분"]=r["printed_category"]
                if item not in choices:choices.append(item)
            packet={"같은 이름의 편성 과목":choices}
            if plan.get("eligibility_ids"):
                matched=[result[k] for k in plan["eligibility_ids"] if k in result]
                notes=[{"학과":r["department"],"원문":clause} for r in matched
                       for clause in registration_notes(r["text"]).get(plan["eligibility_title"],())]
                if notes:
                    packet.update({"과목별 신청 가능 학년·학기 주석":notes,"학생의 소속 학과 확인 필요":plan["confirm_department"]})
                    actual=[*actual,*matched]
            code_only=set(plan["fields"])-{"name"}=={"code"}
            all_codes=code_only and re.search("전부|전체|모든|모두|학과별로|각학과",norm(plan.get("question","")))
            if all_codes and not plan.get("verify_offering") and not plan.get("course_obligation"):
                packet["요청한 학과별 학수번호 전체"]=choices
            if (not plan.get("verify_offering") and not plan.get("course_obligation") and not all_codes and
                    set(plan["fields"])-{"name"} and offerings):
                packet["동명과목의 요청 열 대조"]=scope_columns(offerings,COURSE_FIELDS|HOUR_FIELDS,
                                                         plan["fields"],self.session_labels)
                if plan.get("student_year"):
                    packet["동명과목의 요청 열 대조"]["질문한 학년의 편성 여부"]=year_placement(offerings,plan["student_year"],self.session_labels)
                if "practical_weeks" in plan["fields"] and (stated:=stated_duration(plan.get("question",""),offerings,self.session_labels)):
                    packet["동명과목의 요청 열 대조"]["학생이 적은 수치의 대조"]=stated
            if plan.get("verify_offering") or plan.get("course_obligation"):
                groups={}
                for item in choices:
                    attributes=tuple((k,item[k]) for k in ("학점","이수구분") if k in item)
                    if attributes:groups.setdefault(attributes,[]).append(item["개설 구분"])
                if groups:
                    packet["개설 구분에 따른 편성값"]=[{**dict(attrs),"개설 구분 예시":list(dict.fromkeys(depts))[:2]}
                        for attrs,depts in groups.items()]
                    if plan.get("course_obligation"):
                        for item in packet["개설 구분에 따른 편성값"]:
                            category=norm(item.get("이수구분",""))
                            if category in ("전공필수","필수","공통필수","전공선택","선택","공통선택"):
                                required=category.endswith("필수")
                                item["해당 편성에서 이 과목 자체가 필수"]=required
                                if required:item["학점 합계만으로 이 과목 이수를 대체할 수 있음"]=False
                        packet["개별 이수 의무 비교"]=True
            if campus_rules:
                packet["공통 졸업규정에서 직접 언급된 과목"]=[result[k]["text"] for k in campus_rules if k in result]
            return packet,actual
        if (op=="zero_credit_repeat" and len(actual)==len(rows) and actual
                and all(r.get("credits")==0 for r in actual)):
            earned=actual[0]["credits"]
            facts={"과목":actual[0]["name"],"편성학점":earned,"다시 이수할 때 추가되는 학점":earned,"확인한 편성행 수":len(actual)}
            if plan["stated_credits"] is not None:
                facts.update(학생이_제시한_현재학점=plan["stated_credits"],해당_과목만_다시_이수한_후=plan["stated_credits"]+earned)
            return {"2026창원캠퍼스편람":[{"과목":actual[0]["name"],"학수번호":actual[0]["code"],"PDF면":actual[0]["page"]}],
                    "과목 학점 변동":facts},actual
        fields=plan.get("fields") or list(COURSE_FIELDS.values())
        selected=[]
        for r in actual:
            base={"학과":self.session_labels.get(r["id"],r["department"]),"PDF면":r["page"]}
            if op in ("courses","required","unmatched_course","zero_credit_repeat"):
                base.update({label:r[key] for label,key in (COURSE_FIELDS|HOUR_FIELDS).items()
                             if key in {"name","code",*fields} and r.get(key) not in (None,"")})
            elif op=="tracks":
                base.update({"이수유형":r["track"],**track_values(r)})
            else:base.update({"표제":r.get("caption",""),"원문":r["text"][:1600]})
            if base not in selected:selected.append(base)
        packet={"2026창원캠퍼스편람":selected}
        # A single verified course row is small. Keep its other printed cells available
        # when a student describes a column indirectly or asks for two values together.
        if op=="courses" and plan.get("ordered_catalogue"):
            # Fetch may include continuation rows. Reconstruct the student's order from verified IDs.
            by_id={r["id"]:r for r in actual}
            if all(key in by_id for key in plan["ids"]):
                comparisons=[]
                for key in plan["ids"]:
                    r=by_id[key]
                    cells={label:labelled_value(label,field_value(field,r[field])) for label,field in (COURSE_FIELDS|HOUR_FIELDS).items()
                           if field in fields and r.get(field) not in (None,"")}
                    comparisons.append({"과목":r["name"],"값":cells})
                packet["지정한 과목별 원표 값"]=comparisons
        if op=="courses" and len(actual)==1 and actual[0].get("kind")=="교과목":
            row=actual[0]
            packet["같은 편성행의 확인 가능한 열"]={label:row[key] for label,key in (COURSE_FIELDS|HOUR_FIELDS).items()
                                             if row.get(key) not in (None,"")}
            if plan.get("read_printed_row") and not plan.get("fields"):
                packet["질문에 연결된 원표의 열"]={label:labelled_value(label,field_value(key,row[key]))
                                               for label,key in (COURSE_FIELDS|HOUR_FIELDS).items() if row.get(key) not in (None,"")}
        if plan.get("course_obligation") and selected:
            rules=[result[k] for k in rule_ids if k in result]
            obligation={"과목 편성표":selected,"교양 영역의 이수방법과 적용 예외":[r["text"] for r in rules]}
            recommendations=[r for r in actual if recommendation_row(r)]
            if recommendations:
                obligation["확인한 학과 권장표의 등재 행"]=recommended_course_values(
                    recommendations,["학수번호","교과목명"])["조회한 행"]
            packet["교과목 개별 이수 의무"]=obligation
            return packet,[*actual,*rules]
        if (op=="courses" and "bound_catalogue_field" in plan and len(selected)==1 and len(fields)>1
                and set(fields).intersection(("year","term")) and not plan.get("verify_offering")):
            row=selected[0]
            values={label:labelled_value(label,field_value(key,row[label])) for label,key in COURSE_FIELDS.items()
                    if key in fields and label in row}
            if set(fields)=={COURSE_FIELDS[k] for k in values}:
                packet["학년·학기 단위를 구분한 편성값"]={"교과목":row.get("과목명"),"질문한 열":values}
        if op=="courses" and fields and selected and (plan.get("title_only") or plan.get("verify_offering") or any(f in HOUR_FIELDS.values() for f in fields)):
            packet["요청 과목의 편성표 값"]=[{("편성학점" if k=="학점" else k):v for k,v in r.items() if v not in ("",None)}
                                         for r in selected]
            for course in packet["요청 과목의 편성표 값"]:
                theory,practice=course.get("이론시수"),course.get("실기시수")
                if isinstance(theory,(float,int)) and isinstance(practice,(float,int)):
                    course["주당 전체시수"]=theory+practice
        if plan.get("bound_catalogue_field") and len(selected)==1:
            label=next((label for label,key in (COURSE_FIELDS|HOUR_FIELDS).items() if key==fields[0]),None)
            if label in selected[0]:
                value=selected[0][label]
                if fields==["credits"] and isinstance(value,(int,float)):value=f"{value:g}학점"
                packet["지정한 과목표 열"]={"과목":selected[0]["과목명"],"열":label,"값":value}
        if op=="policy":
            packet["조회규정"]=plan["section"]
            if rule_ids:=plan.get("repeat_rule_ids"):
                clauses=[r["text"] for r in actual if r["id"] in rule_ids]
                if clauses:
                    repeat={"원문":clauses,"종전 성적 삭제":True,"동일과목 학점 이중 산입":False}
                    if "equal_attempt_credits" in plan:
                        repeat["동일과목 재이수 후 최종 취득학점"]=plan["equal_attempt_credits"]
                    packet["같은 과목을 다시 이수한 경우"]=repeat
            conditions=[]
            for r in actual:
                for line in r["text"].splitlines():
                    for person in plan.get("applicants",()):
                        match=re.search(re.escape(person)+r"(?:은|는)\s+([^.,()\n]{1,30}?)\s+(불가|금지|면제)(?:[.\s]|$)",line)
                        if match:
                            conditions.append({"적용대상":person,"행위":match[1].strip(),"규정결과":match[2],
                                               "근거원문":line.strip(),"원본PDF면":r["page"]})
            if conditions:packet["신분별 직접 적용 조항"]=conditions
        if op=="courses" and plan.get("credit_sum"):
            course_values={}
            for r in actual:
                if r.get("credits") is not None:course_values.setdefault((r["code"],r["name"]),set()).add(r["credits"])
            if len(course_values)>1 and all(len(v)==1 for v in course_values.values()):
                packet["서로다른과목의학점합계"]=sum(next(iter(v)) for v in course_values.values())
        if op=="required":
            courses={r["code"]:r for r in actual}
            packet["서로다른필수과목수"]=len(courses)
            if plan.get("fields")==["name","credits"] and courses and all(r.get("credits") is not None for r in courses.values()):
                packet={"학과":plan["subjects"],"전공필수 과목명":[r["name"].rstrip(" ※*†‡") for r in courses.values()],
                        "필수과목수":len(courses),"필수학점합계":sum(r["credits"] for r in courses.values()),
                        "0학점 전공필수":[r["name"] for r in courses.values() if r["credits"]==0]}
        if op=="unmatched_course":packet["신청학과에서일치한편성행수"]=0
        if not selected:packet["관련원문조회결과"]="일치하는 근거 미확인"
        return packet,actual
