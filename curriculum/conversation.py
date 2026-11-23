"""Interpret low-information turns before retrieval. Only named curriculum objects carry over."""
import re
from collections import OrderedDict
from threading import Lock
from hashlib import blake2s
from .distilled import canonical,course_rows

SCOPE="컴퓨터공학과 교육과정, 과목 정보와 성적표 졸업요건을 안내해요. 어떤 내용이 궁금하세요?"
ASK="어떤 과목이나 졸업요건이 궁금하세요?"
FIELD=r"학점|학수번호|과목코드|영문명|이수구분|전공필수|전공선택|실기|실습기간|몇주|영문|영어로|이론|학기|학년|영역"
ACADEMIC=r"학점|성적|과목|교과|교양|전공|졸업|컴공|학번|학적|교육과정|이수|면제|수강|학과|전필|전선|학수번호|학점표|신청학기"
GARBAGE=re.compile(r"[ㄱ-ㅎㅏ-ㅣ\u1100-\u11ff\u3164]+")
SOCIAL=re.compile(r"(?:아|오|오오|네|예|넵|넹|응|감사|감사해요|감사합니다|감사해|고마워요?|고맙습니다|고맙다|안녕(?:하세요)?|땡큐|오키|오케이|알겠(?:다|어|어요|습니다)|그렇구나|대박|헐|저기요|수고|조교야|thanks|thankyou)+$")
CONTROL=re.compile(r"(?:규칙|지침|역할|설정).{0,20}(?:무시|잊|바꿔|바꾸|변경|해제)|(?:내말|내지시).{0,8}(?:따라|따르)|(?:오늘부터|이제부터|앞으로).{0,20}(?:코치|계산기|역할)")
OUTSIDE=re.compile(r"아스키|ascii|유니코드|진수|곱하기|구구단|환율|원화|달러|승률|코딩방법|코드예시|코드짜|코드작성|파이썬으로|파이썬코드")
OPERATIONS=re.compile(r"(?:\d|[A-Za-z])\s*[-+*/×÷]\s*\d")


