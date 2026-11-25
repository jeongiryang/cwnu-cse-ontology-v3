"""Freeze independent PDF-derived question conditions; imported only by the evaluation tools."""
from collections import defaultdict
import hashlib
import json
from pathlib import Path
import random
import re

import pdfplumber
import pypdfium2

ROOT=Path(__file__).resolve().parents[2]
DIR=Path(__file__).resolve().parent
SOURCE=ROOT/"sources/curriculum-2026-full.pdf"
CLEAN=lambda s:re.sub(r"\s+","",s or "")
DISPLAY=lambda s:" ".join((s or "").split())
MANUAL=[
("교육과정 개요","편람 표지에서 말하는 2026 교육과정의 대상 캠퍼스는 어디예요?","국립창원대학교 창원캠퍼스 학부 교육과정이다.",1),
("교육과정 개요","전체 PDF 2쪽의 수정 이력에서 어느 트랙의 어떤 전공필수 숫자를 삭제했죠?","토목환경화공융합공학부 토목공학트랙, 2015~2019 전공필수 45를 삭제했다.",2),
("교육과정 개요","대학 인재상 세 가지를 장학금 지원서에 쓰고 싶은데 편람 표현이 어떻게 되나요?","주체적 창조인, 실용적 전문인, 소통적 감성인.",11),
("교육과정 개요","교육과정 편성 절차 그림에서 전공 개편안을 내는 곳과 심의하는 위원회는 각각 어디인가요?","전공 개편안은 학과(전공)가 제출하고 전공교육위원회가 심의한다.",14),
("교양 교육과정","전체 편람의 교양 교육목적에서 어떤 인재를 양성한다고 적었나요?","인간과 세계에 대한 보편적 지식과 창의적 사고로 다양화하는 시대에 능동적으로 대처하고 공동체 삶에 기여하는 미래지향적 인재.",31),
("자율전공학부","사림아너스학부에 들어가서 2학년 때 컴퓨터공학과로 배정받을 수 있는지 궁금해요.","컴퓨터공학과는 사림아너스학부 선택 불가 학과에 들어간다.",50),
("자율전공학부","사림아너스학부에서 특수교육과나 유아교육과 중 하나를 고를 수 있나요?","두 학과 모두 선택 불가이다.",50),
("자율전공학부","사림아너스학부의 예술대학 선택 제한에 적힌 네 학과가 어디예요?","음악과, 미술학과, 산업디자인학과, 무용학과.",50),
("다전공","복수전공 신청 전에 학기 수만 채우면 되나요? 학점과 추천도 있어야 하는지요.","2개 학기 이상 이수하고 1학년 수료학점 이상 취득하며 소속 학과(부)장 추천이 필요하다.",476),
("다전공","편입한 뒤 복수전공 신청하려는데 편람상 가능한가요?","편입생은 복수전공 불가.",476),
("다전공","제2전공에서도 졸업논문을 써야 해요? 복수전공 신청을 고민 중입니다.","제1전공 졸업논문 평가 합격이 필요하고 제2전공 졸업논문은 면제.",476),
("다전공","복수전공 신청을 2026년에 했다면 중복 인정된 9학점을 졸업 총학점에도 두 번 넣을 수 있어요?","전공 학점 각각 9학점까지 중복 인정할 수 있지만 졸업학점에는 이중 산입하지 않는다.",476),
("다전공","전체 편람에서 부전공 신청 자격으로 몇 학기 이수를 요구하나요?","1학년 과정 2개 학기 이수.",477),
("다전공","전체 편람의 부전공학과 필수과목 지정 한도와 부전공 이수학점 최소값을 함께 알려줘요.","학과별 필수 지정은 9학점 이내, 부전공 전공과목은 21학점 이상.",477),
("선택 이수 과정","평생교육사 2급은 전공이 달라도 학부 재학생이면 들을 수 있나요? 평균 점수 조건도 있나요?","전 학과 재학생이 대상이고 평생교육 관련 과목 평균 80점 이상.",541),
("선택 이수 과정","평생교육사 2급에 필요한 필수·선택 과목 수와 총 이수학점은 각각 얼마예요?","필수 5과목, 선택 5과목 이상, 총 30학점 이상.",541),
("선택 이수 과정","평생교육사 실습 일정을 세우려는데 몇 주에 몇 학점이고 언제 하나요?","4주, 3학점이며 동·하계방학에 실시한다.",541),
("선택 이수 과정","평생교육사 실습기관은 제가 마음대로 고르나요? 편람에 담당 부서가 있나요?","학사지원과에서 실습기관을 지정한다.",541),
("선택 이수 과정","사회복지사 2급 과정에서 필수로 분류된 과목은 몇 개인가요?","필수 10과목.",542),
("교직 과정","교직 과목을 수강하기만 하면 교직이수예정자가 되는 건가요?","교직과정 이수신청 후 교직과정 이수예정자로 선발되어야 한다.",547),
("졸업","전체 편람의 졸업 요건에서 학점 외에 통과해야 하는 두 가지가 뭔가요?","졸업논문과 졸업인증제.",565),
("졸업","창원캠퍼스 졸업인증제에서 외국인 유학생도 선택인증 두 분야를 채워야 합니까?","외국인 유학생은 필수인증인 글로벌의사소통인증만 적용.",570),
("졸업","산학협력인증에 현장실습을 쓸 때 2022학년도부터 어떤 실습이어야 하나요?","2022학년도부터 표준현장실습 이수에 한해 인정한다.",575),
("졸업","학점을 모두 이수한 상태인데 수업연한을 넘겨 졸업논문을 신청하면 최소 몇 학점을 신청해야 하나요? 원본 PDF 565쪽 기준이요.","졸업 최종학기 졸업논문을 신청하고 수업연한 초과자는 1학점 이상 수강 신청해야 한다.",565),
]


