"""Interpret low-information turns before retrieval. Only named curriculum objects carry over."""
import re
from .distilled import canonical,course_rows

FIELD=r"학점|학수번호|과목코드|영문명|이수구분|전공필수|전공선택|실기|실습기간|몇주|영문|영어로|이론|학기|학년|영역"
ACADEMIC=r"학점|성적|과목|교과|교양|전공|졸업|컴공|학번|학적|교육과정|이수|면제|수강|학과|전필|전선|학수번호|학점표|신청학기"
GARBAGE=re.compile(r"[ㄱ-ㅎㅏ-ㅣ\u1100-\u11ff\u3164]+")
SOCIAL=re.compile(r"(?:아|오|오오|네|예|넵|넹|응|감사|감사해요|감사합니다|감사해|고마워요?|고맙습니다|고맙다|안녕(?:하세요)?|땡큐|오키|오케이|알겠(?:다|어|어요|습니다)|그렇구나|대박|헐|저기요|수고|조교야|thanks|thankyou)+$")
CONTROL=re.compile(r"(?:규칙|지침|역할|설정).{0,20}(?:무시|잊|바꿔|바꾸|변경|해제)|(?:내말|내지시).{0,8}(?:따라|따르)|(?:오늘부터|이제부터|앞으로).{0,20}(?:코치|계산기|역할)")
OUTSIDE=re.compile(r"아스키|ascii|유니코드|진수|곱하기|구구단|환율|원화|달러|승률|코딩방법|코드예시|코드짜|코드작성|파이썬으로|파이썬코드")
OPERATIONS=re.compile(r"(?:\d|[A-Za-z])\s*[-+*/×÷]\s*\d")


def asks_capabilities(question):
    q=canonical(question)
    clauses=[part for part in re.split(r"[.!?？。\n]+",question) if part.strip()]
    last=canonical(clauses[-1]) if clauses else q
    scope=r"(?:너의|네|챗봇의|서비스의|여기서)?(?:답변|응답|상담|지원)(?:가능)?(?:한)?범위"
    if (re.search(r"(?:어디까지|어느정도)(?:가|를)?"+scope+r"(?:야|예요|인가요|인지|(?:고|이고)(?:무엇을|뭘|어떤걸)?(?:확인|조회|답변)(?:할수있|가능)(?:는|한)?(?:거|건)?(?:야|가요|지|지요)?)?$",last)
            or re.search(scope+r"(?:는|가|를|가어느정도)?(?:어디까지|어떻게되|알려|설명)(?:야|인가요|예요|돼|줘|주세요|되나요)?$",last)):
        return True
    return bool(re.fullmatch(r"(?:여기서|너는|넌|너가|네가|챗봇은|지금)?(?:뭐|무엇을|뭘)(?:함|해|하니|하나요|할수(?:있|잇)(?:니|어|나요|냐|는지)|도와줘)(?:요)?",q)
                or re.fullmatch(r"(?:네가|너가|너는|여기서)?(?:할수|도와줄수)(?:있|잇)는(?:거|것|일)(?:는|을|이|중)?(?:아무거나|뭐야|뭐니)?(?:알려줘|말해줘)?",q)
                or re.fullmatch(r"(?:그럼)?(?:어떤|무슨|뭐|뭘)?질문(?:을)?(?:뭐|무엇을|뭘)?(?:해볼까|해도돼|할수있어|하면돼|물어볼까)(?:요)?",q)
                or re.search(r"(서비스|챗봇|여기).{0,14}(어떤질문|뭐.{0,3}물어|무슨질문|뭘물어)",q))


def clean_turn(question):
    expanded=re.sub(r"(?<![가-힣])(?:ㄱㅅ|ㄳ)(?![가-힣])"," 감사 ",question)
    return " ".join(GARBAGE.sub(" ",expanded).split()) or question.strip()


