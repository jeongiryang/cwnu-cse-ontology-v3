"""Positions of course names in the printed year, semester and major-ability columns."""
from bisect import bisect_right
from collections import defaultdict
import gzip
import hashlib
import json
import re
from pathlib import Path

from .extract import ORIGINAL_SHA256
from .store import ROOT
from .university_extract import RAW
from .university_graph import DOC, course_title, layout, norm
from .query_trace import run


BUNDLE=ROOT/"data"/"university-roadmap-cells.json.gz"


def printed_lines(chars):
    lines=[]
    for y,x,text in sorted(chars):
        if not lines or y-lines[-1][0]>2.4:
            lines.append((y,[]))
        lines[-1][1].append((x,text))
    return ["".join(ch for _,ch in sorted(chars)).strip() for _,chars in lines]


def calendar_grid(page, index, table, characters):
    grid=layout(table)
    if not grid or len(grid[0])<3:
        return
    first="".join(norm(v) for v in grid[0][:2])
    if "학년" not in first or "학기" not in first:
        return
    preceding=[line[2] for line in page["lines"] if line[1]<=table["y"][0]+1]
    if not any("로드맵" in norm(line) or "이수체계도" in norm(line) for line in preceding[-6:]):
        return
    boxes=defaultdict(list)
    xs,ys=table["x"],table["y"]
    for y,x,char in characters:
        col,row=bisect_right(xs,x)-1,bisect_right(ys,y)-1
        if 2<=col<len(xs)-1 and 1<=row<len(ys)-1:
            boxes[row,col].append((y,x,char))
    for (row,col),chars in sorted(boxes.items()):
        year=re.fullmatch(r"([1-6])(?:학년)?",norm(grid[row][0]))
        term=re.fullmatch(r"([12])(?:학기)?",norm(grid[row][1]))
        ability=grid[0][col]
        if not year or not term or not ability or re.search("비교과|프로그램명|유의사항",norm(ability)):
            continue
        lines=printed_lines(chars)
        if any(lines):
            yield {"table":index,"row":row,"col":col,"year":int(year[1]),"term":int(term[1]),
                   "ability":ability,"lines":lines,"bounds":[xs[col],ys[row],xs[col+1],ys[row+1]]}


def course_locations(lines, catalogue):
    # A course may wrap onto two or more lines. Match a complete list entry or line
    # sequence; a short title embedded in a longer listed course cannot claim its cell.
    matches=set()
    for entry in re.split(r"[⋅∙•▪◦,，]|(?<!\S)[ㆍ·]", "\n".join(lines)):
        parts=[course_title(line.strip(" ·ㆍ*※†‡")) for line in entry.splitlines()]
        parts=[part for part in parts if part]
        candidates=[]
        for start in range(len(parts)):
            title=""
            for end in range(start,len(parts)):
                title+=parts[end]
                if title in catalogue:
                    candidates.append((start,end,title))
        matches.update(name for start,end,name in candidates if not any(
            a<=start and end<=b and (a,b)!=(start,end) for a,b,_ in candidates))
    return matches