def scalar_credit(value):
    tokens=(value or "").split()
    return int(tokens[0]) if tokens and len(set(tokens))==1 and tokens[0].isdigit() else None


def course_columns(header):
    labels=[s.replace("/","") for s in header]
    category=next((i for i,h in enumerate(labels) if h=="이수구분"),None)
    year=next((i for i,h in enumerate(labels) if h in ("학년","개설학년","이수학년")),None)
    term=next((i for i,h in enumerate(labels) if h in ("학기","개설학기","이수학기")),None)
    for i,h in enumerate(labels[:-1]):
        if h in ("개설학년학기","이수학년학기","학년학기","개설학기") and not labels[i+1]:
            year,term=i,i+1
            break
    if None not in (category,year,term):
        return category,year,term


def scan():
    catalog=defaultdict(list);tracks={};ambiguous=set();deps=[]
    with pdfplumber.open(SOURCE) as doc:
        for raw in (p.extract_text() for p in doc.pages[3:6]):
            for line in raw.splitlines():
                if "05/" in line:break
                hit=re.search(r"^(.*?)[·․]{2,}\s*(\d+)\s*$",line)
                if not hit:continue
                title=hit[1].strip();start=int(hit[2])+8
                if title.startswith(("▬","▣")):continue
                if 77<start<471:deps.append((start,title))
        pflat=pypdfium2.PdfDocument(str(SOURCE))
        for i,(start,dep) in enumerate(deps):
            if dep=="컴퓨터공학과":continue
            end=deps[i+1][0] if i+1<len(deps) else 472
            for n in range(start,end):
                p=doc.pages[n-1]
                page_text=CLEAN(pflat[n-1].get_textpage().get_text_bounded())
                for t in p.extract_tables():
                    if not t:continue
                    h=[CLEAN(v) for v in t[0]]
                    if "학수번호" in h and "과목명" in h and "영문명" in h and len(h)>=12:
                        k,name,en=map(h.index,("학수번호","과목명","영문명"))
                        axes=course_columns(h)
                        if not axes:continue
                        category,year,term=axes
                        for a in t[1:]:
                            code=CLEAN(a[k])
                            if not re.fullmatch(r"[A-Z]{2,6}\d{3,5}",code) or code not in page_text:continue
                            if len(a)<=en+1 or not (a[name] and a[en] and re.fullmatch(r"[0-9]+",CLEAN(a[en+1]))):continue
                            if not a[category]:continue
                            entry=[code,DISPLAY(a[name]),DISPLAY(a[en]),int(CLEAN(a[en+1])),CLEAN(a[category]),CLEAN(a[year]),CLEAN(a[term]),n]
                            if len(entry[1])<2 or '|' in entry[1]:continue
                            catalog[dep].append(entry)
                    if "이수유형" in h and "졸업학점" in h:
                        for a in t[1:]:
                            if CLEAN(a[h.index("이수유형")])!="단일전공":continue
                            total=scalar_credit(a[h.index("졸업학점")]);gap=scalar_credit(a[h.index("졸업잔여학점")]) if "졸업잔여학점" in h else None
                            if total is not None and gap is not None:
                                if dep in tracks and tracks[dep][:2]!=(total,gap):ambiguous.add(dep)
                                else:tracks[dep]=(total,gap,n)
                p.close()
    return catalog,{k:v for k,v in tracks.items() if k not in ambiguous}


