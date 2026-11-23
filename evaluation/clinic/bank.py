"""Freeze independent student decisions with source operands and reproducible splits."""
import argparse
from collections import Counter, defaultdict
import hashlib
import json
from pathlib import Path
import random
from openpyxl import load_workbook

from evaluation.solo.bank import ROOT, OUT, manual, source, write
from evaluation.solo.overlap import grams, normalize

HERE = Path(__file__).resolve().parent
GROUPS = ("신청학기와 학점 제한", "이론 중심 과목 선택", "영역과 핵심역량 동시 선택", "학기를 옮길 수 있는 후보",
          "두 과목의 취득학점과 주당 수업량", "실기시간 예산", "수강 취소 후 장바구니", "교양영역 중복",
          "신청번호 두 건 확인", "취득학점 대비 시간표", "성적표 일부 과목 소계", "성적표 내역 대조",
          "교양 상한에 걸친 추가 이수", "경과조치에서 남은 학점", "영어시험 점수 여유", "전공 변경 상담",
          "전공 포트폴리오", "성적표에서 인정한 과목 수")
FIELDS = (["offering_terms","credits"],["theory_hours","practical_hours"],["area","competency"],
          ["offering_terms"],["credits","theory_hours","practical_hours"],["practical_hours"],
          ["credits"],["area"],["course_code","course_name"],["credits","theory_hours","practical_hours"],
          ["course_code"],["course_code"],["credits"],[],[],[],["major_ability_main"],["course_code"])


def ledgers():
    fixtures=json.loads((ROOT/"evaluation/benchmark630/sheets/cases.json").read_bytes())
    tables={}
    for f in fixtures:
        if f['id'] in {"XLS-05","XLS-07","XLS-09","XLS-10","XLS-20","XLS-21","XLS-22","XLS-23"}:continue
        book=load_workbook(ROOT/"evaluation/benchmark630/sheets"/f["file"],read_only=True,data_only=True)
        try:
            for sheet in book:
                rows=iter(sheet.values);header=next(rows)
                def col(*names):
                    return next(i for i,label in enumerate(header) if label in names)
                c=col("학수번호","학수코드");g=col("등급","성적");v=col("취득학점","인정학점")
                records={}
                for row in rows:
                    code=str(row[c]);assert code not in records
                    grade=str(row[g])
                    records[code]=("제외" if grade in ("F","W","수강중") else "인정",float(row[v] or 0),grade)
                tables[f["id"]]=records
        finally:book.close()
    return tables


