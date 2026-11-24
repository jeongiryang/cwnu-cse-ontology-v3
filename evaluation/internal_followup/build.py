"""Seal new student decisions before either frozen service receives them."""
from collections import Counter, defaultdict
from itertools import combinations
from pathlib import Path
import argparse
import json
import random
import re

from openpyxl import load_workbook
from evaluation.additional_holdout.reference import Bank, ROOT, Source, compact, digest, prior_inputs, write
from evaluation.additional_holdout.seal import nearest_questions
from evaluation.audit_split.source_bank import norm
from evaluation.audit_split.student_files import courses_from_source
from .situations import RULES, CLARIFICATIONS

OUT = Path(__file__).resolve().parent
ASSETS = ROOT / "evaluation/additional_holdout"
SEED = 2026112423


def modules(source, bank, rng):
    programs = []
    for page, table in ((508, 1), (509, 0), (510, 0)):
        cells = source.tables[page, table]
        for row, col in sorted(cells):
            if not row or col != 1:
                continue
            get = lambda c: " ".join(source.value((page, table, row, c)).split())
            name, credit, office, year = map(get, (1, 2, 3, 5))
            if credit.isdecimal() and year in ("2023","2024","2025","2026") and name and office:
                refs = [(page, table, row, c) for c in (1,2,3,5)]
                programs.append((name, int(credit), office, year, refs))
    rng.shuffle(programs)
    if len(programs)<50:
        raise ValueError("Too few distinct microdegrees")
    for i,(name, credit, office, year, refs) in enumerate(programs[:50]):
        primer = ""
        anchor = []
        earned = rng.choice((3,6))
        if i%5==0:
            question = f"‘{name}’ 마이크로디그리에서 이미 인정받은 게 {earned}학점이에요. 이수학점 기준까지 몇 학점 더 필요하고 어느 학과에 문의하면 되죠?"
            answer = f"과정 기준 {credit}학점에서 {credit-earned}학점 더 필요하다. 주관학과는 {office}."
        elif i%5==1:
            second = next(p for p in programs if p[1]!=credit and p[0]!=name)
            other, target, _, _, more = second
            question = f"마이크로디그리로 {name}하고 {other} 중 고민이에요. 학점 부담만 보면 어느 쪽이 얼마나 가벼워요?"
            answer = f"{name} {credit}학점, {other} {target}학점. {name if credit<target else other} 쪽이 {abs(credit-target)}학점 적다."
            refs = refs + more
        elif i%5==2:
            primer = f"{name} 마이크로디그리가 몇 학점짜리인지 과정표에서 찾아줄래요?"
            alternative = programs[(i+1) % len(programs)][0]
            question = f"그럼 다른 과정인 {alternative} 말고 방금 물어본 쪽이요. {year}년에 개설됐다는 게 맞는지, 담당 학과가 어디인지도 알려주세요."
            answer = f"{name}의 개설연도는 {year}년, 주관학과는 {office}."
        elif i%5==3:
            question = f"{name} 과정이 주전공 수업하고 3학점 겹쳐요. 두 쪽에 인정되면 졸업 총학점에도 그 3학점을 두 번 쓰나요? MD 자체의 기준도 궁금해요."
            answer = f"{name} 과정은 {credit}학점이다. 주전공과 MD 사이 동일 과목은 최대 3학점 중복 인정하지만 졸업 총학점에는 한 번만 산입한다."
            anchor = [(508, "졸업학점에 이중 산입하지 않음")]
        else:
            question = f"신청서에 {name} 마이크로디그리가 {credit+3}학점이라고 써 놨어요. 편람 기준으로 고치고 개설연도도 같이 적으려면요?"
            answer = f"{credit}학점, {year}년 개설."
        bank.add("마이크로디그리 선택", ["MD", name], question, answer, refs, anchors=anchor, primer=primer)


