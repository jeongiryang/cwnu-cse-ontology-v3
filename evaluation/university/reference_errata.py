"""Apply source-verified grading errata without changing a sealed question or its first attempt."""
import argparse
from hashlib import sha256
import json
from pathlib import Path


def write(path,value):
    path.write_text(json.dumps(value,ensure_ascii=False,indent=2)+"\n",encoding="utf8")


def prepare(run):
    root=Path(__file__).resolve().parents[2]
    manifest=json.loads((root/"evaluation/university/manifest.json").read_bytes())
    if sha256((run/"cases.json").read_bytes()).hexdigest()!=manifest["cases_sha256"]:
        raise ValueError("Different sealed question set")
    if sha256((run/"sheets.json").read_bytes()).hexdigest()!=manifest["workbooks_manifest_sha256"]:
        raise ValueError("Different sealed workbook inputs")
    if sha256((root/"sources/curriculum-2026-full.pdf").read_bytes()).hexdigest()!=manifest["pdf_sha256"]:
        raise ValueError("Different handbook edition")
    cases=json.loads((run/"cases.json").read_bytes())
    sheets=json.loads((run/"sheets.json").read_bytes())
    corrected={}
    for case in cases:
        if case["id"] not in ("UNI26-031","UNI26-292"):continue
        original=case["expected"]
        if original.count("140140학점")!=1 or 352 not in case["pages"]:
            raise ValueError("Reference no longer matches the documented extraction error")
        case["expected"]=original.replace("140140학점","140학점")
        corrected[case["id"]]={"original":original,"corrected":case["expected"]}
    if len(corrected)!=2 or sheets["UNI-X07"]["rules"]["total"]["required"]!=140140:
        raise ValueError("Unexpected reference set")
    sheets["UNI-X07"]["rules"]["total"]["required"]=140
    write(run/"grading-cases.json",cases)
    write(run/"grading-sheets.json",sheets)
    write(run/"reference-errata.json",{"source_pdf_sha256":manifest["pdf_sha256"],"physical_page":352,
          "printed_page":344,"verified_by":"PDF rendered table 9 and independent text extraction; table 12 agrees",
          "basis":"기술경영공학과 학점구조표의 두 행에 각각 140이 인쇄돼 있다. 단일전공 34+85+21=140.",
          "questions":corrected,"workbooks":{"UNI-X07":{"field":"total.required","original":140140,"corrected":140}}})


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("run",type=Path)
    prepare(parser.parse_args().run)
