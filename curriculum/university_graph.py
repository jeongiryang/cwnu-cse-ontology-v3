"""Source-addressable nodes for the 2026 Changwon-campus handbook."""
from __future__ import annotations

from collections import defaultdict
import hashlib
import json
import re

from .extract import ORIGINAL_SHA256
from .university_extract import CHAPTERS, RAW, read_pages
from .store import ROOT, connection, read_bundle

DOC = "cwnu:changwon:2026"
CODE = re.compile(r"[A-Z]{2,6}[0-9]{3,5}")
LAYOUT_VERSION = "2026-11-25-1"
COURSE_LAYOUTS = ROOT / "data" / "university-course-layouts.json.gz"
COURSE_FIELDS = ("code", "name", "english", "category", "area", "credits", "year", "term", "competency", "related_department",
                 "theory_hours", "practical_hours", "practical_weeks")
DEPARTMENTS = {"학과","존속학과","자율전공학부"}


def norm(text):
    return re.sub(r"[\s·ㆍ._\-()]","",str(text)).casefold()


def course_title(text):
    return norm(text).rstrip("※*†‡")


def clean(text):
    return " ".join(str(text).split())


def toc(pages):
    section=college=""
    result=[]
    for p in pages[2:7]:
        for raw in p["text"].splitlines():
            chapter=re.match(r"^\d{2}/\s*(.+)",raw)
            if chapter:
                section=chapter[1].strip();college=""
                continue
            hit=re.match(r"^(.*?)\s*[·.․‧]{2,}[\s·.․‧]*(\d+)\s*$",raw)
            if not hit:continue
            title,start=hit[1].strip(),int(hit[2])+8
            kind="주제"
            if title.startswith(("▬","▣")):
                college=title[1:].strip()
                kind="단과대학" if section=="전공 교육과정" else "분류"
                title=college
            elif section=="전공 교육과정":
                kind="존속학과" if "존속학과" in college else "학과"
            elif section=="자율전공학부" and "학부" in title:kind="자율전공학부"
            title=re.sub(r"^[0-9-]+\.\s*","",title)
            result.append(dict(id=f"{DOC}:s{len(result)}",title=title,start=start,chapter=section,
                               college=college,kind=kind))
    for i,item in enumerate(result):
        ends=[e["start"] for e in result[i+1:] if e["start"]>item["start"]]
        chapter_end=next((p for p in CHAPTERS if p>item["start"]),616)
        item["end"]=min(ends+[chapter_end])-1
    return result


def layout(table):
    grid=[[""]*(len(table["x"])-1) for _ in table["y"][:-1]]
    for r,c,rr,cc,value in table["cells"]:
        for i in range(r,rr):
            for j in range(c,cc):grid[i][j]=clean(value)
    return grid


def named_values(grid,index,depth):
    labels=[]
    for col in range(len(grid[0])):
        parts=list(dict.fromkeys(row[col] for row in grid[:depth] if row[col]))
        labels.append(" / ".join(parts) or f"열{col+1}")
    return list(zip(labels,grid[index]))


def printed_course_fields(pairs):
    """Read course status and schedule by printed headers, preserving merged column order."""
    headings=[[norm(part) for part in label.split(" / ")] for label,_ in pairs]
    fields={}
    for key,names in (("category",("이수구분",)),("year",("개설학년","이수학년","학년")),
                      ("term",("개설학기","이수학기","학기")),
                      ("related_department",("관련학과","관련학과명"))):
        values=[value for parts,(_,value) in zip(headings,pairs) if any(h in names for h in parts)]
        if len(values)==1 and values[0]:fields[key]=values[0]
    competencies=[value for header,value in pairs if norm(header.split(" / ")[0])=="핵심역량"]
    if len(competencies)==1 and competencies[0]:fields["competency"]=competencies[0]
    for header in ("개설학년학기","이수학년학기","학년학기","개설학기"):
        # A shaded strip above the first course code can add data to the end
        # of a heading. Its two printed columns still share the same heading.
        indices=[i for i,parts in enumerate(headings) if parts[0]==header]
        if len(indices)==2 and indices[1]==indices[0]+1:
            for key,index in zip(("year","term"),indices):
                if pairs[index][1]:fields[key]=pairs[index][1]
            break
    return fields


