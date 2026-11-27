"""Look up a department and its rule in a single physical row of a dotted table."""
from collections import defaultdict
import gzip
import hashlib
import json
import re

from .extract import ORIGINAL_SHA256
from .query_trace import run
from .retrieval import explicit_title_spans
from .store import ROOT
from .university_extract import RAW
from .university_graph import DEPARTMENTS, DOC, norm

BUNDLE = ROOT / "data" / "university-department-rules.json.gz"
FIELDS = {"certificate": "학과(전공) 지정 자격증", "thesis": "졸업 논문 대체 요건"}
REVISION_QUERY = """MATCH (:UniversityDoc {id:$doc,sha256:$sha})-[:HAS_DEPARTMENT_RULES]->
    (edition:UniversityRuleEdition:University2026 {id:$revision,edition:$sha}) RETURN edition.count AS count"""
READ_RULES = """UNWIND $ids AS id
    MATCH (rule:UniversityDepartmentRule {revision:$revision,id:id})-[:GROUNDED_IN]->(row:UniversityEvidence)
    RETURN rule.id AS id,row.id AS source,rule.page AS page,rule.kind AS kind,rule.college AS college,
           rule.department AS department,rule.value AS value,rule.extra AS extra"""


def digest(path):
    with path.open("rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest()


def install(session):
    revision = digest(BUNDLE)
    with gzip.open(BUNDLE, "rt", encoding="utf8") as source:
        bundle = json.load(source)
    if bundle["pdf_sha256"] != ORIGINAL_SHA256 or bundle["tables_sha256"] != digest(RAW):
        raise ValueError("Department rules belong to a different handbook")
    records = bundle["rules"]
    if not records or len({r["id"] for r in records}) != len(records):
        raise ValueError("Missing or repeated physical department rule")
    params = dict(doc=DOC, sha=ORIGINAL_SHA256, revision=revision)
    previous = session.run(REVISION_QUERY, **params).single()
    if previous and previous["count"] == len(records):
        return revision
    session.run("""CREATE INDEX department_rule_revision IF NOT EXISTS
                   FOR (r:UniversityDepartmentRule) ON (r.revision,r.id)""").consume()

    def load(tx):
        stored = tx.run("""UNWIND $records AS data
            MATCH (:UniversityPage {physical:data.page})-[:HAS_EVIDENCE]->(source:UniversityEvidence {id:data.source})
            MERGE (r:UniversityDepartmentRule {revision:$revision,id:data.id})
            SET r += data, r:University2026, r.edition=$sha MERGE (r)-[:GROUNDED_IN]->(source)
            RETURN count(r) AS count""", records=records, revision=revision, sha=ORIGINAL_SHA256).single(strict=True)
        if stored["count"] != len(records):
            raise ValueError("A printed department rule has no matching source row")
        tx.run("""MATCH (d:UniversityDoc {id:$doc,sha256:$sha})
            MERGE (e:UniversityRuleEdition {id:$revision}) SET e:University2026,e.edition=$sha,e.count=$count
            MERGE (d)-[:HAS_DEPARTMENT_RULES]->(e) RETURN e.id""",
               count=len(records), **params).single(strict=True)
    session.execute_write(load)
    return revision


def rule_kind(question):
    q = norm(question)
    if "논문" in q and re.search("대체|갈음|대신|논문말고", q):
        return "thesis"
    if ("지정자격증" in q or "실용인증" in q and "자격증" in q
            or re.search(r"학과(?:별|전공별|에서지정한|에서인정하는)자격증", q)):
        return "certificate"


class DepartmentRules:
    def __init__(self, session, scopes):
        self.revision = digest(BUNDLE)
        params = dict(doc=DOC, sha=ORIGINAL_SHA256, revision=self.revision)
        if not session.run(REVISION_QUERY, **params).single():
            raise ValueError("Install the printed department rules on this graph")
        self.colleges = {norm(s["title"]): norm(s["college"]) for s in scopes if s["kind"] in DEPARTMENTS}
        self.college_rows = defaultdict(list)
        self.names = defaultdict(list)
        parents = defaultdict(set)
        for r in session.run("""MATCH (r:UniversityDepartmentRule {revision:$revision})
                RETURN r.id AS id,r.kind AS kind,r.department AS department,r.college AS college,
                       r.page AS page ORDER BY r.page,r.id""", revision=self.revision):
            name = norm(r["department"].split("*")[0])
            record = (r["id"], r["page"])
            if name == "전학과":
                self.college_rows[r["kind"], norm(r["college"])].append(record)
            else:
                self.names[r["kind"], name].append(record)
                pieces=[norm(p) for p in r["department"].splitlines() if p.strip()]
                if len(pieces)>1 and pieces[0].endswith("학부"):
                    parents[r["kind"],pieces[0]].add(name)
                # The legacy table sometimes prints the college in the department cell as well.
                if m := re.fullmatch(r"(.+대학)(.+(?:학과|학부|전공))", name):
                    self.names[r["kind"], m[2]].append(record)
        self.aliases={}
        for (kind,parent),names in parents.items():
            if len(names)==1:self.aliases[kind,parent]=next(iter(names))
            for name in names:
                if name+"전공" in self.colleges:self.aliases[kind,name+"전공"]=name

    def plan(self, question, subjects, page=None):
        kind = rule_kind(question)
        if not kind:
            return
        q = norm(question)
        named = list(dict.fromkeys(self.aliases.get((kind,norm(d)),norm(d)) for d in subjects))
        aliases = {}
        for k, name in self.names:
            if k != kind:
                continue
            aliases[name] = name
            abbreviation = re.fullmatch(r"[가-힣]+어([가-힣]{2})학과", name)
            if abbreviation:
                aliases[abbreviation[1] + "과"] = name
        named.extend(aliases[a] for a in explicit_title_spans(q, aliases))
        if not named:
            parents={parent:value for (k,parent),value in self.aliases.items() if k==kind}
            named.extend(parents[a] for a in explicit_title_spans(q,parents))
        if not named:
            return
        named = list(dict.fromkeys(named))
        rows = {}
        for name in named:
            matches = self.names.get((kind, name)) or self.college_rows.get((kind, self.colleges.get(name)))
            selected = [i for i, pg in matches or () if page is None or pg == page]
            if not selected:
                return
            for i in selected:
                rows.setdefault(i, []).append(name)
        return {"op": "department_rules", "subjects": named, "ids": list(rows),
                "rule_subjects": rows, "question": question}


def details(record):
    field = FIELDS[record["kind"]]
    result = {"단과대학": norm(record["college"]), "학과 표기": record["department"].replace("\n", " "),
              "PDF면": record["page"], **json.loads(record["extra"])}
    if record["value"]:
        result[field] = record["value"]
    else:
        result["빈 열"] = field
    return result


def packet(session, plan, revision):
    records = {r["id"]: r for r in run(session, READ_RULES, ids=plan["ids"], revision=revision)}
    if set(records) != set(plan["ids"]):
        raise ValueError("A selected department rule has lost its source link")
    rows = [dict(details(records[i]), 적용학과=plan["rule_subjects"][i]) for i in plan["ids"]]
    for row, key in zip(rows, plan["ids"], strict=True):
        if records[key]["kind"] != "thesis":
            continue
        for exam, score in re.findall(r"([a-zA-Z][a-zA-Z0-9-]*|[가-힣]{2,8})\s*(\d{2,4})\s*점", plan["question"]):
            cutoff = re.search(r"(?<![a-zA-Z0-9])" + re.escape(exam) + r"\s*(\d{2,4})\s*점\s*이상",
                               records[key]["value"], re.I)
            if cutoff:
                row.setdefault("제시 점수와 논문 대체 기준 비교", {})[exam] = {
                    "제시 점수": int(score), "최소 점수": int(cutoff[1]),
                    "부족 점수": max(0, int(cutoff[1]) - int(score))}
    evidence = [{"id": i, "page": records[i]["page"]} for i in plan["ids"]]
    facts = {"원본 표에서 학과별로 조회한 규정": rows}
    if all(records[i]["kind"] == "thesis" for i in plan["ids"]):
        by_department = defaultdict(set)
        for key, subjects in plan["rule_subjects"].items():
            for name in subjects:
                by_department[name].add(records[key]["value"])
        if all(len(values) == 1 and "" not in values for values in by_department.values()):
            facts["학과별 졸업논문 대체 요건"] = {name: next(iter(values)) for name, values in by_department.items()}
    return facts, evidence


if __name__ == "__main__":
    from .store import connection
    driver, database = connection()
    with driver, driver.session(database=database) as session:
        print(install(session))
