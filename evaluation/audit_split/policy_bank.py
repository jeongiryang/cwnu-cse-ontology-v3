"""School-wide exceptions and program-specific rules. Physical page numbers are used throughout."""
from collections import defaultdict
import re
from .source_bank import RNG, cell, grid, norm


SCENARIOS = """13|자퇴 후 5년 만에 재입학해요. 교양 최소학점하고 영역별 의무를 둘 다 학과 마음대로 바꿀 수 있나요?|최소 이수학점은 이수해야 하며, 4년 경과 시 영역별 의무는 학과 신청으로 따로 정할 수 있다.
13|제적 뒤 재입학 학년을 나이로 정하나요? 예전에 듣던 교육과정 과목으로 돌아가고 싶으면 누가 신청해요?|제적 시점의 이수학점으로 재입학 학년을 정한다. 최초 입학년도 교육과정 과목 이수는 학과 신청으로 가능하다.
13|입학 뒤 교양 영역 필요학점이 줄었어요. 이때의 영역별 이수학점하고 학교가 개편한 이수교과목에는 각각 어느 기준을 적용해요?|교양 영역별 필요학점이 줄면 개편된 영역 기준 적용 가능. 이수교과목은 개편 교육과정을 적용한다.
13|법학과 교육과정 개편 회의에서 전공필수 편성 범위가 3~15라던데, 법학과에도 예외 없이 그 수치만 허용되나요?|통상 3~15학점이지만 법학과는 예외로 할 수 있다.
14|주간 일반 학생인데 마지막 정규학기는 온라인으로 12학점, 그 전 계절학기에는 12학점을 계획했어요. 두 학기의 원격 상한을 비교해 주세요.|졸업 최종학기 상한 없음. 일반 계절학기 9학점이며 12학점은 별도 승인 없이는 초과.
14|일반 학생이 9학점을 넘는 원격수업 승인을 받으려 해요. 창원 본교와 다른 캠퍼스의 승인권자가 같은 직책인가요?|본교 교학부총장, 캠퍼스는 캠퍼스부총장.
14|야간학과 학생과 졸업 전 일반 주간 학생이 같은 12학점 원격수업을 신청해요. 둘 다 학점 초과 승인이 필요한가요?|재직자·평생학습과정 운영학과(야간학과 포함)는 원격학점 상한 없음. 일반 학생은 9학점 초과 시 승인 필요.
14|서로 다른 학과가 동일과목으로 지정한 강의를 타 학과에서 먼저 들었어요. 우리 전공 인정 여부와 나중에 양쪽을 들었을 때 성적 처리가 궁금해요.|타 학과 동일과목도 소속 학과 전공으로 인정. 중복 이수는 재수강으로 간주해 선이수 성적 삭제.
15|학수번호에서 처음 두 영문자와 그 뒤 한 글자는 같은 뜻인가요? 마지막 일련번호가 몇 자리인지도요.|처음 두 영문자는 학과·전공 구분, 다음 한 글자는 학부·대학원 구분, 끝 네 숫자는 과목 일련번호.
15|같은 이름 과목의 선후수를 1·2로 표시한 목록을 봤어요. 편람상 기본 표기와, 아라비아 숫자 허용 여부가 궁금해요.|Ⅰ·Ⅱ 등 로마자가 원칙이며 필요하면 1·2 등도 쓸 수 있다.
476|다른 학과 전공필수를 미리 들었는데 정식 복수전공자로 자동 등록된 건가요? 학과장 추천만 받으면 선발은 생략하나요?|지정 기간에 신청하고 선발되어야 한다. 과목 선이수나 학과장 추천만으로 자동 이수자가 되지 않는다.
476|복수전공을 포기하고 주전공도 함께 포기한 뒤 자유전공으로 남을 수 있나요? 이미 들은 복수전공 과목은 통상 어디로 가요?|제1전공은 포기 불가. 복수전공 포기 시 기이수 전공과목은 자유선택 인정.
476|복수전공에서 전필을 합쳐 많이 들으면 주전공 전필을 한 과목 빠뜨려도 다른 쪽 전필로 채워지나요?|두 전공의 전공필수를 각각 이수하고 각각의 최소전공학점도 충족해야 한다.
477|간호학과 부전공과 건축학전공 부전공 중 하나로 바꾸려는데 둘 중 가능한 게 있나요?|두 곳 모두 부전공 이수 불가 대상.
477|학과가 부전공 필수로 12학점을 묶어 제시하고 전공과목을 모두 18학점만 들으라고 하면 두 수치가 규정에 맞나요?|필수 지정은 9학점 이내, 부전공 이수는 21학점 이상이므로 두 수치 모두 맞지 않는다.
565|논문을 대체할 수 있는 학과라면 졸업 최종학기에 졸업논문 수강신청을 통째로 빼도 되나요? 수업연한 초과자 최소 수강신청도 궁금해요.|최종학기 졸업논문 수강신청 필요. 수업연한 초과자는 1학점 이상 수강신청.
565|졸업논문 대체기준이 입학 뒤 바뀌었어요. 입학년도 것과 2026년 것 둘 다 통과해야 대체가 되나요?|입학년도부터 2026학년도 사이에 해당하는 대체기준 중 어느 하나를 충족하면 된다.
565|사학과에서 졸업논문 대체시험 이름을 적어 달래요. 옆 행 철학과에도 같은 시험이 지정돼 있나요?|사학과와 철학과 모두 대체요건 표에 해당사항 없음. 이를 논문 자체 면제로 단정할 수 없다.
565|독문과와 불문과 학생이 어학자격으로 졸업논문을 대체하려고 해요. 두 학과의 시험명·단계가 각각 어떻게 적혀 있나요?|독어독문학과 독일어능력시험 B1 이상, 불어불문학과 불어능력시험 DELF A2 이상.
565|일문과 논문 대체로 JPT 690점을 냈어요. JPT 기준과, 표에 함께 실린 JLPT 급수 대안을 알려 주세요.|JPT 700점 이상이어서 690점은 10점 부족. JLPT 구 급수 2급(120점) 또는 신 급수 N2(100점).
565|국문과 학생인데 한자능력시험으로 논문을 대체할 때와 한국어능력시험 Tokl로 대체할 때 최소 등급이 같나요?|국가공인 한자능력시험 3급 이상, Tokl 3급 이상.
569|2026 영문과 주간 학생과 야간학과 학생인데 졸업인증제 적용을 같이 봐도 되나요? 야간학과는 면제목록에 있나요?|일반 주간 학생은 적용대상. 야간학과는 졸업인증 면제 대상에 명시됨.
569|2018학년도 적용 외국인 유학생과 2019학년도 적용 유학생이 같이 졸업해요. 글로벌의사소통 필수인증 적용 시점이 갈리나요?|2018학년도 이전 적용 유학생은 면제, 2019 입학자부터 필수 글로벌의사소통인증 적용.
569|2008 교육과정 적용자와 2011 신입학 학생이 복학했어요. 졸업인증제 적용 시작 학번과 2008학번 면제 여부는요?|2011 입학자부터 적용. 2002~2008 교육과정 적용자는 면제 대상.
570|국제처에서 영어 45시간과 다른 언어 45시간을 합쳤어요. 글로벌의사소통 인증의 비교과 90시간 방법을 만족했나요?|단일 외국어 교육과정 90시간 이상이어야 하므로 서로 다른 언어를 합산한 것으로는 충족하지 않는다.
570|외국인 학생이 TOPIK 3급에 선택인증을 세 분야 했어요. 편람 공통 기준에서 선택영역으로 필수 언어요건을 보충할 수 있나요?|필수인증만 적용하며 TOPIK 4급 이상이 필요하고 대체이수요건은 없다.
570|선택인증에서 인성, 사유, 비교과를 보고 있어요. 이 중 두 가지를 끝내면 필수인증도 같이 끝난 것으로 쳐요?|선택인증 다섯 분야 중 두 분야 이상과 별도로 필수인증을 충족해야 한다.
575|교직 자격 관련 법령으로 필수인 실습 하나와 창업교육만 들었어요. 두 종류로 산학협력인증을 신청해도 되나요?|별도 법령에 따라 전문자격을 요하는 현장실습은 불인정. 창업교육만으로는 두 종류가 되지 않는다.
575|캡스톤 하나와 창업 하나인데, 둘 모두 대학정보공시 인정 교과목이어야 하나요? 교과목 이름만으로 서류를 내려구요.|캡스톤디자인과 창업교육 모두 대학정보공시 인정 교과목에 한한다.
575|2022년에 들은 일반 현장실습과 2022년에 들은 표준현장실습은 산학협력인증에서 똑같은 시점 기준인가요?|일반 현장실습은 2021-2학기까지 이수분, 표준현장실습은 2022학년도부터 이수한 과목을 인정.
547|교직이 개설된 학과에 입학하면 교직과정이 자동 시작되나요? 첫 신청은 1학년 여름방학 전인가요?|1학년 2학기 말에 신청해 교직과정 이수예정자로 선발되어야 한다.
541|평생교육사 실습기관을 제가 임의로 골라도 되나요? 실습을 몇 주 잡아야 하는지도요.|학사지원과에서 실습기관 지정. 4주간 현장실습 포함."""