def course_header_depth(grid, header, first_code):
    # Background shading can split a single printed course into several physical strips.
    # Its title and numeric credits may start above the center of its course code.
    title=next((j for j,h in enumerate(header) if h in ("과목명","교과목명","교과목")),None)
    credit_columns=[j for j,h in enumerate(header) if "학점" in h]
    if title is not None:
        for i,row in enumerate(grid[:first_code]):
            if norm(row[title]) not in ("",header[title]) and any(re.fullmatch(r"\d+(?:\.\d+)?",row[j]) for j in credit_columns):
                return i
    return first_code


def table_units(page,ti,table):
    grid=layout(table)
    if not grid:return
    header=[norm(t) for t in grid[0]]
    codecol=next((i for i,s in enumerate(header) if s in ("학수번호","교과목코드","과목코드")),None)
    course_rows=[i for i,r in enumerate(grid) if codecol is not None and CODE.fullmatch(norm(r[codecol]).upper())]
    trackcol=next((i for i,s in enumerate(header) if s=="이수유형"),None)
    tracks=[i for i,r in enumerate(grid) if trackcol is not None and re.search("단일전공|복수전공|부전공|연계전공|융합전공",norm(r[trackcol]))]
    depth=course_header_depth(grid,header,course_rows[0]) if course_rows else tracks[0] if tracks else 1
    before=[ln[2] for ln in page["lines"] if ln[1] <= table["y"][0]+1]
    caption=next((clean(x) for x in reversed(before) if 2<len(x)<95),"")
    tid=f"{DOC}:p{page['page']}:t{ti}"
    for i,raw in enumerate(grid):
        pairs=named_values(grid,i,depth)
        values=[(k,v) for k,v in pairs if v]
        kind="표머리" if i<depth else "표행"
        fields={}
        if i in course_rows:
            col=lambda *names:next((raw[j] for j,h in enumerate(header) if h in names),"")
            code=norm(raw[codecol]).upper()
            title=col("과목명","교과목명","교과목")
            if title:
                kind="교과목"
                fields={"code":code,"name":title,"english":col("영문명","영문교과목명"),
                        "category":col("이수구분","구분"),"area":col("영역")}
                measures={"학점":"credits","이론":"theory_hours","실기":"practical_hours"}
                for k,v in pairs:
                    label=norm(k.split("/")[-1])
                    measure=measures.get(label)
                    if label=="실습" and any(s in norm(k) for s in ("시수","시간수")):
                        measure="practical_hours"
                    if measure and re.fullmatch(r"\d+(?:\.\d+)?",v):
                        fields[measure]=float(v)
                    elif measure=="practical_hours" and (weeks:=re.fullmatch(r"(\d+)\s*주",v)):
                        fields["practical_weeks"]=int(weeks[1])
                if "credits" not in fields:
                    for j,v in enumerate(raw):
                        if "학점" in header[j] and re.fullmatch(r"\d+[-/]\d+[-/]\d+",v):
                            fields["credits"]=float(re.split("[-/]",v,maxsplit=1)[0])
                            break
                fields.update(printed_course_fields(pairs))
        elif i in tracks:
            kind="학점구조"
            fields={"track":raw[trackcol],"name":raw[0]}
            target={"졸업학점":"total","졸업잔여학점":"remaining","교양/계":"general","전공/계":"major",
                    "교양/기초교양":"foundation","교양/균형교양":"balanced","교양/확대교양":"expanded",
                    "교양/교양잔여학점":"general_remaining"}
            for label,val in pairs:
                key=target.get(norm(label))
                if not key and norm(label).startswith("전공/"):
                    key={"전공필수":"major_required","전공선택":"major_elective","전공기초":"major_foundation","심화전공":"advanced"}.get(norm(label.split("/")[-1]))
                if key and re.fullmatch(r"\d+",val):fields[key]=int(val)
        text=" | ".join(f"{k}={v}" for k,v in values) if i>=depth else " | ".join(raw)
        yield dict(id=f"{tid}:r{i}",table=tid,row=i,kind=kind,caption=caption,text=text,
                   values=json.dumps(pairs,ensure_ascii=False,separators=(",",":")),**fields)


