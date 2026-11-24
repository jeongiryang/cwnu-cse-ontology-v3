from collections import Counter, defaultdict
from dataclasses import dataclass
from itertools import combinations
import re

from evaluation.audit_split.source_bank import norm
from .reference import RNG, compact


def label(s):
    return " ".join(s.strip().split())


def distribute(groups, n):
    depts = sorted(groups)
    RNG.shuffle(depts)
    for values in groups.values():
        RNG.shuffle(values)
    i = 0
    while i < n:
        used = i
        for dep in depts:
            if groups[dep] and i < n:
                yield dep, groups[dep].pop()
                i += 1
        if used == i:
            raise ValueError(f"Insufficient distinct sources for {n} examples ({used})")


@dataclass
class Course:
    dep: str
    code: str
    name: str
    credit: int
    theory: int
    practice: int
    refs: tuple


def collect(source, bank):
    courses = defaultdict(list)
    links, totals, offerings, tracks = (defaultdict(list) for _ in range(4))
    for (n,j), cells in sorted(source.tables.items()):
        if not 78 <= n < 472:
            continue
        dep = source.department(n)
        g = {(r,c): label(value) for (r,c),(_,_,value) in cells.items()}
        heads = {compact(v): c for (r,c),v in g.items() if r == 0 and v}
        rows = sorted({r for r,c in g if r})
        def ref(r,*cols):
            return tuple((n,j,r,c) for c in cols)
        if {"학수번호","과목명","학점/시수","영문명"} <= heads.keys():
            codecol, namecol, credit = (heads[k] for k in ("학수번호","과목명","학점/시수"))
            if [compact(g.get((1,c),"")) for c in (credit,credit+1,credit+2)] != ["학점","이론","실기"]:
                continue
            for r in rows:
                code = compact(g.get((r,codecol),""))
                name = g.get((r,namecol),"").strip("※* ")
                nums = [g.get((r,c),"") for c in (credit,credit+1,credit+2)]
                if not re.fullmatch(r"[A-Z]{3}[0-9]{4}",code) or len(norm(name))<3 or not all(re.fullmatch(r"\d{1,2}",v) for v in nums):
                    continue
                if norm(code) in bank.text or norm(name) in bank.text:
                    continue
                courses[dep].append(Course(dep,code,name,*map(int,nums),ref(r,codecol,namecol,credit,credit+1,credit+2)))
        elif "학과전공능력대학핵심역량" in heads and "연계성높음" in norm(source.pages[n]["text"]):
            for r in rows:
                axis = g.get((r,0),"")
                if not axis or len(axis)>30:
                    continue
                for a,b in combinations(sorted(c for rr,c in g if rr==0 and c and g[rr,c]),2):
                    marks = [g.get((r,c)) for c in (a,b)]
                    if any(v not in ("◉","〇","○","") for v in marks):
                        continue
                    if marks[0]==marks[1]:
                        continue
                    links[dep].append((axis,g[0,a],g[0,b],*marks,ref(0,a,b)+ref(r,0,a,b)))
        elif "전공능력기반" in heads and compact(g.get((1,0),""))=="전공과목(학점)":
            items=[]
            for c in sorted(c for rr,c in g if rr==0 and c and compact(g[rr,c]) not in ("합계","계","총계")):
                m = re.fullmatch(r"(\d+)\((\d+)\)",compact(g.get((1,c),"")))
                if m and g[0,c]:
                    items.append((g[0,c],int(m[1]),int(m[2]),ref(0,c)+ref(1,c)))
            totals[dep].extend(combinations(items,2))
        elif {"1학기","2학기","1,2학기","계절수업","합계"} <= heads.keys() and compact(g.get((1,0),""))=="개설과목수":
            cols = [heads[k] for k in ("1학기","2학기","1,2학기","계절수업","합계")]
            s = [g.get((1,c),"") for c in cols]
            if all(re.fullmatch(r"\d+",v) for v in s):
                vals = tuple(map(int,s))
                if sum(vals[:4])==vals[4] and vals[4]>0:
                    offerings[dep].append((vals, ref(0,*cols)+ref(1,0,*cols)))
        elif {"학과","이수유형","졸업학점","졸업잔여학점"} <= heads.keys() and compact(g.get((1,6),""))=="계":
            rem= heads["졸업잔여학점"];total=heads["졸업학점"]
            if compact(g.get((1,rem-1),""))!="계":
                continue
            selected={}
            for r in rows:
                typ=compact(g.get((r,heads["이수유형"]),""))
                if typ not in ("단일전공","복수전공"):continue
                cols=(6,rem-1,rem,total)
                vals=[compact(g.get((r,c),"")) for c in cols]
                if all(re.fullmatch(r"\d{1,3}",v) for v in vals):
                    values=tuple(map(int,vals))
                    if sum(values[:3])==values[3]:
                        selected[typ]=(values,ref(r,heads["이수유형"],*cols))
            if len(selected)==2:
                tracks[dep].append((selected["단일전공"],selected["복수전공"]))
    for dep, pool in courses.items():
        codes=Counter(v.code for v in pool); names=Counter(norm(v.name) for v in pool)
        courses[dep]=[v for v in pool if codes[v.code]==names[norm(v.name)]==1 and max(v.credit,v.theory,v.practice)<=12]
    return courses,links,totals,offerings,tracks


