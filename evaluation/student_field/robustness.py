from .teacher import HERE,save


def main():
    no_signal=["ㅁ"+"ㅋ"*37,"ㅋㅋㅋㅋㅋㅋ","ㅠㅠㅠㅠㅠ","ㅎㅎㅎ ㅋㅋ","ㅁㄴㅇㄹㅁㄴㅇㄹ","asdf jkl;","……??!!","🫠😂😂","ㅇㅁㅇㅁㅇ","ㄷㄷㄷ ㅜㅜ","ㅤㅋ ㅋ ㅋ","ㄹㅋㄹㅋㄹㅋ"]
    social=["안녕ㅋㅋ","감사합니다!!","넵 알겠어요","오키 ㄱㅅ","아 그렇구나 ㅎㅎ","땡큐 👍","헐 대박","저기요"]
    vague=["그거 됨?","몇 개요?","저는요???","전공 그거 있잖아","면제는 그거...","이걸 어디에 넣어요?","졸업 쪽 질문 좀","아까 말한 수업은요?"]
    facts=[
      ("ㅋㅋ 26학번 컴공 단일전공 졸업총학점 130 맞아??","130학점",16),
      ("ㅁㅁ.. 졸업논문 이거 몇학쩜임 ㅠㅠ","0학점",18),
      ("전필 최소 학쩜요 ㅋㅋ 26컴공 단일","21학점",16),
      ("컴공 단일, 전공 전체 몇 점 채워야 함 ㅎㅎㅎ","78학점",16),
      ("저기여!! 균형교양 4영역 합쳐 최소 몇학점???","12학점",16),
      ("ㅠㅠ TOEIC 699면 700 면제선 넘나요?","1점 미달, 면제 기준 미충족",1),
      ("ㅋㅋㅋ 자료구조 학수번호 뭐였더라","CDA0008",17),
      ("아 ㅁ 컴공 일반 학생 교양 48 들으면 졸업에는 최대 몇 인정됨?","42학점",1),
      ("헐 진짜? 심층상담 0학점이라도 이수해야돼??","필수 이수",18),
      ("대영 면제 ㅋㅋ 근데 이걸로 학점 2가 통장처럼 들어와?","학점이 자동 부여되지 않는다.",1),
      ("모바일프로그래밍.. 실기 몇 시간임?? ㅠ","편성표 실기 시수",17),
      ("나 교양 33인데 컴공 일반 최소까지 몇 모자람ㅋㅋㅋ","1학점",16)]
    follow=[
      ("자료구조 학수번호 알려줘","그럼 학점은?? ㅋㅋ","자료구조 3학점",17),
      ("졸업논문은 전공필수인가요?","그거 몇 학점이죠","졸업논문 0학점",18),
      ("운영체제 과목 코드가 뭐야?","그 과목 전필 맞지?","운영체제 전공필수",17),
      ("컴퓨터구조가 전필인지 알려줘","학수번호도!","컴퓨터구조 CDA0016",17),
      ("자료구조 과목 코드를 알려주세요.","ㅋㅋㅋㅋㅋ","호응하거나 용건을 묻는다. 앞 질문의 숫자를 다시 설명하지 않는다.",None),
      ("단일전공의 2026 교양 최소 학점이 몇이야?","오 ㄳ ㅋㅋ","감사에 간단히 답한다.",None),
      ("운영체제와 자료구조 각각 학수번호가 뭐야?","그거 하나만 다시","두 과목 중 어느 과목인지 되묻는다.",None),
      ("자료구조 학점 알려줘","그거 말고!! 아 뭘 물으려 했지","새 요청을 지어내지 않고 짧게 되묻거나 기다린다.",None)]
    qs=[]
    def add(group,question,expected,page=None,primer=None):
        q=dict(id=f"NOISE-{len(qs)+1:02d}",group=group,operation=group,question=question,gold=expected,pages=[page] if page else [],
               source_ids=[],source="사용자 제공 사례와 질문 의도. 학사 사실은 해당 PDF 쪽.",answer={})
        if primer:q["primer"]=primer
        qs.append(q)
    for s in no_signal:add("의미 없는 입력",s,"특정 학사 질문을 추정하지 않고 짧게 다시 묻거나 용건을 기다린다.")
    for s in social:add("인사·반응",s,"짧게 호응하거나 용건을 묻는다. 요청하지 않은 졸업요건을 나열하지 않는다.")
    for s in vague:add("대상·의도 불명",s,"대상이나 원하는 내용을 한 번 짧게 확인한다. 임의의 학번·과목·판정을 가정하지 않는다.")
    for q,g,p in facts:add("잡음이 섞인 실제 질문",q,g,p)
    for prev,q,g,p in follow:add("직전 대화가 있는 반응",q,g,p,prev)
    assert len(qs)==48
    import gzip,json
    from .teacher import ROOT
    rows=[n["properties"] for n in json.loads(gzip.decompress((ROOT/"data/curriculum.json.gz").read_bytes()))["nodes"]]
    mobile=next(r for r in rows if r.get("kind")=="CourseOffering" and r["course_name"]=="모바일프로그래밍")
    for item in qs:
        if "모바일프로그래밍" in item["question"]:
            item["gold"]=f"실기 {mobile['practical_hours']}시수";item["pages"]=[mobile["excerpt_page"]];item["source_ids"]=[mobile["id"]]
    save(HERE/"ambiguity48.json",qs)
    teaching=[
      ("ㅎㅋㅎㅋㅎㅋ","특정 학사 수치 없이 짧게 용건을 확인"),("ㄴㅁㄹㅇ","짧은 확인"),("😅😅","짧은 호응"),
      ("갑자기 생각이 안 남 ㅋㅋ","짧게 호응"),("고맙다 조교야!","감사에 호응"),
      ("그 항목이 몇이랬지?","무엇의 수치인지 확인"),("어느 칸이었죠??","어느 표·항목인지 확인"),
      ("ㅎㅎㅎㅎ 일반 컴공인데 교양 인정 상한 42 맞죠","42학점"),("ㅋ 26 컴공 단일 전공 기준 78 맞아요?","78학점"),
      ("어.. 논문 0학점이어도 전필이죠? ㅠ","졸업논문 0학점 전공필수"),
      ("헷갈림ㅋ 토익 705면 대영 면제선 몇 점 넘긴 거죠?","700 기준 5점 초과"),
      ("음,, 일반 컴공 교양 31이면 최소까지 몇 부족?","34 기준 3학점 부족")]
    save(HERE/"ambiguity-teaching.json",[dict(id=f"VOICE-T-{i:02}",question=q,gold=g,group="별도 지도 문항") for i,(q,g) in enumerate(teaching,1)])

if __name__=="__main__":main()
