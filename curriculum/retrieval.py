"""Retrieve cited records from the isolated graph, including unstructured page content."""
from __future__ import annotations

from collections import Counter
import math
import json
import re
import unicodedata

from neo4j import READ_ACCESS
from .vocabulary import read_links
from .interview_graph import checked_policies

STOP = {"컴퓨터공학과", "알려주세요", "교육과정", "궁금해요", "무엇인가요", "있나요"}
SCHEMA = {
    "CourseOffering": "course_code,course_name,category,area,credits,theory_hours,practical_hours,practical_weeks,competency,major_ability_main,minor_required",
    "CurriculumTrack": "department,degree_track,general_total_credits,major_required_credits,major_elective_credits,major_advanced_credits,major_total_credits,graduation_remaining_credits,graduation_total_credits",
    "Requirement": "category,area,method,modality,credits", "RequirementCreditGroup": "categories,areas,credits,credit_role",
    "CreditRecognitionCap": "credits", "Exemption": "test,score_literal,credit_recognition", "ExemptionCondition": "name,text",
    "RequirementException": "name,text", "Recommendation": "course_code,course_name", "CourseRestriction": "course_code,course_name,reason",
    "RoadmapPlacement": "year,term,major_ability,name,required_mark", "RoadmapCell": "year,term,major_ability,cell_state",
    "Alignment": "subject,target,symbol,strength", "TransitionProvision": "curriculum_year_from,curriculum_year_to,text",
    "TransitionClause": "curriculum_year_from,curriculum_year_to,text",
    "TableAggregate": "name,text", "CareerField": "name,text", "EducationalGoal": "name,text,definition",
    "MajorAbilityDefinition": "name,text", "TalentProfile": "name,text", "OfferingPolicy": "name,text",
    "PolicyStatement": "name,text", "SourceStatement": "name,text", "SourcePage": "text,excerpt_page",
}


def norm(value):
    return re.sub(r"[^가-힣a-z0-9]+", "", unicodedata.normalize("NFKC", str(value or "")).lower())


def explicit_title_spans(text,names):
    """First independently mentioned occurrence of each normalized catalogue title."""
    spans=[]
    for name in set(names):
        if not name:continue
        start=text.find(name)
        while start>=0:
            end=start+len(name)
            spans.append((start,end,name))
            start=text.find(name,end)
    found={}
    edge=-1
    for start,end,name in sorted(spans,key=lambda item:(item[0],-item[1])):
        if start>=edge:
            found.setdefault(name,(start,end))
            edge=end
    return found


def terms(value):
    words = re.findall(r"[가-힣A-Za-z0-9]+", unicodedata.normalize("NFKC", str(value)).lower())
    bag = Counter()
    for word in words:
        if word in STOP:
            continue
        bag[word] += 2
        if re.search("[가-힣]", word):
            for i in range(len(word)-1):
                bag[word[i:i+2]] += 1
    return bag


def public_fact(row):
    return {"id": row["id"], "kind": row["kind"], "page": row["page"], "text": row["text"]}


from .query_trace import run as traced_run