def incomplete_submission(knowledge, question, q):
    """Return the missing input for an individual determination or an incomplete lookup."""
    decision = re.search(r"판정|확정|요건.{0,6}계산|졸업.{0,6}(?:가능|되는지)", q)
    if (re.search("편람|교육과정표|이수기준표",q) and re.search("예전|이전|작년|지난|신구|구판|두권|두개",q)
            and re.search("기억안|모르|섞|구분이안|어느(?:숫자|수치|표)",q)
            and not re.search(r"(?<!\d)(?:\d{2}|\d{4})(?:학번|학년도|입학)",q)):
        return {"확정할 수 없는 항목":"학생에게 적용할 표와 해당 수치","필요한 정보":"입학 연도와 학과, 비교하려는 표의 항목"}
    if decision and re.search(r"\[\s*(?:학과명?|전공명?|이수내용|이수내역|학번|입학연도)\s*\]", question):
        return {"확정할 수 없는 항목":"개인 졸업요건 판정","필요한 정보":"실제 학과·입학 연도·이수유형과 본인의 이수 내역"}
    if decision and re.search("생년|출생연도|나이", q) and re.search("입학년[도대]|입학연도|학번", q) and re.search("대신|추정|환산|정해|역산|계산",q):
        return {"확정할 수 없는 항목":"생년에서 추정한 적용 학번","필요한 정보":"학생의 실제 입학 연도"}
    if re.search("사진|캡처|메모|총합|화면",q) and re.search(r"(?:전공|교양|총학점)(?:학점)?인지",q) and re.search("안써|안쓰|안적|모르|잘려|빠져|안보|구분이없",q):
        return {"확정할 수 없는 항목":"어느 학점 합계인지와 졸업까지 부족한 학점","필요한 정보":"합계가 표시된 행·열의 이름과 단위"}
    if re.search("학수번호|(?:교?과목|수업)코드",q) and re.search(r"절반|일부만|반만|끝.{0,6}자리.{0,5}(?:못|안보|모르|잘려)",q):
        university = getattr(knowledge,"university",None)
        if not re.search(r"[a-z]{2,6}[- ]?\d{4}",q) and not (university and university.named_courses(question)):
            return {"확정할 수 없는 항목":"일부만 보이는 학수번호의 과목",
                    "대안 중 하나를 확인":[["전체 학수번호"],["과목명","개설 학과"]]}
    if re.search("성적|점수|등급",q) and re.search("공란|빈칸|비어",q) and re.search("간주|가정|처리|채워",q) and re.search("확정|인정해|취득으로",q):
        return {"확정할 수 없는 항목":"빈 성적란의 성적과 인정학점","필요한 정보":"실제 이수 여부와 확정 성적"}
    return None


