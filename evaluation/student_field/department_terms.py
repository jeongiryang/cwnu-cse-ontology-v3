"""Paired language checks for the student's 학과지정 / 학과권장 terminology."""
import gzip
import json
from .teacher import HERE,ROOT,save


def main():
    rows=[n["properties"] for n in json.loads(gzip.decompress((ROOT/"data/curriculum.json.gz").read_bytes()))["nodes"]]
    rec=[r for r in rows if r.get("kind")=="Recommendation"]
    hist=next(r for r in rows if r.get("kind")=="TransitionClause" and "학과지정 교과목 이수 해제" in r["text"])
    tests=[]
    def add(prompt,gold,refs):
        tests.append(dict(id=f"TERM-{len(tests)+1:02d}",group="학과지정·권장 용어",operation="학과지정·권장 용어",
            question=prompt,gold=gold,pages=sorted({r["excerpt_page"] for r in refs}),source_ids=[r["id"] for r in refs],answer={}))
    for term in ("학과지정교과목","학과 권장 교과목"):
        add(f"26학번인데 {term}이 뭐뭐예요?",", ".join(r["course_name"] for r in rec),rec)
        add(f"컴퓨터프로그래밍은 {term}이라던데 몇 학년 몇 학기에 권하나요?","1학년 2학기.",[rec[1]])
        add(f"컴공 {term} 세 개를 전부 이수해야만 졸업할 수 있나요?","학과 권장 과목. 그 세 과목 자체가 개별 필수는 아님.",rec)
        add(f"2023학번 {term}의 이수 의무가 경과조치로 어떻게 됐어요?",hist["text"]+" (2021~2024 교육과정)",[hist])
        add(f"공업수학이 {term}인 건 알겠는데 거기 적힌 학수번호랑 학점은요?",f"{rec[2]['course_code']}, {rec[2]['credits']}학점.",[rec[2]])
    add("2026년 컴공에서 학과지정교과목이라고 부르는 거랑 학과권장교과목 목록이 다른가요?","같은 권장 과목 목록. "+", ".join(r["course_name"] for r in rec),rec)
    add("2026 컴공 졸업논문도 학과지정교과목 세 개 중 하나인가요? 전필이라서 헷갈립니다.","졸업논문은 0학점 전공필수. 세 권장 과목 목록에 없음.",rec+[next(r for r in rows if r.get('kind')=='CourseOffering' and r['course_name']=='졸업논문')])
    save(HERE/"department-terms12.json",tests)


if __name__=="__main__":main()
