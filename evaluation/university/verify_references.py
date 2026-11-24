"""Read cell text from PDFium inside the original PDF's ruled cells to audit the sealed synthetic table references."""
import json
import ctypes
from functools import lru_cache
from pathlib import Path
import re
import unicodedata

import pypdfium2
import pypdfium2.raw as pdfium
from curriculum.university_graph import contents, layout, norm
from evaluation.university.build_cases import scalar_credit


ROOT=Path(__file__).resolve().parents[2]
DIGITS=re.compile(r"[A-Z]{2,6}[0-9]{3,5}")
def clean(s):
    return re.sub(r"\s+","",unicodedata.normalize("NFKC",s)).casefold().strip("※*†‡")


def verify():
    directory=ROOT/"evaluation/university"
    cases=json.loads((directory/"cases.json").read_bytes())
    specs=json.loads((directory/"sheet-specs.json").read_bytes())
    pages={p["page"]:p for p in contents()[0]}
    doc=pypdfium2.PdfDocument(ROOT/"sources/curriculum-2026-full.pdf")
    @lru_cache(maxsize=4)
    def pdf_text(n):
        page=doc[n-1]
        text=page.get_textpage()
        xs=[];x=ctypes.c_double();y=ctypes.c_double()
        for i in range(text.count_chars()):
            ch=chr(pdfium.FPDFText_GetUnicode(text.raw,i))
            if ch.isspace() or ch=="\x00":continue
            l,b,r,t=text.get_charbox(i)
            pdfium.FPDFText_GetCharOrigin(text.raw,i,ctypes.byref(x),ctypes.byref(y))
            xs.append(((l+r)/2,(b+t)/2,y.value,ch))
        return page,xs
    def text_at(n,ti,row,col):
        t=pages[n]["tables"][ti]
        hit=next((r for r in t["cells"] if r[0]<=row<r[2] and r[1]<=col<r[3]),None)
        if not hit:return ""
        i,j,ii,jj,_=hit
        page,glyphs=pdf_text(n);h=page.get_height()
        chars=sorted(((base,x,ch) for x,cy,base,ch in glyphs if t["x"][j]<=x<t["x"][jj]
                     and h-t["y"][ii]<cy<=h-t["y"][i]),key=lambda row:-row[0])
        lines=[]
        for base,x,ch in chars:
            if not lines or lines[-1][0]-base>1.8:lines.append((base,[]))
            lines[-1][1].append((x,ch))
        return "\n".join("".join(ch for _,ch in sorted(line)) for _,line in lines)
    def track(n):
        p=pages[n]
        for ti,t in enumerate(p["tables"]):
            g=layout(t)
            if not g:continue
            heads=[norm(s) for s in g[0]]
            if not {"이수유형","졸업학점","졸업잔여학점"}<=set(heads):continue
            for i,_ in enumerate(g):
                if clean(text_at(n,ti,i,heads.index("이수유형")))!="단일전공":continue
                return tuple(scalar_credit(text_at(n,ti,i,heads.index(h))) for h in ("졸업학점","졸업잔여학점"))
        return None
    def course(n,code,title):
        for ti,t in enumerate(pages[n]["tables"]):
            g=layout(t)
            if not g:continue
            heads=[norm(s) for s in g[0]]
            if not {"학수번호","과목명","영문명"}<=set(heads):continue
            ci,ni,ei=(heads.index(k) for k in ("학수번호","과목명","영문명"))
            for i,row in enumerate(g):
                if code and clean(row[ci])!=clean(code) or title and clean(row[ni])!=clean(title):continue
                if not DIGITS.fullmatch(clean(row[ci]).upper()):continue
                cols={"code":ci,"title":ni,"english":ei,"credit":ei+1,"category":ci-1,"year":0,"term":1}
                vals={k:text_at(n,ti,i,col) for k,col in cols.items()}
                if code and clean(code)!=clean(vals["code"]) or title and clean(title)!=clean(vals["title"]):continue
                return vals
        return None
    result=[]
    for case in cases:
        cat=case["category"];q=case["question"];expected=case["expected"];ns=list(dict.fromkeys(case["pages"]))
        ids=DIGITS.findall(q);name=re.search("『(.*?)』",q)
        got=None
        if cat in ("요건","성적표"):
            minimum=track(ns[0])
            if minimum and all(x is not None for x in minimum):
                total,gap=minimum
                got=(f"총 {total}학점, 졸업 잔여 {gap}학점." if cat=="요건" else
                     f"현재 인정 총학점 {specs[case['fixture']]['total_earned']}학점, 졸업 총학점 기준 {total}학점.")
        elif cat in ("코드","과목명","영문명","학점","학점과구분","이수구분","편성","합산"):
            targets=[(c,None) for c in ids]
            if not targets and name:targets=[(None,name[1])]
            entries=[]
            for code,title in targets:
                entry=next((x for n in ns if (x:=course(n,code,title))),None)
                if entry:entries.append(entry)
            if entries and len(entries)==len(targets):
                first=entries[0];credit=scalar_credit(first["credit"])
                if cat=="코드":got=first["code"]
                elif cat=="과목명":got=first["title"]
                elif cat=="영문명":got=first["english"]
                elif cat=="이수구분":got=first["category"]
                elif cat=="편성":got=f"표의 학년 {first['year']}, 학기 {first['term']}."
                elif cat=="합산" and all(scalar_credit(r["credit"]) is not None for r in entries):
                    got=f"두 과목의 합계 {sum(scalar_credit(r['credit']) for r in entries)}학점."
                elif cat=="학점" and credit is not None:got=f"{credit}학점"
                elif cat=="학점과구분" and credit is not None:got=f"{credit}학점, {first['category']}"
        else:continue
        state="match" if got is not None and clean(got)==clean(expected) else ("difference" if got is not None else "needs_visual_review")
        result.append({"id":case["id"],"pages":ns,"category":cat,"status":state,"reference":expected,"readback":got})
    return result


if __name__=="__main__":
    import argparse
    from collections import Counter
    p=argparse.ArgumentParser();p.add_argument("out",type=Path);a=p.parse_args()
    results=verify()
    a.out.write_text(json.dumps(results,ensure_ascii=False,indent=2)+"\n",encoding="utf8")
    print(dict(Counter(r["status"] for r in results)))
