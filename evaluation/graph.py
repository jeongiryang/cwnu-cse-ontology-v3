"""Check all page texts, glyph counts and curriculum rows through a live Bolt connection."""
from pathlib import Path
import argparse
import json
import hashlib

import pdfplumber
from pypdf import PdfReader
from curriculum.store import SOURCE,connection

# Counts transcribed from the 14 course table pages; the remaining pages carry policy, tables and diagrams.
ROWS = [0,17,24,25,24,25,24,26,26,25,25,23,18,0,0,0,23,20,0]
def main(output):
    reader=PdfReader(SOURCE);driver,database=connection()
    results=[]
    with driver, pdfplumber.open(SOURCE) as pdf, driver.session(database=database) as db:
        for number,expected_courses in enumerate(ROWS,1):
            raw=reader.pages[number-1].extract_text() or ""
            glyphs=pdf.pages[number-1].chars
            row=db.run("""MATCH (p:SourcePage {excerpt_page:$page}) OPTIONAL MATCH (c:CourseOffering {excerpt_page:$page})
                RETURN p.text AS text,p.glyph_count AS glyphs,count(c) AS courses""",page=number).single(strict=True)
            pairs={"page_text":(raw,row["text"]),"glyph_count":(len(glyphs),row["glyphs"]),"course_rows":(expected_courses,row["courses"])}
            mismatches=[key for key,(expected,actual) in pairs.items() if expected!=actual]
            results.append({"page":number,"passed":not mismatches,"mismatches":mismatches,"text_sha256":hashlib.sha256(raw.encode()).hexdigest(),
                            "actual_text_sha256":hashlib.sha256(row["text"].encode()).hexdigest(),"pdf_glyphs":len(glyphs),"graph_glyphs":row["glyphs"],
                            "pdf_course_rows":expected_courses,"graph_course_rows":row["courses"]})
    with output.open("x",encoding="utf-8") as f:json.dump(results,f,ensure_ascii=False,indent=2)
if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__);p.add_argument("output",type=Path);main(p.parse_args().output)