def academic_years(source, bank, rng):
    choices = defaultdict(list)
    aliases = {"사":"사학","철":"철학","법":"법학","수":"수학","국어국문":"국어국문학","영어영문":"영어영문학",
               "불어불문":"불어불문학","독어독문":"독어독문학","일어일문":"일어일문학"}
    for page in range(597,605):
        cells=source.tables[page,0]
        headers={compact(v):c for (r,c),(_,_,v) in cells.items() if r==0}
        year_col=headers["학년도"]
        general_col=cells[0,headers["교양이수학점"]][1]-1
        major_col=cells[0,headers["전공이수학점"]][1]-1
        if any(compact(cells[1,col][2])!="소계" for col in (general_col,major_col)):
            continue
        remaining_col, total_col=headers["졸업잔여학점"],headers["졸업학점"]
        for (row,col),(end,_,raw) in sorted(cells.items()):
            if col!=year_col-1 or row<2:continue
            dept=compact(raw)
            if not dept or "※" in dept or len(dept)>18:continue
            dept=aliases.get(dept,dept)
            for line in range(row,end):
                cols=(year_col,general_col,major_col,remaining_col,total_col)
                values=[compact(cells.get((line,n),(0,0,""))[2]) for n in cols]
                if not all(v.isdecimal() for v in values):continue
                year, general, major, left, total = map(int,values)
                if not 2020<=year<=2024 or general+major+left!=total:continue
                refs=[(page,0,row,col)]+[(page,0,line,k) for k in cols]
                choices[dept].append((year,general,major,left,total,refs))
    # Rotate across departments before selecting another admission year in the same one.
    departments=sorted(choices);rng.shuffle(departments)
    for rows in choices.values():rng.shuffle(rows)
    selected=[(dept,*choices[dept][i]) for i in range(2) for dept in departments if len(choices[dept])>i][:48]
    if len(selected)!=48:raise ValueError("Too few unambiguous admission-year rows")
    for i,(dept,year,general,major,left,total,refs) in enumerate(selected):
        header=f"{year}학번 {dept} 학생인데 26년 편람의 예전 입학자 표를 보고 있어요."
        primer=""
        if i%4==0:
            question=f"{header} 전공 소계와 교양 소계를 다 채웠다고 치면 표의 졸업학점까지 몇 학점이 남죠? 두 소계도 적어 주세요."
            answer=f"교양 소계 {general}, 전공 소계 {major}, 졸업잔여 {left}학점(졸업 {total}학점)."
        elif i%4==1:
            question=f"{header} 교양은 {general}학점 채웠고 전공은 {major-3}이에요. 표에 적힌 전공 소계만 보려면 한 과목 3학점 더 들으면 딱 맞나요?"
            answer=f"전공 소계 {major}학점이므로 해당 전공으로 인정되는 3학점을 더 이수하면 그 소계에 도달한다."
        elif i%4==2:
            question=f"{header} 졸업잔여 칸에 {left+3}, 졸업학점에 {total}을 썼는데 두 숫자 중 어디를 고쳐야 하나요?"
            answer=f"졸업잔여는 {left}학점으로 고친다. 졸업학점 {total}은 맞다."
        else:
            primer=f"예전 입학생 기준도 볼 수 있어요? {year}학번 {dept}의 졸업학점이 궁금해요."
            question=f"그때 적용 표에서 전공 {major}학점은 전체 졸업학점인가요, 전공 소계인가요? {dept} 교양 소계도 따로 알려줘요."
            answer=f"{major}는 전공 소계이고 교양 소계는 {general}학점, 졸업학점은 {total}학점이다."
        bank.add("입학연도별 학점표", ["구학번",dept,year],question,answer,refs,primer=primer)


