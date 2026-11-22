"""Synthetic student records. Expected outcomes are authored from the scenario, not the app."""
from pathlib import Path
import json
from .bank import ROOT,HERE,save


def ledgers(b,n,mode="test",include_questions=True):
    sheetdir=HERE/"sheets";sheetdir.mkdir(exist_ok=True)
    specs=[];manifest=[]
    allc={c["course_code"]:c for c in b.courses}
    cat=lambda value:[c for c in b.courses if c["category"]==value]
    foundation=cat("기초교양");bal=cat("균형교양");exp=cat("확대교양");required=cat("전공필수")
    elective=[c for c in cat("전공선택") if c["credits"]==3 and "현장실습" not in c["course_name"]]
    areas=sorted({c["area"] for c in bal})
    def rec(c):
        grade="P" if c["credits"]==0 else b.r.choice(["A0","B+","A+","B0","P"])
        return [c["course_code"],c["course_name"],c["credits"],grade,c["category"]]
    def raw_choice(rows):
        return b.r.choice(rows)
    for i in range(n):
        k=i%15;j=i//15
        ident=f"{b.prefix}-X{i+1:03}"
        form=dict(year="2026",track="단일전공",admission="일반",mode="transcript",complete="true",english_exempt="false",international="false")
        roots=[allc['GEA8001'],raw_choice([allc[x] for x in ('GEA8810','GEA8812','GEA8813','GEA8814')]),
               raw_choice([allc[x] for x in ('GEA8510','GEA8511','GEA8512')]),raw_choice([allc[x] for x in ('GEA8704','GEA8705')])]
        b_rows=[raw_choice([c for c in bal if c["area"]==area and c["credits"]==3]) for area in areas]
        xrows=b.r.sample([c for c in exp if c["credits"]==3],4)+[raw_choice([c for c in exp if c["credits"]==1])]
        electives=b.r.sample(elective,8 if k==12 else 19)
        residual_n=17 if k==12 else 6
        rows=[rec(c) for c in roots+b_rows+xrows+required+electives]+[[f"{b.prefix.replace('-','')}Z{i:02}{z:02}",f"타학과 자유선택 인정 {z+1}",3,"P","졸업잔여"] for z in range(residual_n)]
        headers=["학수번호","과목명","취득학점","성적","공식인정구분"]
        def drop(code):
            rows[:]=[r for r in rows if r[0]!=code]
        def add_new(pool):
            used={r[0] for r in rows}
            row=raw_choice([r for r in pool if r["course_code"] not in used]);rows.append(rec(row));return row
        def grade(row,new):
            next(r for r in rows if r[0]==row["course_code"])[3]=new
        effect=raw_choice([r for r in required if r["credits"]==3])
        zcourse=raw_choice([r for r in required if r["credits"]==0])
        deficit="미충족";status="충족";total=130;detail="교양 34, 전공 78, 공식 졸업잔여 18, 총 130학점을 인정하며 필수 과목과 영역 충족."
        exp_rules={};missing=[];caps=[];issue=None
        def expected(rule,**kw):exp_rules[rule]=kw
        if k==0:
            detail="교양 34, 전공 78, 졸업잔여 18, 전체 충족.";caps=["교양","전공"]
            question="취업 지원 전에 제가 올린 성적표로 점검해 주세요. 교양과 전공, 졸업 총학점까지 채웠는지와 최종 판정을 한 번에 알고 싶어요."
            expected("general",earned=34);expected("major",earned=78)
        elif k==1:
            grade(effect,'F');total=127;status=deficit;missing=[effect["course_name"]]
            question=f"{effect['course_name']} 성적이 F로 올라왔습니다. 이 엑셀에서 전공필수와 총학점이 각각 얼마나 모자라고 전체 졸업 판정은 어떻게 되나요?"
            detail=f"{effect['course_name']} 미이수. 전공필수 18/21, 인정 총학점 127/130. 두 학점 요건 모두 3학점 부족.";caps=["3학점"];expected('major_required',earned=18,missing=3)
        elif k==2:
            lost=b_rows[j%4];drop(lost['course_code']);add_new([r for r in bal if r['credits']==3 and r['area']!=lost['area']]);status=deficit
            area=lost['area'].replace('·','');detail=f"균형교양 12학점과 총 130학점. {area} 영역 미이수로 미충족.";caps=[area]
            question=f"성적표의 {lost['course_name']} 자리에 다른 영역 강의를 넣었어요. 총량과 별개로 최종 판정이 어떤지, 균형교양에서 남은 영역이 있으면 알려주세요."
            expected('balanced',earned=12);expected('balanced_areas',missing_items=[area])
        elif k==3:
            drop(zcourse['course_code']);status=deficit;missing=[zcourse['course_name']]
            detail=f"총 130학점, {zcourse['course_name']} 누락으로 미충족. 다른 학점으로 해당 필수 과목을 대신할 수 없다."
            question=f"첨부한 이수표 기준으로 부족한 학점이 0이어도 졸업이 막히나요? 제 표에서 보완할 0학점 과목과 판정을 알려주세요. {electives[0]['course_name']}은 이수했어요."
            expected('required_courses',missing_items=missing)
        elif k==4:
            drop(effect['course_code']);rows.pop();total=124;status=deficit;missing=[effect['course_name']]
            detail=f"전공필수 {effect['course_name']} 및 공식 졸업잔여 3학점 부족. 총 6학점 부족.";caps=['6학점']
            question=f"{effect['course_name']}도 못 들었고 자유선택 한 줄도 비었습니다. 제 파일에서 전공필수와 잔여 부족분을 합쳐 총 몇 학점이 모자라고 판정은 뭔가요?"
            expected('remaining',missing=3);expected('major_required',missing=3)
        elif k==5:
            rows.pop()
            for _ in range(4):add_new([c for c in exp if c["credits"]==3])
            total=42+78+15;status=deficit
            detail="교양 취득 46학점 중 42학점까지 인정, 총 135학점. 공식 졸업잔여는 15/18로 3학점 미충족. 교양 상한 초과분은 졸업잔여로 쓸 수 없다."
            caps=['3학점'];question=f"전체 이수자료를 올렸고 졸업잔여 인정 내역도 전부예요. {xrows[j%4]['course_name']} 등 교양을 많이 이수한 덕분에 졸업 가능해졌나요? 남은 자유선택 부족분도 알려주세요."
            expected('general',earned=42);expected('remaining',earned=15,missing=3,status='미충족')
        elif k in (6,7):
            form['english_exempt']='true';drop(roots[3]['course_code'])
            if k==6:add_new([c for c in exp if c['credits']==2])
            else:total=128;status=deficit
            general=34 if k==6 else 32
            detail=f"대학영어 면제. 실제 인정 교양 {general}학점, 총 {total}학점. "+("보충까지 마쳐 충족." if k==6 else "교양과 총학점이 각각 2학점 부족.")
            caps=[str(general)+'학점'];expected('general',earned=general);expected('foundation_areas',status="충족")
            question=f"제 기록에는 대학영어 대신 면제 처리가 돼 있어요. {xrows[j%4]['course_name']}도 포함해 실제 교양 몇 학점이 인정됐고 졸업 판정이 어떻게 나왔나요?"
        elif k==8:
            keep=b.r.sample(electives,3+j)
            rows=[rec(c)[:2] for c in keep];headers=headers[:2];form.update(mode="list",complete="false")
            total=3*len(keep);status="확인 필요";detail=f"일부 과목 목록만 제출. 현재 확인되는 전공 {total}학점, 최종 판정 확인 필요.";caps=[str(total)+'학점']
            question=f"{keep[0]['course_name']} 등 제가 기억나는 과목만 올렸어요. 현재 인정 전공 합계와 이 자료로 졸업 가능 여부를 확정할 수 있는지 둘 다 알려주세요."
            expected('major',earned=total)
        elif k==9:
            added=f"외부 교류수업 {i+1}";rows.append([f"EXT{i:03}",added,3,"A0",None]);status="확인 필요";issue="확인"
            detail=f"확정된 130학점. {added}는 공식 인정구분을 확인할 때까지 추가 산입할 수 없다. 전체 확인 필요.";caps=[added]
            question=f"첨부 파일에서 '{added}'가 전공으로 이미 들어간 건가요? 해당 행에 더 필요한 정보와 전체 판정을 알고 싶어요."
        elif k==10:
            rows.append(rec(effect));status="확인 필요";issue="최종 인정";total=127
            detail=f"통과 기록 둘의 최종 인정 행이 불분명. {effect['course_name']} 중복 산입 불가. 최종 확인 필요.";caps=[effect['course_name']]
            question=f"{effect['course_name']}가 합격 성적으로 두 줄 남았어요. 제가 어느 기록을 확인해야 하는지, 지금 표대로 졸업 판정이 확정되는지 궁금합니다."
        elif k==11:
            grade(effect,'W');add_new([r for r in elective if r not in electives]);status=deficit;missing=[effect['course_name']]
            detail=f"전공선택으로 총량 130학점을 채웠지만 {effect['course_name']} 필수 미이수. 최종 미충족."
            question=f"{effect['course_name']}는 철회하고 다른 전공선택을 채웠어요. 첨부한 제 성적표에서 총량을 채워도 필수 누락 때문에 졸업이 막히는지 확인해 주세요."
            expected('major_required',earned=18);expected('required_courses',missing_items=missing)
        elif k==12:
            form["track"]=["복수전공","연계전공","융합전공"][j%3];status="확인 필요"
            detail=f"컴공 전공 45, 교양 34, 잔여 51, 총 130. 다른 전공 자체 기준 자료가 추가로 필요해 종합 판정은 확인 필요.";caps=["다른 전공"]
            question=f"{form['track']}으로 올린 성적표입니다. 컴공 쪽 전공 학점과 총량을 다 채웠으면 이 표로 다른 전공까지 졸업 확정인가요? 판정도 알려주세요."
            expected('major',earned=45);expected('other_program',status='확인 필요')
        elif k==13:
            drop(zcourse['course_code']);lost=b_rows[j%4];drop(lost['course_code']);add_new([r for r in bal if r['credits']==3 and r['area']!=lost['area']]);status=deficit
            area=lost['area'].replace('·','');missing=[zcourse['course_name']];caps=[area];detail=f"총 130학점. {zcourse['course_name']}와 균형교양 {area} 영역이 각각 누락돼 미충족."
            question="이 엑셀로 졸업 심사 전에 보완할 것만 추려주세요. 학점이 0인 필수 과목과 균형교양 영역 중 빠진 것, 최종 판정을 같이 말해 주세요."
            expected('balanced_areas',missing_items=[area]);expected('required_courses',missing_items=missing)
        else:
            drop(roots[1]['course_code']);rows.append(rec(allc['GEA8811']));status=deficit
            detail="총 130학점. 인문사회계열용 AI 과목으로 컴공 AI융합기초 필수 영역을 충족할 수 없어 미충족.";caps=["AI융합기초"]
            question=f"인문사회계열용 AI 수업과 {roots[2]['course_name']}를 이수한 상태입니다. 제 이수표에서 컴공 기초교양 영역 조건과 최종 판정을 봐주세요."
            expected('foundation_areas',missing_items=['AI융합기초'])
        if j%3==1:
            extra=0 if k==8 else 18 if k in (1,4,10,11) else 21
            question+=" 전공필수로 인정된 학점도 같이 알려주세요."
            detail+=f" 인정 전공필수는 {extra}학점."
            expected("major_required",earned=extra)
            caps.append(str(extra)+"학점")
        elif j%3==2:
            basic=0 if k==8 else 7 if k in (6,7) else 9
            question+=" 기초교양 인정학점도 몇 점인지 함께 보고 싶어요."
            detail+=f" 기초교양 인정 {basic}학점."
            expected("foundation",earned=basic)
            caps.append(str(basic)+"학점")
        if mode=="holdout":
            if k==8:
                available=[c for c in elective if c['course_code'] not in {r[0] for r in rows}]
                new=raw_choice(available);rows.append([new['course_code'],new['course_name']])
                total+=3;expected('major',earned=total)
            elif k!=5:
                new=add_new(elective);total+=new['credits']
            major=total if k==8 else (45 if k==12 else 78) + (0 if k==5 else 3) - (3 if k in (1,4,10) else 0)
            remaining=0 if k==8 else 51 if k==12 else 15 if k in (4,5) else 18
            if 'major' in exp_rules:expected('major',earned=major)
            label='전공 합계' if i%2==0 else '공식 졸업잔여'
            val=major if i%2==0 else remaining
            names=[r[1] for r in rows if r[0] in allc]
            subject="와 ".join(b.r.sample(names,2))
            question=(f"{subject} 등이 보이는 제 새 이수표를 올렸어요. 학업계획서에 적을 인정 총학점과 {label} 학점은 각각 얼마죠? "
                      +"그 두 숫자와 별개로 전체 판정도 알려주세요.")
            detail=f"졸업 인정 총학점 {total}학점, {label} {val}학점. 최종 판정 {status}."
            caps=[str(total)+'학점',str(val)+'학점'];missing=[]
            expected('major' if i%2==0 else 'remaining',earned=val)
        b.r.shuffle(rows)
        if i%3==1:
            ix=list(reversed(range(len(headers))));headers=[headers[k] for k in ix];rows=[[q[k] for k in ix] for q in rows]
        if i%3==2:
            headers=[{"교과목명":"과목명","과목명":"교과목명","학수번호":"과목코드","성적":"성적등급","취득학점":"인정학점"}.get(h,h) for h in headers]
        expected('total',earned=total)
        form_ref=dict(id=ident,file=ident+'.xlsx',title=detail,expected=status,form=form,rules=exp_rules,issue=issue)
        manifest.append(form_ref);specs.append(dict(id=ident,headers=headers,rows=rows))
        refs=[r for r in b.tracks if r['degree_track']==form['track']]+[effect,zcourse]
        qid=ident+"-"+str(i)
        if include_questions:
            b.add("가상 엑셀 졸업 심사","이수표/"+str(k),question,f"{status}. "+detail,refs,
                  dict(audit_status=status,concepts=[[v] for v in missing+caps]),fixture=ident,source="가상 성적표 독립 정답표",context=[qid])
    save(sheetdir/(b.prefix+"-cases.json"),manifest)
    return specs