EXAMS = [("TOEIC",500,700),("TOEIC Speaking",80,130),("TOEFL iBT",56,79),
         ("New TEPS",195,264),("구 TEPS",370,494),("G-TELP Level 2",36,65),
         ("G-TELP Level 3",55,85),("영어 FLEX",530,630),("JPT",450,650)]


def policies(bank, pages):
    group="규정·예외 적용"
    start=len(bank.cases)
    for line in SCENARIOS.splitlines():
        page,q,ref=line.split("|")
        bank.add(group,"규정 적용",q,ref,[int(page)],[int(page),q[:18]])
    for exam,other,own in EXAMS:
        department = "일어일문학과" if exam=="JPT" else "영어영문학과"
        for score,which in ((other,"경계점"),(own-1,"자학과 경계 직전")):
            q=(f"졸업인증 서류에 {exam} {score}점을 적었어요. 2026학번 컴공 학생과 {department} 학생이 각자 해당 외국어 점수로 낸다면 "
               +("누구의 외국어 공인점수 기준에 닿나요?" if which=="경계점" else "각자 점수 기준이 얼마고 더 필요한 점수가 있나요?"))
            ans=f"컴공 타학과 기준 {other}점으로 충족. {department} 자학과 기준 {own}점으로 {own-score}점 부족. 해당 외국어 공인점수 경로에 관한 판정."
            bank.add(group,"언어 인증 비교",q,ans,[570],[exam,which])
    table=grid(pages[547]["tables"][0])
    for r,c in sorted(table):
        if c!=0 or not r: continue
        dep="".join(table[r,0].split());subject=cell(table.get((r,1),""))
        intake,slots=table.get((r,2),""),table.get((r,3),"")
        if not (dep.endswith(("과","부")) and intake.isdigit() and slots.isdigit() and subject not in ("-","")):continue
        q=f"편람 원본 547쪽에서 {dep} 교직과정의 입학정원을 선발인원으로 잘못 옮긴 것 같아요. 두 숫자와 표시과목을 바로잡아 주세요."
        bank.add(group,"교직 표 열 구분",q,f"입학정원 {intake}명, 교직 선발 {slots}명, 표시과목 {subject}.",[547],["교직",dep,r])
    recs=[]
    for n in range(78,472):
        for ti,t in enumerate(pages[n]["tables"]):
            g=grid(t)
            if "".join(g.get((0,0),"").split())!="구분(영역)" or cell(g.get((0,5),""))!="이수학기":continue
            for r in sorted({r for r,c in g if r>0}):
                code,name,credit,hours,term=(cell(g.get((r,c),"")) for c in (1,2,3,4,5))
                if not re.fullmatch(r"[A-Z]{3}\d{4}",code) or not credit.isdigit() or not hours.isdigit() or not re.fullmatch(r"[1-6]-[12]",term):continue
                recs.append((n,ti,r,code,name,credit,hours,term))
    RNG.shuffle(recs)
    for i,(n,ti,r,code,name,credit,hours,term) in enumerate(recs[:35]):
        if i%2:
            q=f"원본 {n}쪽 학과지정교과목에서 {code}를 봤어요. 권장 학년·학기와 학점을 묶어서 확인해 주세요."
            ref=f"{name} {term[0]}학년 {term[2]}학기, {credit}학점."
        else:
            q=f"원본 {n}쪽 학과권장교과목 표의 {code}를 옮겨 적는데, 학점 말고 시수까지 필요해요. 과목명과 두 값을 알려 주세요."
            ref=f"{name}, {credit}학점, 시수 {hours}시간."
        bank.add(group,"학과지정·권장 표",q,ref,[n],[n,ti,r,code])
    # These rows explicitly enumerate each course in a named minor/interdisciplinary program.
    pools=defaultdict(list)
    for n in (479,480,483,484,485,486,487,488,491,492,493,498,499,500,501,502,*range(511,535)):
        source=pages[n];first=next((s for s in source["text"].splitlines()[:4] if "❚" in s),"")
        for ti,t in enumerate(source["tables"]):
            if n>=511:
                lower=source["tables"][ti-1]["y"][-1] if ti else 65
                titles=[match for _,y,line in source["lines"] if lower<y<t["y"][0]
                        and (match:=re.match(r"^(\d{1,2})\s+(.{2,})",line)) and "학점" not in line and "학수번호" not in line]
                if len(titles)!=1:continue
                num,head=titles[0].groups()
                name=re.split(r"\s+(?=[A-Z][a-z]{2,})",head,maxsplit=1)[0]
                program=f"마이크로디그리 {num}번 {name}"
            elif first:program=first.split("❚",1)[1].strip()
            else:continue
            g=grid(t)
            header={norm(v):c for (r,c),v in g.items() if r==0}
            fields=("학수번호","과목명","학점","개설학과")
            if not all(k in header for k in fields):continue
            for row in sorted({r for r,c in g if r>=1}):
                cols=[g.get((row,header[k]),"").strip().splitlines() for k in fields]
                if len({len(v) for v in cols})!=1:continue
                kinds=g.get((row,0),"").splitlines()
                if len(kinds)==1:kinds*=len(cols[0])
                if len(kinds)!=len(cols[0]):continue
                for ind,(code,name,credit,dept) in enumerate(zip(*cols)):
                    kind=cell(kinds[ind])
                    if kind not in ("필수","선택","전공필수","전공선택"):continue
                    if not re.fullmatch(r"[A-Z]{3}\d{4}",code) or not credit.isdigit() or int(credit)>8:continue
                    if not name.strip() or not dept.strip():continue
                    pools[program].append((n,ti,row,ind,kind,code,cell(name),int(credit),cell(dept)))
    for records in pools.values():RNG.shuffle(records)
    programs=sorted(pools);RNG.shuffle(programs)
    i=0
    while len(bank.cases)-start<200:
        eligible=[s for s in programs if len(pools[s])>=2]
        if not eligible:raise RuntimeError("Insufficient unambiguous program rows")
        program=eligible[i%len(eligible)]
        a,b=pools[program].pop(),pools[program].pop()
        if a[5]==b[5]:continue
        if i%4==0:
            q=f"{program} 이수표의 {a[5]}하고 {b[5]}가 필수인지 선택인지 서로 헷갈려요. 두 과목 구분을 알려줄래요?"
            ref=f"{a[6]}({a[5]}) {a[4]}, {b[6]}({b[5]}) {b[4]}. 해당 과정 이수구분."
        elif i%4==1:
            q=f"{program} 이수계획 상담인데 {a[5]}의 개설학과로 연락하려고 해요. {b[5]}도 같은 학과에서 개설하나요?"
            ref=f"{a[5]} 개설학과 {a[8]}, {b[5]} 개설학과 {b[8]}."
        elif i%4==2:
            q=f"{program} 학생입니다. {a[6]}와 {b[6]}를 한 번씩 채우면 이 과정 표에서 각각 어떤 구분이고 합쳐 몇 학점인가요?"
            ref=f"{a[6]} {a[4]}, {b[6]} {b[4]}, 합계 {a[7]+b[7]}학점."
        else:
            q=f"{program}에서 {a[5]}를 넣을 칸은 필수인지 선택인지, {b[5]}를 개설하는 소속은 어디인지 확인해 주세요."
            ref=f"{a[5]}는 {a[4]}, {b[5]}의 개설학과는 {b[8]}."
        bank.add(group,"다전공 편성·개설 적용 "+str(i%4),q,ref,[a[0],b[0]],[program,a[:4],b[:4]])
        i+=1
