"""Prepare fictional student portfolios only for the teacher's supported attachment workflow."""
import argparse
from pathlib import Path
import random
from .teacher import ROOT,OUT,save
import json,gzip


def build(folder, labeled=False):
    from openpyxl import load_workbook
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont
    from reportlab.lib.pagesizes import A4
    from reportlab.pdfgen.canvas import Canvas
    pdfmetrics.registerFont(TTFont("CampusKR","C:/Windows/Fonts/malgun.ttf"))
    nodes=[n["properties"] for n in json.loads(gzip.decompress((ROOT/"data/curriculum.json.gz").read_bytes()))["nodes"]]
    courses=[n for n in nodes if n.get("kind")=="CourseOffering"]
    lookup={c["course_name"]:c for c in courses};bycode={c["course_code"]:c for c in courses}
    def entry(label,grade):
        r=lookup[label];return [r["course_code"],label,r["credits"],grade,r["category"]]
    base=load_workbook(ROOT/"evaluation/transcripts/XLS-01.xlsx",read_only=True,data_only=True)
    rows=[list(r) for r in list(base.active.values)[1:] if r[0]];base.close()
    rng=random.Random(99331)
    cases=[]
    def add(title,ledger,qs,keys,whole=False):
        cases.append(dict(id=f"PORT-{len(cases)+1:02d}",title=title,rows=ledger,questions=qs,expected=keys,complete=whole))
    add("이수한 두 전공", [entry('컴퓨터구조','A0'),entry('논리설계','B+')],
        ['제 첨부 이력에서 컴퓨터구조와 논리설계를 모두 취득했나요? 이 둘로 취득한 학점도 알려주세요.','이 두 줄만으로 졸업 전체가 충족됐다고 확정할 수 있나요?'],
        ['두 과목 합격, 6학점.','두 과목뿐인 일부 이력으로 졸업 충족 확정 불가.'])
    add("미이수 성적", [entry('알고리즘','F'),entry('운영체제','A+')],
        ['업로드한 두 과목 중 전공필수로 취득한 학점이 몇이고 F까지 합치는지 봐주세요.','둘 중 아직 이수하지 못한 과목은 어느 쪽인가요?'],
        ['운영체제 3학점만 취득. F인 알고리즘 제외.','알고리즘 미이수.'])
    add("0학점 합격 기록", [entry('졸업논문','P'),entry('심층상담','P'),entry('데이타통신','B0')],
        ['제 이력에서 0학점인 필수 두 과목도 이수 완료로 잡히나요? 두 과목 이름을 알려주세요.','세 과목이 모두 통과이면 제 전공필수 취득학점 합계는 몇 학점인가요?'],
        ['졸업논문과 심층상담 모두 이수 완료.','3학점.'])
    add("수강 중인 과목", [entry('컴퓨터구조','B+'),entry('데이타베이스개론','수강중'),entry('운영체제','A0')],
        ['제 기록에서 수강중인 과목을 빼면 취득을 마친 전공필수가 몇 과목, 몇 학점인가요?','이 표로 데이터베이스개론까지 이미 이수했다고 처리해도 되나요?'],
        ['2과목 6학점.','데이타베이스개론은 아직 수강 중이므로 취득으로 확정 불가.'])
    for index in range(4):
        data=[r[:] for r in rows]
        existing={r[0] for r in data}
        for j,r in enumerate(data):
            old=bycode.get(r[0]);pool=[c for c in courses if c["course_code"] not in existing and c["credits"]==r[2] and c["category"]==r[4]
                    and (not old or c.get("area")==old.get("area")) and len(c["course_name"])<22]
            if pool and r[4] in ("균형교양","확대교양","전공선택") and rng.random()<.4:
                new=rng.choice(pool);existing.add(new["course_code"]);data[j]=[new['course_code'],new['course_name'],new['credits'],'A0',new['category']]
        if index==1:data=[r for r in data if r[1]!='졸업논문']
        if index==2:
            for r in data:
                if r[1]=='알고리즘':r[3]='F'
        if index==3:data=[r for r in data if r[0] not in ('TEST001','TEST002')]
        stat=['충족','미충족','미충족','미충족'][index];total=[130,130,127,124][index]
        note=['교양 34, 전공 78, 공식 잔여 18, 필수 목록 이수','필수 졸업논문 누락','알고리즘 F, 전공필수 3학점 부족','공식 졸업잔여 6학점 부족'][index]
        add('전체 이수 이력 '+str(index+1),data,['업로드한 전체 이수표 기준으로 2026 컴공 단일전공의 졸업요건 판정과 그 이유를 설명해주세요.',
                 '제가 취득한 졸업 인정 총학점과 130 기준의 부족분이 각각 얼마인지 알려주세요.'],
            [stat+'. '+note+f'. 총 {total}학점.',f'총 {total}학점, 부족 {130-total}학점.'],True)
    folder.mkdir(parents=True,exist_ok=True)
    for f in cases:
        filename=folder/(f["id"]+'.pdf')
        pdf=Canvas(str(filename),pagesize=A4)
        for start in range(0,len(f["rows"]),27):
            pdf.setFont("CampusKR",16);pdf.drawString(32,803,"가상 이수성적표")
            pdf.setFont("CampusKR",9);pdf.drawString(32,780,"학과: 컴퓨터공학과   입학연도: 2026   전공유형: 단일전공")
            pdf.drawString(32,762,"범위: "+("전체 이수내역" if f["complete"] else "발췌한 일부 이수내역"))
            xs=[32,105,343,393,438,507]
            if labeled:
                pdf.drawString(32,733,"이수학기 · 학수번호 · 과목명 · 학점 · 이수구분 · 성적 · 이수상태")
            else:
                for x,s in zip(xs,["학수번호","교과목명","취득학점","성적","이수구분","이수학기"]):pdf.drawString(x,733,s)
            pdf.line(32,726,562,726);y=706
            for code,title,credits,grade,cat in f["rows"][start:start+27]:
                if labeled:
                    marker="미이수" if grade in ("F","W") else "수강중" if grade=="수강중" else "이수완료"
                    text=f"2026-1   {code}   {title}   {credits}학점   {cat}   성적 {grade}   {marker}"
                    pdf.setFont("CampusKR",min(9,522/max(1,pdfmetrics.stringWidth(text,"CampusKR",1))))
                    pdf.drawString(32,y,text);y-=23
                    continue
                for x,value in zip(xs,[code,title,credits,grade,cat,"2026-1"]):
                    size=8 if x==105 else 8.3
                    if x==105: size=min(size,225/max(1,pdfmetrics.stringWidth(str(value),"CampusKR",1)))
                    pdf.setFont("CampusKR",size);pdf.drawString(x,y,str(value))
                y-=23
            pdf.showPage()
        pdf.save()
    save(folder/"input.json",cases)


if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("folder",type=Path);a=p.parse_args();build(a.folder)