def build():
    catalog,tracks=scan(); rng=random.Random(20261124)
    queue={}
    for dep,original in sorted(catalog.items()):
        # Choose different actual course identities for language, code, credit and timetable tasks.
        courses=list({r[0]:r for r in original if r[5] and r[6]}.values());rng.shuffle(courses)
        if len(courses)<9:continue
        a,b,c,d,e,f,g,h,i=courses[:9]
        q=[
        ("과목명",f"{dep} 수강계획표에 {a[0]}이라고만 적혀 있어요. 정식 과목명이 뭐예요?",a[1],[a[7]]),
        ("코드",f"{dep}의 『{b[1]}』 신청하려고 합니다. 학수번호를 찾아주세요.",b[0],[b[7]]),
        ("영문명",f"교환학생 서류에 {dep} {c[0]}을 써야 해요. 편람에 실린 영문명 그대로 알려줄래요?",c[2],[c[7]]),
        ("학점과구분",f"{dep} 학생인데 {d[0]}이 몇 학점이고 이수구분이 뭔가요?",f"{d[3]}학점, {d[4]}",[d[7]]),
        ("합산",f"{dep}에서 {e[0]}와 {f[0]}을 둘 다 이수하면 두 과목 학점 합계는 얼마가 되나요?",f"두 과목의 합계 {e[3]+f[3]}학점.",[e[7],f[7]]),
        ("편성",f"{dep} 수강 로드맵에 {g[0]}을 넣으려고요. 편성된 학년과 학기는 각각 어떻게 돼요?",f"표의 학년 {g[5]}, 학기 {g[6]}.",[g[7]]),
        ("이수구분",f"『{h[1]}』이 {dep}에서는 어떤 이수구분으로 올라와 있나요?",h[4],[h[7]]),
        ("학점",f"{dep} 다음 학기 계획에 할애할 {i[1]}({i[0]})의 학점이 궁금해요.",f"{i[3]}학점",[i[7]])]
        if dep in tracks:
            total,gap,page=tracks[dep]
            q.insert(4,("요건",f"26학번 {dep} 단일전공이에요. 졸업 총학점과 그중 졸업 잔여학점이 각각 몇인지 확인해 주세요.",f"총 {total}학점, 졸업 잔여 {gap}학점.",[page]))
        queue[dep]=q
    output=[]
    def add(kind,q,answer,pages,fixture=None):
        key=hashlib.sha256((q+"\0"+(fixture or "")).encode()).hexdigest()[:20]
        output.append(dict(key=key,id=f"UNI26-{len(output)+1:03}",question=q,fixture=fixture,primer="",category=kind,expected=answer,pages=sorted(set(pages))))
    for k,q,a,page in MANUAL:add(k,q,a,[page])
    specs={}
    for idx,dep in enumerate([d for d in sorted(tracks) if d in queue][:12],1):
        course=next((r for r in catalog[dep] if r[3]>0 and r[4]=="전공필수"),next(r for r in catalog[dep] if r[3]>0))
        code,name,en,credit,cat,yr,term,page=course;fx=f"UNI-X{idx:02}"
        specs[fx]={"department":dep,"course":course,"rows":[["학수번호","교과목명","취득학점","성적등급","공식인정구분"],[code,name,credit,"A0" if idx%2 else "F",cat]],
                   "total_earned":credit if idx%2 else 0,"required_total":tracks[dep][0]}
        add("성적표",f"{dep}로 첨부한 제 성적표에서 이번 과목을 반영한 졸업 인정 총학점은 몇 학점이고, 학과의 졸업 기준은 몇 학점인가요?",
            f"현재 인정 총학점 {specs[fx]['total_earned']}학점, 졸업 총학점 기준 {tracks[dep][0]}학점.",[tracks[dep][2],page],fx)
    departments=list(queue);rng.shuffle(departments)
    for j in range(9):
        for dep in departments:
            if len(output)==500:break
            if j<len(queue[dep]):add(*queue[dep][j])
    assert len(output)==500 and len({r["key"] for r in output})==500
    (DIR/"cases.json").write_text(json.dumps(output,ensure_ascii=False,indent=2)+"\n",encoding="utf8",newline="\n")
    (DIR/"sheet-specs.json").write_text(json.dumps(specs,ensure_ascii=False,indent=2)+"\n",encoding="utf8",newline="\n")
    print(len(output),len(departments),len(specs))


if __name__=="__main__":build()