def teacher_education(source, bank, rng):
    groups=[]
    for page in (552,553,554):
        cells=source.tables[page,0]
        for row,col in sorted(cells):
            if not row or col!=0:continue
            label=compact(cells[row,0][2])
            lists=[cells[row,c][2].splitlines() for c in (3,4,5,6)]
            if not all(len(v)==3 for v in lists):continue
            triples=list(zip(*lists))
            if not all(re.fullmatch(r"[A-Z]{3}\d{4}",code) and n.isdigit() and
                       re.fullmatch(r"[1-4]학년\s*[12]학기",term) for code,_,n,term in triples):continue
            groups.append((label, triples, [(page,0,row,c) for c in (0,3,4,5,6)]))
    rng.shuffle(groups)
    selections=[(label,rows,refs,i) for i in range(3) for label,rows,refs in groups][:30]
    if len(selections)!=30:raise ValueError("Too few aligned teaching courses")
    for subject,rows,refs,index in selections:
        code,name,credit,term=rows[index];other=rows[(index+1)%3]
        if index==0:
            q=f"교직 표시과목 {subject} 준비하면서 {name}을 먼저 넣었어요. 교과교육영역 표에서 다음으로 {other[1]}을 고르면 두 과목이 같은 학기에 잡혀 있나요?"
            a=f"{name}은 {term}, {other[1]}은 {other[3]}이다. {'같은' if compact(term)==compact(other[3]) else '다른'} 학기다."
        elif index==1:
            q=f"{subject} 교직 교과교육영역에서 {code}랑 {other[0]}을 신청서에 번호만 적었어요. 각각 무슨 과목이고 두 개를 더하면 몇 학점이에요?"
            a=f"{code}는 {name} {credit}학점, {other[0]}은 {other[1]} {other[2]}학점, 합계 {int(credit)+int(other[2])}학점."
        else:
            q=f"교직 {subject} 표시과목 준비 중이에요. 교과교육영역 표에 실린 세 과목 중 {name}만 남았는데, 표에는 몇 학년 몇 학기에 몇 학점으로 적혀 있나요?"
            a=f"{name}은 {term}, {credit}학점."
        bank.add("교직 교과교육영역",["교직",subject,code],q,a,refs)


def workbooks(source, bank, rng):
    assets=json.loads((ASSETS/"sheets.json").read_bytes())
    originals=json.loads((ASSETS/"sheet-specs.json").read_bytes())
    courses={c[0]:c for c in courses_from_source(source.pages)}
    used={};targets={"list":16,"transcript":24};counts=Counter()
    keys=list(assets);rng.shuffle(keys)
    for key in keys:
        spec=assets[key];mode=spec["form"]["mode"]
        if counts[mode]>=targets[mode]:continue
        path=ASSETS/spec["file"]
        if digest(path)!=spec["sha256"]:raise ValueError("Workbook changed "+key)
        book=load_workbook(path,read_only=True,data_only=True)
        try:rows=[[("" if v is None else v) for v in row] for row in book.active.values]
        finally:book.close()
        if rows!=originals[key]["rows"]:raise ValueError("Original sheet mismatch "+key)
        counted=[];totals=Counter()
        for row in rows[1:]:
            code,title=row[:2];found=courses.get(code)
            if mode=="transcript":
                credit,grade,category,state=row[2:]
                if grade=="W" or state=="철회":continue
                if found and (found[1]!=title or found[2]!=credit):continue
            else:
                if not found or found[1]!=title:raise ValueError("Unknown completion-list row")
                credit,category=found[2:4]
            totals[category]+=credit
            if found and found[2]>0:
                counted.append((code,title,credit,found[-1],category))
        earned=min(42,sum(totals[c] for c in ("기초교양","균형교양","확대교양")))+sum(totals[c] for c in ("전공필수","전공선택","졸업잔여"))
        if earned!=spec["rules"]["total"]["earned"]:raise ValueError("Independent ledger "+key)
        possible=[pair for pair in combinations(counted,2) if pair[0][0]!=pair[1][0] and pair[0][1]!=pair[1][1]]
        if not possible:continue
        first,second=rng.choice(possible);one,two=first[1],second[1]
        subtotal=first[2]+second[2]
        prefix="보낸 이수 과목목록" if mode=="list" else "올린 성적표"
        if counts[mode]%3==0:
            q=f"{prefix}에서 ‘{one}’과 ‘{two}’ 두 줄만 골라서 볼게요. 각각 인정되는 학점과 두 줄의 합계를 알려주세요."
            a=f"{one} {first[2]}학점, {two} {second[2]}학점, 두 과목 합계 {subtotal}학점."
        elif counts[mode]%3==1:
            q=f"{prefix}에서 {one}하고 {two}는 각각 교양 쪽인가요, 전공 쪽인가요? 인정 구분과 두 과목 학점을 알려주세요."
            a=f"{one}은 {first[4]} {first[2]}학점, {two}는 {second[4]} {second[2]}학점."
        else:
            q=f"{prefix} 요약에 {one}하고 {two}의 합계만 적은 것 같아요. 이 둘의 학점 합계랑 실제 파일 전체에서 인정된 총학점을 구분해 주세요."
            a=f"두 과목 합계 {subtotal}학점, 이 자료로 확인한 전체 인정학점 {earned}학점."
        bank.add("컴공 엑셀의 개별 과목",["이수명세",key,first[0],second[0]],q,a,
                 anchors=[(int(first[3]),one),(int(second[3]),two)],fixture=key)
        used[key]=spec;counts[mode]+=1
    if dict(counts)!=targets:raise ValueError(counts)
    return used


