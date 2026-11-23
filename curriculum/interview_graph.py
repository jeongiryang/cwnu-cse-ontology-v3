"""Versioned adviser statements and their interview references, separate from PDF literals."""
import hashlib
import json
from pathlib import Path

PROJECT="cwnu-cse-ontology-v3"
SOURCE=Path(__file__).resolve().parents[1]/"data/interview-policies.json"


def edition():
    rows=json.loads(SOURCE.read_bytes())
    content=json.dumps(rows,sort_keys=True,ensure_ascii=False,separators=(",",":")).encode("utf8")
    return hashlib.sha256(content).hexdigest(),rows


def read_policies(session):
    digest,_=edition()
    cursor=session.run("""MATCH (p:CurriculumInterviewPolicy {project:$project,edition:$edition})
        OPTIONAL MATCH (p)-[:SUPPORTED_BY_INTERVIEW]->(r:CurriculumInterviewReference {project:$project})
        WITH p,r ORDER BY r.reference_id
        RETURN p.policy_id AS id,p.subject AS subject,p.text AS text,collect(r.reference_id) AS references
        ORDER BY p.policy_id""",project=PROJECT,edition=digest)
    return {row["id"]:row.data() for row in cursor}


def checked_policies(session):
    digest,source=edition()
    expected={r["id"]:{**r,"references":sorted(r["references"])} for r in source}
    actual=read_policies(session)
    if actual!=expected:raise ValueError("조교 규정 또는 인터뷰 출처가 등록된 판본과 다릅니다.")
    return digest,actual


def verify_interviews(session):
    digest,actual=checked_policies(session)
    return {"interview_edition":digest,"interview_policies":len(actual),
            "interview_references":len({ref for p in actual.values() for ref in p["references"]})}


def install_interviews(session,bundle):
    digest,rows=edition()
    marker=session.run("MATCH (s:CurriculumImport {project:$p,digest:$d}) RETURN s.project AS project",
                       p=PROJECT,d=bundle["manifest"]["bundle_sha256"]).single()
    if marker is None:raise ValueError("인터뷰를 연결할 교육과정 원본이 다릅니다.")
    for label in ("CurriculumInterviewPolicy","CurriculumInterviewReference"):
        session.run(f"CREATE CONSTRAINT IF NOT EXISTS FOR (n:{label}) REQUIRE n.source_key IS UNIQUE").consume()

    def save(tx):
        tx.run("""UNWIND $rows AS row
            MERGE (p:CurriculumInterviewPolicy {source_key:$edition + ':' + row.id})
            ON CREATE SET p.project=$project,p.edition=$edition,p.policy_id=row.id,p.subject=row.subject,p.text=row.text
            WITH p,row UNWIND row.references AS reference
            MERGE (r:CurriculumInterviewReference {source_key:$project + ':' + reference})
            ON CREATE SET r.project=$project,r.reference_id=reference
            MERGE (p)-[:SUPPORTED_BY_INTERVIEW]->(r)""",project=PROJECT,edition=digest,rows=rows).consume()
    session.execute_write(save)
    return verify_interviews(session)
