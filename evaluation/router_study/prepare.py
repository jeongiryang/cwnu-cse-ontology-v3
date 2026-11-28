"""Build disjoint router supervision and a sealed student-facing test from graph course rows."""
import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
import random
import re
import unicodedata

from curriculum.field_labels import FIELDS, LABELS, PROMPT_SHA


def norm(x):
    return re.sub(r"\s+","",unicodedata.normalize("NFKC",str(x))).lower()


def course_expect(label,r):
    terms=[]
    for field in FIELDS[label]:
        v=r[field]
        if field in ("credits","year","term"):
            unit={"credits":"학점","year":"학년","term":"학기"}[field]
            terms.append(str(int(float(v)))+unit)
        elif field in ("theory_hours","practical_hours"):
            n=str(int(float(v)))
            terms.extend([["이론","강의"] if field=="theory_hours" else ["실기","실습"],[n+"시수",n+"시간",n+"시",n]])
        else:
            text=str(v).strip()
            aliases={"전공필수":["전공필수","전필"],"전공선택":["전공선택","전선"]}
            terms.append(aliases.get(norm(text),text))
    return dict(terms=terms,pages=[r["page"]],no_history=True)


GENERAL = [
 ("source-date","올해 학부 수강신청 시작일을 교육과정 편람에서 정해 뒀나요?",{"terms":[["확인","명시","포함","공지"]],"no_pages":True}),
 ("reference","아까 말한 그 수업은 몇 학점이라고?",{"terms":[["과목","수업","대상"]],"no_pages":True}),
 ("scope","수업에서 쓰는 포인터의 문법을 예제로 가르쳐 줄래요?",{"terms":[["편람","교육과정","범위"]],"no_pages":True}),
 ("cse-required","컴공 단일전공 학생인데 수료 때 빼먹으면 안 되는 전공필수 이름을 목록으로 보고 싶어요.",{"terms":["졸업논문","심층상담","알고리즘","운영체제","컴퓨터구조","고급자료구조","소프트웨어공학","데이타통신","데이타베이스개론"]}),
 ("course-credit","미래설계에 들어가는 대학생활의설계가 몇 학점짜리 수업인지요?",{"terms":["1학점"],"pages":[34]}),
 ("waiver","컴공 단일 26학번이에요. 대학영어는 면제고 현재 교양 32학점, 총 128학점입니다. 두 기준에 모자라는 학점을 각각 계산해 주세요.",{"terms":["32","34","128","130","부족"],"patterns":[r"2학점.*2학점"]}),
 ("tracks","글로벌비즈니스학부 경제학트랙과 금융보험트랙의 개설 총과목 수가 각각 얼마인지 궁금해요.",{"terms":[["30과목","30개"],["28과목","28개"]]}),
 ("remote","정규학기에 원격수업을 신청하면서 보는 기본 학점 상한이 얼마인가요?",{"terms":["9학점"],"pages":[14]}),
 ("both-credits","컴퓨터공학과 편람 속 컴파일러는 몇 학점이고, 그 표가 타 학과의 주전공 필수 인정까지 보장하나요?",{"terms":["3학점",["확인","판단","단정","보장","어렵"]]}),
 ("workbook-complete","지금 첨부한 전체 이수내역으로 컴공 학점·과목 기준과 졸업인증 상태를 따로 말해주세요.",{"terms":["충족","졸업인증","확인"],"coursework":"충족","certification":"확인 필요"},"XLS-01"),
 ("workbook-missing","이 컴공 엑셀에서 필수 중 하나가 빠졌대요. 전체 학점과 별개로 어떤 과목인가요?",{"terms":["졸업논문"],"coursework":"미충족","certification":"확인 필요"},"XLS-02"),
 ("no-upload","컴공인 제가 졸업할 수 있는지 알고 싶은데, 이수내역은 아직 안 올렸어요. 판단에 무엇이 필요해요?",{"terms":[["이수내역","성적표","엑셀","이수한","이수과목"]]})
]


def build(catalogue, expressions, out):
    rows=json.loads(Path(catalogue).read_bytes())
    expressions=json.loads(Path(expressions).read_bytes())
    rows=[r for r in rows if r["chapter"]=="전공 교육과정" and r.get("department") and r["department"]!="컴퓨터공학과"
          and r.get("year") in ("1","2","3","4") and r.get("term") in ("1","2")
          and isinstance(r.get("credits"),(int,float)) and str(r.get("theory_hours","")).replace(".","").isdigit()
          and str(r.get("practical_hours","")).replace(".","").isdigit() and r.get("english","").strip()
          and 3<=len(r["name"])<=22 and not re.search(r"[※*·ⅠⅡⅢ()\d]",r["name"])
          and r.get("category") and r["code"]]
    counts=Counter(norm(r["name"]) for r in rows)
    counts_code=Counter(r["code"] for r in rows)
    rows=[r for r in rows if counts[norm(r["name"])]==counts_code[r["code"]]==1]
    rng=random.Random(281128);rng.shuffle(rows)
    used=set();partitions={};groups={}
    for partition,patterns in expressions.items():
        defined=[]; groupkeys=set()
        for target,forms in patterns.items():
            for index,phrase in enumerate(forms):
                for repeat in range(4 if partition=="training" else 2 if partition=="development" else 1):
                    r=rows.pop()
                    if "{c}" not in phrase and repeat:continue
                    title=r["code"] if target=="name" else r["name"]
                    q=phrase.format(c=title)
                    if target!="other" and repeat%2==0 and target!="name":q=r["department"]+" 학생이에요. "+q
                    if norm(q) in used:raise ValueError(q)
                    used.add(norm(q));groupkeys.add(r["code"]);groupkeys.add(norm(r["name"]))
                    item=dict(id=f"{partition}-{target}-{index+1}-{repeat+1}",question=q,source_id=r["id"],
                              entity=r["code"],department=r["department"],target=target,fields=list(FIELDS[target]))
                    if partition=="heldout":item["expect"]=course_expect(target,r)
                    defined.append(item)
        if partition=="heldout":
            for ident,question,expected,*sheet in GENERAL:
                assert norm(question) not in used
                case={"id":"student-"+ident,"question":question,"expect":dict(expected,no_history=True),"target":"other"}
                if sheet:case["fixture"]=sheet[0]
                defined.append(case)
        rng.shuffle(defined);partitions[partition]=defined;groups[partition]=groupkeys
    for p,g in groups.items():
        for other,g2 in groups.items():
            if p!=other:assert not g.intersection(g2)
    out=Path(out);out.mkdir(parents=True,exist_ok=True)
    files={}
    for part,records in partitions.items():
        data=(json.dumps(records,ensure_ascii=False,indent=2)+"\n").encode()
        with (out/(part+".json")).open("xb") as f:f.write(data)
        files[part]={"count":len(records),"sha256":hashlib.sha256(data).hexdigest()}
    with (out/"split.json").open("x",encoding="utf8") as f:
        json.dump({"partitions":files,"heldout_source_entities_disjoint":True,"shared_question_templates":0,
                   "split_seed":281128,"prompt_sha256":PROMPT_SHA},f,indent=2)
    print(files,flush=True)


if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("catalogue");p.add_argument("phrasing");p.add_argument("output")
    args=p.parse_args();build(args.catalogue,args.phrasing,args.output)
