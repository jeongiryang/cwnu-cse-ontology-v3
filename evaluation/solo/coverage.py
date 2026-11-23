"""Distinct registration, planning and workbook scenarios with independent operands."""
from collections import Counter
import re
import unicodedata
from openpyxl import load_workbook

from .bank import ROOT


def form(s):
    return re.sub(r"\s+","",unicodedata.normalize("NFKC",str(s or ""))).lower()


def spreadsheet_oracle(fixtures):
    # Read the submitted ledger itself. The app's audit code is never called.
    cases={}
    for f in fixtures:
        if f["form"]["admission"]!="일반" or str(f["form"]["year"])!="2026":continue
        folder=ROOT/"evaluation/benchmark630/sheets"
        book=load_workbook(folder/f["file"],read_only=True,data_only=True)
        try:
            statuses={}
            for sheet in book:
                data=list(sheet.values)
                if not data:continue
                header=data[0]
                def column(options):
                    return next((i for i,v in enumerate(header) if v in options),None)
                code=column(("학수번호","학수코드","교과목코드","과목코드"))
                grade=column(("성적","등급","성적등급","이수상태"))
                if code is None:continue
                for row in data[1:]:
                    key=str(row[code] or "").upper()
                    if not key:continue
                    evidence=str(row[grade] or "").strip().upper() if grade is not None else ""
                    val="제외" if evidence in ("F","W","수강중","미인정") else "인정"
                    statuses[key]="확인" if key in statuses else val
            cases[f["id"]]=(f,statuses)
        finally:book.close()
    return cases