class Knowledge:
    def __init__(self, driver, database):
        self.driver, self.database = driver, database
        with self.session() as session:
            self.query_topics=read_links(session)
            self.interview_edition,self.interview_policies=checked_policies(session)
            self.records = []
            for row in session.run("""MATCH (n:CurriculumLiteral) WHERE n.answer_eligible OR n:SourcePage
                                      RETURN n.id AS id, coalesce(n.kind,'SourcePage') AS kind,
                                      n.name AS name,n.text AS text,n.excerpt_page AS page,
                                      n.course_code AS code,n.category AS category,n.degree_track AS track"""):
                self.records.append(row.data())
            self.courses = [r["p"] for r in session.run("MATCH (c:CourseOffering) RETURN properties(c) AS p ORDER BY c.excerpt_page,c.table_row")]
            self.rules = [r["p"] for r in session.run("""MATCH (n:CurriculumLiteral) WHERE n.answer_eligible AND NOT n:CourseOffering
                                                       RETURN properties(n) AS p ORDER BY n.id""")]
            self.headers = {r["id"]: r["text"].split(" | ") for r in session.run(
                "MATCH (n:TableRow) WHERE n.row_index IN [0,1] RETURN n.id AS id,n.text AS text")}
            recommendations = [row for row in self.rules if row["kind"] == "Recommendation"]
            self.recommendation_hours = {}
            for row in recommendations:
                cells = row["source_unit_ids"]
                header = self.headers[cells[0].split(":row:")[0]+":row:000"]
                column = next(i for i, value in enumerate(header) if value.strip() == "시수")
                cell = next(key for key in cells if key.endswith(f":cell:{column:02}"))
                value = session.run("MATCH (c:TableCell {id:$id}) RETURN c.text AS hours", id=cell).single(strict=True)
                self.recommendation_hours[row["id"]] = int(value["hours"])
        self.course_index = [(row,norm(row["course_name"]),row["course_code"].lower()) for row in self.courses]
        self.course_dimensions = {key:{r[key] for r in self.courses if r.get(key)} for key in ("area","competency")}
        self.rule_by_id = {r["id"]:r for r in self.rules}
        self.aggregates = {}
        for row in self.rules:
            if row["kind"] != "TableAggregate" or not row.get("values_json"):
                continue
            table = row["id"].split(":row:")[0]
            header = self.headers.get(table+":row:000",[])
            sub = self.headers.get(table+":row:001",[]) if row.get("row_index",0)>1 else []
            cells = []
            parent = ""
            for cell in json.loads(row["values_json"]):
                col = cell["column_index"]
                title = header[col].strip() if col < len(header) else ""
                if title: parent = title
                child = sub[col].strip() if col<len(sub) else ""
                label = (parent+" "+child).strip() if re.fullmatch(r"[12]학기",child) else title
                if label and cell["literal"]:
                    cells.append((label.replace("\n"," "),cell["literal"],col))
            self.aggregates[row["id"]] = cells
        self.by_id = {r["id"]: r for r in self.records}
        self.tokens = {r["id"]: terms((r["name"] or "")+" "+(r["name"] or "")+" "+r["text"]) for r in self.records}
        counts = Counter(t for bag in self.tokens.values() for t in bag)
        self.idf = {t: math.log(1+(len(self.records)-n+0.5)/(n+0.5)) for t,n in counts.items()}

    def session(self):
        return self.driver.session(database=self.database, default_access_mode=READ_ACCESS)

    def matching_topics(self,question):
        focus=norm(question)
        return {name:topic for name,topic in self.query_topics.items() if any(alias in focus for alias in topic['aliases'])}

    def rank(self, question, intent, limit=12):
        keywords = " ".join(intent.get("keywords", []))
        q = terms(question+" "+keywords)
        codes = set(re.findall(r"(?:CDA|GEA)[0-9]{4}", question.upper()))
        tags = set(intent.get("labels", []))
        pages = set(intent.get("pages", []))
        focus = norm(question)
        related={v for t in self.matching_topics(question).values() for ids in t['links'].values() for v in ids}
        scored = []
        for r in self.records:
            if r["kind"] == "SourcePage" and r["page"] not in pages:
                continue
            bag = self.tokens[r["id"]]
            score = sum(self.idf[t]*(min(q[t],3)**0.5)*(count/(count+1.2)) for t in q if (count:=bag.get(t,0)))
            if r['id'] in related:score+=6
            if r["kind"] in tags:
                score += 5
            if r["page"] in pages:
                score += 3
            if r["code"] in codes:
                score += 40
            name = norm(r["name"])
            if len(name) >= 3 and name in focus:
                score += 13
            if r["track"] and r["track"] == intent.get("track"):
                score += 14
            if score > 0:
                scored.append((score,r["id"]))
        return [ident for _,ident in sorted(scored,reverse=True)[:limit]]

    def course_ids(self, question, names):
        codes = set(re.findall(r"[A-Z]{3}\d{4}",question.upper()))
        requested = [norm(n) for n in names if len(norm(n))>=2]
        normalized = norm(question)
        return [c["id"] for c in self.courses if c["course_code"] in codes or
                norm(c["course_name"]) in requested or
                (len(norm(c["course_name"]))>=3 and norm(c["course_name"]) in normalized)]

    def fetch(self, ids):
        with self.session() as session:
            records = traced_run(session,"""UNWIND $ids AS key MATCH (n:CurriculumLiteral {id:key})
                WHERE n.answer_eligible OR n:SourcePage RETURN n.id AS id,coalesce(n.kind,'원문') AS kind,
                n.excerpt_page AS page,n.text AS text,n.department AS department,n.degree_track AS track""", ids=list(dict.fromkeys(ids)))
            data = {r["id"]:r.data() for r in records}
        for ident,fact in data.items():
            rule=self.rule_by_id.get(ident,{})
            if ident in self.aggregates:
                fact["text"] += "\n"+rule["name"]+" 행: "+", ".join(f"{col}={val}" for col,val,_ in self.aggregates[ident])
            if rule.get("kind")=="TransitionClause":
                fact["text"]=f"적용 교육과정 {rule['curriculum_year_from']}~{rule['curriculum_year_to']}학년도: "+fact["text"]
        return [data[i] for i in dict.fromkeys(ids) if i in data]

    def fetch_interviews(self,keys):
        source_keys=[self.interview_edition+":"+k for k in keys]
        with self.session() as session:
            rows=traced_run(session,"""UNWIND $source_keys AS source_key
                MATCH (p:CurriculumInterviewPolicy {source_key:source_key})-[:SUPPORTED_BY_INTERVIEW]->(r:CurriculumInterviewReference)
                WITH p,r ORDER BY r.reference_id
                RETURN p.policy_id AS id,p.subject AS subject,p.text AS text,collect(r.reference_id) AS references""",
                source_keys=source_keys)
            verified={r["id"]:r.data() for r in rows}
        if any(verified.get(k)!=self.interview_policies[k] for k in keys):
            raise ValueError("질문에 적용할 조교 인터뷰 근거가 등록 판본과 다릅니다.")
        return [verified[k] for k in keys]

    def generated_ids(self, query):
        query = query.strip().removesuffix(";").strip()
        if not re.match(r"(?i)^(?:OPTIONAL\s+)?MATCH\s*\(",query) or len(query)>4200:
            raise ValueError("MATCH 조회 형식이 필요합니다.")
        if re.search(r"(?i)\b(?:call|load|foreach|create|merge|delete|detach|set|remove|drop|alter|grant|deny|use|show|terminate|profile|explain)\b|;|//|/\*|\$|\x60",query):
            raise ValueError("허용된 읽기 조회 범위를 벗어났습니다.")
        with self.session() as session, session.begin_transaction(timeout=4) as tx:
            plan = traced_run(tx,"EXPLAIN "+query)
            if plan.keys()!=["id"] or plan.consume().query_type != "r":
                raise ValueError("읽기 전용 단일 id 반환이 필요합니다.")
            cursor = traced_run(tx,query)
            ids = []
            for row in cursor:
                if not isinstance(row["id"],str) or row["id"] not in self.by_id:
                    raise ValueError("원문에 연결할 수 없는 결과입니다.")
                ids.append(row["id"])
                if len(ids) > 350:
                    raise ValueError("조회 범위가 너무 넓습니다.")
            return list(dict.fromkeys(ids))

    def page(self, number):
        with self.session() as session:
            row = session.run("MATCH (p:SourcePage {excerpt_page:$n}) RETURN p.text AS text,p.printed_page AS printed,p.original_pdf_page AS original",n=number).single()
            return row.data() if row else None
