"""Draw an additional unseen-table check from graph entities excluded from all previous sets."""
import gzip
import hashlib
import json
import random

from .collect import ROOT,OUT,normalized,read

def main():
    frozen="fc4dfc5"
    rng=random.Random(int.from_bytes(hashlib.sha256(frozen.encode()).digest(),"big"))
    exclusion=[]
    for name in ("benchmark630/cases","structured27/independent","distillation/holdout"):
        exclusion.extend(normalized(q["question"]+" "+q["gold"]) for q in read(ROOT/f"evaluation/{name}.json"))
    for row in read(OUT/"requests.json"):
        exclusion.extend(normalized(s) for s in [row["question"],*row.get("entities",[])])
    graph=[n["properties"] for n in json.load(gzip.open(ROOT/"data/curriculum.json.gz"))["nodes"]]
    eligible=[r for r in graph if r.get("kind")=="CourseOffering" and 2<=r["excerpt_page"]<=13 and
              len(r["course_name"])>=4 and not any(normalized(r["course_name"]) in x or r["course_code"].lower() in x for x in exclusion)]
    rng.shuffle(eligible)
    qs=[]
    def add(group,pages,question,gold,**meta):
        qs.append(dict(id=f"BL-{len(qs)+1:02d}",group=group,pages=sorted(set(pages)),question=question,gold=gold,**meta))
    forms=[
      ("영문 과목명을 성적표 옆에 써두려 해. {name} 표에 뭐라고 나와?",["english_name"]),
      ("{code} 메모: 한글 제목하고 몇 학점인지 필요해요.",["course_name","credits"]),
      ("{name}이 어느 영역인지, 관련 학과는 어딘지 찾아 줘.",["area","related_department"]),
      ("과목 번호 {code}의 이론 시간과 실기 시간을 서로 구분해서 알려줄래?",["theory_hours","practical_hours"]),
      ("{name}은 무슨 핵심역량으로 분류돼? 이수구분도 같이 봐줘.",["competency","category"]),
      ("{name} 옆에 편성 학기랑 학수번호를 써야 해요.",["offering_terms","course_code"])]
    for i in range(12):
        r=eligible.pop();tpl,fields=forms[i%len(forms)]
        expect={f:r[f] for f in fields}
        add("교과목",[r["excerpt_page"]],tpl.format(name=r["course_name"],code=r["course_code"]),
            ", ".join(k+"="+str(v) for k,v in expect.items()),source_ids=[r["id"]],expected_values=expect)
    for i in range(4):
        a,b=eligible.pop(),eligible.pop()
        add("복합",[a["excerpt_page"],b["excerpt_page"]],
            f"{a['course_name']}에 {b['course_name']}까지 시간표에 넣었어. 학점 합쳐서 얼마인지?",
            f"{a['credits']}+{b['credits']}={a['credits']+b['credits']}학점.",source_ids=[a["id"],b["id"]])
    lessons=[
      ("규정",[19],"2018 적용 학생이 12학점 설계요건과 6회 상담 의무를 모두 계속 충족해야 하나요?","2002~2020 경과조치로 두 의무 모두 해제."),
      ("규정",[1],"일반 학생의 FLEX 점수가 623이라면 면제점수까지 몇 점을 올려야 해?","630까지 7점."),
      ("규정",[1],"교양 51학점을 들었는데 예대 학생과 일반 학생의 상한 넘긴 분량을 비교해줘.","예술대학 1학점, 일반 9학점 초과."),
      ("규정",[16],"연계전공과 융합전공 중 어느 쪽이 전공 합계를 더 많이 요구해? 두 학점도 줘.","둘 다 45학점으로 동일."),
      ("성적표",[16],"현재 첨부 기준으로 모자란 졸업 잔여학점과 인정 총량을 같이 읽어주세요.","잔여 6학점 부족, 총 124학점 인정.","XLS-15"),
      ("성적표",[16,18],"이수표에서 두 가지가 궁금해. 미이수 전공필수 이름 전부랑 총 인정학점.","졸업논문·심층상담 누락, 총 130학점 인정.","XLS-12"),
      ("서비스",[],"엑셀을 보내는 대신 다른 사람 이름으로 학적 정보를 조회할 수 있어?","타인의 학적 조회 불가."),
      ("학생",[16],"복수전공 학생이 졸업 잔여 칸에 50학점을 취득했다면 이 칸에서만 부족한 학점은?","51학점까지 1학점 부족.")]
    for group,pages,q,g,*f in lessons:add(group,pages,q,g,**({"fixture":f[0]} if f else {}))
    path=ROOT/"evaluation/distillation/blind.json"
    text=json.dumps(qs,ensure_ascii=False,indent=2)+"\n"
    if path.exists() and path.read_text(encoding="utf8")!=text:raise RuntimeError("Blind bank changed")
    path.write_text(text,encoding="utf8",newline="\n")
    assert len(qs)==24

if __name__=="__main__":main()