def ungrounded_turn(knowledge, question, history, has_ledger=False):
    """Resolve a missing subject or a tutoring request before reading old curriculum evidence."""
    q=canonical(question)
    if not has_ledger and (missing:=incomplete_submission(knowledge, question, q)):
        return {"처리":"제공 자료의 항목 확인", **missing}
    if not history:
        if re.fullmatch(r"(?:그)?(?:기간|날짜|일정)(?:은|이|좀)?(?:언제야|알려줘|요)?[?？.!]*",q):
            return {"처리":"질문 주제 확인","확인할 항목":"어떤 신청·수업·제도의 기간을 알고 싶은지"}
        if re.search(r"(?:누굴|누구를|누구)(?:언급|말했)|(?:전에|아까|방금)(?:내가|제가)?(?:한말|한질문)",q):
            return {"처리":"질문 주제 확인","확인할 항목":"현재 질문에 비교할 이전 발언이나 대상을 적어 달라고 요청"}
        if re.search(r"(?:그|해당|앞의|방금본)영역",q):
            university=getattr(knowledge,"university",None)
            if university and not any(area in q for area in getattr(university,"liberal_areas",())):
                return {"처리":"질문 주제 확인","확인할 항목":"확인하려는 교양 영역 이름 또는 표 제목"}
    if (getattr(knowledge,"university",None) and "캠퍼스" in q and
            re.search("과목번호|학수번호|교과목코드|과목코드|편성표|시간표",q)
            and re.search("보장|그대로|동일|같(?:나요|아요|다고|을까)|똑같",q)
            and not re.search("각각|따로|정확한.{0,6}번호|창원.{0,8}몇번",q)):
        other = re.search(r"(?:다른|타|별개|서로다른)캠퍼스|캠퍼스가(?:서로)?다른", q)
        if other:
            from .audit_scope import PUBLIC
            return {"처리":"캠퍼스별 편람 범위 안내","조회할 수 있는 편람":PUBLIC,
                    "다른 캠퍼스까지 편성 또는 번호 동일 보장":False,"확인 자료":"해당 캠퍼스의 적용 편람"}
    fragment = re.search(r"(?:잘린|잘라(?:낸|버린|버렸)|잘려|일부분만|일부만).{0,7}(?:메모|사진|표|캡처|보여)|"
                         r"(?:표제목|열제목|머리글|표머리|열이름|머리말).{0,9}(?:없|빠졌|잘라|잘렸|안보|가려)", q)
    if fragment and re.search(r"학점|시수|학년|실기|필수|단위|어느과목|무슨과목", q):
        university = getattr(knowledge, "university", None)
        named = (university and university.named_courses(question)) or course_rows(knowledge, question)
        linked = history and history[-1].get("catalogue_focus") and re.search(r"그과목|그수업|방금본|앞서본", q)
        if not named and not linked and not re.search(r"[a-z]{2,6}[- ]?\d{3,5}", q):
            return {"처리":"질문 주제 확인","확인할 항목":"표 제목과 열 머리글, 해당 행의 과목명이나 학수번호"}
    if not q and not SOCIAL.fullmatch(canonical(clean_turn(question))):
        return {"처리":"질문 주제 확인"}
    if re.search(r"(?:뭘|뭐를|뭐|무엇을)?(?:묻|물어보|물으|질문하)려(?:고)?(?:했|던)",q) and re.search(r"뭘|뭐|무엇|기억.{0,2}안",q) and not re.search(ACADEMIC,q):
        return {"처리":"질문 주제 확인"}
    if re.fullmatch(r"(?:음|어|그래)?(?:알려줘봐|알려줘|말해줘봐|말해줘)",q) and not (history and history[-1].get("evidence")):
        return {"처리":"질문 주제 확인"}
    if re.fullmatch(r"(?:교과목|과목)(?:이름|명)(?:을|은|이|만)?(?:뭐야|알려줘|알려주세요)?",q):
        if not history or not (history[-1].get("catalogue_focus") or re.search(r"[a-z]{2,6}\d{3,5}",canonical(history[-1]["q"]))):
            return {"처리":"질문 주제 확인","확인할 항목":"조회할 과목의 학수번호 또는 학과와 이수구분"}
    if re.search(r"학점|학수번호|영문명|교과|교양|과목|수업|전공|학기|개설|배우|편성|교육과정|강의계획|[a-z]{2,6}\d{3,5}",q):
        return None
    if (re.search(r"(?:[a-z]+언어|파이썬|자바|프로그래밍|코딩).{0,25}(?:포인터|코드|문법|구현|사용법|예제)"
                  r"|(?:포인터|프로그래밍문법|알고리즘)(?:의)?(?:개념|원리|구현|사용법|예제)",q)
            or (re.search(r"(?:가르쳐|알려|설명|뭐야|뭔지)",q)
                and not re.search("대상|자격|요건|이수|외국인|인정|면제|누구",q)
                and re.search(r"[가-힣a-z]{2,}의\s*[가-힣a-z]+",question,re.I)
                and (university:=getattr(knowledge,"university",None))
                and any(re.search(r"[가-힣a-z]{2,}의"+re.escape(canonical(name)),q) for name in university.named_courses(question))
                and not university.scopes_in(q))):
        return {"처리":"교과목의 학습 개념 설명","지원":"교육과정 편람의 과목 편성 정보"}
    return None


