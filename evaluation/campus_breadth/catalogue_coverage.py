"""Check sealed single-course, two-course and department questions against an independent PDF scan."""
from collections import Counter, defaultdict
from pathlib import Path
import argparse
import gzip
import json
import re
import unicodedata

FIELDS = ("학수번호", "과목명", "영문명", "학점", "이수구분", "학년", "편성학기", "PDF면")
CATEGORIES = {"과목명": ("과목명",), "코드": ("학수번호",), "영문명": ("영문명",),
              "학점과구분": ("학점", "이수구분"), "합산": ("학점",), "편성": ("학년", "편성학기"),
              "이수구분": ("이수구분",), "학점": ("학점",)}
PAIR_FIELDS = ([("학점",), ("학점",)], [("학년","편성학기")]*2, [("이수구분",)]*2,
               [("영문명",),("과목명",)], [("학점",)]*2, [("과목명",)]*2,
               [("학수번호",),("학년",)], [("영문명","이수구분")], [("학점","학수번호","과목명")],
               [("학년","편성학기")]*2)
ROOM_FIELDS = ([(),("영문명","학수번호")], [("학점",)]*2, [("학년","편성학기")]*2,
               [("이수구분",)]*2, [(),("과목명","영문명")], [("학점",)]*2)


def norm(value):
    if isinstance(value, (int,float)):
        return f"{value:g}"
    return re.sub(r"\s+", "", unicodedata.normalize("NFKC",str(value)).strip().rstrip("※†‡")).casefold()


def shift_name(value):
    return norm(value).replace("(주)","(주간)").replace("(야)","(야간)")


def in_scope(actual, requested):
    a,b=shift_name(actual),shift_name(requested)
    if b.endswith("(주/야)"):
        return a.removesuffix("(주간)").removesuffix("(야간)")==b.removesuffix("(주/야)") or a==b
    return a==b


def read_tracks(pdf, pages):
    import pdfplumber
    from evaluation.university.build_cases import scalar_credit
    found=defaultdict(list)
    with pdfplumber.open(pdf) as document:
        for n in sorted(pages):
            for table in document.pages[n-1].extract_tables():
                if not table:continue
                header=[norm(v or "") for v in table[0]]
                if not {"학과","이수유형","졸업잔여학점","졸업학점"}<=set(header):continue
                for row in table[1:]:
                    if norm(row[header.index("이수유형")])!="단일전공":continue
                    label=row[header.index("학과")]
                    total=scalar_credit(row[header.index("졸업학점")])
                    remaining=scalar_credit(row[header.index("졸업잔여학점")])
                    if label and total is not None and remaining is not None:
                        found[n].append({"학과":label,"이수유형":"단일전공","졸업총학점":total,"졸업잔여학점":remaining,"PDF면":n})
            document.pages[n-1].close()
    return found


