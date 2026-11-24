"""Compare stored pages, physical cells and source rows with the locally pinned handbook."""
import hashlib
import json

from .store import connection
from .university_extract import SOURCE
from .university_graph import DEPARTMENTS,DOC,LAYOUT_VERSION,ORIGINAL_SHA256,contents,norm


def verify():
    with SOURCE.open("rb") as handle:
        if hashlib.file_digest(handle,"sha256").hexdigest()!=ORIGINAL_SHA256:
            raise ValueError("Published PDF differs from the verified handbook")
    pages,scopes,chapters=contents()
    expected_scopes={s["id"]:s for s in scopes}
    covering={(scope,p["page"]) for p in pages for scope in p["scopes"]}
    chapter_scopes={(chapters[s["chapter"]],s["id"]) for s in scopes}
    offerings={(u["code"],u["id"]) for p in pages for u in p["units"] if u["kind"]=="교과목"}
    by_name={norm(s["title"]):s["id"] for s in scopes if s["kind"] in DEPARTMENTS}
    applies=set()
    for p in pages:
        for u in p["units"]:
            if u["kind"]=="학점구조":
                scope_id=by_name.get(norm(p["department"])) or by_name.get(norm(u["name"]))
                if scope_id:applies.add((u["id"],scope_id))
    expected_pages={p["page"]:(p["text"],p["image_text"],p["chapter"],p["department"]) for p in pages}
    tables={f"{DOC}:p{p['page']}:t{i}":(t["x"],t["y"]) for p in pages for i,t in enumerate(p["tables"],1)}
    cells={f"{DOC}:p{p['page']}:t{i}:r{r}:c{c}":(r,c,rr,cc,v) for p in pages
           for i,t in enumerate(p["tables"],1) for r,c,rr,cc,v in t["cells"]}
    units={u["id"]:dict(u,page=p["page"],page_id=f"{DOC}:p{p['page']}",department=p["department"],chapter=p["chapter"],
                        college=p["college"]) for p in pages for u in p["units"]}
    counts={"pages":len(pages),"tables":len(tables),"cells":len(cells),"evidence":len(units),"scopes":len(scopes),
            "scope_page_links":len(covering),"credit_scope_links":len(applies),"chapter_scope_links":len(chapter_scopes)}
    driver,db=connection()
    def match(expected,key,value):
        if key not in expected or expected.pop(key)!=value:raise ValueError(f"Source graph differs at {key}")
    with driver,driver.session(database=db) as session:
        with session.begin_transaction() as tx:
            document=tx.run("MATCH (d:UniversityDoc {id:$id,version:$version,ready:true}) RETURN d.sha256",
                            id=DOC,version=LAYOUT_VERSION).single(strict=True)
            if document[0]!=ORIGINAL_SHA256:raise ValueError("Handbook document identity mismatch")
            for record in tx.run("MATCH (s:UniversityScope) RETURN properties(s)"):
                scope=record[0].copy();scope.pop("edition",None);scope.pop("cid",None)
                match(expected_scopes,scope["id"],scope)
            for label,expected,statement in [
                ("chapter membership",chapter_scopes,"MATCH (c:UniversityChapter)-[:HAS_SCOPE]->(s:UniversityScope) RETURN c.id,s.id"),
                ("scope coverage",covering,"MATCH (s:UniversityScope)-[:COVERS]->(p:UniversityPage) RETURN s.id,p.physical"),
                ("credit applicability",applies,"MATCH (u:UniversityEvidence)-[:APPLIES_TO]->(s:UniversityScope) RETURN u.id,s.id"),
                ("course identity",offerings,"MATCH (c:UniversityCourse)-[:OFFERED_AS]->(u:UniversityEvidence) RETURN c.id,u.id"),
            ]:
                actual=[tuple(r.values()) for r in tx.run(statement)]
                if len(actual)!=len(expected) or set(actual)!=expected:raise ValueError(f"{label} differs from the published rows")
            for r in tx.run("MATCH (:UniversityChapter)-[:HAS_PAGE]->(p:UniversityPage) RETURN p.physical,p.text,p.image_text,p.chapter,p.department"):
                k,*v=r.values();match(expected_pages,k,tuple(v))
            for r in tx.run("MATCH (:UniversityPage)-[:HAS_TABLE]->(t:UniversityTable) RETURN t.id,t.x,t.y"):
                k,x,y=r.values();match(tables,k,(x,y))
            for r in tx.run("MATCH (:UniversityEvidence)-[:STARTS_CELL]->(c:UniversityCell) RETURN c.id,c.r0,c.c0,c.r1,c.c1,c.text"):
                k,*v=r.values();match(cells,k,tuple(v))
            for r in tx.run("MATCH (:UniversityPage)-[:HAS_EVIDENCE]->(u:UniversityEvidence) RETURN properties(u) AS u"):
                u=r["u"]
                if u.pop("edition")!=ORIGINAL_SHA256:raise ValueError("Edition mismatch")
                match(units,u["id"],u)
            mapped=dict(r.values() for r in tx.run("MATCH (s:SourcePage)-[:EXCERPT_OF]->(p:UniversityPage) RETURN s.excerpt_page,p.physical"))
            assert mapped=={n:n+(32 if n<=13 else 245) for n in range(1,20)}
            subject_count=tx.run("MATCH (:UniversityCourse)-[:OFFERED_AS]->(u) RETURN count(DISTINCT u) AS n").single(strict=True)["n"]
            expected=sum(u["kind"]=="교과목" for p in pages for u in p["units"])
            if subject_count!=expected:raise ValueError("Missing offering links")
    if expected_pages or tables or cells or units or expected_scopes:raise ValueError("Source content missing from database")
    return dict(counts,offering_rows=subject_count,excerpt_links=len(mapped),source_sha256=ORIGINAL_SHA256)


if __name__=="__main__":print(json.dumps(verify(),ensure_ascii=False))
