import argparse
from collections import Counter, defaultdict
import json
from pathlib import Path

from evaluation.audit_split.source_bank import norm
from . import catalog, student_files, student_situations
from .reference import Bank, OUT, ROOT, RNG, SEED, Source, digest, prior_inputs, write

PREVIOUS="7a07f95aba2c9fdf89a41816cced4a3e41231825"
CANDIDATE="a38889cbee4aa19a17962972451c120c8fde25df"


def nearest_questions(prior,cases):
    def grams(text):
        return {text[i:i+3] for i in range(len(text)-2)}
    earlier=sorted(prior);sizes=[];indices=defaultdict(list)
    for i,text in enumerate(earlier):
        tokens=grams(text);sizes.append(len(tokens))
        for token in tokens:indices[token].append(i)
    close=[]
    for case in cases:
        tokens=grams(norm(case["question"]));hits=Counter()
        for token in tokens:hits.update(indices[token])
        score,i=max(((n/(len(tokens)+sizes[i]-n),i) for i,n in hits.items()),default=(0,0))
        close.append((round(score,4),case["id"],earlier[i]))
    return sorted(close,reverse=True)


def build(database,diagnostics):
    RNG.seed(SEED)
    previous,attempts=prior_inputs(database)
    source=Source();bank=Bank(previous)
    courses,*others=catalog.collect(source,bank)
    catalog.course_questions(bank,courses)
    catalog.department_questions(bank,*others)
    student_situations.add(bank)
    files=student_files.build(bank,source)
    RNG.shuffle(bank.cases)
    for i,c in enumerate(bank.cases,1):c["id"]=f"J26-{i:04}"
    assert len(bank.cases)==len({c["key"] for c in bank.cases})==len(bank.seen)==1000
    assert sum(bool(c["primer"]) for c in bank.cases)==120
    assert len(files)==160
    refs={ref for c in bank.cases for ref in c["cells"]}
    physical=source.verify(refs,bank.anchors)
    near=nearest_questions(previous,bank.cases)
    diagnostics.mkdir(parents=True,exist_ok=True)
    write(diagnostics/"physical-differences.json",physical)
    write(diagnostics/"nearest-previous.json",near[:30])
    if physical:
        raise ValueError(f"{len(physical)} source cell/text differences: {physical[:4]}")
    if near[0][0]>=0.75:
        raise ValueError(f"Review possible prior rephrasings before sealing: {near[:3]}")
    write(OUT/"sheet-specs.json",files)
    write(OUT/"cases.json",bank.cases)
    counts=Counter(c["category"] for c in bank.cases)
    manifest={"previous":PREVIOUS,"candidate":CANDIDATE,"seed":SEED,"questions":1000,
              "groups":counts,"workbooks":len(files),"workbook_modes":Counter(s["form"]["mode"] for s in files.values()),
              "previous_normalized":len(previous),"previous_attempts":attempts,
              "normalized_overlap":0,"highest_previous_character_trigram_jaccard":near[0][0],
              "dialogues":120,"source_pages":len({n for c in bank.cases for n in c["pages"]}),
              "physical_pdf_cells_verified":len(refs),"physical_text_anchors_verified":sum(len(x) for x in bank.anchors.values()),
              "pdf_sha256":digest(ROOT/"sources/curriculum-2026-full.pdf"),
              "source":"합성 학생 상황과 독립 이수명세. 원본 615쪽 PDF의 표 셀을 PDFium으로 따로 읽었다. 모델 답변은 출제에 사용하지 않았다."}
    write(OUT/"authoring.json",manifest)
    print(manifest,flush=True)


def finish():
    from openpyxl import load_workbook
    from evaluation.audit_split.student_files import courses_from_source
    files=json.loads((OUT/"sheet-specs.json").read_bytes());index={r[0]:r for r in courses_from_source(Source().pages)}
    published=json.loads((OUT/"sheets.json").read_bytes());seen=set()
    for name,spec in files.items():
        asset=published[name]
        path=OUT/asset["file"]
        assert digest(path)==asset["sha256"] and asset["sha256"] not in seen
        seen.add(asset["sha256"])
        with path.open("rb") as f:
            book=load_workbook(f,read_only=True,data_only=True,keep_links=False)
            try:rows=[[("" if v is None else v) for v in row] for row in book.active.values]
            finally:book.close()
        assert rows==spec["rows"] and spec["form"]==asset["form"]
        totals=Counter()
        for row in rows[1:]:
            code,title=row[:2];known=index.get(code)
            if len(row)==2:
                assert known and known[1]==title
                totals[known[3]]+=known[2]
            else:
                _,_,credit,grade,category,state=row
                if state=="철회" or grade=="W":continue
                if known and (known[1]!=title or known[2]!=credit):continue
                assert known or category=="졸업잔여"
                totals[category]+=credit
        general=sum(totals[k] for k in ("기초교양","균형교양","확대교양"))
        major=totals["전공필수"]+totals["전공선택"]
        earned=min(42,general)+major+totals["졸업잔여"]
        assert earned==asset["rules"]["total"]["earned"],(name,earned,asset["rules"]["total"])
        if spec["form"]["complete"]=="true":
            assert general==asset["rules"]["general"]["earned"] and major==asset["rules"]["major"]["earned"]
        assert asset["certification_status"]=="확인 필요"
    m=json.loads((OUT/"authoring.json").read_bytes())
    m["verified_excel_files"]=len(seen)
    m["sha256"]={name:digest(OUT/name) for name in ("cases.json","sheets.json","sheet-specs.json")}
    write(OUT/"manifest.json",m)
    print("Cases, independent ledgers and original PDF sealed.",m["sha256"])


if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("--ledger",type=Path);p.add_argument("--diagnostics",type=Path);p.add_argument("--finish",action="store_true")
    a=p.parse_args()
    if a.finish:finish()
    else:build(a.ledger,a.diagnostics)