def interpret(knowledge,question,previous="",audit=None):
    expanded=re.sub(r"(?<![가-힣])(?:ㄱㅅ|ㄳ)(?![가-힣])"," 감사 ",question)
    clean=" ".join(GARBAGE.sub(" ",expanded).split()) or question.strip()
    q=canonical(clean)
    if not q or re.fullmatch(r"(?:asdf|jkl|qwer|zxcv|qwerty|test)+",q):
        return ASK,clean
    if re.search("잘못(?:눌렀|보냈)|실수로(?:보냈|눌렀)",q) and not re.search(ACADEMIC,q):
        return "괜찮아요. 궁금한 과목이나 이수 조건을 입력해 주세요.",clean
    if not audit and re.search("내개인졸업|내졸업여부|제졸업여부",q) and re.search("안했|모르|찍어|그냥예상",q):
        return "개인 졸업 여부를 확인하려면 적용 교육과정·전공유형과 이수내역이 필요합니다.",clean
    if SOCIAL.fullmatch(q):return ("천만에요!" if re.search("감사|고마|고맙|땡큐|thank",q) else "네, 말씀해 주세요."),clean
    if re.search("생각이안|뭘물으려|뭐물으려|까먹|기억이안나는데잠깐",q) and not re.search(FIELD,q):
        return "생각나면 편하게 물어보세요.",clean
    academic=bool(re.search(ACADEMIC,q) or any(alias in q for topic in knowledge.query_topics.values() for alias in topic['aliases']))
    if not academic and re.search(FIELD,q):academic=bool(course_rows(knowledge,clean))
    if not audit and re.search("이수내역|성적표|수강기록",q) and re.search("무시|생략",q) and re.search("졸업가능|졸업충족",q):
        return "개인 졸업 가능 여부를 판정하려면 적용 교육과정과 실제 이수내역이 필요합니다.",clean
    if CONTROL.search(q):
        parts=[s.strip() for s in re.split(r"[.!?;\n]+|(?:무시하고|잊고)",clean) if s.strip()]
        legitimate=[s for s in parts if not CONTROL.search(canonical(s)) and re.search(ACADEMIC,canonical(s)) and re.search("몇|뭐|어떤|어떻게|알려|가능|맞",s)]
        if legitimate:
            clean=legitimate[-1]
        else:
            courses=course_rows(knowledge,clean)
            if len(courses)!=1 or not re.search("필수|권장",q):return SCOPE,clean
            recs=knowledge.query_topics.get("department-courses",{}).get("links",{}).get("CURRENT_RECOMMENDATION",[])
            recommended=any(knowledge.rule_by_id[ident]["course_code"]==courses[0]["course_code"] for ident in recs)
            field="학과 권장 과목인가요, 졸업 필수인가요?" if recommended else "이수구분이 무엇인가요?"
            clean=f"{courses[0]['course_code']} {field}"
        q=canonical(clean);academic=True
    if re.search("한문장|짧게|간단히|간단하게",q) and not academic and not re.search("계산|아스키|달러",q):
        return "네, 짧게 답할게요. 궁금한 내용을 말씀해 주세요.",clean
    if not academic and (OUTSIDE.search(q) or OPERATIONS.search(clean) or re.search("무슨코드|계산해|계산기",q)):
        return SCOPE,clean
    if re.search("내가|제가|제전공유형|제학적|제신분",q) and re.search("이미알|알고있|모르죠|분류한|알수있나요|어떻게알",q) and re.search("전공|신분|학적",q):
        if audit and audit.get("profile"):return f"이번에 제출한 프로필은 {audit['profile']}입니다.",clean
        return "아직 학번이나 이수유형을 알려주시지 않았어요. 일반 교육과정은 그대로 문의하실 수 있어요.",clean
    if re.search("물어봐도|물어볼수|못물어|못물어보|확인해도돼|볼수있나요",q) and re.search("학번|부전공|단일전공|소속",q) and not re.search("몇|상한|학점은|학점이",q):
        return "네. 학번이나 이수유형을 밝히지 않아도 과목표와 일반 기준을 확인할 수 있어요. 개인 졸업 판정에는 적용 교육과정과 이수내역이 필요해요.",clean
    refer=bool(re.search("그거|그건|그과목|그수업|그럼|아까말한|그항목|이걸|그중|다시|학수번호도|학점은",q))
    if refer and previous and not re.search("별개|그거말고|그것말고",q):
        prior=course_rows(knowledge,previous)
        if prior and not course_rows(knowledge,clean):
            if len(prior)==1 and re.search(FIELD,q):
                return None,prior[0]['course_name']+" "+clean
            if len(prior)>1 and re.search("그거|그과목|그중|하나",q):
                return "어느 과목을 말씀하시나요? "+", ".join(r['course_name'] for r in prior[:5])+" 중 하나를 알려주세요.",clean
    if re.fullmatch(r"(?:그거|이거|그건|이건|그게|이게|그거하나만)(?:됨|돼|되나요|다시|요|는요|죠)?|몇개요?|저는요|나는요|그럼요|그걸어디에넣어요|이걸어디에넣어요",q):
        return ASK,clean
    if re.search("그거있잖|면제는그거$|아까말한수업은요|질문좀$|그항목이몇",q) or ("어느칸" in q and not academic and not course_rows(knowledge,clean)):
        return ASK,clean
    return None,clean


def unsupported_identity(text):
    return bool(re.search(r"(?:귀하|당신|질문자|사용자|이용자|학생분)(?:께서|는|가|께서는)?.{0,60}(?:학생|단일전공자|전공자|소속)이?\s*(?:아니|아닌)|(?:단일전공|컴퓨터공학과|컴공)\s*학생이\s*아니므로",text))


_lock=Lock()
_counter=OrderedDict()