def course_questions(bank, courses):
    # A follow-up refers to the earlier course; its second course is new information.
    pairs = defaultdict(list)
    for dep,rows in courses.items():
        RNG.shuffle(rows)
        for _ in range(min(len(rows)//3, 8)):
            pairs[dep].append((rows.pop(),rows.pop()))
    for i,(dep,(a,b)) in enumerate(distribute(pairs,120)):
        primer = [f"저 {dep}예요. 이번 상담에서 {a.name}({a.code})을 기준 과목으로 삼을게요. 이론 시수를 먼저 알려 주세요.",
                  f"{dep}에서 실습 과목을 찾는 중이에요. {a.code}가 무슨 과목인지 먼저 확인해 줘요.",
                  f"교환학점 양식 작성 중인데 {dep}의 {a.name}부터 찾아 주세요. 편성 학점이 얼마예요?"][i%3]
        choices=[
            (f"그 수업 대신 {b.name}를 넣으면 실기 시수가 얼마에서 얼마로 바뀌죠?",f"{a.name} 실기 {a.practice}시수에서 {b.name} 실기 {b.practice}시수로 바뀐다."),
            (f"비교 대상은 {b.code}예요. 앞 수업이랑 이 수업을 하나씩 신청하는 안의 이론 시수와 실기 시수 합을 따로 적어 줄래요?",f"이론 합계 {a.theory+b.theory}시수, 실기 합계 {a.practice+b.practice}시수."),
            (f"교체 후 과목은 {b.name}예요. 제가 앞서 말한 과목과 새 과목의 인정 예정 학점을 각각 적으면 되나요? 편람 학점으로요.",f"{a.name} 편성 {a.credit}학점, {b.name} 편성 {b.credit}학점."),
            (f"아까 그거까지 두 과목이에요. {b.code}까지 합쳐서 수업 시수와 이수 학점을 다른 칸에 적으면 각각 몇이죠?",f"두 과목 이론·실기 합계 {a.theory+a.practice+b.theory+b.practice}시수, 편성학점 합 {a.credit+b.credit}학점."),
            (f"{b.name}를 옆에 놓고 실기 있는 것만 표시하려고요. 앞서 말한 수업이랑 이번 수업 각각에 표시가 들어가요?",f"{a.name} 실기 {a.practice}시수, {b.name} 실기 {b.practice}시수. 실기 시수가 0보다 큰 과목에만 표시."),
            (f"추가 후보 {b.code}까지 두 개를 시간표에 넣었어요. 앞 과목만 빼면 이론 시수는 얼마나 빠지고 얼마나 남죠?",f"{a.theory}시수가 빠져 {b.theory}시수가 남는다.")]
        q,answer=choices[i%len(choices)]
        bank.add("후속 대화",["비교 대상 변경",a.code,b.code],q,answer,a.refs+b.refs,primer=primer)
    for i,(dep,a) in enumerate(distribute(courses,255)):
        if i>=230:
            options=[
                ("지금 남은 자리까지 확인해서 신청 여부를 정하고 싶어요","실시간 잔여석은 수강신청 시스템 확인"),
                ("담당 교수님이 오늘 올린 실습실 변경 호수도 알려 주세요","현재 실습실·변경 공지는 강의 공지 확인"),
                ("이 수업이 이번 주 폐강 확정인지도 봐 주세요","이번 주 폐강 확정은 실시간 공지 확인"),
                ("내 대기번호가 몇 번인지도 여기서 보이나요","개인 대기순번은 수강신청 시스템 확인"),
                ("친구가 속한 실제 분반 명단도 필요해요","타인의 분반 명단은 안내할 수 없음"),
                ("내 휴대폰에 수강신청 알림이 왔는지도 확인하고 싶어요","개인 알림 수신 여부는 직접 확인"),
                ("실습 재료비 결제 승인 내역도 가져올 수 있죠","개인 결제 승인 내역은 확인할 수 없음")]
            extra,limit=options[i%len(options)]
            q=f"{dep}의 {a.name}({a.code})에서 실기가 몇 시수인지요. {extra}."
            bank.add("판정 범위와 확인 질문",["편람과 실시간 정보",a.code],q,f"편람상 실기 {a.practice}시수. {limit}.",a.refs)
            continue
        q,a0=[
          (f"{dep} {a.name}은 학점만 보고 시간을 잡으면 될까요? 이론·실기 시수랑 편성학점을 따로 옮겨 쓰고 싶어요.",f"이론 {a.theory}, 실기 {a.practice}시수. 편성 {a.credit}학점."),
          (f"{dep}에서 {a.code} 신청하려는데 실기 없이 이론으로만 구성된 수업인지, 표의 두 시수 기준으로 확인해 줘요.",f"이론 {a.theory}, 실기 {a.practice}시수. "+("이론만 있다." if a.theory>0 and a.practice==0 else "이론으로만 구성된 과목이 아니다.")),
          (f"{dep} {a.name} 교류 서류에 실제 수업 시수 합계를 묻네요. 이론과 실기를 더한 수치와 편람 학점은요?",f"이론·실기 합계 {a.theory+a.practice}시수, 편성 {a.credit}학점."),
          (f"{dep}의 {a.code}에서 실기에 해당하는 숫자는 학점 옆 두 칸 중 어느 값인가요? 이론 숫자도 같이 부탁해요.",f"실기 {a.practice}시수, 이론 {a.theory}시수."),
          (f"{dep} 『{a.name}』을 듣는다면 실기 수업량이 이론보다 많은가요, 적은가요? 같을 수도 있어서 수치로 봐 주세요.",f"실기 {a.practice}시수, 이론 {a.theory}시수. 실기가 "+("더 많다." if a.practice>a.theory else "더 적다." if a.practice<a.theory else "이론과 같다.")),
          (f"{dep} {a.code}가 몇 학점인지 적었는데 제 서류엔 실기 시수도 필수래요. 이 두 칸에 들어가는 숫자를 순서대로 알려줘요.",f"{a.credit}학점과 실기 {a.practice}시수."),
          (f"{dep} {a.name}의 이론 시간만 먼저 배정했어요. 전체 시수 중 남은 실기가 얼마고 전체가 몇 시수인지 계산해 주세요.",f"남은 실기 {a.practice}시수, 이론·실기 전체 {a.theory+a.practice}시수."),
          (f"{dep}의 {a.code} 이수 계획을 한 줄로 적으려는데, 이름이랑 강의식 이론 시수만 확인해 줄래요?",f"{a.name}, 이론 {a.theory}시수.")][i%8]
        bank.add("강의·실기 시간표",["수업 구성",dep,a.code],q,a0,a.refs)


def department_questions(bank, links, totals, offerings, tracks):
    marks={"◉":"높음","〇":"적음","○":"적음","":"없음"}
    for i,(dep,(axis,a,b,x,y,refs)) in enumerate(distribute(links,150)):
        loc=f"{dep} 편람 원본 {refs[0][0]}쪽" if i%4==0 else dep
        qs=[f"{loc} 포트폴리오에 '{axis}' 항목을 채우고 있어요. '{a}'와 '{b}'는 연계 정도가 각각 어떻게 표시돼요?",
            f"{loc}에서 '{axis}'에 맞춰 '{a}'나 '{b}'를 골라 설명하려고요. 둘 중 표에서 더 강하게 연결된 쪽이 어디죠? 두 수준을 알려주세요.",
            f"{loc} 전공능력 표를 읽다가 헷갈렸어요. '{b}'와 '{a}'를 '{axis}' 행에서 본다면 각각 높음·적음·없음 중 어느 건가요?"]
        bank.add("전공능력과 핵심역량",["역량 연결",refs],qs[i%3],f"{axis} 행에서 {a}는 연계성 {marks[x]}, {b}는 {marks[y]}.",refs,anchors=[(refs[0][0],"연계성 높음")])
    for i,(dep,(a,b)) in enumerate(distribute(totals,110)):
        na,sa,ha,ra=a;nb,sb,hb,rb=b
        q,v=[
          (f"{dep}의 전공능력별 편성표에서 '{na}'는 몇 과목이고 '{nb}'는 몇 학점 규모인가요? 개인 졸업요건 말고 편성 규모를 보고 있어요.",f"{na} {sa}과목, {nb} {hb}학점."),
          (f"{dep} 설명회 자료에서 '{na}'와 '{nb}'로 분류된 전공과목 수를 합치면 몇인가요? 두 묶음의 편성학점 합도 필요해요.",f"총 {sa+sb}과목, {ha+hb}학점."),
          (f"{dep}에서 '{na}'랑 '{nb}' 중 편성학점이 어느 쪽이 얼마나 더 많은지 봐 줄래요?",f"{na} {ha}학점, {nb} {hb}학점. 차이 {abs(ha-hb)}학점."),
          (f"{dep} 전공능력별 과목수(학점) 표의 '{na}'와 '{nb}' 숫자를 그대로 풀어 읽어줄래요? 괄호 안팎이 헷갈려요.",f"{na} {sa}과목({ha}학점), {nb} {sb}과목({hb}학점).")][i%4]
        bank.add("능력별 전공 편성 규모",["편성 규모",ra,rb],q,v,ra+rb)
    simple={dep:[(v,part) for part in (0,1) for v in items] for dep,items in offerings.items() if len(items)==1}
    for dep,((v,refs),part) in distribute(simple,80):
        a,b,both,summer,total=v
        if part==0:
            q=f"{dep} 전공 개설현황에서 ‘1,2학기’ 칸과 ‘계절수업’ 칸만 따로 보면 몇 과목씩인가요? 학기별 편성 과목 수를 보는 중이에요."
            ans=f"1,2학기 {both}과목, 계절수업 {summer}과목."
        else:
            q=f"{dep} 개설현황에서 순수 ‘1학기’와 ‘2학기’ 칸의 과목 수 차이는 몇이고 전체 개설 과목수는 몇이에요? 양 학기 칸은 따로 두고요."
            ans=f"1학기 {a}, 2학기 {b}과목으로 차이 {abs(a-b)}과목. 표의 전체 {total}과목."
        bank.add("학기별 개설 현황",["개설현황",dep,refs[0][0],part],q,ans,refs)
    simple={dep:[(v,part) for part in (0,1) for v in items] for dep,items in tracks.items() if len(items)==1}
    for dep,((a,b),part) in distribute(simple,60):
        (ga,ma,ra,ta),refs=a;(gb,mb,rb,tb),other=b
        if part==0:
            q=f"26학번 {dep} 주전공에서 단일전공 계획을 복수전공 계획으로 바꾸면 학점구조표의 주전공 계와 졸업 잔여 칸은 각각 얼마에서 얼마가 되나요?"
            ans=f"단일→복수전공 주전공 계 {ma}→{mb}학점, 졸업 잔여 {ra}→{rb}학점. 제1전공 표 기준."
        else:
            q=f"복수전공을 하는 {dep} 26학번이에요. 주전공 학점구조표의 교양 계와 주전공 계를 더한 값이 몇이고 표의 졸업학점까지 차이는 몇이에요?"
            ans=f"복수전공 행의 교양 {gb}+주전공 {mb}={gb+mb}학점, 졸업학점 {tb}까지 표상 차이 {tb-gb-mb}학점."
        bank.add("이수경로와 학사 규정",["학점구조 행 선택",dep,refs[0][0],part],q,ans,refs+other)