def restore_catalog_tables(page, corrections):
    """Keep the original rows addressable and index courses from the verified printed grid."""
    previous = {row["id"]: row for row in page["units"] if row["kind"] == "교과목"}
    retired = []
    for correction in corrections:
        for row_id in correction["retired_rows"]:
            row = previous.pop(row_id)
            retired.append(row_id)
            for field in COURSE_FIELDS:
                row.pop(field, None)
            row["kind"] = "표행"
        table = correction["grid"]
        page["tables"].append(table)
        page["units"].extend(table_units(page, len(page["tables"]), table))
    page["retired_course_rows"] = retired


def contents(*, use_catalog_layouts=True):
    pages=list(read_pages());scopes=toc(pages)
    corrections = {}
    if use_catalog_layouts:
        recovered = read_bundle(COURSE_LAYOUTS)
        with RAW.open("rb") as source:
            if (recovered["pdf_sha256"] != ORIGINAL_SHA256
                    or recovered["tables_sha256"] != hashlib.file_digest(source, "sha256").hexdigest()):
                raise ValueError("Recovered course layouts belong to a different handbook export")
        corrections = recovered["pages"]
    chapter_ids={name:f"{DOC}:ch{i:02}" for i,name in enumerate(CHAPTERS.values(),1)}
    chapter_ids["표지 및 목차"]=f"{DOC}:ch00"
    for p in pages:
        number=p["page"]
        chapter=next((CHAPTERS[k] for k in reversed(CHAPTERS) if k<=number),"표지 및 목차")
        scopes_here=[s for s in scopes if s["start"]<=number<=s["end"] and s["chapter"]==chapter]
        p["chapter"]=chapter;p["scopes"]=[s["id"] for s in scopes_here]
        p["department"]=next((s["title"] for s in scopes_here if s["kind"] in DEPARTMENTS),"")
        p["college"]=next((s["college"] for s in scopes_here if s["college"]),"")
        p["units"]=[]
        # Paragraphs also retain text outside ruled tables, including footnotes.
        lines=[l[2] for l in p["lines"] if not any(t["y"][0]+1< (l[0]+l[1])/2 <t["y"][-1]-1 for t in p["tables"])]
        paragraphs=[p["image_text"]] if p["image_text"] else []
        current=[]
        for line in lines:
            if current and (sum(map(len,current))>230 or re.match(r"^(?:[Ⅰ-Ⅻ]|[가-하0-9]+\.\s|[①-⑳]|※)",line)):
                paragraphs.append("\n".join(current));current=[]
            current.append(line)
        if current:paragraphs.append("\n".join(current))
        for i,text in enumerate(paragraphs):
            if text:p["units"].append(dict(id=f"{DOC}:p{number}:b{i}",kind="본문",text=text,caption=""))
        for ti,t in enumerate(p["tables"],1):p["units"].extend(table_units(p,ti,t))
        if str(number) in corrections:
            restore_catalog_tables(p, corrections[str(number)])
    return pages,scopes,chapter_ids