def build(pdf_path, output=BUNDLE):
    import pdfplumber
    from .university_graph import contents

    with Path(pdf_path).open("rb") as stream:
        if hashlib.file_digest(stream,"sha256").hexdigest()!=ORIGINAL_SHA256:
            raise ValueError("Unexpected source handbook")
    pages,_,_=contents()
    by_department=defaultdict(lambda:defaultdict(list))
    for page in pages:
        for row in page["units"]:
            if row["kind"]=="교과목" and page["department"] and row.get("code"):
                by_department[page["department"]][course_title(row["name"])].append(row)
    placements=[]
    with pdfplumber.open(pdf_path) as pdf:
        for page in pages:
            dept=page["department"]; catalogue=by_department.get(dept)
            if not catalogue or not re.search("로드맵|이수체계도",norm(page["text"])):
                continue
            physical=pdf.pages[page["page"]-1]
            chars=[((c["top"]+c["bottom"])/2,(c["x0"]+c["x1"])/2,c["text"]) for c in physical.chars]
            for i,table in enumerate(page["tables"],1):
                for cell in calendar_grid(page,i,table,chars):
                    for title in sorted(course_locations(cell["lines"],catalogue)):
                        courses=catalogue[title]
                        if len({r["code"] for r in courses})!=1:
                            continue
                        code=courses[0]["code"]
                        placements.append(dict(cell,page=page["page"],department=dept,code=code,name=courses[0]["name"],
                                               offering_ids=sorted({r["id"] for r in courses})))
            physical.close()
    if not placements:
        raise ValueError("No courses matched original roadmap cells")
    with RAW.open("rb") as stream:
        tables_sha=hashlib.file_digest(stream,"sha256").hexdigest()
    bundle={"pdf_sha256":ORIGINAL_SHA256,"tables_sha256":tables_sha,"placements":placements}
    output.write_bytes(gzip.compress(json.dumps(bundle,ensure_ascii=False,separators=(",",":")).encode(),mtime=0))
    return len(placements)


def install(session):
    with gzip.open(BUNDLE,"rt",encoding="utf8") as stream:
        bundle=json.load(stream)
    with RAW.open("rb") as stream:
        if bundle["pdf_sha256"]!=ORIGINAL_SHA256 or bundle["tables_sha256"]!=hashlib.file_digest(stream,"sha256").hexdigest():
            raise ValueError("Roadmap cells belong to a different handbook export")
    digest=hashlib.sha256(BUNDLE.read_bytes()).hexdigest()
    records=[]
    for r in bundle["placements"]:
        table=f"{DOC}:p{r['page']}:t{r['table']}"
        records.append(dict(r,id=f"{table}:roadmap:r{r['row']}:c{r['col']}:{r['code']}",
                            row_id=f"{table}:r{r['row']}",table_id=table))
    if len({r["id"] for r in records})!=len(records):
        raise ValueError("Duplicate roadmap cell and course")
    installed=session.run("""MATCH (:UniversityDoc {id:$doc,sha256:$sha})-[:HAS_ROADMAP_EDITION]->
                      (e:UniversityRoadmapEdition:University2026 {id:$revision,edition:$sha}) RETURN e.count AS n""",
                          doc=DOC,sha=ORIGINAL_SHA256,revision=digest).single()
    if installed and installed["n"]==len(records):
        return digest
    session.run("CREATE INDEX roadmap_cell_revision IF NOT EXISTS FOR (p:UniversityRoadmapPlacement) ON (p.revision,p.id)").consume()
    def install_version(tx):
        for i in range(0,len(records),250):
            result=tx.run("""UNWIND $records AS r
                MATCH (t:UniversityTable {id:r.table_id})-[:HAS_ROW]->(u:UniversityEvidence {id:r.row_id})
                MATCH (course:UniversityCourse {id:r.code})-[:OFFERED_AS]->(o:UniversityEvidence)
                WHERE o.id IN r.offering_ids
                WITH r,u,course,collect(o) AS offerings
                MERGE (p:UniversityRoadmapPlacement {id:r.id, revision:$revision})
                SET p:University2026,p.edition=$sha,p.page=r.page,p.department=r.department,p.name=r.name,p.code=r.code,
                    p.year=r.year,p.term=r.term,p.ability=r.ability,p.lines=r.lines,p.bounds=r.bounds
                MERGE (p)-[:GROUNDED_IN]->(u)
                FOREACH (offering IN offerings | MERGE (p)-[:PLACES_OFFERING]->(offering))
                RETURN count(p) AS installed""",records=records[i:i+250],revision=digest,sha=ORIGINAL_SHA256).single(strict=True)
            if result["installed"]!=len(records[i:i+250]):
                raise ValueError("Roadmap placement missing source row or offering")
        doc=tx.run("""MATCH (d:UniversityDoc {id:$doc,sha256:$sha})
                      MERGE (e:UniversityRoadmapEdition {id:$revision}) SET e:University2026,e.edition=$sha,e.count=$n
                      MERGE (d)-[:HAS_ROADMAP_EDITION]->(e) RETURN e.id AS revision""",
                   doc=DOC,sha=ORIGINAL_SHA256,revision=digest,n=len(records)).single(strict=True)
        return doc["revision"]
    return session.execute_write(install_version)


