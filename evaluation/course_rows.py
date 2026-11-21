"""Independently compare course table cells in the PDF to live semantic properties."""
import argparse
from collections import Counter
import json
from pathlib import Path
import re
import unicodedata

import pdfplumber
from curriculum.store import SOURCE, connection

def text(value):
    return re.sub(r"\s+", "", unicodedata.normalize("NFKC", str(value or "")))

def read_cells(row, major):
    ci = 3 if major else 2
    name,english,credit,theory,practice = row[ci+1:ci+6]
    data={"course_name":text(name).replace("※",""),"english_name":text(english),"credits":int(credit),
          "theory_hours":int(theory),"practical_weeks":None,"practical_hours":None,"competency":text(row[9])}
    cell=text(practice)
    data["practical_weeks" if cell.endswith("주") else "practical_hours"]=int(cell.rstrip("주"))
    terms=text(row[1] if major else row[8])
    data["offering_terms"]=re.findall(r"하계|동계|이룸|[12]",terms)
    if major:
        data.update(category=text(row[2]),minor_required="※" in (name or ""),
                    major_ability_main=text(row[10]),major_ability_secondary=text(row[11]))
    else:
        # Merged continuation cells have no independent text on the continuation row.
        for k,v in (("category",row[0]),("area",row[1]),("related_department",row[10])):
            if v:data[k]=text(v)
    return data

def main(output):
    driver,database=connection()
    with driver,driver.session(database=database) as session:
        stored={(x["p"]["excerpt_page"],x["p"]["course_code"]):x["p"] for x in session.run("MATCH (n:CourseOffering) RETURN properties(n) AS p")}
    items=[];counts=Counter()
    with pdfplumber.open(SOURCE) as pdf:
        for n in [*range(2,14),17,18]:
            major=n>=17;idx=3 if major else 2
            for table in pdf.pages[n-1].extract_tables():
                for row in table:
                    if len(row)<11 or not re.fullmatch(r"(CDA|GEA)\d{4}",str(row[idx])):continue
                    code=row[idx]
                    expected=read_cells(row,major)
                    actual=stored.pop((n,code),{});diff=[]
                    for k,value in expected.items():
                        got=actual.get(k)
                        if isinstance(value,str):got=text(got)
                        counts[k]+=1
                        if got!=value:diff.append({"field":k,"pdf":value,"graph":got})
                    items.append({"page":n,"code":code,"course":expected["course_name"],"cells":len(expected),"differences":diff})
    result={"rows":len(items),"explicit_field_comparisons":dict(counts),"clean_rows":sum(not x["differences"] for x in items),
            "unmatched_graph_rows":list(stored),"items":items}
    with output.open("x",encoding="utf-8") as f:json.dump(result,f,ensure_ascii=False,indent=2)
if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument("output",type=Path);main(parser.parse_args().output)