def install():
    from .department_names import registered_aliases
    pages,scopes,chapters=contents()
    driver,db=connection()
    def batches(tx,query,rows):
        for pos in range(0,len(rows),400):tx.run(query,rows=rows[pos:pos+400]).consume()
    try:
        with driver.session(database=db) as session:
            if not session.run("MATCH (s:CurriculumImport {project:'cwnu-cse-ontology-v3'}) RETURN s LIMIT 1").peek():
                raise ValueError("Load the linked PDF excerpt in a dedicated curriculum database first")
            for label in ["UniversityDoc","UniversityChapter","UniversityScope","UniversityPage","UniversityTable","UniversityEvidence","UniversityCell","UniversityCourse"]:
                session.run(f"CREATE CONSTRAINT IF NOT EXISTS FOR (n:{label}) REQUIRE n.id IS UNIQUE").consume()
            # A single transaction per page makes retries harmless. Readers use only the verified edition.
            session.run("MERGE (d:UniversityDoc {id:$id}) ON CREATE SET d.sha256=$sha "
                        "WITH d WHERE d.sha256=$sha SET d.ready=false RETURN d.sha256 AS sha",
                        id=DOC,sha=ORIGINAL_SHA256).single(strict=True)
            session.run("MATCH (d:UniversityDoc {id:$id}) UNWIND $rows AS r MERGE (c:UniversityChapter {id:r.id}) SET c.title=r.title MERGE (d)-[:HAS_CHAPTER]->(c)",
                        id=DOC,rows=[{"id":v,"title":k} for k,v in chapters.items()]).consume()
            session.run("UNWIND $rows AS r MATCH (c:UniversityChapter {id:r.cid}) MERGE (s:UniversityScope {id:r.id}) SET s+=r MERGE (c)-[:HAS_SCOPE]->(s) "
                        "WITH s,r WHERE r.kind IN $dept_kinds SET s.aliases=reduce(a=coalesce(s.aliases,[]),v IN $aliases[r.id] | CASE WHEN v IN a THEN a ELSE a+v END)",
                        dept_kinds=sorted(DEPARTMENTS),aliases={s["id"]:registered_aliases(s["title"]) for s in scopes if s["kind"] in DEPARTMENTS},
                        rows=[dict(s,cid=chapters[s["chapter"]]) for s in scopes]).consume()
            cells_expected=units_expected=tables_expected=0
            for p in pages:
                n=p["page"];pid=f"{DOC}:p{n}"
                def write(tx):
                    retired = p.get("retired_course_rows", [])
                    if retired:
                        tx.run("""MATCH (u:UniversityEvidence) WHERE u.id IN $ids
                            REMOVE u.code,u.name,u.english,u.category,u.area,u.credits,u.year,u.term,u.theory_hours,u.practical_hours,u.practical_weeks""",
                               ids=retired).consume()
                        tx.run("""MATCH (c:UniversityCourse)-[link:OFFERED_AS]->(u:UniversityEvidence)
                            WHERE u.id IN $ids DELETE link WITH DISTINCT c
                            WHERE NOT EXISTS { MATCH (c)--() } DELETE c""", ids=retired).consume()
                    tx.run("""MATCH (c:UniversityChapter {id:$chapter}) MERGE (p:UniversityPage {id:$id})
                        SET p+=$props MERGE (c)-[:HAS_PAGE]->(p) WITH p UNWIND $scopes AS sid
                        MATCH (s:UniversityScope {id:sid}) MERGE (s)-[:COVERS]->(p)""",id=pid,chapter=chapters[p["chapter"]],scopes=p["scopes"],
                        props={"physical":n,"printed":n-8 if n>=9 else 0,"text":p["text"],"image_text":p["image_text"],
                               "images":json.dumps(p["images"]),"department":p["department"],"college":p["college"],"chapter":p["chapter"]}).consume()
                    for ti,t in enumerate(p["tables"],1):
                        tid=f"{pid}:t{ti}"
                        tx.run("MATCH (p:UniversityPage {id:$page}) MERGE (t:UniversityTable {id:$id}) SET t.x=$x,t.y=$y MERGE (p)-[:HAS_TABLE]->(t)",
                               page=pid,id=tid,x=t["x"],y=t["y"]).consume()
                    batches(tx,"""UNWIND $rows AS r MATCH (p:UniversityPage {id:r.page_id}) MERGE (u:UniversityEvidence {id:r.id})
                        SET u+=r MERGE (p)-[:HAS_EVIDENCE]->(u)""",[dict(u,page_id=pid,page=n,department=p["department"],chapter=p["chapter"],college=p["college"]) for u in p["units"]])
                    batches(tx,"""UNWIND $rows AS r MATCH (t:UniversityTable {id:r.table}),(u:UniversityEvidence {id:r.id})
                        MERGE (t)-[:HAS_ROW]->(u)""",[{"table":u["table"],"id":u["id"]} for u in p["units"] if "table" in u])
                    batches(tx,"""UNWIND $rows AS r MATCH (u:UniversityEvidence {id:r.row_id})
                        MERGE (v:UniversityCell {id:r.id}) SET v+=r MERGE (u)-[:STARTS_CELL]->(v)""",
                        [dict(id=f"{pid}:t{ti}:r{r}:c{c}",row_id=f"{pid}:t{ti}:r{r}",r0=r,c0=c,r1=rr,c1=cc,text=v)
                         for ti,t in enumerate(p["tables"],1) for r,c,rr,cc,v in t["cells"]])
                    batches(tx,"""UNWIND $rows AS r MATCH (u:UniversityEvidence {id:r.id}) MERGE (c:UniversityCourse {id:r.code})
                        MERGE (c)-[:OFFERED_AS]->(u)""",[dict(id=u["id"],code=u["code"]) for u in p["units"] if u.get("code")])
                    excerpt=n-32 if 33<=n<=45 else n-245 if 259<=n<=264 else None
                    if excerpt:
                        tx.run("""MATCH (p:UniversityPage {id:$id}),(s:SourcePage {excerpt_page:$excerpt})
                                  MERGE (s)-[:EXCERPT_OF]->(p)""",id=pid,excerpt=excerpt).consume()
                session.execute_write(write)
                cells_expected+=sum(len(t["cells"]) for t in p["tables"])
                tables_expected+=len(p["tables"]);units_expected+=len(p["units"])
                if n%50==0:print(f"loaded {n}/{len(pages)}",flush=True)
            # Link university-wide credit structures and departmental source rows to the same scoped major.
            scopes_by_title={norm(s["title"]):s for s in scopes if s["kind"] in DEPARTMENTS}
            linked_rows=[]
            for p in pages:
                for u in p["units"]:
                    if u["kind"]=="학점구조":
                        target=scopes_by_title.get(norm(p["department"])) or scopes_by_title.get(norm(u.get("name","")))
                        if target:linked_rows.append({"rid":u["id"],"sid":target["id"]})
            session.run("""UNWIND $rows AS r MATCH (u:UniversityEvidence {id:r.rid}),(s:UniversityScope {id:r.sid})
                         MERGE (u)-[:APPLIES_TO]->(s)""",rows=linked_rows).consume()
            for label in ("UniversityDoc","UniversityChapter","UniversityScope","UniversityPage","UniversityTable","UniversityEvidence","UniversityCell","UniversityCourse"):
                session.run(f"MATCH (n:{label}) SET n:University2026,n.edition=$sha",sha=ORIGINAL_SHA256).consume()
            counts={}
            for label,expected in [("UniversityPage",len(pages)),("UniversityTable",tables_expected),("UniversityCell",cells_expected),
                                   ("UniversityEvidence",units_expected),("UniversityScope",len(scopes))]:
                count=session.run(f"MATCH (n:{label}) RETURN count(n) AS n").single(strict=True)["n"]
                if count!=expected:raise ValueError((label,expected,count))
                counts[label]=count
            linked=session.run("MATCH (:SourcePage)-[:EXCERPT_OF]->(:UniversityPage) RETURN count(*) AS n").single(strict=True)["n"]
            if linked!=19:raise ValueError(("excerpt_links",linked))
            from .roadmap_cells import install as install_roadmaps
            install_roadmaps(session)
            from .department_rules import install as install_department_rules
            install_department_rules(session)
            session.run("MATCH (d:UniversityDoc {id:$id,sha256:$sha}) SET d.ready=true,d.version=$v RETURN d.id",id=DOC,sha=ORIGINAL_SHA256,v=LAYOUT_VERSION).single(strict=True)
            print(json.dumps(dict(counts,excerpt_links=linked,sha256=ORIGINAL_SHA256),ensure_ascii=False),flush=True)
    finally:driver.close()


if __name__=="__main__":install()