def check(case, catalog, tracks, section_tracks):
    category=case.get("category")
    pair=category in ("학과 편성표","대화 맥락")
    prepared=category in (*CATEGORIES,"요건") and case["id"].startswith("UNI26-")
    if not (pair or prepared):
        return None
    packet=case.get("packet") or {}
    actual=packet.get("대화에서 학생이 지정한 순서의 과목") or packet.get("2026창원캠퍼스편람") or []
    question=case["question"]
    subject=max((d for d in catalog if norm(d) in norm(question)),key=len,default=None) if prepared else case["source_key"][0]
    refs=[]
    checks=[]
    if category=="요건":
        refs=[ref for n in case["pages"] for ref in tracks.get(n,[]) if in_scope(ref["학과"],subject)]
        if not refs and subject in section_tracks:
            # A table can abbreviate its department or print a typo. Bind a single
            # table using its independently scanned section, page and both values.
            total,remaining,page=section_tracks[subject]
            if page in case["pages"] and len(tracks.get(page,[]))==1:
                ref,=tracks[page]
                if (ref["졸업총학점"],ref["졸업잔여학점"])==(total,remaining):
                    refs=[dict(ref,학과=subject,원표학과표기=ref["학과"])]
        if not refs:raise ValueError((case["id"],subject,case["pages"],"Missing raw degree table"))
        checks=[any(in_scope(row.get("학과"),ref["학과"])
                    and all(norm(row.get(k))==norm(v) for k,v in ref.items() if k not in ("학과","원표학과표기")) for row in actual) for ref in refs]
    else:
        available=[dict(zip(FIELDS,line)) for line in catalog[subject] if line[7] in case["pages"]]
        if pair:
            codes=case["source_key"][1:]
            index=int(case["scenario"].split()[-1])
            groups=(ROOM_FIELDS if category=="대화 맥락" else PAIR_FIELDS)[index]
        else:
            codes=re.findall(r"(?<![A-Za-z0-9])[A-Z]{2,6}[0-9]{3,5}(?![A-Za-z0-9])",question)
            if not codes:
                named=re.search(r"『(.+?)』",question)
                names={r["학수번호"] for r in available if named and norm(named[1])==norm(r["과목명"])}
                codes=sorted(names)
            groups=[CATEGORIES[category]]*len(codes)
        assert codes and len(codes)==len(groups),(case["id"],subject,codes,groups)
        for code,requested in zip(codes,groups):
            rows=[r for r in available if r["학수번호"]==code]
            if not rows:raise ValueError((case["id"],code,"Missing reference in scanned PDF"))
            fields=list(dict.fromkeys(("학수번호",*requested)))
            expected=[{k:r[k] for k in fields} for r in rows]
            refs.append({"학과":subject,"가능한 원행":rows,"대조할 열":fields})
            checks.append(any(in_scope(row.get("개설 구분",row.get("학과","")),subject)
                              and all(norm(row.get(k))==norm(v) for k,v in ref.items())
                              for row in actual for ref in expected))
        if category=="합산":
            credit=sum(next(r["학점"] for r in available if r["학수번호"]==c) for c in codes)
            checks.append(packet.get("서로다른과목의학점합계")==credit)
    return {"id":case["id"],"key":case["key"],"category":category,"build":case["candidate"],"question":question,
            "primer":case.get("primer"),"pages":case["pages"],"expected":case["expected"],"reference":refs,
            "graph_fields":actual,"checks":checks,"passed":all(checks),"evidence":(case.get("trace") or {}).get("evidence")}


def audit(folder, reference, source_pdf):
    with gzip.open(reference,"rt",encoding="utf8") as stream:
        pdf=json.load(stream)
    paths=sorted(folder.glob("*-lookups.jsonl.gz"))
    pages=set()
    for path in paths:
        with gzip.open(path,"rt",encoding="utf8") as stream:
            pages.update(n for c in map(json.loads,stream) if c["id"].startswith("UNI26-") and c.get("category")=="요건" for n in c["pages"])
    tracks=read_tracks(source_pdf,pages)
    counts=defaultdict(Counter)
    out=folder/"catalogue-source-fields.jsonl.gz"
    tmp=out.with_suffix(".pending")
    with gzip.open(tmp,"wt",encoding="utf8") as writer:
        for path in paths:
            with gzip.open(path,"rt",encoding="utf8") as stream:
                for case in map(json.loads,stream):
                    row=check(case,pdf["table_rows"],tracks,pdf["tracks"])
                    if row:
                        counts[row["category"]][row["passed"]]+=1
                        writer.write(json.dumps(row,ensure_ascii=False)+"\n")
    if sum(sum(c.values()) for c in counts.values())!=964:
        raise ValueError(f"Unexpected case count {counts}")
    tmp.replace(out)
    return {name:{"source_match":v[True],"total":sum(v.values())} for name,v in counts.items()}


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder",type=Path)
    parser.add_argument("independent_pdf_scan",type=Path)
    parser.add_argument("source_pdf",type=Path)
    args=parser.parse_args()
    print(json.dumps(audit(args.folder,args.independent_pdf_scan,args.source_pdf),ensure_ascii=False))
