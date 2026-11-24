import argparse
from collections import Counter
import gzip
import hashlib
import json

from .source_bank import Bank, OUT, ROOT, RNG, archived_questions, course_cases, norm
from .policy_bank import policies
from .student_files import build_files
from .service_cases import boundary_cases


def write(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2)+"\n", encoding="utf8", newline="\n")


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def build(cache):
    previous=archived_questions()
    bank=Bank(previous)
    with gzip.open(ROOT/"data/university-2026.jsonl.gz","rt",encoding="utf8") as f:
        pages={p["page"]:p for line in f if (p:=json.loads(line))}
    if cache:
        raw=json.loads(cache.read_bytes())["courses"]
    else:
        from evaluation.university.build_cases import scan
        raw,_=scan()
    course_cases(bank,raw)
    policies(bank,pages)
    specs=build_files(bank,pages)
    boundary_cases(bank)
    RNG.shuffle(bank.cases)
    assert len(bank.cases)==len({c["key"] for c in bank.cases})==1000
    from pypdfium2 import PdfDocument
    doc=PdfDocument(str(ROOT/"sources/curriculum-2026-full.pdf"))
    text={}
    for n in sorted({n for c in bank.cases for n in c["pages"]}):
        page=doc[n-1];tp=page.get_textpage();text[n]=norm(tp.get_text_bounded());tp.close();page.close()
    doc.close()
    import re
    for i,c in enumerate(bank.cases,1):
        c["id"]=f"H26-{i:04}"
        if c["category"] in ("학과 편성표","대화 맥락"):
            for code in c["source_key"][1:]:
                assert any(norm(code) in text[n] for n in c["pages"]),(c["id"],code)
        if c["category"]=="규정·예외 적용":
            for code in re.findall(r"(?<![A-Za-z])[A-Z]{3}\d{4}",c["question"]):
                assert any(norm(code) in text[n] for n in c["pages"]),(c["id"],code)
    write(OUT/"cases.json",bank.cases)
    write(OUT/"sheet-specs.json",specs)
    write(OUT/"manifest.json",{"build":"a38889cbee4aa19a17962972451c120c8fde25df",
          "prior":"7a07f95aba2c9fdf89a41816cced4a3e41231825","seed":261124737,
          "counts":dict(Counter(i["category"] for i in bank.cases)), "workbooks":len(specs),
          "fixture_modes":dict(Counter(c["form"]["mode"] for c in specs.values())),
          "previous_normalized_questions":len(bank.previous),"normalized_overlap":0,
          "unique_condition_keys":len(bank.conditions),"pdf_physical_pages":len(text),
          "pdf_sha256":digest(ROOT/"sources/curriculum-2026-full.pdf"),
          "cases_sha256":digest(OUT/"cases.json"),"sheet_specs_sha256":digest(OUT/"sheet-specs.json"),
          "design":"합성 학생 상황. 공개·후보 답변을 보지 않고 PDF의 원래 행·열과 별도 가상 이수명세로 정답을 작성. 기존 기록과 질문 문자열, 신규 편성표·대화에서는 기존에 질문에 등장한 과목명·코드도 제외. 생산 앱에서 문항·기대값을 읽지 않는다."})
    print(len(bank.cases),len(specs),len(bank.previous),len(text))


if __name__=="__main__":
    from pathlib import Path
    parser=argparse.ArgumentParser()
    parser.add_argument("--pdf-scan-cache",type=Path)
    build(parser.parse_args().pdf_scan_cache)
