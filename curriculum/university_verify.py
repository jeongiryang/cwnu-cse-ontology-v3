"""Compare stored pages, physical cells and source rows with the locally pinned handbook."""
import json

from .store import connection
from .university_graph import DOC, ORIGINAL_SHA256, contents


def verify():
    pages,scopes,chapters=contents()
    expected_pages={p["page"]:(p["text"],p["image_text"],p["chapter"],p["department"]) for p in pages}
    tables={f"{DOC}:p{p['page']}:t{i}":(t["x"],t["y"]) for p in pages for i,t in enumerate(p["tables"],1)}
    cells={f"{DOC}:p{p['page']}:t{i}:r{r}:c{c}":(r,c,rr,cc,v) for p in pages
           for i,t in enumerate(p["tables"],1) for r,c,rr,cc,v in t["cells"]}
    units={u["id"]:dict(u,page=p["page"],page_id=f"{DOC}:p{p['page']}",department=p["department"],chapter=p["chapter"],
                        college=p["college"]) for p in pages for u in p["units"]}
    counts={"pages":len(pages),"tables":len(tables),"cells":len(cells),"evidence":len(units),"scopes":len(scopes)}
    driver,db=connection()
    def match(expected,key,value):
        if key not in expected or expected.pop(key)!=value:raise ValueError(f"Source graph differs at {key}")
    with driver,driver.session(database=db) as session:
        with session.begin_transaction() as tx:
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
    if expected_pages or tables or cells or units:raise ValueError("Source content missing from database")
    return dict(counts,offering_rows=subject_count,excerpt_links=len(mapped),source_sha256=ORIGINAL_SHA256)


if __name__=="__main__":print(json.dumps(verify(),ensure_ascii=False))