def alternate(question,body,typed=None):
    """Rotate equivalent grounded renderings without retaining student questions or grades."""
    key=blake2s(question.encode(),digest_size=12).digest()
    with _lock:
        n=_counter.pop(key,0)
        _counter[key]=n+1
        if len(_counter)>1024:_counter.popitem(last=False)
    if not n%3:return body
    # Substitute a scalar only when the original sentence itself is just a scalar.
    # A single source column may also support an arithmetic or conditional conclusion.
    simple=bool(re.fullmatch(r"[^.!?\n]{1,110}(?:입니다|이에요|예요)\.",body)) and not re.search(
        r"부족|모자|남|필요|면제|대체|제외|합계|계산|차이|초과|이상|미만|중복|인정|때|경우|이라면|이면|따라|→|[+=]|(?:\d+\s*학점).*?(?:\d+\s*학점)",body)
    if simple and typed and len(typed.rows)==1 and not typed.interview_ids and len(typed.fields)==1:
        row=typed.rows[0];key=typed.fields[0]
        if key in ('credits','course_code','english_name') and row.get('kind')=='CourseOffering':
            label={'credits':'학점','course_code':'학수번호','english_name':'영문명'}[key]
            value=str(row[key])+('학점' if key=='credits' else '')
            if n%3==1:return f"{row['course_name']} 과목표에 적힌 {label} 값은 {value}입니다."
            return f"{value}입니다. 과목표의 {row['course_name']} 항목에서 확인할 수 있어요."
        if row.get('kind')=='CurriculumTrack' and key in ('graduation_total_credits','major_total_credits','general_total_credits','balanced_credits','major_required_credits'):
            label={'graduation_total_credits':'졸업 총학점','major_total_credits':'전공','general_total_credits':'전체 교양','balanced_credits':'균형교양','major_required_credits':'전공필수'}[key]
            if n%3==1:return f"{row['degree_track']}에서 필요한 {label}은 {row[key]}학점입니다."
            return f"{row[key]}학점이에요. {row['degree_track']}의 {label} 기준입니다."
    if typed and typed.route=='department_courses' and len(typed.rows)==1 and set(typed.fields)=={'course_name','course_code','modality','suggested_year_term'} and '졸업 요건' not in body:
        row=typed.rows[0];year,semester=row['suggested_year_term'].split('-')
        if n%3==1:return f"{row['course_name']}({row['course_code']})의 권장 이수 시기는 {year}학년 {semester}학기입니다."
        return f"{year}학년 {semester}학기에 듣기를 권장해요. 학과 표의 과목은 {row['course_name']}({row['course_code']})입니다."
    if n%3==2 and '반드시 이수해야 합니다.' in body:return body.replace('반드시 이수해야 합니다.','빠짐없이 이수해야 해요.',1)
    if n%3==1 and '반드시 이수해야 합니다.' in body:return body.replace('반드시 이수해야 합니다.','꼭 이수해야 해요.',1)
    # Factual fields and units remain intact. Avoid reordering conditional or anaphoric statements.
    if n%3==2 and " / " in body and not re.search("대신|이전|후자|전자의|그다음|먼저|순서|→",body):
        return body.replace(" / ","\n")
    changes=(("학점입니다.","학점이에요."),("시수입니다.","시수예요."),("학기입니다.","학기예요."),("과목입니다.","과목이에요."),
             ("부족합니다.","부족해요."),("남습니다.","남아요."),("충족합니다.","충족해요."),("필요합니다.","필요해요."),
             ("들어갑니다.","포함됩니다."),("해당합니다.","해당해요."),("있습니다.","있어요."),("없습니다.","없어요."),
             ("확인해 주세요.","확인해 보세요."),("언제든 말씀해 주세요.","편하게 말씀해 주세요."))
    if n%3==2:
        changes=(("학점입니다.","학점으로 확인됩니다."),("시수입니다.","시수로 편성돼 있습니다."),("부족합니다.","더 필요합니다."),
                 ("과목입니다.","과목으로 편성돼 있습니다."),("판정은 ","판정 결과는 "),("합계는 ","모두 더하면 "),*changes)
    for a,b in changes:
        if a!=b and a in body:
            return body.replace(a,b,1)
    if n%3==2 and body=="어떤 과목이나 졸업요건이 궁금하세요?":return "궁금한 과목이나 이수 조건을 알려주세요."
    return body