def generate():
    rng=random.Random(7832401)
    all_rows=source()
    codes=Counter(r["course_code"] for r in all_rows)
    pool=[r for r in all_rows if codes[r["course_code"]]==1 and len(normalize(r["course_name"]))>=3]
    regular=[r for r in pool if r["practical_hours"] is not None and set(r["offering_terms"])<={"1","2"}]
    balanced=[r for r in regular if r["category"]=="균형교양"]
    major=[r for r in regular if r.get("major_ability_main")]
    sheets=ledgers();cases=[];seen=set()
    for op in range(len(GROUPS)):
        size=0
        while size<25:
            v=size%3; f=None;policy=[]
            rows=rng.sample(regular,3)
            if op in (2,7):rows=rng.sample(balanced,3)
            if op==16:rows=rng.sample(major,2)
            if op in (4,8):rows=rows[:2]
            if op in (9,12):rows=rows[:1]
            if op in (13,14,15):rows=[]
            if op in (10,11,17):
                f=rng.choice(sorted(sheets));ledger=sheets[f]
                present=[r for r in regular if ledger.get(r["course_code"],("미기재",))[0]=="인정"]
                missing=[r for r in regular if r["course_code"] not in ledger]
                failed=[r for r in regular if ledger.get(r["course_code"],("",))[0]=="제외"]
                if size%5==0:
                    if not failed:continue
                    rows=[rng.choice(failed),rng.choice(present)]
                elif size%5==1:rows=rng.sample(present,2)
                elif size%5==2:rows=rng.sample(missing,2)
                else:rows=[rng.choice(present),rng.choice(missing)]
                if op==17:rows.append(rng.choice([r for r in present+missing if r not in rows]))
                rng.shuffle(rows)
            names=[r["course_name"] for r in rows];ns=" / ".join(names); refs=[r["id"] for r in rows]
            def value(amount,unit):
                return dict(type="number",amount=int(amount),unit=unit)
            def pick(matches):
                return dict(type="selection",include=[r["course_name"] for r in matches],
                            exclude=[r["course_name"] for r in rows if r not in matches])
            def form(*choices):return choices[v]
            if op==0:
                t=rng.choice("12");cap=rng.choice((2,3));matches=[r for r in rows if t in r["offering_terms"] and r["credits"]<=cap]
                if not matches or len(matches)==len(rows) or not any(r["credits"]>cap for r in rows) or not any(t not in r["offering_terms"] for r in rows):continue
                q=form(f"{ns} 중 {t}학기 편성이면서 {cap}학점 이하인 수업만 남겨 주세요.",f"남은 자리 하나에 {cap}학점까지 담을 수 있어요. {ns} 가운데 {t}학기 표에도 있는 후보는요?",f"{t}학기에 신청할 거고 한 과목당 {cap}학점이 상한이에요. {ns}에서 조건을 둘 다 통과하는 과목은?")
                o=pick(matches)
            elif op==1:
                minimum=rng.choice((2,3));matches=[r for r in rows if r["practical_hours"]==0 and r["theory_hours"]>=minimum]
                if not matches or len(matches)==3 or not any(r["practical_hours"] for r in rows):continue
                q=form(f"{ns} 중 이론 {minimum}시수 이상이면서 실기가 아예 없는 수업만 알려주세요.",f"요즘 실기는 못 들어요. 이론도 주 {minimum}시간 이상 듣고 싶은데 {ns} 가운데 어느 과목들이 맞을까요?",f"시간표 후보가 {ns}입니다. 실기 0, 이론 최소 {minimum}시수라는 조건으로 추려 줄래요?")
                o=pick(matches)
            elif op==2:
                a=rng.choice(rows);area=a["area"];ability=a["competency"];matches=[r for r in rows if (r["area"],r["competency"])==(area,ability)]
                if not any((r["area"]==area)!=(r["competency"]==ability) for r in rows):continue
                q=form(f"{ns} 중 {area} 영역과 {ability} 핵심역량을 한꺼번에 채우는 과목은요?",f"상담표에 {area}와 {ability}를 같이 써야 해요. {ns} 가운데 두 칸이 모두 일치하는 수업만 찾아주세요.",f"희망 영역은 {area}, 희망 핵심역량은 {ability}예요. {ns} 중 어느 걸 골라야 둘 다 맞나요?")
                o=pick(matches)
            elif op==3:
                matches=[r for r in rows if set(r["offering_terms"])=={"1","2"}]
                if not matches or len(matches)==3:continue
                q=form(f"{ns} 중 봄에 못 들으면 가을로 옮겨도 되는 과목만 표에서 추려주세요. 양 학기 편성 기준이에요.",f"아직 휴학할 학기를 못 정했어요. {ns} 중 1학기든 2학기든 편성표에 나오는 후보만요.",f"{ns}를 보고 있어요. 봄하고 가을 양쪽 모두 편성되는 수업은 어떤 건가요?")
                o=pick(matches)
            elif op==4:
                cr=sum(r["credits"] for r in rows);hours=sum(r["theory_hours"]+r["practical_hours"] for r in rows)
                if cr==hours:continue
                q=form(f"{ns} 두 수업을 같이 담으면 취득학점 합계와 주당 수업시간 합계가 각각 얼마예요?",f"시간표에 {ns}를 추가할 건데 두 과목 전체가 몇 학점이고 이론·실기 합쳐 일주일에 몇 시수죠?",f"장학 서류에는 학점, 근무지에는 주당 수업시수를 내야 해요. {ns} 두 과목의 합계를 각각 적어주세요.")
                o=dict(type="pairnum",values=[[cr,"학점"],[hours,"시수"]])
            elif op==5:
                used=sum(r["practical_hours"] for r in rows)
                if not used:continue
                cap=rng.randrange(max(used,4),max(used,4)+6)
                q=form(f"실기는 주 {cap}시수까지 가능해요. {ns}를 함께 들으면 실기 시간은 몇 시수 더 남죠?",f"{ns}를 넣은 뒤 실습 시간을 더 잡으려고요. 주당 실기 예산 {cap}시간에서 남은 시간만 알려주세요.",f"실기에 쓸 수 있는 시간이 {cap}시수인데 {ns}를 선택했어요. 주당 실기 여유가 얼마죠?")
                o=value(cap-used,"시수")
            elif op==6:
                ix=rng.randrange(3);omit=names[ix]
                q=form(f"제 장바구니는 {ns}예요. 여기서 {omit}만 취소하고 나머지를 들으면 몇 학점 남아요?",f"{ns} 세 과목 중 {omit}만 빼려고요. 유지하는 수업의 학점 합계는요?",f"{ns}로 계획서를 냈는데 {omit}는 철회했어요. 최종적으로 남는 과목들의 취득학점 합이 궁금해요.")
                o=value(sum(r["credits"] for i,r in enumerate(rows) if i!=ix),"학점")
            elif op==7:
                areas=list(dict.fromkeys(r["area"] for r in rows))
                if len(areas)!=2:continue
                q=form(f"{ns}를 모두 들을 때 균형교양에서 겹치는 영역을 한 번만 세면 어떤 영역들이 남아요?",f"영역별로 한 칸씩 체크 중입니다. {ns} 이 세 과목으로 체크할 영역 이름만 중복 없이 보여주세요.",f"{ns}의 영역을 묶어서 적으려고요. 같은 영역을 합치면 어떤 균형교양 영역을 이수하게 돼요?")
                o=dict(type="areas",include=areas)
            elif op==8:
                codes2=" / ".join(r["course_code"] for r in rows)
                q=form(f"수강신청 내역에 {codes2} 두 번호만 남았어요. 이 순서대로 각각 어느 강의인지 찾아주세요.",f"서류에 {codes2}가 찍혔는데 각 번호에 해당하는 한글 과목명 두 개가 필요해요.",f"학수코드 두 개가 헷갈려요. {codes2} 각각 무슨 과목인지 번호 순서대로 불러주세요.")
                o=dict(type="map",pairs=[[r["course_code"],r["course_name"]] for r in rows])
            elif op==9:
                a=rows[0];diff=a["theory_hours"]+a["practical_hours"]-a["credits"]
                if (diff!=0)!=(size%3!=0) or diff<0:continue
                q=form(f"{ns}는 시간표에 잡히는 주당 시수가 취득학점 숫자보다 얼마나 큰가요? 같으면 0으로요.",f"{ns}의 이론과 실기를 합친 뒤 학점을 빼면 주당 몇 시간이 더 드나요?",f"학점만 보고 잡은 시간보다 {ns} 실제 주당 수업시수가 얼마나 더 긴지 차이만 알고 싶어요.")
                o=value(diff,"시수")
            elif op in (10,11,17):
                states=[ledger.get(r["course_code"],("미기재",0,"")) for r in rows]
                if op==10:
                    q=form(f"제 성적표에서 {ns} 이 두 과목만 묶으면 실제 인정학점 소계가 몇 학점이에요?",f"올린 엑셀에서 {ns} 두 줄에 해당하는 인정학점만 합산해 주세요. 없는 줄은 0이에요.",f"{ns}만 따로 정산하고 싶어요. 첨부한 파일 기준으로 둘을 합쳐 몇 학점을 취득했죠?")
                    o=value(sum(credit for state,credit,_ in states if state=="인정"),"학점")
                elif op==11:
                    q=form(f"{ns} 두 과목을 제 성적표에서 각각 인정, 제외, 미기재 중 어디에 체크하면 돼요?",f"파일 확인 부탁해요. {ns} 각각 인정된 건지, 줄은 있지만 제외인지, 아예 없는지 알려주세요.",f"인정 여부를 두 칸에 따로 쓰려고 해요. {ns} 각각 제 엑셀에서 어떤 상태인가요?")
                    o=dict(type="states",pairs=[[n,s[0]] for n,s in zip(names,states)])
                else:
                    q=form(f"첨부 성적표에서 {ns} 중 실제로 인정된 수업이 몇 과목이에요? 학점 합계는 필요 없어요.",f"{ns} 세 수업에 대해 제 파일에서 이수 인정된 과목 수만 세 주세요.",f"이수한 수업 개수를 적는 칸인데요. {ns} 가운데 제 엑셀상 몇 개가 인정됐나요?")
                    o=value(sum(s[0]=="인정" for s in states),"과목")
            elif op==12:
                a=rows[0]
                if not a["category"].endswith("교양") or a["credits"]<2:continue
                old=rng.randrange(38,45);policy=[1];delta=max(0,min(42-old,a["credits"]))
                q=form(f"26학번 컴공이고 교양을 이미 {old}학점 이수했어요. {ns}를 처음 더 들으면 졸업학점에 새로 반영되는 교양은 몇 학점이죠?",f"컴공 2026학번입니다. 교양만 {old}학점인데 {ns}를 추가 이수할 때 교양 상한 안에서 추가 산입되는 학점은요?",f"제 교양 취득이 {old}학점이에요. 26 컴공에서 {ns}를 새로 들으면 이번 과목 중 졸업소요학점으로 몇 학점을 더 쓸 수 있나요?")
                o=value(delta,"학점")
            elif op==13:
                year=rng.randrange(2002,2025);component=rng.choice(("교양","전공필수","전공선택"))
                threshold={"교양":26,"전공필수":15 if year<=2010 else 21,"전공선택":48 if year<=2020 else 57}[component]
                earned=threshold-rng.randrange(1,12);policy=[19]
                q=form(f"{year}학년도 적용자예요. 경과조치 표의 {component} 기본 이수학점 기준으로 지금 {earned}학점이면 몇 학점 부족한가요? 괄호 밖 수치 기준이에요.",f"졸업 상담 전 검산 중이에요. {year} 과정의 {component}을 {earned}학점 채웠을 때 경과조치 본표 기준 남은 학점만 계산해주세요.",f"{year} 교육과정에서 {component}을 {earned}학점 들었어요. 19쪽 소급표의 괄호 밖 기준까지 얼마나 더 들어야 해요?")
                o=value(threshold-earned,"학점")
            elif op==14:
                exam,threshold=rng.choice((("TOEIC",700),("TOEIC Speaking",130),("TOEFL iBT",79),("New TEPS",264),("구 TEPS",494),("G-TELP Level 2",65),("G-TELP Level 3",85),("FLEX",630)))
                delta=rng.randrange(1,10)*(10 if exam=="TOEIC Speaking" else 5 if exam=="TOEIC" else 1)
                score=threshold-delta;step=(10 if exam=="TOEIC Speaking" else 5 if exam=="TOEIC" else 1)
                gain=rng.randint(1,min(5,delta//step+1))*step;policy=[1]
                q=form(f"대학영어 면제를 준비해요. {exam} 모의점수가 {score}점이고 다음에 {gain}점 더 받는다면 그래도 기준까지 몇 점 부족해요?",f"{exam} {score}점에서 {gain}점 올리는 걸 목표로 잡았어요. 그 목표를 달성한 뒤 글로벌의사소통 면제선까지 남는 점수는요?",f"지금 모의 {exam}가 {score}점이에요. 실제 시험에서 여기보다 {gain}점 높게 나오면 대학영어 면제까지 더 필요한 점수만 알려주세요.")
                o=value(max(0,threshold-score-gain),"점")
            elif op==15:
                earned=rng.randrange(22,79);track=rng.choice(("복수전공","연계전공","융합전공"));policy=[16]
                q=form(f"26학번 컴공 전공으로 {earned}학점을 인정받았어요. 단일전공 유지와 {track} 선택 시 각각 전공 총량까지 몇 학점씩 더 필요하죠?",f"컴공 2026학번이고 전공 소계가 {earned}학점입니다. 단일전공과 {track}을 놓고 전공 합계 부족분만 순서대로 비교해주세요.",f"전공으로 인정된 게 {earned}학점인데 26 컴공 단일전공일 때와 {track}일 때 남는 전공학점이 각각 어떻게 돼요? 합계 기준이요.")
                o=dict(type="tracks",pairs=[["단일전공",max(0,78-earned)],[track,max(0,45-earned)]])
            else:
                q=form(f"포트폴리오에 {ns}를 적으려고요. 두 과목 각각 주 전공능력 칸에는 뭘 적어요?",f"{ns} 두 수업을 전공능력별로 분류해야 해요. 포트폴리오용으로 각 과목의 주 전공능력만 짝지어 주세요.",f"내 수강목록 {ns} 옆에 주 전공능력 이름을 하나씩 쓰면 뭐가 맞죠?")
                o=dict(type="map",pairs=[[r["course_name"],r["major_ability_main"]] for r in rows])
            conditions={13:lambda:(year,component,earned),14:lambda:(exam,score,gain),15:lambda:(track,earned),12:lambda:(old,)}
            key=(op,tuple(sorted(refs)),f,conditions[op]() if op in conditions else ())
            if key in seen or any(x["question"]==q for x in cases):continue
            seen.add(key);pg=sorted(set(policy)|{r["excerpt_page"] for r in rows})
            refs+=["pdf19:curriculum:2026:page:"+format(p,"02") for p in policy]
            case=dict(id=f"CL-{op+1:02}-{size+1:02}",group=GROUPS[op],operation=GROUPS[op],question=q,
                      pages=pg,source_ids=refs,check_fields=FIELDS[op],answer={},oracle=o,gold=describe(o))
            if f:case["fixture"]=f
            cases.append(case);size+=1
    return cases


def describe(o):
    typ=o["type"]
    if typ=="number":return f"{o['amount']}{o['unit']}."
    if typ=="selection" or typ=="areas":return ", ".join(o["include"])+"."
    if typ=="pairnum":return ", ".join(str(v)+s for v,s in o["values"])+"."
    return " / ".join(f"{k} → {v}"+("학점" if typ=="tracks" else "") for k,v in o["pairs"])+"."
