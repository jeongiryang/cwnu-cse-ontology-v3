"""Freeze new questions from the source material after the product commit; no runtime imports this bank."""
import gzip
import hashlib
import json
import random
from pathlib import Path

from evaluation.distillation.collect import ROOT, OUT, normalized, read

FREEZE="6c4a529"
DEST=Path(__file__).with_name("holdout.json")

def main():
    old=[q for f in ("benchmark630/cases","distillation/holdout","distillation/blind","distillation/final6","structured27/independent")
         for q in read(ROOT/f"evaluation/{f}.json")]+read(OUT/"requests.json")
    old_texts={normalized(x["question"]) for x in old}
    exclusions=" ".join(normalized(x["question"]+" "+str(x.get("entities",[]))+" "+x.get("gold","")) for x in old)
    rows=[n["properties"] for n in json.load(gzip.open(ROOT/"data/curriculum.json.gz"))["nodes"]]
    catalog=sorted((r for r in rows if r.get("kind")=="CourseOffering" and 2<=r["excerpt_page"]<=13 and
               len(r["course_name"])>=4 and normalized(r["course_name"]) not in exclusions and r["course_code"].lower() not in exclusions),
                   key=lambda r:r["id"])
    rng=random.Random(int.from_bytes(hashlib.sha256((FREEZE+"-academic-independent").encode()).digest(),"big"))
    rng.shuffle(catalog)
    items=[]
    def put(group,question,gold,pages,**attrs):
        assert normalized(question) not in old_texts
        old_texts.add(normalized(question))
        items.append(dict(id=f"R3-{len(items)+1:02d}",group=group,question=question,gold=gold,pages=pages,**attrs))
    forms=[("학사 안내지에 {code}를 넣으려고 해. 과목 이름과 교양 분류 두 칸에 뭘 적을까?",("course_name","category")),
           ("{name}을 넣으면 어떤 교양 영역을 채우고 몇 학점을 얻을 수 있나요?",("area","credits")),
           ("{code} 시간표 보고 있어요. 이론 시수랑 실기 시수 알려줘.",("theory_hours","practical_hours")),
           ("{name} 과목의 영문명과 학수번호를 수강 메모에 써줄래?",("english_name","course_code"))]
    for i in range(12):
        r=catalog.pop(); pattern,fields=forms[i%4]; vals={f:r[f] for f in fields}
        put("교과목",pattern.format(name=r["course_name"],code=r["course_code"]),", ".join(f"{k}={v}" for k,v in vals.items()),[r["excerpt_page"]],source_ids=[r["id"]],expected_values=vals)
    for i in range(3):
        a,b=catalog.pop(),catalog.pop()
        put("합산",f"시간표에 {a['course_name']}와 {b['course_name']}를 담았어. 두 과목 합계가 어떻게 돼?",f"{a['credits']}+{b['credits']}={a['credits']+b['credits']}학점.",sorted({a['excerpt_page'],b['excerpt_page']}),source_ids=[a["id"],b["id"]])
    queries=[
      ("학적","휴학했다 내년에 돌아오면 저는 복학한 해 교육과정으로 바뀌는 건가요?","일반 복학생은 입학 연도 교육과정 적용.",[],["01-02"]),
      ("학적","재입학 승인을 받았어. 첫 입학 때랑 이번 재입학 때 교육과정 중 고를 수 있어?","재입학생은 둘 중 선택 가능.",[],["01-03"]),
      ("학적","28년에 3학년으로 컴공에 편입하는 사람은 어느 학번 교육과정에 들어가나요?","2028년 3학년 편입은 2026 교육과정 적용.",[],["10-01","01-02"]),
      ("학적","졸업 기준은 예전 학번인 채로, 이번 학기 개설된 수업을 들으면 어느 학기 편성표를 봐야 해요?","과목 이수는 수강하는 학기의 편성표를 따름.",[],["08-02"]),
      ("인터뷰","둘 다 이미 이수하고 나서야 동일교과목으로 지정됐다면 두 학점을 어떻게 세지?","각각 별개로 산입. 소급 적용이면 다를 수 있음.",[],["05-06"]),
      ("인터뷰","심층상담을 매 학기 꼭 들어야 해요, 아니면 매 학기는 권장이고 최소 횟수는 따로예요?","0학점 전공필수. 1회 이상 이수, 매 학기 수강 권장.",[18],["04-04"]),
      ("인터뷰","부전공 필수라는 기호가 붙은 수업이면 단일전공 학생인 나한테도 별도 의무가 붙나요?","부전공 표시 자체로는 단일전공자에게 별도 의무가 없음.",[17],["07-02"]),
      ("인터뷰","없어진 강의를 대체할 걸 찾을 때 대체교과목 말고 확인할 지정이 또 있나요?","대체교과목 조회와 동일교과목 지정 여부 확인.",[],["08-03"]),
      ("인터뷰","전공필수 교과를 낙제했는데 그 과목을 재수강하는 것과 다른 과목을 동일교과로 인정받는 게 둘 다 돼요?","지정 전공필수는 재수강 가능. 다른 동일교과목 인정 없음.",[],["04-06"]),
      ("교양","현재 컴공 교양을 48학점 취득했다면 성적표에 잡히는 건 몇이고 졸업 교양으로 인정되는 건 몇이에요?","총 취득 48, 졸업 인정 42. 초과 6은 졸업에 산입하지 않음.",[1],["05-02"]),
      ("교양","교양 53학점일 때 예술대학이랑 일반 학과는 각각 몇 학점이 상한 밖인가요?","예술대학 3, 일반 11학점 초과.",[1],[]),
      ("교양","편입생의 균형교양 영역 의무와 컴공 일반 신입생의 영역 의무는 어떻게 달라요?","편입생 교양 의무 면제. 일반 신입생은 균형교양 네 영역 각각 한 과목 이상.",[1],["03-01","03-04"]),
      ("교양","토익 성적으로 대학영어는 면제됐고 교양을 31학점 들었어. 남은 교양 최소분 계산해 줘.","최소 34학점까지 3학점 부족. 영어 면제 학점은 부여하지 않음.",[1,16],[]),
      ("과거","2015학년도 교육과정인데 현장실습 4학점 이상 의무와 한국사의 이해 이수 의무는 각각 경과조치로 풀렸나요?","2015 과정은 두 해제의 적용 구간에 모두 포함.",[19],[]),
      ("과거","2018 교육과정에도 2012~2016 현장실습 4학점 의무 해제가 적용돼요?","현장실습 4학점 의무 해제는 2012~2016에만 적용되므로 2018에는 이 조항 적용 안 됨.",[19],[]),
      ("표","컴퓨터개론은 학과 권장표에서 어느 학년 어느 학기이고 시수는 얼마인가요?","1학년 1학기 권장, 3시수.",[16],[]),
      ("표","학과 권장 교양인 공업수학은 이수 권장 시점이 언제고 몇 학점이야?","2학년 1학기 권장, 3학점.",[16],[]),
      ("표","컴공 복수전공으로 전공을 41학점 취득했어요. 전공 합계에 몇 학점이 더 필요해요?","전공 합계 45학점까지 4학점 부족.",[16],[]),
      ("표","전공능력 과목수 표의 합계 144랑 단일전공 학생이 실제로 채워야 할 전공 합계가 같은 건가요?","144는 편성 43과목의 학점 합. 단일전공 졸업 전공 이수요건은 78학점.",[16],[]),
      ("표","로드맵에서 과목명에 찍힌 *하고 17쪽 교과목표의 부전공 필수 표시는 무슨 차이인가요?","로드맵 별표는 필수교과목. 17쪽 별도 표시는 부전공 필수 이수.",[15,17],[]),
      ("표","균형교양 4개 모든 영역에서 각각 1학점짜리를 한 과목씩 이수하면 학점은 몇 점 모자라?","영역 조건 충족. 4학점 취득, 12학점까지 8학점 부족.",[1,16],["03-03"]),
    ]
    for group,question,answer,pages,refs in queries:
        put(group,question,answer,pages,interview_refs=["TA-"+v for v in refs])
    fixtures=[
        ("XLS-03","첨부한 파일에서 균형교양 학점 총량과 비어 있는 영역이 각각 어떻게 돼요?","균형 12학점, 자연·과학·기술의이해 영역 미이수.",[1,16]),
        ("XLS-06","이 엑셀에서 누락된 필수 과목 이름과 전공필수 인정학점을 같이 알려줘.","알고리즘 누락, 전공필수 인정 18학점.",[16,17]),
        ("XLS-15","내가 올린 파일로 보면 인정된 총학점과 졸업 잔여 부족분은 각각 얼마야?","총 124학점 인정, 졸업 잔여 6학점 부족.",[16]),
        ("XLS-17","내 성적표의 기초교양 부족분하고 졸업 총학점 부족분을 따로 적어줘.","기초교양 1학점 부족, 총학점 1학점 부족.",[1,16])]
    for fixture,q,g,p in fixtures:put("성적표",q,g,p,fixture=fixture)
    assert len(items)==40
    body=json.dumps(items,ensure_ascii=False,indent=2)+"\n"
    if DEST.exists():assert DEST.read_text(encoding="utf8")==body
    else:DEST.write_text(body,encoding="utf8",newline="\n")

if __name__=="__main__":main()
