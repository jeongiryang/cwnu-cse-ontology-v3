"""Generate hypothetical student records and solve the questions from their source ledgers."""
from evaluation.audit_split.student_files import courses_from_source
from evaluation.audit_split.source_bank import norm
from .reference import RNG, compact

HEADERS=["학수번호","교과목명","취득학점","성적등급","공식인정구분","이수상태"]
AREAS=("디지털커뮤니케이션","인문예술","사회와문화","자연·과학·기술의이해")
EXTERNAL=("산촌문화아카이브","지역소비조사실습","마을교류프로젝트","지역문화기록세미나","구술자료분석","해외지역조사연습")


def build(bank, source):
    subjects=courses_from_source(source.pages)
    index={c[0]:c for c in subjects}
    refs={}
    for (n,j),g in source.tables.items():
        if n not in {c[5] for c in subjects}:continue
        for (r,k),(_,_,text) in g.items():
            code=compact(text)
            if code not in index or index[code][5]!=n or k!=(3 if n in (262,263) else 2):continue
            refcols=[k,k+1,k+3,2 if n in (262,263) else 0]
            if n not in (262,263):refcols.append(1)
            if all((r,col) in g for col in refcols):
                refs[code]=[(n,j,r,col) for col in refcols]
    # PDFium decodes a punctuation glyph in this printed course name as a control character.
    subjects=[c for c in subjects if c[0] in refs and c[0] != "GEA8633"]
    foundation=[c for c in subjects if c[3]=="기초교양" and all(term not in c[1] for term in ("인문사회계열을위한","외국인"))]
    balanced=[c for c in subjects if c[3]=="균형교양"]
    expanded=[c for c in subjects if c[3]=="확대교양"]
    required=[c for c in subjects if c[3]=="전공필수"]
    regular=[c for c in subjects if c[3]=="전공선택" and c[2]==3]
    six=[c for c in subjects if c[3]=="전공선택" and c[2]==6]
    assert len(required)==9 and sum(c[2] for c in required)==21 and len(six)==2
    files={}
    for i in range(160):
        fx=f"CSE-J{i+1:03}";kind=i%8
        mode="list" if kind in (4,5) else "transcript"
        complete=kind<2
        form={"year":"2026","department":"컴퓨터공학과","track":"단일전공","admission":"일반",
              "mode":mode,"complete":str(complete).lower(),"english_exempt":"false"}
        rows=[];evidence=set();rules={};status="확인 필요"
        def add(c, grade="A0", state="이수", claim=None, override_code=None):
            rows.append([override_code or c[0],c[1],c[2] if claim is None else claim,grade,c[3],state])
            for code in (c[0],override_code):
                evidence.update(refs.get(code,()))
        def outer(pos,credit=3):
            return (f"XJ{i+1:03}{pos:02}",EXTERNAL[pos],credit,"졸업잔여","",0)
        if complete:
            base=[RNG.choice([v for v in foundation if v[4]==area]) for area in sorted({v[4] for v in foundation})]
            balances=[RNG.choice([v for v in balanced if v[4]==area and v[2]==3]) for area in AREAS]
            extra=RNG.sample([v for v in expanded if v[2]==3],3)+RNG.sample([v for v in expanded if v[2]==2],2)
            electives=RNG.sample(regular,19)
            required_credit=RNG.choice([v for v in required if v[2]==3])
            for c in base+balances+extra+required+electives+[outer(j) for j in range(6)]:
                if kind==1 and c==required_credit:
                    add(c,"W","철회")
                else:add(c)
            if kind==0:
                status="충족";withdraw=RNG.choice([v for v in extra if v[2]==2])
                q=f"제 표에서 {withdraw[1]} 이수가 나중에 철회된다고 가정해 주세요. 지금과 가정 후의 교양 인정합계, 졸업 인정 총합을 각각 계산하고 현재 졸업인증 상태도 알려 주세요."
                expected="현재 교양 34·총 130학점. 그 2학점만 철회되면 교양 32·총 128학점. 현재 졸업인증 공식 결과는 별도 확인 필요."
                rules["general"]={"earned":34};rules["major"]={"earned":78}
            else:
                replace=RNG.choice([v for v in balanced if v[2]==3 and v not in balances])
                add(replace)
                status="미충족"
                q=f"철회된 {required_credit[1]} 대신 교양 {replace[1]}가 3학점 추가됐어요. 성적표상 현재 교양·전공 합과 총학점, 이 상태의 학점·과목 판정은요?"
                expected=f"교양 37학점, 전공 75학점, 총 130학점. {required_credit[1]} 전공필수 미이수로 학점·과목 이수요건 미충족."
                rules["general"]={"earned":37};rules["major"]={"earned":75}
            total=130
            # Both identifying courses also carry an assessed fact, so each record poses its own question.
            options=list(electives);RNG.shuffle(options)
            for_ref=next(v for v in options if norm(q+f" 덧붙여 『{v[1]}』의 이수구분도 써 주세요.") not in bank.seen)
            q+=f" 덧붙여 『{for_ref[1]}』의 이수구분도 써 주세요."
            expected+=f" {for_ref[1]}는 전공선택."
        else:
            e,f,h=RNG.sample(regular,3); big=RNG.choice(six)
            a=RNG.choice([v for v in balanced if v[2] in (1,2)])
            b=RNG.choice([v for v in expanded if v[2] in (1,2)])
            if kind==2:
                add(big,"P");add(a,"P");add(b);add(e,"W","철회");add(f)
                total=big[2]+a[2]+b[2]+f[2]
                q=f"{big[1]}와 {a[1]}가 P예요. 제 파일에서 P로 획득한 학점만의 합, 철회한 {e[1]}의 인정분, 다른 성적까지 포함한 총합을 나눠 줄래요?"
                expected=f"P 두 과목 {big[2]+a[2]}학점, 철회한 {e[1]} 0학점, 확정 총합 {total}학점."
            elif kind==3:
                add(e,override_code=f[0]);add(f,override_code=e[0]);add(big);add(a);add(b)
                total=big[2]+a[2]+b[2]
                q=f"{e[1]}와 {f[1]} 두 줄은 번호가 뒤바뀐 것 같아요. 표를 임의로 보정하기 전에 확실한 다른 과목들 합만 계산하고 두 줄에서 무엇을 원본 대조할지 알려주세요."
                expected=f"다른 과목 확정 합 {total}학점. {e[1]}와 {f[1]} 각각 과목명과 학수번호의 공식 대응을 대조하기 전 두 행을 산입하지 않는다."
            elif kind==4:
                for c in (big,e,a,b):add(c)
                total=big[2]+e[2]+a[2]+b[2]
                q=f"{a[1]}와 {e[1]}가 같이 적힌 이수과목 목록이에요. 파일 전체의 전공 소계와 교양 소계를 나누고 6학점으로 편성된 과목명을 써 주세요."
                expected=f"전공 9학점, 교양 {a[2]+b[2]}학점. 6학점 과목은 {big[1]}."
            elif kind==5:
                selected=RNG.sample(list(AREAS),2)
                one,two=RNG.sample([v for v in balanced if v[4]==selected[0]],2)
                three=RNG.choice([v for v in balanced if v[4]==selected[1]])
                for c in (one,two,three,e):add(c)
                total=one[2]+two[2]+three[2]+e[2]
                missing=[v for v in AREAS if v not in selected]
                q=f"제 목록의 {one[1]}와 {two[1]}는 영역이 겹치는 것 같아요. {three[1]}까지 합쳐 이 자료에서 확인되는 균형교양 영역 수와 이 파일에 안 보이는 두 영역은요?"
                expected=f"확인되는 서로 다른 영역은 2개({selected[0]}, {selected[1]}). 이 자료에 없는 영역은 {missing[0]}, {missing[1]}. 부분 자료 기준."
            elif kind==6:
                claim=RNG.choice((1,2,4))
                add(e,claim=claim);add(big);add(a);add(b);add(f)
                total=big[2]+a[2]+b[2]+f[2]
                q=f"제 표의 {e[1]} 학점이 편람과 다르대요. 양쪽 표기 숫자를 대조하고 {big[1]} 등 확실한 다른 행만 인정한 현재 합계를 계산해 주세요."
                expected=f"{e[1]} 성적표 {claim}학점, 편람 3학점으로 공식 인정값 확인 필요. 해당 행 제외 확정 합계 {total}학점."
            else:
                ext=RNG.sample(range(6),2);x,y=RNG.sample((1,2,3,4),2)
                first,second=outer(ext[0],x),outer(ext[1],y)
                add(first,"P");add(second,"W","철회");add(big);add(e);add(a)
                total=x+big[2]+e[2]+a[2]
                q=f"공식 배정란에 {first[1]}와 {second[1]} 둘 다 졸업잔여라고 쓰여 있고 {second[1]}는 철회예요. 잔여 인정분, 전공 인정분, 교양까지 합한 파일 총합을 따로 볼래요. 전공에는 {e[1]}도 있어요."
                expected=f"졸업잔여 {x}학점, 전공 9학점, 교양 {a[2]}학점을 포함해 총 {total}학점. 철회 행은 제외."
        if not complete:
            verified=[index[r[0]] for r in rows if r[0] in index and index[r[0]][1]==r[1]
                      and index[r[0]][2]==r[2] and r[5]=="이수"]
            RNG.shuffle(verified)
            item=next(v for v in verified if norm(q+f" 인정된 {v[1]}의 학수번호도 메모해 주세요.") not in bank.seen)
            q+=f" 인정된 {item[1]}의 학수번호도 메모해 주세요."
            expected+=f" {item[1]} 학수번호 {item[0]}."
        if mode=="list":
            rows=[r[:2] for r in rows];headers=HEADERS[:2]
        else:headers=HEADERS
        rules["total"]={"earned":total,"required":130}
        RNG.shuffle(rows)
        files[fx]={"form":form,"expected":status,"expected_coursework":status,"expected_certification":"확인 필요",
                   "rules":rules,"rows":[headers,*rows]}
        bank.add("컴공 학생 이수내역",["첨부 명세",fx,kind],q,expected,evidence,pages=[33,261,565,569],fixture=fx)
    return files
