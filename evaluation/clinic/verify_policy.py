"""Recompute dated/exam/degree/cap oracles from the PDF and student-supplied numbers."""
import json
import re
from collections import Counter
import pdfplumber
from evaluation.solo.bank import ROOT,OUT,source


def verify():
    offerings={r["id"]:r for r in source()}
    with pdfplumber.open(ROOT/"sources/curriculum-2026.pdf") as pdf:
        p1=pdf.pages[0]
        cap=int(re.search(r"교양과목의 이수학점은 (\d+)학점",p1.extract_text())[1])
        exams=p1.extract_tables()[1]
        score=lambda row: int(re.findall(r"\d+",exams[row][2])[-1])
        limits={"TOEIC Speaking":score(2),"TOEIC":score(1),"TOEFL iBT":score(3),"New TEPS":score(4),
                "구 TEPS":int(re.findall(r"\d+",exams[4][2])[0]),"G-TELP Level 2":score(6),"G-TELP Level 3":score(7),"FLEX":score(8)}
        track={}
        for row in pdf.pages[15].extract_tables()[1][3:]:
            if row[11]:last=int(row[11])
            track[row[1]]=last
        historic=pdf.pages[18].extract_tables()[1:]
    checked=Counter()
    for bank in ("clinic-dev400","clinic-blind100"):
        for item in json.loads((OUT/(bank+".json")).read_bytes()):
            group=item["group"];q=item["question"]
            if group=="교양 상한에 걸친 추가 이수":
                previous=int(re.search(r"(\d+)\s*학점",q)[1])
                credit=offerings[item["source_ids"][0]]["credits"]
                actual=max(0,min(previous+credit,cap)-min(previous,cap))
            elif group=="경과조치에서 남은 학점":
                year=int(re.search(r"20\d\d",q)[0])
                held=int(re.search(r"(\d+)\s*학점",q)[1])
                table=next(t for t in historic if any(int(r[0][:4])<=year<=int(r[0][-4:]) for r in t[1:]))
                row=next(r for r in table[1:] if int(r[0][:4])<=year<=int(r[0][-4:]))
                col=next(i for i,name in enumerate(table[0]) if i and name in q)
                actual=max(0,int(re.match(r"\d+",row[col])[0])-held)
            elif group=="영어시험 점수 여유":
                exam=next(k for k in limits if k in q)
                scores=[int(x) for x in re.findall(r"(\d+)\s*점",q)]
                actual=max(0,limits[exam]-sum(scores))
            elif group=="전공 변경 상담":
                held=int(re.search(r"(\d+)\s*학점",q)[1])
                for name,n in item["oracle"]["pairs"]:assert n==max(0,track[name]-held),item["id"]
                checked[group]+=1;continue
            else:continue
            assert actual==item["oracle"]["amount"],item["id"]
            checked[group]+=1
    assert sum(checked.values())==100
    print(dict(checked))

if __name__=="__main__":verify()