def offering_index(session):
    with BUNDLE.open("rb") as stream:
        revision=hashlib.file_digest(stream,"sha256").hexdigest()
    doc=session.run("""MATCH (:UniversityDoc {id:$doc,sha256:$sha})-[:HAS_ROADMAP_EDITION]->
                    (e:UniversityRoadmapEdition {id:$revision}) RETURN e.id AS rev""",
                    doc=DOC,sha=ORIGINAL_SHA256,revision=revision).single()
    if not doc:
        raise ValueError("Install the matching verified roadmap cells on this graph")
    available={record["id"] for record in session.run("""
        MATCH (:UniversityRoadmapPlacement {revision:$revision})-[:PLACES_OFFERING]->(o)
        RETURN DISTINCT o.id AS id""",revision=revision)}
    return revision,available


def placement_request(question):
    if re.search("수강로드맵|내로드맵|나의로드맵|제로드맵",question) and re.search("편성된|편성표|개설학기|개설된",question):
        return False
    return (re.search("로드맵|이수체계도",question) and re.search("학년|학기|전공능력|능력열|배치|어느칸|위치",question)
            and not re.search("필수|별표|표시|이수구분|학점|시수|간격|먼저|다음과목|순서|같은칸|차이|몇학기뒤",question))


def placement_packet(session,plan,revision,units):
    records=run(session,"""UNWIND $ids AS id
        MATCH (o:UniversityEvidence {id:id})<-[:PLACES_OFFERING]-(p:UniversityRoadmapPlacement {revision:$revision})
        MATCH (p)-[:GROUNDED_IN]->(u:UniversityEvidence)
        RETURN DISTINCT p.id AS id,p.page AS page,u.id AS source,p.department AS department,p.name AS name,
               p.year AS year,p.term AS term,p.ability AS ability ORDER BY department,year,term,ability""",
                ids=plan["ids"],revision=revision)
    rows=[];sources=[];located=set()
    for item in records:
        row={"학과":item["department"],"과목":item["name"],"학년":item["year"],"학기":item["term"],
             "로드맵의 전공능력 열":item["ability"]}
        if row not in rows:rows.append(row)
        located.add(item["department"])
        sources.extend([{"id":item["id"],"page":item["page"]},{"id":item["source"],"page":item["page"]}])
    unplaced=sorted({units[k]["department"] for k in plan["ids"] if units[k]["department"]}-located)
    data={"원본 로드맵에서 확인한 배치":rows}
    if len(located)>4 and not plan.get("all_departments"):
        profiles=defaultdict(list)
        for row in rows:profiles[row["학과"]].append(row)
        examples={}
        for group in profiles.values():
            signature=tuple(tuple(item[k] for k in plan["requested"]) for item in group)
            examples.setdefault(signature,group)
        data["원본 로드맵에서 확인한 배치"]=[r for group in list(examples.values())[:3] for r in group]
        data["확인된 학과 수"]=len(located)
        data["표시 범위"]="학과별로 요청한 배치가 달라지는지 비교한 예시"
    if unplaced:
        data["편성표에 있으며 로드맵 위치 추가 확인이 필요한 학과"]=unplaced if plan.get("all_departments") else unplaced[:3]
        data["로드맵 위치를 확인하지 못한 학과 수"]=len(unplaced)
    return {"교육과정 로드맵의 과목 위치":data},[*sources,*({"id":k,"page":units[k]["page"]} for k in plan["ids"])]


if __name__=="__main__":
    import argparse
    from .store import connection
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--build",type=Path)
    cli=parser.parse_args()
    if cli.build:
        print(build(cli.build))
    else:
        driver,database=connection()
        with driver,driver.session(database=database) as session:
            print(install(session))