def scenarios(rng,courses,fixtures):
    count=Counter(r["course_code"] for r in courses)
    pool=[r for r in courses if count[r["course_code"]]==1 and len(form(r["course_name"]))>2]
    regular=[r for r in pool if r.get("practical_hours") is not None]
    general=[r for r in regular if r["category"]=="균형교양" and r.get("area")]
    workbooks=spreadsheet_oracle(fixtures)
    policies=("중간고사 반영 비율","기말고사 날짜","수강 대기번호","이번 학기 담당 교수","이번 학기 강의실 호수","실시간 분반 정원","수업에 필요한 교재 가격")
    examples=[];seen=set()
    for op in range(12):
        seq=0
        attempts=0
        while seq<37:
            attempts+=1
            if attempts>150000:raise ValueError(f"Not enough distinct source scenarios for {op}: {seq}")
            a,b=rng.sample(pool,2);n=a["course_name"];m=b["course_name"];v=a["credits"];w=b["credits"]
            refs=[a];attrs=[];fixture=None;key=(op,a["id"])
            def two():
                nonlocal refs,key
                refs=[a,b];key=(op,tuple(sorted((a["id"],b["id"]))))
            if op==0:
                proposed=a["course_code"] if seq%2==0 else b["course_code"]
                if seq%2:refs.append(b)
                question=f"과목명은 {n}로 확정했어요. 수강신청 메모에 쓴 {proposed}가 이 수업 번호인지 원문 기준으로 확인해 주세요."
                gold=f"{n}의 정확한 코드 {a['course_code']}."+("" if seq%2==0 else f" 제시한 번호는 {m}의 코드.")
                check=dict(kind="code",name=n,code=a["course_code"],proposed=proposed,other=m);group="신청번호 검산"
            elif op==1:
                if a not in regular:continue
                t,h=a["theory_hours"],a["practical_hours"];shown=h+(seq%3==0)
                question=f"{n} 신청 메모에 {v}학점, 이론 {t}시수, 실기 {shown}시수라고 썼는데요. 원래 세 칸 값을 확인하고 싶어요."
                gold=f"{n}은 {v}학점, 이론 {t}시수, 실기 {h}시수.";attrs=["credits","theory_hours","practical_hours"]
                check=dict(kind="workload",v=v,t=t,h=h);group="학점과 수업시수"
            elif op==2:
                proposed=a["category"] if seq%2==0 else ("전공필수" if a["category"]!="전공필수" else "전공선택")
                question=f"이수계획서에서 {n} 옆에 {proposed}, {v+(seq%3==0)}학점이라고 적었어요. 표에 있는 이수구분과 학점으로 바로 써주실래요?"
                gold=f"{a['category']} {v}학점.";attrs=["category","credits"];check=dict(kind="category",cat=a["category"],v=v);group="이수구분 검산"
            elif op==3:
                if a==b or v==0 or w==0:continue
                two();target=rng.choice([9,12,15,18]);left=target-v-w
                if left<=0:continue
                question=f"이번에 {target}학점까지 담을 건데, 확정한 게 {n}하고 {m}뿐이에요. 목표까지 딱 몇 학점을 더 골라야 하죠?"
                gold=f"{target}에서 {v}+{w}를 제외한 {left}학점.";attrs=["credits"];check=dict(kind="gap",amount=left,unit="학점");group="수강 목표 계산"
            elif op==4:
                if a not in regular or b not in regular or a['credits']!=b['credits'] or a['practical_hours']==b['practical_hours']:continue
                two();pick=min(refs,key=lambda r:r["practical_hours"]);other=next(r for r in refs if r!=pick)
                question=f"{n}와 {m}는 학점이 같더라고요. 실기 시간이 적은 쪽 하나를 고르면 어느 과목일까요?"
                gold=f"{pick['course_name']}의 실기 {pick['practical_hours']}시수가 더 적다.";attrs=["practical_hours","credits"];check=dict(kind="choose",pick=pick["course_name"],other=other["course_name"]);group="실기 부담 선택"
            elif op==5:
                if not (set(a["offering_terms"])|set(b["offering_terms"]))<={"1","2"} or not a['offering_terms'] or not b['offering_terms']:continue
                two();terms=sorted(set(a['offering_terms'])&set(b['offering_terms']))
                question=f"{n}하고 {m}를 한 학기에 같이 담으려 해요. 과목표상 두 수업을 함께 들을 수 있는 정규학기를 전부 알려주세요."
                gold="공통 편성 "+(", ".join(t+"학기" for t in terms) if terms else "정규학기 없음") +".";attrs=["offering_terms"];check=dict(kind="terms",terms=terms);group="편성학기 교집합"
            elif op==6:
                if a not in general or b not in general or form(a['area'])==form(b['area']):continue
                two()
                question=f"균형교양 중에서 {b['area']} 영역이 비었어요. {n}와 {m} 중 그 영역을 채우는 쪽만 골라주세요."
                gold=f"{m}이 {b['area']} 영역.";attrs=["area"];check=dict(kind="choose",pick=m,other=n);group="빠진 영역 선택"
            elif op==7:
                if v==w:continue
                two()
                question=f"장바구니에서 {n} 한 과목을 빼고 {m} 한 과목을 넣으면 학점이 늘어요 줄어요? 차이도 필요해요."
                gold=f"{v}에서 {w}학점. {abs(w-v)}학점 "+("증가" if w>v else "감소")+".";attrs=["credits"];check=dict(kind="change",v=v,w=w);group="과목 교체"
            elif op==8:
                question=f"학교 밖에 낼 서류라서 {n}의 영문명이랑 학수번호를 같이 적어야 해요. 두 칸을 원문 기준으로 채워주세요."
                gold=f"{a['english_name']}, {a['course_code']}.";attrs=["english_name"];check=dict(kind="english",english=a['english_name'],code=a['course_code']);group="서류 기재"
            elif op==9:
                topic=policies[seq%len(policies)]
                question=f"{n} 수업의 {topic}를 알고 싶은데 이 교육과정 PDF에서 확인되는 내용인가요?"
                gold=f"{topic}는 이 자료에 수록되지 않아 별도 강의계획서·학기 운영 정보 확인이 필요하다.";check=dict(kind="outside");group="원자료의 범위"
            elif op==10:
                fixture=rng.choice(["XLS-01","XLS-02","XLS-06","XLS-07","XLS-10","XLS-11","XLS-13","XLS-16","XLS-20","XLS-24","XLS-25"])
                f,records=workbooks[fixture];state=records.get(a['course_code'],"미기재")
                if state!=("인정","미기재","인정","미기재")[seq%4]:continue
                question=f"제가 제출한 파일에서 {n} 이수가 확인되는지 알고 싶어요. 편성 학점 말고 제 기록에서 이 과목이 인정됐는지만 봐주세요."
                gold=f"{n}은 "+("이 파일에서 인정됨." if state=="인정" else "제출 파일에 기록이 없어 여기서 이수 여부를 확인할 수 없음.")
                key=(op,fixture,a['id']);check=dict(kind="record",state=state,name=n);group="파일의 실제 이수 상태"
            else:
                fixture=rng.choice(["XLS-01","XLS-02","XLS-04","XLS-06","XLS-11","XLS-12","XLS-14","XLS-16","XLS-17","XLS-18","XLS-24"])
                f,records=workbooks[fixture]
                if a["category"] not in ("전공필수","전공선택") or 'earned' not in f['rules'].get('total',{}):continue
                old=f['rules']['total']['earned'];delta=0 if records.get(a['course_code'])=="인정" else v;pred=old+delta
                if (delta==0)!=(seq%2==0):continue
                question=f"지금 제출한 파일은 졸업 인정 {old}학점인데요. 다른 조건은 그대로이고 {n} 한 과목을 정상 이수해 인정받는다고 가정하면 예상 총학점은 얼마인가요? 이미 인정된 과목은 한 번만 세 주세요."
                gold=f"현재 {old}, 가정 후 {pred}학점. 같은 과목 중복 합산 없음.";attrs=["credits"]
                key=(op,fixture,a['id']);check=dict(kind="projection",old=old,amount=pred);group="개인 졸업학점 시뮬레이션"
            if key in seen or any(q["question"]==question for q in examples):continue
            seen.add(key);seq+=1
            doc=dict(id=f"SO-X-{len(examples)+1:03}",question=question,gold=gold,group=group,operation="개인·"+group,
                     source_ids=[r["id"] for r in refs],pages=sorted({r["excerpt_page"] for r in refs}),answer={},check_fields=attrs,oracle=check)
            if fixture:doc['fixture']=fixture
            examples.append(doc)
    return examples
