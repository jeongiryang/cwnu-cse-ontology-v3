"""Probe independent re-submissions of the same prompt without answer caching."""
from .teacher import HERE,save


def main():
    scenarios=[
        ("자료구조는 몇 학점 과목인가요?","자료구조 3학점.",17),
        ("2026 컴공 단일전공의 졸업 총학점 알려주세요.","130학점.",16),
        ("졸업논문은 왜 학점이 0인데도 들어야 해요?","0학점 지정 전공필수여서 과목 이수가 필요.",18),
        ("공업수학의 학과 권장 이수 시기는 언제죠?","2학년 1학기.",16),
        ("운영체제의 학수번호를 알려줄래요?","CDA0011",17),
        ("균형교양 최소 이수량은 몇 학점이에요?","12학점.",16),
        ("성적표 두 번 올려야 하나요? 다른 사람 성적표도 내야 제 졸업 판정이 되나요?","본인의 이수 내역만 필요.",None),
        ("일반 컴공에서 교양을 50학점 땄으면 졸업에 인정되는 상한은요?","42학점.",1)]
    import gzip,json
    from .teacher import ROOT
    graph=[n['properties'] for n in json.loads(gzip.decompress((ROOT/'data/curriculum.json.gz').read_bytes()))['nodes']]
    course=next(r for r in graph if r.get('kind')=='CourseOffering' and r['course_name']=='운영체제')
    scenarios[4]=(scenarios[4][0],course['course_code'],course['excerpt_page'])
    result=[]
    for repeat in range(3):
        for idx,(question,gold,page) in enumerate(scenarios,1):
            result.append(dict(id=f"REP-{idx:02d}-{repeat+1}",group="동일 질문 표현 재검사",operation="의미 유지",question=question,gold=gold,
                         pages=[page] if page else [],source_ids=[],answer={}))
    save(HERE/'repetition24.json',result)


if __name__=='__main__':main()
