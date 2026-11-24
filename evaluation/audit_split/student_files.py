from collections import Counter
import re
from .source_bank import RNG, cell, grid


def courses_from_source(pages):
    rows=[]
    for page in [*range(34,46),262,263]:
        major=page>=262
        for table in pages[page]["tables"]:
            g=grid(table)
            col=3 if major else 2
            for r in sorted({r for r,c in g}):
                code=g.get((r,col),"")
                if not re.fullmatch(r"[A-Z]{3}\d{4}",code):continue
                val=lambda c:cell(g.get((r,c),"")).replace("※","")
                name,credit=val(col+1),val(col+3)
                if not credit.isdigit() or int(credit)>8 or not name:continue
                kind="".join(val(2 if major else 0).split())
                area="" if major else "".join(val(1).split())
                rows.append((code,name,int(credit),kind,area,page))
    counts=Counter(r[0] for r in rows)
    return [r for r in rows if counts[r[0]]==1]


def build_files(bank, pages):
    courses=courses_from_source(pages)
    foundation=[c for c in courses if c[3]=="기초교양" and all(v not in c[1] for v in ("인문사회계열을위한","외국인"))]
    balanced=[c for c in courses if c[3]=="균형교양" and c[2]==3]
    expanded=[c for c in courses if c[3]=="확대교양"]
    required=[c for c in courses if c[3]=="전공필수"]
    elect=[c for c in courses if c[3]=="전공선택" and c[2]==3]
    assert len(required)==9 and sum(c[2] for c in required)==21
    assert len({c[4] for c in foundation})==4 and len({c[4] for c in balanced})==4
    assert len(elect)>=20
    results={}
    foreign_names=("도시기록의 이해","생활 속 통계읽기","국제문화교류세미나","지역언어와 문화","지속가능한 공동체","인문자료 조사법")
    for i in range(250):
        fx=f"CSE-H{i+1:03}"
        t=i%12
        mode="list" if t==5 else "transcript"
        complete=t not in (4,5,6,7,10)
        english=t==3
        form=dict(year="2026",department="컴퓨터공학과",track="단일전공",admission="일반",
                  mode=mode,complete=str(complete).lower(),english_exempt=str(english).lower())
        columns=["학수번호","교과목명","취득학점","성적등급","공식인정구분","이수상태"]
        rows=[];locations={33,261};status="충족" if complete else "확인 필요"
        rules={}
        def entry(c,grade="A0",state="이수"):
            if c[5]:locations.add(c[5])
            v=[c[0],c[1],c[2],grade,c[3],state]
            rows.append(v)
            return v
        if complete:
            base=[RNG.choice([c for c in foundation if c[4]==a]) for a in sorted({c[4] for c in foundation})]
            balances=[RNG.choice([c for c in balanced if c[4]==a]) for a in sorted({c[4] for c in balanced})]
            # 9 + 12 + 13 = 34, with independent course choices in every file.
            extra=RNG.sample([c for c in expanded if c[2]==3],3)+RNG.sample([c for c in expanded if c[2]==2],2)
            electives=RNG.sample(elect,19)
            all_courses=base+balances+extra+required+electives
            raw={c[0]:entry(c) for c in all_courses}
            outsider=[(f"XC{n+1:04}",name,3,"졸업잔여","",None) for n,name in enumerate(foreign_names)]
            extrows=[entry(c) for c in outsider]
            total=130
            if t==0:
                q="이 성적표로 학점·과목 요건과 졸업인증을 각각 판정하면 어떻게 돼요? 졸업을 확정할 수 있는지도요."
                ref="학점·과목 이수요건 충족, 졸업인증 공식 처리 결과는 확인 필요. 이 파일만으로 최종 졸업 확정 불가."
            elif t==1:
                missing=RNG.choice([c for c in required if c[2]==0])
                rows.remove(raw[missing[0]]);status="미충족"
                q="학점 총합은 채운 것 같은데 0학점 필수 하나가 빠졌대요. 과목명과 이수요건 판정, 졸업인증 상태를 각각 알려 줘요."
                ref=f"130학점이나 필수 {missing[1]} 누락으로 이수요건 미충족. 졸업인증은 확인 필요."
                rules["required_courses"]={"missing_items":[missing[1].replace(" ","")]}
            elif t==2:
                missed=RNG.choice([c for c in required if c[2]])
                raw[missed[0]][3:]=["F",missed[3],"미이수"]
                sub=RNG.choice([c for c in elect if c not in electives]);entry(sub);status="미충족"
                q=f"{missed[1]}에서 F가 났지만 {sub[1]}를 이수했어요. 총학점과 전공필수 충족 여부는 어느 쪽이 달라졌어요?"
                ref=f"총학점 130 충족. 전공필수 {missed[1]}가 미이수여서 필수 미충족; 전공선택으로 대신할 수 없다."
            elif t==3:
                en=next(c for c in base if c[4]=="글로벌의사소통")
                rows.remove(raw[en[0]])
                replaces=(i//12)%2==0
                if replaces:entry(RNG.choice([c for c in expanded if c[2]==2 and c not in extra]))
                else:total-=2;status="미충족"
                q="대학영어 면제를 선택한 제 파일에서 졸업 인정 총학점과 부족분이 각각 얼마예요? 면제되면 기준도 내려가나요?"
                ref=f"인정 {total}학점, 졸업 기준 130학점, 부족 {130-total}학점. 면제로 총학점 기준은 내려가지 않는다."
            elif t==8:
                missing=RNG.choice(balances)
                rows.remove(raw[missing[0]])
                entry(RNG.choice([c for c in balanced if c not in balances and c[4]!=missing[4]]))
                status="미충족"
                q="균형교양 합계가 12라서 충분한 줄 알았어요. 제 파일에서 빠진 영역이 있는지, 이수요건에 어떤 영향인지 봐 주세요."
                ref=f"균형교양 12학점이지만 {missing[4]} 영역 한 과목이 빠져 이수요건 미충족."
            elif t==9:
                extra_count=RNG.randrange(3,6)
                for c in RNG.sample([c for c in balanced if c not in balances],extra_count):entry(c)
                total=138
                q="교양을 추가로 들었어요. 제 표의 실제 교양합계, 졸업에 들어가는 교양, 인정 총학점을 구분해서 알려 주세요."
                ref=f"교양 실제 {34+3*extra_count}학점, 상한 적용 인정 42학점, 졸업 인정 총학점 138학점."
                rules["general"]={"earned":42}
            else:
                cut=RNG.randint(1,3)
                for row in RNG.sample(extrows,cut):rows.remove(row)
                total-=cut*3;status="미충족"
                q="교류학점 중 공식 졸업잔여 배정 행만 넣었어요. 이 파일의 잔여 인정분과 잔여 부족, 졸업 인정 총합이 궁금해요."
                ref=f"졸업잔여 {18-cut*3}학점 인정, {cut*3}학점 부족. 졸업 인정 총학점 {total}."
            # A pair of actual rows identifies the independently constructed student's record.
            cue=f"제 표에 {electives[0][1]}와 {balances[0][1] if t!=8 else electives[1][1]}가 들어 있어요. "
        else:
            a,b,c,d=RNG.sample(elect,4)
            x=RNG.choice([c for c in required if c[2]==3])
            z=RNG.choice([c for c in required if c[2]==0])
            cue=f"제가 올린 이수내역에서 {a[1]}와 {b[1]}를 봐 주세요. "
            if t==4:
                for v in (a,b,x):entry(v)
                entry(c,"F","미이수");entry(d,"","수강중");total=9
                q=f"{c[1]}는 F이고 {d[1]}는 수강 중입니다. 이 둘까지 반영하면 현재 파일에서 확인된 학점이 얼마이고 전체 이수를 확정할 수 있나요?"
                ref="두 과목은 취득에서 제외. 현재 확인 9학점이며 부분 자료로 전체 학점·과목 충족과 최종 졸업은 확인 필요."
            elif t==5:
                for v in (a,b,x,z):entry(v,"","")
                rows=[r[:2] for r in rows];columns=columns[:2];total=9
                q=f"이수과목목록에 {z[1]}도 있는데, 네 줄의 확인 학점 합계와 0학점으로 이수한 과목을 짚어 주세요."
                ref=f"이수한 네 과목 합계 9학점, {z[1]}는 0학점 이수."
            elif t==6:
                entry(a);entry(b);entry(x);entry(x,"B+");total=6
                q=f"{x[1]}는 서로 다른 성적 두 줄이고 어느 게 최종인지 표시가 없어요. 지금 확정된 총학점과 확인이 필요한 과목은요?"
                ref=f"확정 {total}학점. {x[1]}의 중복 행 중 최종 인정 행이 확인돼야 한다. 두 번 산입하지 않는다."
            elif t==7:
                entry(a);entry(b);entry(x,"C0","재수강삭제");entry(x,"B+","이수");total=9
                q=f"{x[1]}의 예전 행만 재수강삭제라고 돼요. 그 과목 최종 인정학점과 이번 파일 총합을 알려주세요."
                ref=f"{x[1]}는 최종 3학점 한 번만 인정. 이 파일의 확인 총합 9학점."
            else:
                entry(a);entry(b);entry(z,"P");failed=next(v for v in required if v[2]==0 and v!=z);entry(failed,"NP","미이수");total=6
                q="학점이 0인 두 과목도 상태는 다르네요. 이번 표에서 통과한 0학점 필수와 통과하지 못한 0학점 필수 이름, 총 인정학점은요?"
                ref=f"0학점 필수 {z[1]} 통과, {failed[1]} 미이수. 확인된 인정 총학점 6학점."
        if not complete and t!=5:
            # Different remaining earned rows change the student's actual credit total.
            used={r[0] for r in rows}
            bonus=RNG.sample([c for c in elect if c[0] not in used],RNG.randrange(4))
            for course in bonus:entry(course)
            if bonus:
                original_total=total
                total+=sum(c[2] for c in bonus)
                ref=ref.replace(f"총합 {original_total}학점",f"총합 {total}학점").replace(f"확인 {original_total}학점",f"확인 {total}학점").replace(f"확정 {original_total}학점",f"확정 {total}학점").replace(f"총학점 {original_total}학점",f"총학점 {total}학점")
        # The extra named rows are themselves assessed. A different ledger changes the answer.
        available={r[0]:r for r in rows if len(r)==2 or (r[3] not in ("F","NP") and r[5]=="이수")}
        if not complete and t==6:available.pop(x[0],None)
        lookup={c[0]:c for c in courses}
        first,second=RNG.sample([lookup[k] for k in available if k in lookup],2)
        extra_question=[
            f"신청서에는 {first[1]}와 {second[1]}의 이수구분도 각각 적어야 해요.",
            f"상담 전에 {first[1]}와 {second[1]} 두 줄의 인정학점 합도 써 두고 싶어요.",
            f"제가 들은 {first[1]}의 학수번호와 {second[1]}의 인정학점도 같이 부탁해요.",
        ]
        extra_reference=[f"{first[1]} {first[3]}, {second[1]} {second[3]}.",
                         f"두 행 인정학점 합은 {first[2]+second[2]}학점.",
                         f"{first[1]}의 학수번호 {first[0]}, {second[1]} 인정 {second[2]}학점."]
        q=q+" "+extra_question[(i//12)%3]
        ref=ref+" "+extra_reference[(i//12)%3]
        rules["total"]={"earned":total,"required":130}
        RNG.shuffle(rows)
        result=dict(form=form,expected=status,rules=rules,rows=[columns,*rows],
                    expected_certification="확인 필요",expected_coursework=status)
        results[fx]=result
        bank.add("컴공 개인 이수","성적·과목 명세 "+str(t),cue+q,ref,locations | ({565,569} if t in (0,1,4) else set()),[fx,t],fixture=fx)
    return results