def build(database):
    rng=random.Random(SEED);source=Source()
    previous,attempts=prior_inputs(database)
    for case in json.loads((ASSETS/"cases.json").read_bytes()):
        previous.update(norm(q) for q in (case["question"],case["primer"]) if q)
    bank=Bank(previous)
    modules(source,bank,rng);academic_years(source,bank,rng);teacher_education(source,bank,rng)
    sheets=workbooks(source,bank,rng)
    for i,(page,anchor,q,answer) in enumerate(RULES):
        bank.add("예외가 있는 학사 규정",["규정",i],q,answer,anchors=[(page,anchor)])
    for i,(q,answer) in enumerate(CLARIFICATIONS):
        bank.add("확인 질문·상담 범위",["불명확",i],q,answer)
    rng.shuffle(bank.cases)
    for i,case in enumerate(bank.cases,1):case["id"]=f"INT26-{i:03}"
    if len(bank.cases)!=200 or len({c["key"] for c in bank.cases})!=200:raise ValueError("Repeated test condition")
    refs={cell for case in bank.cases for cell in case["cells"]}
    errors=source.verify(refs,bank.anchors)
    if errors:raise ValueError(f"Source readback: {errors[:12]}")
    nearest=nearest_questions(previous,bank.cases)
    if nearest[0][0]>=.75:raise ValueError(f"Near prior item: {nearest[:3]}")
    write(OUT/"cases.json",bank.cases);write(OUT/"sheets.json",sheets)
    manifest={"count":200,"groups":dict(Counter(c["category"] for c in bank.cases)),"seed":SEED,
              "workbooks_reused":len(sheets),"workbook_modes":dict(Counter(s["form"]["mode"] for s in sheets.values())),
              "prior_turns":sum(bool(c["primer"]) for c in bank.cases),
              "prior_questions_and_primers":len(previous),"prior_attempts":attempts,"normalized_duplicates":0,
              "max_previous_trigram_jaccard":nearest[0][0],"verified_cells":len(refs),
              "verified_text_anchors":sum(map(len,bank.anchors.values())),"physical_pages":len({p for c in bank.cases for p in c["pages"]}),
              "pdf_sha256":digest(ROOT/"sources/curriculum-2026-full.pdf"),
              "sha256":{n:digest(OUT/n) for n in ("cases.json","sheets.json")}}
    write(OUT/"manifest.json",manifest)
    print(json.dumps(manifest,ensure_ascii=False))


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument("database",type=Path)
    build(parser.parse_args().database)
