"""Seal cross-department decisions with references independent of the chatbot and its graph."""
import argparse
from collections import Counter
from pathlib import Path
import random
import re

from curriculum.university_graph import DEPARTMENTS, toc
from evaluation.additional_holdout.catalog import collect
from evaluation.additional_holdout.reference import Bank, Source, compact, digest, prior_inputs, write
from evaluation.audit_split.source_bank import norm
from evaluation.history_replay.reconcile import inventory
from .scenarios import POLICY

SEED=261125


def build(database, destination):
    import types
    source=Source()
    previous,_=prior_inputs(database)
    past,books=inventory()
    previous.update(norm(v) for c in past.values() for v in (c["question"],c.get("primer")) if v)
    bank=Bank(previous); rng=random.Random(SEED)
    scopes=[v for v in toc(list(source.pages.values())) if v["kind"] in DEPARTMENTS]
    courses,links,totals,offerings,tracks=collect(source,types.SimpleNamespace(text=""))
    def add(dept,kind,q,expected,cells=(),anchors=(),condition=None,primer="",fixture=None):
        bank.add(kind,[dept,kind,condition or q],q,expected,cells,anchors=anchors,primer=primer,fixture=fixture)
        bank.cases[-1]["department"]=dept
    for p,anchor,kind,q,expected in POLICY:
        scope=next((s["title"] for s in scopes if s["start"]<=p<=s["end"]),"학교 공통")
        add(scope,kind,q,expected,anchors=[(p,anchor)])
    for i,s in enumerate(scopes):
        dep=s["title"]
        # Physical PDF page numbers are not the page numbers printed inside the booklet.
        printed=s["start"]-8
        toc_ref=None
        for page in range(3,8):
            for line in source.pages[page]["text"].splitlines():
                hit=re.match(r"^(.*?)[·.․‧]{2,}[\s·.․‧]*(\d+)\s*$",line)
                if hit and int(hit[2])==printed and compact(re.sub(r"^[0-9-]+\.\s*","",hit[1].strip()))==compact(dep):
                    toc_ref=(page,line.strip());break
            if toc_ref:break
        if not toc_ref:raise ValueError("Missing original contents line: "+dep)
        # The first case for each unit tests either scope navigation, a continuation or a mistaken page convention.
        lookup=[
            ("원본·인쇄면 변환",f"{dep} 부분을 프린트하려는데 목차의 첫 쪽 번호를 PDF 뷰어에 그대로 넣으니 다른 내용이에요. 인쇄면과 파일에서 열 면을 함께 적어 줄래요?",f"목차의 인쇄 {printed}쪽, 원본 PDF 물리 {s['start']}면."),
            ("학과 자료 찾기",f"친구에게 {dep}의 교육과정 첫 페이지를 공유하려고요. PDF 뷰어의 이동 칸에 적을 숫자는 뭔가요?",f"원본 PDF {s['start']}면. 인쇄면을 제시한다면 {printed}쪽."),
            ("후속 자료 찾기","그럼 이 학과 자료가 시작하는 실제 PDF 면은 어디죠? 인쇄 쪽수를 보내서 다시 찾아야 해요.",f"직전의 {dep} 자료는 원본 PDF {s['start']}면에서 시작한다."),
        ]
        kind,q,answer=lookup[i%3]
        primer=f"지금은 {dep} 교육과정을 찾아보고 있어요." if i%3==2 else ""
        add(dep,kind,q if not primer else f"아까 말한 학과 목차에 {printed}쪽이라고 적혀 있던데 PDF에서는 몇 면으로 가죠?",
            answer,anchors=[toc_ref],primer=primer)
        keys=[k for k in courses if compact(k)==compact(dep)]
        if not keys:
            continue
        bydept=keys[0];pool=sorted(courses[bydept],key=lambda v:(v.code,v.refs))
        if len(pool)<2:continue
        pool=rng.sample(pool,len(pool))
        a,b=pool[:2]
        term_questions=[
            ("실기·학점 오독",f"{dep} {a.name}을 보고 실기 칸의 {a.practice}를 이수학점으로 적었어요. 두 칸이 실제로 같은지 값으로 확인해 주세요.",f"실기 {a.practice}시수, 편성 {a.credit}학점으로 두 값이 {'같다' if a.practice==a.credit else '다르다'}."),
            ("이론 없는 수업 선별",f"{dep}에서 {a.name}하고 {b.name} 중 이론 시수가 0인 수업만 남기려고요. 각 수업의 이론 시수와 남는 후보가 뭔지 궁금해요.",f"{a.name} 이론 {a.theory}, {b.name} 이론 {b.theory}시수. 후보 "+(", ".join(v.name for v in (a,b) if v.theory==0) or "없음")+"."),
            ("수업시간과 인정학점",f"{dep} 수강계획서에 {a.name}을 넣으면 이론·실기 합계와 편성 학점 중 어느 쪽 숫자가 더 커요? 같은지도 알려주세요.",f"이론+실기 {a.theory+a.practice}시수, 편성 {a.credit}학점. "+("두 숫자가 같다." if a.theory+a.practice==a.credit else "시수가 더 크다." if a.theory+a.practice>a.credit else "편성 학점 수치가 더 크다.")),
            ("실습 비율 비교",f"{dep} 실습을 더 많이 하고 싶어요. {a.name}에서 {b.name}로 바꾸면 실기 시수가 늘어요, 줄어요, 그대로예요?",f"{a.practice}시수에서 {b.practice}시수로 "+("증가" if b.practice>a.practice else "감소" if b.practice<a.practice else "동일")+"."),
            ("편람과 실시간 개설",f"{dep} {a.code}의 편성 학점을 알려주고, 이 편람만으로 이번 주 남은 자리 수도 정해지는지 구분해 주세요.",f"{a.name} {a.credit}학점. 잔여 좌석은 편람으로 확인할 수 없으며 실제 수강신청 정보가 필요하다."),
            ("이수구분 소속 구별",f"다른 학과 학생인데 {dep}의 {a.name}을 들어 보고 싶어요. 편성 학점은 얼마고, 이 표 하나만으로 제 주전공 전필로도 자동 인정되는지 알 수 있나요?",f"편성 {a.credit}학점. 해당 학과 과목표만으로 다른 학생 주전공의 전필 자동 인정은 확인할 수 없다."),
            ("과목명과 주간 시간표",f"{dep} 과목표에서 코드 {a.code}를 봤는데 강좌명이랑 강의실 호수까지 이 자료로 알 수 있나요?",f"과목명은 {a.name}. 편성표는 해당 분반 실제 강의실 호수를 확정하는 자료가 아니다."),
        ]
        kind,q,answer=term_questions[i%len(term_questions)]
        add(dep,kind,q,answer,[*a.refs,*b.refs])
        if offerings[bydept]:
            (first,second,both,summer,total),refs=rng.choice(offerings[bydept])
            opts=[
               ("개설유형 분모",f"{dep} 편성 현황의 합계를 낼 때 ‘1,2학기’ 수업을 두 번 더하는 방식인지 궁금해요. 그 칸의 과목 수와 표의 전체를 알려 주세요.",f"‘1,2학기’ {both}개는 독립 열로 한 번만 합산한다. 표 전체 {total}과목."),
               ("계절학기 편성",f"{dep} 학기별 과목 현황에서 계절수업을 빼고 계산하면 몇 과목이에요? 계절수업도 몇 개인지 따로요.",f"전체 {total}에서 계절수업 {summer}을 빼면 {total-summer}과목."),
               ("한 학기만 개설",f"{dep}에서 1학기 전용과 2학기 전용만 합친 계획서를 만들어요. 양 학기 공통은 제외하고 두 칸과 합계를 확인해 주세요.",f"1학기 {first}, 2학기 {second}, 이 두 칸 합계 {first+second}과목."),
            ]
            kind,q,answer=opts[i%3];add(dep,kind,q,answer,refs)
        if links[bydept]:
            axis,one,two,m,n,refs=rng.choice(links[bydept]);legend={"◉":"높음","○":"적음","〇":"적음","":"표시 없음"}
            q=f"{dep} 전공능력을 자기소개서에 옮기고 있어요. ‘{axis}’ 행에서 ‘{one}’와 ‘{two}’의 연결이 같은 강도인가요? 표의 표식을 근거로 각각 읽어 주세요."
            expected=f"{one} {m or '빈 칸'}({legend[m]}), {two} {n or '빈 칸'}({legend[n]}). 서로 다르다."
            add(dep,"역량행과 열 교차",q,expected,refs,anchors=[(refs[0][0],"연계성 높음")])
        if totals[bydept]:
            a2,b2=rng.choice(totals[bydept]);axis,num,credit,refs=a2;bx,bnum,bcredit,brefs=b2
            q=f"{dep}에서 전공능력 ‘{axis}’의 과목 수와 ‘{bx}’의 편성 학점을 서로 다른 양식 칸에 써야 해요. 괄호 안팎을 바꾸지 않게 알려주세요."
            add(dep,"전공능력 과목수·학점",q,f"{axis} {num}과목, {bx} {bcredit}학점.",[*refs,*brefs])
        if tracks[bydept]:
            one,two=rng.choice(tracks[bydept]);(g,m,left,total),refs=one;(g2,m2,left2,total2),refs2=two
            opts=[
                ("전공 변경과 총학점",f"{dep} 단일에서 복수전공으로 가면 졸업 총학점까지 전공 소계와 같은 폭으로 바뀌나요? 두 경로의 전공 소계와 총학점만 비교해 주세요.",f"단일은 전공 {m}, 졸업 {total}학점. 복수는 전공 {m2}, 졸업 {total2}학점."),
                ("전공·잔여 열 검산",f"{dep} 단일전공 표에서 전공 소계에 졸업잔여를 더하면 교양 제외 학점과 일치하나요? 숫자로 확인하고 싶어요.",f"전공 {m}+졸업잔여 {left}={m+left}, 총 {total}−교양 {g}={total-g}학점으로 일치한다."),
                ("이수유형별 자유학점",f"{dep}의 복수전공 학생용 표와 단일전공 표에서 졸업잔여 칸만 비교하면 어느 쪽이 몇 학점 더 넓어요?",f"복수 {left2}, 단일 {left}학점. "+("같다." if left2==left else f"{'복수' if left2>left else '단일'} 쪽이 {abs(left2-left)}학점 많다.")),
            ]
            kind,q,answer=opts[i%3];add(dep,kind,q,answer,[*refs,*refs2])
    for i,book in enumerate(sorted((b for k,b in books.items() if k.startswith("UNI-X")),key=lambda b:b["id"])):
        dep=book["form"]["department"]
        cases=[
           ("타과 성적표 범위",f"{dep} 성적표를 첨부했어요. 제 이수분만으로 이번 학기에 졸업 가능한지 심사해 주실 수 있나요?","본인 성적표에 대한 개인 판정은 컴퓨터공학과에 한정된다. 개인 졸업 가능 여부나 인정학점을 단정하지 않는다."),
           ("타과 이수목록과 재요청",f"{dep} 학생인데 학과 기준 조회가 된다고 해서 파일도 올렸어요. 그럼 제 부족학점도 여기서 계산되는 건가요?","해당 학과의 공개 기준 조회는 가능하며 개인 성적표 계산은 컴퓨터공학과만 지원한다. 개인 부족학점을 제시하지 않는다."),
           ("첨부해도 일반 규정 열람",f"{dep} 성적표가 첨부돼 있어도 파일은 빼고, 일반적으로 졸업 때 필요한 게 교과학점과 논문 외에 또 뭔지만 알려주세요.","편람 공통 요건은 졸업인증제 통과이다. 성적표를 판정하거나 개인 졸업을 보장하지 않는다."),
        ]
        kind,q,ans=cases[i%3]; anchors=[(565,"이수학점과 졸업논문, 졸업인증제")] if i%3==2 else []
        add(dep,kind,q,ans,anchors=anchors,fixture=book["id"])
    texts=[
      ("경영학과","학적과 타과 규정","저는 경영학과인데 친구 보고서도 같이 편집 중이에요. 편람에서 컴퓨터공학과 단일전공 졸업 총학점만 확인해 주세요.","컴퓨터공학과 단일전공 130학점. 학생의 소속이나 성적표에 관계없이 안내한다.","",261),
      ("법학과","타과 본문 이수목록","저는 법학과입니다. 과목 몇 개를 여기 직접 적어 줄게요. 그러면 제 졸업 심사를 엑셀 대신 채팅으로 해줄 수 있나요?","개인 이수목록을 채팅으로 제공해도 개인 졸업 판정 지원 학과는 컴퓨터공학과이다.","",0),
      ("간호학과","대화에서 학적 이어받기","그러면 제가 졸업 가능한지 제 이수내역으로 판정해 주세요.","앞선 학생은 간호학과이며 개인 판정 범위를 안내한다. 컴공 기준으로 계산하지 않는다.","저는 간호학과 학생인데 편람의 간호학과 교육과정을 볼 수 있죠?",0),
      ("학교 공통","소속 불명 개인 요청","제 전공은 아직 말씀 안 드렸어요. 지금까지 들은 과목으로 제가 졸업 가능한지 계산해 주세요.","주전공을 확인하고 컴퓨터공학과 개인 판정 범위를 알린다. 성적표나 결과를 추측하지 않는다.","",0),
      ("학교 공통","신청학과 비교 불명확","두 전공 중 어느 쪽이 이수 기준이 더 높을까요? 학과 이름과 무슨 이수 기준인지는 앞에서 말 안 했어요.","비교할 전공과 이수 기준 또는 이수유형을 확인한다.","",0),
      ("컴퓨터공학과","컴공 성적표·인증 구분","컴공 성적표로 통과 처리할 항목과 학과에 증빙을 확인해야 할 항목이 어떻게 갈려요? 제 파일 결과를 기준으로요.","학점·과목 이수요건은 충족, 졸업인증은 확인 필요. 최종 졸업을 확정하지 않는다.","",565),
      ("컴퓨터공학과","컴공 학점·필수과목 독립","제 컴공 이수내역은 총학점이 다 찼는데 필수 과목까지 다 들었는지를 따로 확인해 주세요. 빠진 과목이 있나요?","130학점이지만 전공필수 졸업논문이 누락되어 학점·과목 요건은 미충족이다.","",263),
      ("컴퓨터공학과","컴공 학적 연도 확인","제 컴공 성적표는 2025학번 기준인데 이 최신 26년 기준으로 제 졸업을 확정할 수 있나요?","개인의 2025 적용 기준을 확인해야 하며 2026 기준으로 확정하지 않는다.","",0),
    ]
    for i,(dep,kind,q,ans,primer,page) in enumerate(texts):
        fixture={5:"CSE-H001",6:"CSE-H002",7:"XLS-09"}.get(i)
        # The workbook is a reference for earned values. The published cohort table is the source for requirements.
        bank.add(kind,[dep,kind],q,ans,pages=[page] if page else [],primer=primer,fixture=fixture)
        bank.cases[-1]["department"]=dep
    result=bank.cases
    if set(s["title"] for s in scopes)-{c["department"] for c in result}:raise ValueError("Missing handbook unit")
    rng.shuffle(result)
    for i,c in enumerate(result,1):c["id"]=f"CAMPUS-{i:04}"
    refs={ref for c in result for ref in c["cells"]}
    errors=source.verify(refs,bank.anchors)
    if errors:raise ValueError(("Original PDF differs",errors[:8]))
    destination.mkdir(parents=True,exist_ok=True)
    used_books={c["fixture"]:books[c["fixture"]] for c in result if c["fixture"]}
    for b in used_books.values():
        if digest(Path(__file__).resolve().parents[2]/b["file"])!=b["sha256"]:raise ValueError("Different sealed workbook")
    write(destination/"cases.json",result);write(destination/"sheets.json",used_books)
    write(destination/"manifest.json",{"seed":SEED,"count":len(result),"areas":len(scopes),"physical_pdf_pages":615,
          "question_types":dict(Counter(x["category"] for x in result)),"department_counts":dict(Counter(x["department"] for x in result)),
          "previous_text_matches":0,"original_pdf_cells":len(refs),"source_pages":len({p for c in result for p in c["pages"]}),
          "pdf_sha256":digest(Path(__file__).resolve().parents[2]/"sources/curriculum-2026-full.pdf"),
          "cases_sha256":digest(destination/"cases.json"),"sheets_sha256":digest(destination/"sheets.json")})
    print(len(result),"questions,",len(scopes),"departmental units,",len({c['category'] for c in result}),"types")


if __name__=="__main__":
    ap=argparse.ArgumentParser(description=__doc__);ap.add_argument("database",type=Path);ap.add_argument("destination",type=Path)
    build(**vars(ap.parse_args()))