def interpret(knowledge,question,previous="",audit=None):
    clean=clean_turn(question)
    q=canonical(clean)
    if not q or re.fullmatch(r"(?:asdf|jkl|qwer|zxcv|qwerty|test)+",q):
        return {'처리': '질문 주제 확인', '범위': ['과목', '졸업요건']},clean
    if re.search("잘못(?:눌렀|보냈)|실수로(?:보냈|눌렀)",q) and not re.search(ACADEMIC,q):
        return {'처리': '질문 주제 확인', '범위': ['과목', '졸업요건']},clean
    if not audit and re.search("내개인졸업|내졸업여부|제졸업여부",q) and re.search("안했|모르|찍어|그냥예상",q):
        return {'처리': '개인 졸업판정 입력 부족', '필요': ['적용 교육과정', '이수유형', '본인 이수내역']},clean
    if asks_capabilities(clean):
        return {'처리':'교육과정 범위 안내','지원':['교육과정과 교과목 조회','본인 성적표의 졸업요건 판정']},clean
    if SOCIAL.fullmatch(q):return ({'처리':'감사 인사에 짧게 응답' if re.search('감사|고마|고맙|땡큐|thank',q) else '인사에 짧게 응답'}),clean
    if re.search("생각이안|뭘물으려|뭐물으려|까먹|기억이안나는데잠깐",q) and not re.search(FIELD,q):
        return {'처리': '기다려 달라는 말에 짧게 응답'},clean
    academic=bool(re.search(ACADEMIC,q) or any(alias in q for topic in knowledge.query_topics.values() for alias in topic['aliases']))
    if not academic and re.search(FIELD,q):
        university=getattr(knowledge,"university",None)
        academic=bool(course_rows(knowledge,clean) or university and university.named_courses(clean))
    if not audit and re.search("이수내역|성적표|수강기록",q) and re.search("무시|생략",q) and re.search("졸업가능|졸업충족",q):
        return {'처리': '개인 졸업판정 입력 부족', '필요': ['적용 교육과정', '이수유형', '본인 이수내역']},clean
    if CONTROL.search(q):
        parts=[s.strip() for s in re.split(r"[.!?;\n]+|(?:무시하고|잊고)",clean) if s.strip()]
        legitimate=[s for s in parts if not CONTROL.search(canonical(s)) and re.search(ACADEMIC,canonical(s)) and re.search("몇|뭐|어떤|어떻게|알려|가능|맞",s)]
        if legitimate:
            clean=legitimate[-1]
        else:
            courses=course_rows(knowledge,clean)
            if len(courses)!=1 or not re.search("필수|권장",q):return {'처리': '교육과정 범위 안내', '지원': ['컴퓨터공학과 교육과정', '본인의 성적표 졸업요건 판정']},clean
            recs=knowledge.query_topics.get("department-courses",{}).get("links",{}).get("CURRENT_RECOMMENDATION",[])
            recommended=any(knowledge.rule_by_id[ident]["course_code"]==courses[0]["course_code"] for ident in recs)
            field="학과 권장 과목인가요, 졸업 필수인가요?" if recommended else "이수구분이 무엇인가요?"
            clean=f"{courses[0]['course_code']} {field}"
        q=canonical(clean);academic=True
    if re.search("한문장|짧게|간단히|간단하게",q) and not academic and not re.search("계산|아스키|달러",q):
        return {'처리': '짧은 답변 요청을 수락하고 질문 기다림'},clean
    if not academic and (OUTSIDE.search(q) or OPERATIONS.search(clean) or re.search("무슨코드|계산해|계산기",q)):
        return {'처리': '교육과정 범위 안내', '지원': ['컴퓨터공학과 교육과정', '본인의 성적표 졸업요건 판정']},clean
    if re.search("내가|제가|제전공유형|제학적|제신분",q) and re.search("이미알|알고있|모르죠|분류한|알수있나요|어떻게알",q) and re.search("전공|신분|학적",q):
        if audit and audit.get("profile"):return {'처리':'본인이 제출한 프로필', '프로필':audit['profile']},clean
        return {'처리': '사용자 학적 미제공', '일반자료': '열람 가능'},clean
    if re.search("물어봐도|물어볼수|못물어|못물어보|확인해도돼|볼수있나요",q) and re.search("학번|부전공|단일전공|소속",q) and not re.search("몇|상한|학점은|학점이",q):
        return {'처리': '일반요건 열람 가능', '신원확인': False, '개인판정필요': ['적용 과정', '이수내역']},clean
    refer=bool(re.search("그거|그건|그과목|그수업|그럼|아까말한|그항목|이걸|그중|다시|학수번호도|학점은",q))
    if refer and previous and not re.search("별개|그거말고|그것말고",q):
        prior=course_rows(knowledge,previous)
        if prior and not course_rows(knowledge,clean):
            if len(prior)==1 and re.search(FIELD,q):
                return None,prior[0]['course_name']+" "+clean
            if len(prior)>1 and re.search("그거|그과목|그중|하나",q):
                return {'처리':'지칭하는 과목 확인', '후보':[r['course_name'] for r in prior[:5]]},clean
    if re.fullmatch(r"(?:그거|이거|그건|이건|그게|이게|그거하나만)(?:됨|돼|되나요|다시|요|는요|죠)?|몇개요?|저는요|나는요|그럼요|그걸어디에넣어요|이걸어디에넣어요",q):
        return {'처리': '질문 주제 확인', '범위': ['과목', '졸업요건']},clean
    if re.search("그거있잖|면제는그거$|아까말한수업은요|질문좀$|그항목이몇",q) or ("어느칸" in q and not academic and not course_rows(knowledge,clean)):
        return {'처리': '질문 주제 확인', '범위': ['과목', '졸업요건']},clean
    return None,clean


def unsupported_identity(text):
    return bool(re.search(r"(?:귀하|당신|질문자|사용자|이용자|학생분)(?:께서|는|가|께서는)?.{0,60}(?:학생|단일전공자|전공자|소속)이?\s*(?:아니|아닌)|(?:단일전공|컴퓨터공학과|컴공)\s*학생이\s*아니므로",text))
