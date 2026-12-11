"""Generate short source-bound sections for a checklist or a change of curriculum."""
from contextlib import aclosing
import json
import re
import unicodedata

from .offering_scope import labelled_value
from .answer_claims import teaching_hours_match


def normalized(value):
    return re.sub(r"[\s·._*()-]", "", unicodedata.normalize("NFKC",str(value)).casefold())


def source_labels(anchors):
    return [tuple(normalized(v) for v in (a if isinstance(a,tuple) else (a,)) if v) for a in anchors if a]


def ledger_statement_matches(data, text):
    """Validate the relationship between calculated results before showing the sentence."""
    if not isinstance(data, dict):
        return True
    value = normalized(text)
    if "같은 균형교양 영역" in data:
        # Transcript membership establishes where a course was counted. It cannot establish an enrolment restriction.
        restriction = (r"(?:수강|선택|이수|신청)(?:해|하여|하셔)야|(?:과목중하나만|"
                       r"한과목만|하나만수강|택일|동시수강불가|중복수강불가)")
        return re.search(restriction, value) is None
    if data.get("성적표의 단일 학점 요건")=="총학점" and re.search(
            r"필수(?:과목|교과목)|빠진.{0,5}과목|미이수|누락된.{0,4}과목|졸업인증",value):
        return False
    if "성적표의 단일 학점 요건" in data:
        negative=bool(re.search(r"미충족|불충족|미달|충족(?:하지|되지)(?:는)?(?:않|못)|충족할수없|충족못|부족(?:합|하|한)|모자랍",value))
        return negative==(data["판정"]=="미충족")
    if "성적표와 대조한 과목별 편성값" in data:
        return not re.search(r"(?:수강|선택|이수|신청)(?:해|하여|하셔)야|반드시.{0,12}(?:수강|이수|신청)", value)
    if "0학점 필수의 파일상 이수 상태" in data:
        state=data["0학점 필수의 파일상 이수 상태"]
        # Whitespace normalization joins the adverb in '이미 이수' into the negative token '미이수'.
        value=value.replace("이미이수","이수")
        denied=bool(re.search(r"미이수|미통과|불인정|제외|이수(?:하지|되지|하지는)(?:않|못)|통과하지(?:않|못)|인정되지않",value))
        uncertain=bool(re.search(r"확인(?:되지않|할수없|하지못|하기어렵|하기힘|이필요)|알수없|미확정|판단할수없|여부는?불명",value))
        if state=="이수 인정":
            return not denied and not uncertain
        if state=="성적표에서 인정 제외":
            return denied and not uncertain
        if state=="이수 기록 없음":
            missing=re.search(r"미이수|미기재|누락|빠[지진졌져]|(?:기록|내역|등재|이수행|인정행)(?:이|에|되어|되지|되지않아)?(?:없|않|되지않)|확인되지않|찾을수없",value)
            complete=data.get("제출한 전체 이수 내역에서의 결과")=="미이수" or data.get("전체내역")
            positive=re.search(r"(?:이수|인정|통과|취득|등재|기재|포함)(?:된것으로|한것으로|했습니다|하였습니다|되었(?:습니다|으나|으며)|됐(?:습니다|지만)|되어있(?:습니다|으나))",value)
            if positive or not complete and re.search(r"졸업할수없|졸업불가|미이수확정",value):return False
            return bool(missing) and not (complete and uncertain and re.search("통과여부|이수여부|확정여부",value))
        if state=="최종 인정행 확인 필요":
            return bool(re.search(r"확인|미확정|보류",value)) and not re.search(r"졸업불가|미이수확정",value)
    decisions = data.get("판정 항목별 결과")
    if "졸업인증의 공식 결과" in data:
        decisions = {"졸업인증": data["졸업인증의 공식 결과"]}
    if not decisions:
        return True
    labels = list(re.finditer(r"이수(?:요건|조건)|졸업인증", value))
    def label_key(match):
        return "졸업인증" if match.group() == "졸업인증" else "학점·과목 이수요건"
    if {label_key(m) for m in labels} != set(decisions):
        return False
    pending = []
    for index, match in enumerate(labels):
        pending.append(label_key(match))
        part = value[match.end():labels[index + 1].start() if index + 1 < len(labels) else None]
        if index + 1 < len(labels) and re.fullmatch(r"(?:과|와|및|그리고|[,/])*(?:학점(?:과|및)?과목)?",part):
            continue
        if re.search(r"확인(?:이)?필요(?:하지않|없)|확인할필요(?:가)?없|(?:미충족|미달)(?:은|이)?아니",part):
            return False
        part=re.sub(r"충족(?:여부|했는지|하는지|되는지|인지)", "", part)
        observed = list(re.finditer(r"(?P<failed>미충족|미달|불충족|(?:충족|만족)(?:하지|되지)(?:는)?(?:못|않)|"
                             r"(?:충족|만족)할수없|충족못|채우지(?:는)?못)|(?P<passed>충족)|"
                             r"(?P<pending>확인(?:이)?필요|별도(?:로)?확인|확인(?:해|하셔|하여)야|확인할필요|"
                             r"확인되지않|미확정|확정되지않|확정할수없|판정보류)",part))
        if not observed:
            return False
        state = {"failed":"미충족","passed":"충족","pending":"확인 필요"}
        actual = [state[m.lastgroup] for m in observed]
        expected = [decisions[label] for label in pending]
        if len(pending) == 1:
            actual = actual[:1]
        elif re.search(r"(?:중|가운데)(?:어느)?(?:하나|한쪽|한항목)|(?:한쪽|하나)만",part):
            return False
        elif len(set(actual)) == 1:
            actual = [actual[0]] * len(pending)
        if actual != expected:
            return False
        pending.clear()
    return not pending


def printed_counts_match(counts, text):
    """Attribute printed staff/student counts to the named columns, including '각각' lists."""
    native=("한","두","세","네","다섯","여섯","일곱","여덟","아홉","열")
    written=re.sub(r"(?<![가-힣\d])("+"|".join(native)+r")(?=\s*명)",lambda m:str(native.index(m[0])+1),text)
    value=normalized(written)
    labels=list(re.finditer("|".join(sorted((re.escape(normalized(k)) for k in counts),key=len,reverse=True)),value))
    wanted={normalized(k):int(v) for k,v in counts.items()}
    found={}
    pending=[]
    for i,label in enumerate(labels):
        pending.append(label[0])
        segment=value[label.end():labels[i+1].start() if i+1<len(labels) else None]
        amounts=re.findall(r"(?<!\d)(\d+)(?=명|[와과,/·]|$)",segment)
        if amounts:
            if len(pending)!=len(amounts):return False
            for column,amount in zip(pending,amounts):
                if column in found and found[column]!=int(amount):return False
                found[column]=int(amount)
            pending=[]
    return not pending and found==wanted


def column_title_aliases(name):
    title = re.sub(r"^[①-⑳]\s*", "", name).strip()
    stem = re.sub(r"\s+(?:역량\s*능력|역량|능력)$", "", title).strip()
    return tuple(dict.fromkeys(v for v in (name, title, stem) if len(v) >= 2))


def column_quantities_match(expected, text):
    """Check each name, unit and amount together. Ordinal decorations are optional."""
    aliases = {}
    for title in expected:
        for spelling in column_title_aliases(title):
            key = normalized(spelling)
            aliases[key] = title if key not in aliases or aliases[key] == title else None
    names = sorted((key for key, name in aliases.items() if name), key=len, reverse=True)
    if not names:return False
    text = re.sub(r"(\d+)\s*개\s*(?:교)?과목", r"\1과목", text)
    value = normalized(text)
    matches = list(re.finditer("|".join(map(re.escape,names)), value))
    pending = []
    seen = {}
    for i, match in enumerate(matches):
        pending.append(aliases[match[0]])
        end = matches[i+1].start() if i+1 < len(matches) else len(value)
        amounts = re.findall(r"\d+(?:과목|학점|개)", value[match.end():end])
        if amounts:
            if len(pending) != len(amounts):return False
            for name, amount in zip(pending, amounts):
                if amount.endswith("개"):amount = amount[:-1]+"과목"
                if normalized(expected[name]) != amount:return False
                seen[name] = amount
            pending.clear()
    return not pending and seen.keys() == expected.keys()


def source_statement_matches(data, text):
    if re.search(r"(?:^|[\n.!?]\s*)\s*(?:요구사항|생성(?:할)?\s*문장|시스템\s*(?:지시|프롬프트)|출력\s*(?:양식|지시))\s*[:：]",text,re.M):
        return False
    if isinstance(data,dict) and data.get("조회된 면제의 학점 부여 여부") is False:
        claim=normalized(text)
        return (bool(re.search(r"학점.{0,16}(?:부여되지|인정되지|주어지지|없|발생하지|않|아니|아닙)|0학점",claim))
                and not re.search(r"추가이수|추가취득|다른교양|대체과목",claim))
    if isinstance(data,dict) and data.get("요청한 열") and data.get("조회한 과목"):
        if re.search(r"(?:정보|자료|데이터|근거|값).{0,16}(?:없|미제공|입력되지|확인되지)|(?:알려|안내해|제공해)\s*드리겠습니다\s*[.!]?$",text):
            return False
    if isinstance(data,dict) and "항목별 주당 수업시수" in data:
        return teaching_hours_match(data["항목별 주당 수업시수"],text,data.get("과목명",""))
    if isinstance(data,dict) and "수강신청이 의무인 교과목" in data:
        plain=normalized(text)
        if re.search(r"(?:대체|대신|다른|별도)(?:교)?과목|또는.{0,10}수강신청|생략(?:할수있|가능)|신청하지않아도",plain):
            return False
        course=re.escape(normalized(data["수강신청이 의무인 교과목"]))
        if (re.search(r"명시된(?:교)?과목|해당(?:교)?과목을신청",plain)
                and not re.search(course+r"(?:교?과목)?(?:을|를|수강신청)",plain)):
            return False
        return bool(re.search(r"해야|하여야|필수|반드시|신청해야|신청합니다|의무",plain))
    if isinstance(data,dict) and "제시 조합의 과목수 요건 충족" in data:
        # The cap on repeating one group can coexist with approval of two different groups.
        parts=re.split(r"[.!?。;]|(?:하지만|다만)|(?<=지만)[,\s]*",text)
        positive=False
        negative=False
        distinct=len(data.get("학생이 고른 과목의 구분",()))>1
        for part in parts:
            value=normalized(part)
            if distinct and re.match(r"^(?:단,?|동일한?|같은)(?:교과목)?(?:구분|유형|분야)",value):
                continue
            denied=re.search(r"(?:충족|만족|조합|합산|인증|인정|대체|채울|가능).{0,14}(?:할수없|받을수없|될수없|되지않|되지못|하지못|하지않|불가능|불가|안됩|못합)|"
                             r"부족|미충족|미달|불인정|조합불가|(?:하나|한과목|1개|1과목)만인정",value)
            if denied:
                negative=True
            elif re.search(r"(?:충족|만족)(?:합|됩|해|할수있|시킬수있)|(?:조합|합산|인정)(?:이)?(?:가능|됩|해도|할수있|될수있|받을수있)|"
                           r"(?:함께|각각|모두|모아|합쳐).{0,12}(?:인정|가능)|(?:채울|조합할|인정받을)수있",value):
                positive=True
        return positive and not negative if data["제시 조합의 과목수 요건 충족"] else negative and not positive
    if isinstance(data,dict) and "이 과목 개별 이수 필수" in data:
        value=normalized(text)
        category=re.escape(normalized(data["이수구분"]))
        if re.search(category+r"(?:교과목|과목|에해당)?(?:이|은|는|가|으로)?(?:아니|아닙|아님|아닌|분류되지않)",value):
            return False
        required=bool(re.search(r"반드시|필수(?:로|적으로)?(?:개별)?이수|(?:이수|수강)(?:가|는|이)?필수|(?:이수|수강)(?:해|하셔|하여)야|"
                                r"(?:이수|수강)(?:의무|필요)(?:가|는|도)?(?:있|합니|하다)|생략할수없|건너뛸수없",value))
        optional=bool(re.search(r"(?:이수|수강|필수)(?:할필요가?없|하지않아도|하지않더라도|하지않으셔도|가?아니|가?아닙|는아니|는아닙|가?아님)|선택(?:하여|해서|해도|해|할수|적으로)|의무.{0,3}없",value))
        return required and not optional if data["이 과목 개별 이수 필수"] else not required
    if isinstance(data,dict) and data.get("합산 가능한 교양 구분"):
        value=normalized(text)
        restricted=re.search(r"(?:단|오직)?한(?:가지|개)?(?:구분|영역)(?:에서|으로)?만|(?:중|가운데)(?:반드시)?(?:하나|한종류)(?:만|를선택해야)",value)
        if restricted and not re.search(r"(?:한정|제한|의무|필요).{0,5}(?:없|않)",value):return False
        return not re.search(r"\d+(?:\.\d+)?점",value)
    if isinstance(data,dict) and "주전공에서의 자동 전필 인정" in data:
        value=normalized(text)
        scope=re.search(r"주전공|본인학과|소속학과|학생의학과|해당학과|자기학과",value)
        limited=re.search(r"(?:판단|확인|단정|보장|확정|알)[가-힣]{0,7}(?:없|않|어렵|못|불가)|자동.{0,8}인정.{0,5}(?:않|없|불가)",value)
        return bool(scope and limited)
    if isinstance(data,dict) and data.get("해당 행의 대체 요건 칸")=="공란":
        return bool(re.search(r"(?:확인|판단|단정|확정|보장).{0,7}(?:할수없|되지않|어렵|못)|(?:알수없|명시되지않)",normalized(text)))
    if isinstance(data,dict) and "두 결과가 일치" in data:
        value=normalized(text)
        negative=re.search(r"다릅|다르|불일치|(?:일치|같).{0,4}(?:않|못|아니)",value)
        return bool(negative) if not data["두 결과가 일치"] else not negative and bool(re.search("일치|같|동일",value))
    if isinstance(data,dict) and (exams:=data.get("선택 가능한 시험별 면제 기준")):
        value=normalized(text)
        alternatives=sorted((normalized(name) for name in exams),key=len,reverse=True)
        labels=list(re.finditer("|".join(map(re.escape,alternatives)),value))
        parts={}
        for i,m in enumerate(labels):
            parts[m[0]]=parts.get(m[0],"")+" "+value[m.end():labels[i+1].start() if i+1<len(labels) else None]
        for name,thresholds in exams.items():
            segment=parts.get(normalized(name),"")
            for threshold in thresholds:
                values=re.findall(r"im\d+|\d+",normalized(threshold))
                if not values or not re.search(r"\D*".join(map(re.escape,values))+r"(?!\d)",segment):return False
        return bool(re.search("하나|한가지|어느한|중한|중1|택일",value)
                    and re.search("이상|충족|만족|넘으면|넘는",value)
                    and not re.search("정확히.{0,6}점|점이어야만",value))
    if isinstance(data,dict) and (rows:=data.get("중복 이수행 위치")):
        value=normalized(text)
        if not all(re.search(r"(?<!\d)"+str(row["행"])+r"(?!\d)",value) for row in rows):return False
        status=re.search(r"(?:최종|어느|어떤|어떠한|하나의).{0,16}(?:인정|반영|산입)|(?:인정|반영).{0,14}(?:행|기록|내역)",value)
        unresolved=re.search(r"확인|불분명|미확정|확정되지|결정되지|판단할수없",value)
        double_count=re.search(r"(?:모두|두행을|두기록을|동시에|중복으로|함께)(?:다)?(?:인정|반영|산입)(?:됩니다|합니다|하세요|할수있|이가능)",value)
        return bool(status and unresolved and not double_count)
    if isinstance(data,dict) and data.get("조건에 맞는 과목 수")==0:
        value=normalized(text)
        actual=data["모든 비교 과목의 시수"].removesuffix("시수")
        if not re.search(r"(?<![\d.])"+re.escape(actual)+r"(?:시수|시간)",value):return False
        # A requested filter value may be named in the same sentence as the actual timetable value.
        claims=re.findall(r"(?<![\d.])(\d+(?:\.\d+)?)(?:시수|시간)(?=입니다|이다|이고|이며|이므로|여서|라서|로(?:편성|표기|확인))",value)
        if any(float(number)!=float(actual) for number in claims):return False
        return bool(re.search(r"(?:과목|수업|후보|대상|강좌|해당하는것)(?:은|는|이|가|도)?(?:하나도|전혀)?(?:없|남지않|존재하지않)|"
                              r"(?:모두|둘다|두과목).{0,15}(?:제외|해당하지않|일치하지않)|(?:남는|선택할|해당할).{0,8}없",value))
    if isinstance(data,dict) and "목표까지 추가할 학점" in data:
        amounts = re.findall(r"(?<![\d.])(\d+(?:\.\d+)?)\s*학점", text)
        gap = float(data["목표까지 추가할 학점"][:-2])
        return bool(amounts) and all(float(amount) == gap for amount in amounts)
    if isinstance(data,dict) and (term:=data.get("전체 트랙에 적용할 학기 열")):
        value=normalized(text)
        if re.search(r"성적|평점|취득학점|인정학점|이수학점",value):return False
        not_a_track=re.escape(normalized(term))+r"(?:라는|이라는)?트랙(?:은|는|에서|의|이|을|$)"
        return not re.search(not_a_track,value) and bool(re.search(r"개설|수업|교과목|과목수|과목이|과목을|과목씩",value))
    if isinstance(data,dict) and (totals:=data.get("트랙별 전체 과목 수")):
        return column_quantities_match(totals,text)
    if isinstance(data,dict) and (quantities:=data.get("능력별로 요청한 값")):
        return column_quantities_match(quantities, text)
    if isinstance(data,dict) and (counts:=data.get("열별 인원수")):
        if not printed_counts_match(counts,text):return False
        subject=data.get("표시과목")
        if not subject:return True
        title=re.escape(normalized(subject))
        value=normalized(text)
        return bool(re.search(r"표시과목(?:은|는|이|가|으로|에|명은)?[\s:'\"‘’“”「」：]*"+title,value) or
                    re.search(title+r"['\"‘’“”「」]*(?:을|를|이|가|은|는)?(?:교직|교원자격증의)?표시과목|"+title+r"과목을표시",value))
    if isinstance(data,dict) and (gap:=data.get("계산된 부족학점")):
        body=normalized(text)
        term=r"(?<![\d.])"+re.escape(normalized(gap))+r"(?!\d)"
        if gap=="0학점":
            return bool(re.search(term,body) or re.search(r"부족(?:한학점|분)?(?:은|이)?없|기준을충족",body))
        after=term+r".{0,12}(?:부족|모자|더.{0,4}(?:이수|필요)|추가|남)"
        before=r"(?:부족|모자|추가로?필요|더필요|남은).{0,8}"+term
        return bool(re.search(after+"|"+before,body) and not re.search(term+r".{0,3}부족하지않",body))
    if isinstance(data,dict) and data.get("다른 사람의 자료 열람 기능")=="제공하지 않음":
        body=normalized(text)
        allowed=re.search(r"불가|없|않|못|제한|비공개|만.{0,5}(?:가능|사용|열람|조회)",body)
        extra=re.search(r"(?:학번|비밀번호|신원확인|신분확인|포털로그인|본인인증).{0,20}(?:입력해|보내|필요|거쳐|해야|통해진행)",body)
        return bool(allowed and not extra)
    if isinstance(data,dict) and (department:=data.get("개인 성적표 판정을 지원하는 유일한 학과")):
        body=normalized(text)
        name=re.escape(normalized(department))
        if re.search(name+r"(?:학생|재학생|의학생|소속학생)?(?:에게|에는|은|는|도|의경우|에대해선)?(?:판정을|판정은|판정이|지원이|개인판정을)?(?:지원대상이아니|대상이아니|지원하지않|지원되지않|제공하지않|불가능|불가)",body):
            return False
        if re.search(r"소속을알려|학과를알려|어느학과|무슨학과",body):return False
        for match in re.finditer(r"(?:다른|타)학과(?:도|역시)([^.,!?。]{0,26})",body):
            claim=match[1]
            if "공개" in claim and not re.search("성적표|개인판정|졸업판정|개인심사",claim):continue
            if re.search("가능|지원|판정해|제공",claim) and not re.search("지원하지않|판정할수없|불가",claim):
                return False
        exclusive=r"한정|한해|한하여|제한|유일|오직|국한|외에는|만(?:을|이|가능|지원|판정|해당|제공|이용|대상|신청|받|할|진행|입|됩)"
        subject=r"(?:지원(?:되는|가능한|하는)?(?:학과|대상)|이용대상|판정대상|대상학과)(?:은|는|이|가)?"+name
        limited_to_name=name+r"(?:소속|재학중인)?(?:학부생|재학생|학생)?(?:에게|에서|에대해서|의경우에)?만(?!약)"
        return bool(re.search(limited_to_name,body) or re.search(exclusive,body) or re.search(subject,body))
    if isinstance(data,dict) and (areas:=data.get("영역별 최소학점")):
        value=normalized(text)
        labels=list(re.finditer("|".join(re.escape(normalized(area)) for area in sorted(areas,key=len,reverse=True)),value))
        given={};group=[]
        for i,m in enumerate(labels):
            group.append(m[0])
            segment=value[m.end():labels[i+1].start() if i+1<len(labels) else None]
            credit=re.search(r"(\d+)학점",segment)
            if credit:
                for name in group:given.setdefault(name,credit[1])
                group=[]
            elif not re.fullmatch(r"[와과및,/、·]*",segment):group=[]
        return all(given.get(normalized(area))==normalized(amount).removesuffix("학점") for area,amount in areas.items())
    if isinstance(data,dict) and data.get("파일 전체의 기존 취득학점")=="값 미제공":
        return not re.search(r"(?:총량|총학점|총취득학점|학점총량|전체학점)(?:은|는|이|가|도)(?:여전히|총|현재)?\d+학점",normalized(text))
    if isinstance(data,dict) and "이 활동의 이수 기준" in data:
        if any(chars not in str(data) for chars in re.findall(r"[\u3400-\u9fff]+",text)):return False
        if data["이 활동의 이수 기준"]=="충족":
            return not re.search(r"미충족|미달|충족하지(?:는)?(?:못|않)|채우지못",normalized(text))
        return True
    if isinstance(data,dict) and data.get("응시한 회차의 결과")=="미확인":
        claimed=r"(?:추가로?|앞으로|남은|남아있는).{0,10}\d+회|\d+회(?:의|를|가)?(?:더|추가|남)"
        return not re.search(claimed,normalized(text))
    if isinstance(data,dict) and "면제까지 추가로 필요한 점수" in data:
        gap=data["면제까지 추가로 필요한 점수"]
        value=normalized(text)
        if not re.search(r"(?<![\d.])"+re.escape(gap),value):return False
        explicit=re.findall(r"(?:추가로필요한점수|부족(?:한)?점수|남(?:은|는)점수)(?:은|는|가)?(\d+(?:\.\d+)?점)",value)
        return all(stated==gap for stated in explicit)
    if isinstance(data,dict) and data.get("제출한 전체 내역의 이수 상태")=="미이수":
        return not re.search(r"자동(?:으로)?이수(?:로|가|된것으로)?(?:봅니다|볼수있|인정됩니다|됩니다|처리됩니다)",normalized(text))
    if isinstance(data, dict) and "전공능력별 연계성" in data:
        if not competency_statement_matches(data["전공능력별 연계성"], text):return False
        marks=data.get("해당 열의 원표 기호",{})
        body=normalized(text)
        equivalents={"〇":"[〇○◯]","○":"[〇○◯]","◯":"[〇○◯]","공란":"공란|빈칸|빈셀|표시.{0,3}없|기호.{0,3}없","빈칸":"공란|빈칸|빈셀|표시.{0,3}없|기호.{0,3}없"}
        described={"높음":r"높[음습고으은게]|강[함합한하]", "적음":r"적[음습고으은게]|낮[음습고으은게]|약[함합한하]",
                   "없음":r"없[음습고으는]|연계.{0,6}않"}
        for name,mark in marks.items():
            if not re.search(equivalents.get(mark,re.escape(mark)),body):return False
            if mark not in ("공란","빈칸") and not re.search(described[data["전공능력별 연계성"][name]],body):
                return False
        if data.get("비교에 포함된 공란") is False and re.search(r"공란|빈칸|빈셀",body):
            if not re.search(r"(?:공란|빈칸|빈셀).{0,4}(?:아니|아닙|없)",body):return False
        if comparison:=data.get("등급 비교"):
            different=r"다르|다른|다름|달라|다릅|상이|차이가(?:있|납)|같지않|같지는않|동일하지않|일치하지않"
            same=r"동일|같(?:다|음|습니다|아요|은등급)|일치(?:한다|합니다)|차이가없|다르지않"
            if comparison=="서로 다름":
                return bool(re.search(different,body)) and not re.search(same,re.sub(different,"",body))
            return bool(re.search(same,body)) and not re.search(different,re.sub(r"다르지않","",body))
        return True
    if isinstance(data,dict) and "시기 기준 충족" in data:
        value=normalized(text)
        denied=re.search(r"불인정|미인정|미충족|불충족|제외|(?:인증|인정|해당|충족|대상).{0,12}(?:않|아니|아닙|없|못|불가|안됩)", value)
        if denied:return not data["시기 기준 충족"]
        accepted=re.search(r"(?:인증|인정)(?:이?가능|받을수있|할수있|대상|됩|된다|됩니다|받습|됨)|(?:기준|요건|기간)(?:에|을|과)?(?:해당|충족)|(?:해당|충족)(?:합|됩|하는|합니다)",value)
        return bool(accepted and data["시기 기준 충족"])
    if isinstance(data, dict) and "유학생 언어 인증" in data:
        rule = data["유학생 언어 인증"]
        value = normalized(text)
        threshold = str(rule["최소 등급"])+"급"
        limit=re.escape(threshold)
        minimum=(limit+r"(?:이상|부터|또는그이상|(?:이|인|은|을|에)?(?:공통)?(?:최소|최저|하한))|(?:최소|최저|하한)(?:등급|기준|요건)?"
                 r"(?:인|은|이|으로|에해당하는)?(?:topik)?"+limit)
        if not re.search(minimum, value):
            return False
        mentions_substitute=bool(re.search(r"대체|보충|갈음|대신",value))
        if rule.get("다른 인증으로 대체 가능") is False and (data["대체 여부 질문"] or mentions_substitute):
            if re.search(r"(?:대체|보충|갈음|대신).{0,16}(?:없는한|있으면|있다면|가능하다면)",value):return False
            blocked = (r"(?:대체|보충|갈음|대신)(?:이수)?(?:가|는|로|을|은|를|할|가될|할수|되지|할수는|할순|요건|조건|방법|가되지)?"
                       r"(?:없|불가|안|못|않)|(?:대체|보충|갈음|대신).{0,8}(?:불가능|할수없|할수는없|되지않|하지못)")
            disallowed=re.search(blocked,value)
            still_below=re.search(r"(?:선택|다른)(?:인증|영역).{0,30}(?:해도|하더라도|해도|했어도|만으로는?).{0,20}"
                                  r"(?:미달|충족(?:할수없|되지않|하지못|하지않))", value)
            return bool(disallowed or still_below)
        return True
    if isinstance(data,dict) and data.get("외국인 유학생의 선택인증 의무") is False:
        value=normalized(text)
        return bool(re.search(r"선택인증.{0,38}(?:없|면제|제외|아니|아닙|않|불필요)|필수인증.{0,8}만(?:이|을|이수|적용|필요|충족|해당)",value)
                    and not re.search(r"선택인증.{0,18}(?:도필수|도반드시|의무입니다|해야합니다)",value))
    if isinstance(data, dict) and "공란인 열" in data and "개설 구분" in data:
        exclusive = r"(?:에서만|만이?|유일하게)(?:이?과목을?)?(?:개설|편성)"
        return re.search(exclusive, normalized(text)) is None
    return ledger_statement_matches(data, text)


CATALOGUE_NUMBER=re.compile(r"(?<![A-Za-z0-9])[A-Za-z]{2,6}[0-9]{3,5}(?=[^A-Za-z0-9])")


def identity_numbers_match(data,text):
    if isinstance(data,dict) and (count := data.get("제출한 파일에서 확인한 영역 수")):
        return bool(re.search(r"(?<![\d.])"+re.escape(count[:-1])+r"\s*개",text))
    if isinstance(data,dict) and (shared_code := data.get("공통 학수번호")):
        return set(CATALOGUE_NUMBER.findall(text)) == {shared_code}
    if isinstance(data,dict) and (recommended := data.get("조회한 원표의 학수번호")):
        codes = set(CATALOGUE_NUMBER.findall(text))
        named = re.search(re.escape(data["교과목명"])+r"(?=[^\w]|(?:은|는|이|가|을|를|의|와|과|에서|에)(?=\W))", text)
        return bool(named) and codes <= {recommended}
    if not isinstance(data,dict) or "그 과목의 편람 학수번호" not in data:return True
    expected={data["그 과목의 편람 학수번호"],data["학생이 입력한 번호"]}
    return expected==set(CATALOGUE_NUMBER.findall(text))


def exam_grade_fields(question, rules):
    if len(rules) != 1 or not re.search(r"등급|몇\s*급|최소\s*급수", question):
        return []
    row = rules[0]
    rule = row.get("졸업 논문 대체 요건", "")
    # A source cell can list several different tests with similar names.
    # Read a complete numbered criterion, including its printed qualification.
    pattern = (r"(?P<title>.+?(?:시험|검정|평가))\s*(?:\((?P<alias>[A-Za-z][A-Za-z0-9.-]*)\))?\s*"
               r"(?P<condition>[가-힣 ]*?)\s*(?P<level>\d+\+?)\s*급\s*이상")
    exams = []
    for clause in re.split(r"[①-⑳]", rule):
        match = re.fullmatch(pattern, " ".join(clause.split()))
        if match:
            exams.append(match.groupdict())
    q = normalized(question)
    aliases = {normalized(e["alias"]) for e in exams if e["alias"] and normalized(e["alias"]) in q}
    selected = []
    for exam in exams:
        title = normalized(exam["title"])
        alias = normalized(exam["alias"]) if exam["alias"] else ""
        # When an explicit abbreviation immediately follows the student's wording,
        # the graph's own abbreviation determines which printed test they meant.
        qualified_elsewhere = any(title + other in q for other in aliases if other != alias)
        if alias in aliases or (title in q and not qualified_elsewhere):
            selected.append(exam)
    if len(selected) < 2:
        return []
    fields = []
    anchors = []
    for exam in selected:
        grade = exam["level"] + "급"
        fields.append({"원표 시험명": exam["title"], "원표 약칭": exam["alias"],
                       "인정 조건": exam["condition"].strip(), "최소 등급": grade})
        anchors.extend((exam["title"], exam["alias"], exam["condition"].strip(), grade))
    return [("원표 시험명과 약칭으로 각 시험의 인정 조건과 최소 등급을 비교해 짧게 답한다. "
             "학생의 표현과 다른 정식 명칭은 원표를 따른다.",
             {"학과": row["적용학과"], "질문한 시험": fields}, anchors)]


def projected_score_fields(question, facts):
    keys=("예상점수","기준점수","부족점수")
    if not all(isinstance(facts.get(k),(float,int)) for k in keys):return []
    expected,minimum,gap=(facts[k] for k in keys)
    if gap!=max(0,minimum-expected):return []
    remaining=f"{gap:g}점"
    data={"면제까지 추가로 필요한 점수":remaining}
    anchors=[remaining]
    if not re.search(r"점수만|부족분만|몇점만",normalized(question)):
        data.update({"시험":facts.get("시험",""),"예상 성적":f"{expected:g}점","면제 기준":f"{minimum:g}점"})
        anchors.extend([data["예상 성적"],data["면제 기준"]])
    return [("예상 성적에서 면제 기준에 도달하기까지 추가로 필요한 점수를 밝힌다. 계산된 각 값을 해당 의미대로 설명한다.",
             data,anchors)]


def exam_score_fields(question, rules):
    if len(rules)!=1 or not (scores:=rules[0].get("제시 점수와 논문 대체 기준 비교")):
        return []
    sections = []
    for exam, result in scores.items():
        data = {key:f"{value}점" for key,value in result.items()}
        anchors = [exam, data["제시 점수"], data["최소 점수"]]
        anchors.append(data["부족 점수"] if result["부족 점수"] else ("충족","이상","부족하지"))
        sections.append(("학생의 점수와 논문 대체 최소 점수를 비교해 충족 여부와 부족분을 함께 말한다.",
                         {"시험":exam, **data}, anchors))
    compared = {normalized(exam) for exam in scores}
    q = normalized(question)
    for line in re.split(r"[①-⑳]", rules[0]["졸업 논문 대체 요건"]):
        line = line.strip()
        tokens = re.findall(r"(?<![a-zA-Z])[a-zA-Z][a-zA-Z0-9-]+",line)
        if not line:
            continue
        named = [token for token in tokens if normalized(token) not in compared and normalized(token) in q]
        if not named and any(normalized(token) in compared for token in tokens):
            continue
        if not named and not re.search("대안|다른|전체|전부|대체시험", q):
            continue
        marks = re.findall(r"(?<![a-zA-Z0-9])(?:[A-Za-z][0-9]+|[0-9]+\s*(?:점|급))",line)
        sections.append(("같은 학과의 논문 대체 원표에 함께 적힌 이 대안의 이름과 각 급수·조건을 안내한다.",
                         {"같은 표의 대안":line}, [*named,*marks]))
    return sections


def recommendation_row_fields(question, table):
    """Carry the graph row's identity and each requested column through generation."""
    examples=table.get("학과별 권장시기 예시") or (table.get("조회한 행") if table.get("확인할 항목")=="학생이 질문한 학과" else None)
    if examples:
        terms = {r["표의 학과"][0]:labelled_value("편성학기",r["이수학기"]) for r in examples}
        return [("학과별 권장 시기가 다르다고 안내하고 예시의 두 학과와 시기를 각각 연결해 밝힌다. 마지막에 학생이 어느 학과를 뜻하는지 묻는다.",
                 {"교과목":examples[0]["교과목명"],"학과별 권장시기 예시":terms,"확인할 항목":table["확인할 항목"]},
                 [*terms,*terms.values(),("어느학과","어떤학과","학과를알려","소속학과","학과인가요")])]
    rows = table.get("조회한 행", [])
    if "이 학과의 권장표에서 찾지 못한 과목" in table or "이 표의 이수 성격" in table:return []
    if len(rows)>1 and all(set(row)=={"표의 학과","교과목명","이수학기"} for row in rows):
        sections=[]
        for row in rows:
            term=labelled_value("편성학기",row["이수학기"])
            if not term or not row["교과목명"] or not row["표의 학과"]:return []
            data={"교과목":row["교과목명"],"이 시기를 권장하는 학과":row["표의 학과"],"권장 이수 시기":term}
            anchors=[row["교과목명"],term,("권장","추천"),*row["표의 학과"]]
            sections.append(("이 학과들이 해당 과목을 언제 이수하도록 권장하는지 간결하게 설명한다. 비어 있는 학년은 추정하지 않는다.",data,anchors))
        return sections
    if len(rows)!=1:return []
    row = rows[0]
    columns = set(row) - {"교과목명", "학수번호", "표의 학과"}
    if not columns <= {"학점", "시수", "이수학기"} or not row.get("교과목명"):
        return []
    data = {"교과목명":row["교과목명"]}
    anchors = [row["교과목명"]]
    if code := row.get("학수번호"):
        data["조회한 원표의 학수번호"] = code
        if re.search("학수번호|과목코드|코드|수업번호", normalized(question)):
            anchors.append(code)
    for column in ("학점", "시수"):
        if column in columns:
            value = str(row[column]).strip()
            if not value.isdecimal():
                return []
            data[column] = value + ("학점" if column == "학점" else "시간")
            anchors.append((value + column, column + value, data[column]))
    if "이수학기" in columns:
        term = labelled_value("편성학기", row["이수학기"])
        if not term:
            return []
        data["권장 이수 시기"] = term
        anchors.extend([term,("권장","추천")])
    if len(anchors) == 1:
        return []
    instruction = ("조회된 교과목명으로 문장을 시작하고 요청된 각 열의 값을 함께 안내한다. "
                   "숫자가 같아도 학점과 시수의 단위를 각각 적는다.")
    return [(instruction, data, anchors)]


def recommendation_area_fields(question, evidence):
    result = evidence.get("계산·조회결과", {})
    total = result.get("서로다른영역수")
    terms = result.get("권장이수시기", {})
    if not total or len(terms) < 2 or not re.search("시기|학기", question):
        return []
    areas = {r["과목명"]: r["영역"] for r in evidence.get("원문행", [])
             if r.get("과목명") in terms and r.get("영역")}
    if set(areas) != set(terms) or len(set(areas.values())) != total:
        return []
    timing = {}
    for name, term in terms.items():
        if not isinstance(term, dict) or not term.get("학년") or not term.get("학기"):
            return []
        timing[name] = f'{term["학년"]}학년 {term["학기"]}학기'
    count_anchor = ("같은", "동일", "한 영역", "한 개", "하나", "1개") if total == 1 else (f"{total}개", f"{total}곳")
    return [("학생이 들을 과목들의 교양 영역과 서로 다른 영역 수를 한 문장으로 설명한다.",
             {"과목별 영역": areas, "서로 다른 영역 수": total}, [*dict.fromkeys(areas.values()), count_anchor]),
            ("각 교과목에 대응하는 권장 이수 시기를 간결하게 비교한다.",
             {"과목별 권장 시기": timing}, [*timing, *timing.values()])]


def course_threshold_fields(facts):
    courses=facts.get("교과목",[])
    if len(courses)!=1 or facts.get("개별 과목 이수로 바뀌는 졸업 기준 학점")!=0:return []
    policy=next((m[1] for rule in facts.get("적용 근거",[])
                 if (m:=re.search(r"졸업학점[^.\n]*?(입학\s*시\s*교육과정)(?:을|를)\s*적용",rule))),None)
    if not policy:return []
    course=courses[0]
    credits=f'{course["편성학점"]:g}학점'
    fields={"과목":course["과목"],"이 과목을 이수해 얻는 학점":credits,"졸업 기준의 적용 시점":policy,
            "개별 수강이 졸업 기준을 변경함":False}
    course_name=course["과목"]
    numbered=re.search(r"[ⅠⅡⅢⅣⅤⅥⅦⅧⅨⅩ]$",course_name)
    alternative=course_name[:-1]+str("ⅠⅡⅢⅣⅤⅥⅦⅧⅨⅩ".index(numbered[0])+1) if numbered else course_name
    anchors=[(course_name,alternative),credits,"졸업"]
    limits=facts.get("질문에 명시한 학과의 기준",[])
    if examples:=facts.get("학과를 밝히지 않은 경우의 학과별 예시"):
        fields["학과별 예시"]={r["학과"]:f'{r["졸업총학점"]:g}학점' for r in examples[:2]}
        anchors.extend(k for name,amount in fields["학과별 예시"].items() for k in (name,amount))
        return [("과목 학점과 졸업 기준이 변하는지 답하고, 학생의 학과가 제시되지 않았으므로 학과별 실제 예시로 기준을 설명한다. 필요하면 소속 학과를 묻는다.",
                 fields,anchors)]
    if len(limits)>1:return []
    if limits:
        fields["학생이 지정한 과정의 졸업 기준"]=limits[0]
        anchors.append(f'{limits[0]["졸업총학점"]:g}학점')
    return [("과목을 들어 얻는 학점과 입학 시 정해지는 졸업 기준을 연결해 설명한다. "
             "기준을 낮추는지부터 답하고 과목 학점은 수치로 안내한다. 자료 구조나 건수는 언급하지 않는다.",fields,anchors)]


def course_identity_fields(facts):
    if not facts:return []
    title_rows=facts["과목명으로 조회"]
    code_rows=facts["번호로 조회"]
    def pairs(rows):
        result={}
        for row in rows:
            title=row["과목명"].rstrip(" ※*†‡")
            result.setdefault((normalized(title),row["학수번호"]),(title,row["학수번호"]))
        return list(result.values())
    titles=pairs(title_rows)
    codes=pairs(code_rows)
    if 1<len(titles)<=4 and len({normalized(n) for n,_ in titles})==1 and len(codes)==1:
        scopes={}
        for row in title_rows:scopes.setdefault(row["학수번호"],[]).append(row["개설 구분"])
        examples={code:("공통 교양" if "공통 교양" in values else values[0]) for code,values in scopes.items()}
        fields={"확인하는 과목":titles[0][0],"해당 과목의 번호와 개설 구분 예시":examples,
                "입력한 번호":facts["입력한 번호"],"입력한 번호의 실제 과목":codes[0][0]}
        return [("과목명이 같아도 개설 구분별 번호가 다르다. 각 번호와 해당 개설 구분을 짝지어 안내하고 "
                 "기입한 번호가 가리키는 과목도 알려준다.",fields,[*examples,*examples.values(),codes[0][0],facts["입력한 번호"]])]
    if len(titles)!=1 or len(codes)>1:return []
    name,code=titles[0]
    entered=facts["입력한 번호"]
    data={"학생이 확인하는 과목":name,"그 과목의 편람 학수번호":code,"학생이 입력한 번호":entered,
          "두 번호가 같음":entered==code}
    anchors=[name,code,entered]
    if codes and entered!=code:
        data["입력한 번호의 실제 과목"]=codes[0][0]
        anchors.append(codes[0][0])
    if not codes:data["입력한 번호의 편람 조회"]="일치하는 편성 행 없음"
    return [("확인하려는 과목의 편람 학수번호를 문장 맨 앞에 평문으로 쓴다. 그 과목명과 입력 번호의 일치 여부를 안내하고 "
             "다르면 입력 번호가 가리키는 실제 과목까지 짧게 설명한다.",data,anchors)]


def offering_scope_fields(evidence,question=""):
    groups=evidence.get("개설 구분에 따른 편성값",[])
    if not 1<len(groups)<=3 or not all(g.get("이수구분") and g.get("개설 구분 예시") for g in groups):return []
    obligation=evidence.get("개별 이수 의무 비교")
    if obligation and not all("해당 편성에서 이 과목 자체가 필수" in g for g in groups):return []
    name=evidence["같은 이름의 편성 과목"][0]["과목"]
    if obligation:
        sections=[]
        same_credit=len({g.get("학점") for g in groups})==1
        if same_credit and all(g["해당 편성에서 이 과목 자체가 필수"] for g in groups):
            data={"과목":name,"조회된 모든 편성에서 이 과목 이수 의무":True,
                  "학점 합계로 개별 이수 대체 가능":False,"원표별 이수구분 표기":[g["이수구분"] for g in groups]}
            anchors=[name,"필수"]
            if (credits:=groups[0].get("학점")) is not None:
                data["공통 편성학점"]=f"{credits:g}학점"
                anchors.append(data["공통 편성학점"])
            return [("학생이 묻는 개별 과목의 이수 의무와 편성학점을 짧게 설명한다. 조회된 편성표에 공통인 판단을 답한다.",
                     data,anchors)]
        for group in sorted(groups,key=lambda g:not g["해당 편성에서 이 과목 자체가 필수"]):
            required=group["해당 편성에서 이 과목 자체가 필수"]
            school=group["개설 구분 예시"][0]
            data={"과목":name,"편성표에서 확인한 예시 학과":school,"그 학과에서의 이수구분":group["이수구분"],
                  "이 과목 미이수 허용":not required}
            anchors=[school,(group["이수구분"],"전필" if required else "전선","필수" if required else "선택")]
            if group.get("학점") is not None:
                data["해당 과목의 편성학점"]=f'{group["학점"]:g}학점'
                # A confirmed premise need not be repeated to explain the obligation.
                value=re.escape(f'{group["학점"]:g}')
                stated=re.search(r"(?<![\d.])"+value+r"(?:\.0+)?\s*학점",question)
                if not same_credit or (not sections and not stated):
                    anchors.append(data["해당 과목의 편성학점"])
            if required:
                data["전공필수 합계학점 충족으로 이 지정과목 이수를 대체할 수 있음"]=group["학점 합계만으로 이 과목 이수를 대체할 수 있음"]
                instruction="편람에 나온 예시 학과의 이름을 밝히고, 그 학과처럼 필수인 경우에만 적용되는 판단을 설명한다. 전공필수 합계를 채워도 이 과목을 이수해야 하는지 답한다."
            else:
                instruction="편람에 나온 예시 학과의 이름을 밝히고, 그 학과처럼 선택인 경우 이 과목을 생략할 수 있는지 답한다. 다른 전공필수의 완료 여부는 판단하지 않는다."
            if data.get("해당 과목의 편성학점") in anchors:
                instruction+=" 이 조건의 편성학점을 숫자와 단위로 쓴다."
            if len(sections)==len(groups)-1:
                data["확인할 학생 정보"]="소속 학과"
                instruction+=" 이어서 학생의 소속 학과를 묻는다."
            sections.append((instruction,data,anchors))
        return sections
    sections=[]
    for row in groups:
        school=row["개설 구분 예시"][0]
        data={"과목":name,"이 편성의 예시 학과":school,"이 학과에서의 이수구분":row["이수구분"]}
        anchors=[school,row["이수구분"]]
        if row.get("학점") is not None:
            credits=f'{row["학점"]:g}학점'
            data["이 학과의 편성학점"]=credits
            anchors.append(credits)
        instruction="예시 학과를 조건으로 명시한 뒤 이 과목의 이수구분과 주어진 학점을 말한다."
        if len(sections)==len(groups)-1:
            data["확인할 학생 정보"]="소속 학과"
            instruction+=" 문장 끝에 학생의 학과를 묻는다."
        sections.append((instruction,data,anchors))
    return sections


def competency_statement_matches(cells, text):
    """Bind each named column to the grade that follows it, including shared grades."""
    value = normalized(text)
    names = {normalized(name): grade for name, grade in cells.items()}
    name_pattern = "|".join(re.escape(name) for name in sorted(names, key=len, reverse=True))
    # A repeated column in "A의 연계성이 B보다 높다" names the reference for
    # a comparison. It does not assign the following grade to B.
    subject = r"(?:의?(?:연계성|연계강도|연계도|등급|강도))?(?:쪽)?(?:은|는|이|가)?"
    than = r"(?:보다(?:는|도)?|에비해(?:서)?|에비하여)"
    comparison = r"(?:상대적으로|훨씬|조금|더)?(?P<direction>높|강|낮|약)"
    first = re.compile(fr"(?P<left>{name_pattern}){subject}(?P<right>{name_pattern}){than}{comparison}")
    second = re.compile(fr"(?P<right>{name_pattern}){than}(?P<left>{name_pattern}){subject}{comparison}")
    level_rank = {"없음":0,"적음":1,"높음":2}
    for pattern in (first, second):
        for match in pattern.finditer(value):
            difference = level_rank[names[match["left"]]] - level_rank[names[match["right"]]]
            higher = match["direction"] in ("높","강")
            if (higher and difference <= 0) or (not higher and difference >= 0):
                return False
            if re.match(r"(?:지|하지|지는|하지는)않|(?:을|할)수없", value[match.end():]):return False
        value = pattern.sub(" ", value)
    grades = {"높": "높음", "강":"높음", "적": "적음", "낮": "적음", "약":"적음", "없": "없음"}
    token = re.compile(
        rf"(?P<name>{name_pattern})|(?P<grade>[높적낮없](?:음|습|으|고|아|어|지|다|은)|"
        r"[강약](?:함|하(?:게|고|며|지|다)|합|한)|"
        r"(?:연계|연결)(?:가|이|성이|성은|은|는)?(?:되(?:어있)?(?:지|지는)않|없|나타나지않)|공란|빈칸|[◉〇○◯])"
    )
    waiting = set()
    matched = set()
    for hit in token.finditer(value):
        name = hit["name"]
        if name:
            waiting.add(name)
            continue
        phrase = hit["grade"]
        if value[:hit.start()].endswith(("더","가장")):
            continue
        if phrase.startswith(("연계", "연결")) or phrase in ("빈칸","공란"):
            grade = "없음"
        elif phrase in ("◉","〇","○","◯"):
            grade = "높음" if phrase=="◉" else "적음"
        else:
            grade = grades[phrase[0]]
            if phrase.endswith("지") or re.match(r"(?:이|은|는)?(?:아니|아닙|아닌)",value[hit.end():]):
                return False
        if waiting:
            if any(names[n] != grade for n in waiting):
                return False
            matched.update(waiting)
            waiting.clear()
    if any(grade != "없음" for grade in names.values()) and re.search(r"가장강.{0,15}(?:항목|능력)(?:은|는|이|가)?없",value):
        return False
    rank=("높음","적음","없음")
    top=min(rank.index(g) for g in names.values())
    for name,grade in names.items():
        if rank.index(grade)==top:continue
        title=re.escape(name)
        if re.search(title+r"(?:이|가|은|는)(?:가장|더)(?:강|높)|(?:가장|더)강.{0,12}(?:항목|능력)(?:은|는|이|가)"+title,value):
            return False
    return matched == set(names)


def competency_fields(question, table):
    if table.get("표")!="핵심역량 연계성":
        return []
    cells={}
    for name,cell in table.get("해당 열",{}).items():
        level=cell.get("연계성")
        if level not in ("높음","적음","없음"):
            return []
        cells[name]=level
    if not cells:
        return []
    if re.search("기호|표식|표시|마크",question) and all(table["해당 열"][n].get("표 기호") for n in cells):
        # One independently verified cell per clause avoids associating a printed mark
        # with the next column when a student asks about a mix of blanks and symbols.
        sections=[]
        for i,(name,level) in enumerate(cells.items()):
            data={"전공능력별 연계성":{name:level},"해당 열의 원표 기호":{name:table["해당 열"][name]["표 기호"]}}
            data["비교에 포함된 공란"]=any(v in ("공란","빈칸") for v in (table["해당 열"][n]["표 기호"] for n in cells))
            instruction="이 능력명에 대응하는 실제 기호와 범례의 등급을 차례로 밝힌다. 등급은 원표 값 그대로 명시한다."
            if i==len(cells)-1 and len(cells)>1 and re.search("같은|동일|다른|어느|더",question):
                data["등급 비교"]="모두 동일" if len(set(cells.values()))==1 else "서로 다름"
                instruction+=" 앞서 읽은 열과 비교해 두 등급이 같은지 다른지까지 밝힌다."
            sections.append((instruction,data,[name]))
        return sections
    rank=("높음","적음","없음")
    ordered=dict(sorted(cells.items(),key=lambda item:rank.index(item[1])))
    data={"전공능력별 연계성":ordered}
    if len(ordered) > 1 and re.search(r"더\s*강|강하게|강도|어느\s*쪽", question):
        highest = next(iter(ordered.values()))
        strongest = [name for name, grade in ordered.items() if grade == highest]
        data["비교 결과"] = {"동률인 항목": strongest} if len(strongest) == len(ordered) else {"가장 강한 항목": strongest}
    instruction=("첫 번째 능력명으로 시작한다. 각 능력명 바로 뒤에 그 능력의 실제 범례 등급(높음·적음·없음)을 붙인다. "
                 "학생이 비교한 모든 등급을 먼저 알려 주고 비교 결과도 한 문장으로 답한다.")
    return [(instruction,data,list(ordered))]


def shared_track_columns(groups):
    """Separate per-track totals from a semester column whose counting rule is shared."""
    if len(groups)<2:return []
    totals={}
    semester=set()
    calculations={"선택한 두 열의 합계","선택한 두 열의 차이","계절 제외 개설 과목 수"}
    for group in groups:
        cells=group.get("해당 열",{})
        other=cells.keys()-{"합계"}
        if len(other)>1 or "합계" not in cells or calculations.intersection(group):return []
        total=cells["합계"].get("개설 과목 수")
        if not isinstance(total,int) or not group.get("학과"):return []
        totals[group["학과"]]=f"{total}과목"
        if not other:
            semester.add(None)
            continue
        column,=other
        count=cells[column].get("개설 과목 수")
        times=group.get("합계와 대조한 각 열의 반영 횟수")
        if not all(isinstance(n,int) for n in (count,times)):return []
        semester.add((column,count,times))
    if len(semester)!=1 or len(totals)!=len(groups):return []
    total_section=("각 트랙 이름 뒤에 원표의 전체 과목 수를 과목 단위로 알려 준다.",{"트랙별 전체 과목 수":totals},list(totals))
    if None in semester:return [total_section]
    column,count,times=semester.pop()
    data={"집계 대상":"개설 과목 수","전체 트랙에 적용할 학기 열":column,"트랙마다 이 열의 과목 수":f"{count}과목",
          "학기 열을 각 합계에 더하는 횟수":f"{times}회"}
    frequency=(data["학기 열을 각 합계에 더하는 횟수"],"한 번","한 차례","1번","중복 없이") if times==1 else data["학기 열을 각 합계에 더하는 횟수"]
    return [("개설현황 표의 학기 열 이름, 트랙별 개설 과목 수, 합계 반영 횟수를 이 순서로 짧게 설명한다. 과목 수와 횟수는 자료의 숫자와 단위(과목, 회)를 붙여 그대로 쓴다.",data,
             [column,data["트랙마다 이 열의 과목 수"],frequency]),
            total_section]


def department_stat_fields(question,table):
    if groups:=table.get("트랙별 개설현황"):
        if common:=shared_track_columns(groups):return common
        sections=[]
        for i,group in enumerate(groups):
            projected=department_stat_fields(question,group)
            if not projected:return []
            for instruction,data,anchors in projected:
                if i and data.get("두 학기에 개설되는 열의 합계 반영 횟수"):
                    data={k:v for k,v in data.items() if k!="두 학기에 개설되는 열의 합계 반영 횟수"}
                    anchors=[v for v in anchors if not isinstance(v,tuple)]
                sections.append(("먼저 해당 트랙 이름을 밝힌다. "+instruction,{"트랙":group["학과"],**data},[group["학과"],*anchors]))
        return sections
    cells=table.get("해당 열",{})
    if not cells:return []
    if table.get("표")=="개설현황":
        if not all("개설 과목 수" in cell for cell in cells.values()):return []
        counts={h:f'{cell["개설 과목 수"]}과목' for h,cell in cells.items()}
        data={"원표 열별 개설 과목 수":counts}
        required=list(counts.values())
        for key in ("선택한 두 열의 합계","선택한 두 열의 차이","계절 제외 개설 과목 수"):
            value=table.get(key)
            if isinstance(value,dict):value=value.get("개설 과목 수")
            if value is not None:
                data[key]=f"{value}과목";required.append(data[key])
        if count:=table.get("합계와 대조한 각 열의 반영 횟수"):
            data["두 학기에 개설되는 열의 합계 반영 횟수"]=f"{count}회"
            required.append(("한 번","1회","1번","한 차례","중복하지","중복 없이","두 번 세지"))
        if not (len(data)>1 or len(counts)==1):return []
        return [("조회된 각 열의 이름과 과목 수를 바로 알려 준다. 계산 결과가 있으면 별도로 구분한다. "
                 "합계 반영 횟수가 주어지면 그 횟수와 ‘회’ 단위를 명시한다. 과목 수에는 과목 단위를 붙인다.",data,required)]
    if table.get("표")=="전공능력별 편성 규모" and len(cells)>=2:
        value=normalized(question)
        keys=[]
        for name in cells:
            aliases = [normalized(spelling) for spelling in column_title_aliases(name)]
            found = next((key for key in aliases if key in value), None)
            if not found:return []
            keys.append((found,name))
        if len({key for key,_ in keys}) != len(keys):return []
        keys.sort(key=lambda entry:value.index(entry[0]))
        requested={}
        for i,(key,name) in enumerate(keys):
            tail=value[value.index(key)+len(key):value.index(keys[i+1][0]) if i+1<len(keys) else None]
            fields=re.findall(r"과목수|학점",tail)
            if not fields or "편성 과목 수" not in cells[name] or "편성 학점" not in cells[name]:return []
            if fields[0]=="과목수":requested[name]=f'{cells[name]["편성 과목 수"]}과목'
            else:requested[name]=f'{cells[name]["편성 학점"]}학점'
        if not (any(v.endswith("학점") for v in requested.values()) and any(v.endswith("과목") for v in requested.values())):return []
        return [("각 전공능력명 바로 뒤에 해당 개수 또는 학점을 단위와 함께 쓴다. 표의 순번은 생략해도 된다.",
                 {"능력별로 요청한 값":requested},[column_title_aliases(name) for name in requested])]
    return []


def ordered_fields(question, rows):
    """Project only the requested properties from a pair whose order the student supplied."""
    if len(rows)!=2 or any("편성표의 서로 다른 행" in r for r in rows):return []
    q=normalized(question)
    if re.search("영문|영어명|영어이름",q) and not re.search("학점|시수|이수구분|학년|학기",q):
        if re.search("두번째|둘째|뒤쪽|나중에",q):row=rows[1]
        elif re.search("첫번째|첫째|앞쪽|처음",q):row=rows[0]
        else:return []
        keys=["영문명"]
        if re.search("국문|한글|한국어",q):keys.append("과목명")
        if re.search("학수번호|코드|과목번호",q):keys.append("학수번호")
        if any(not row.get(k) for k in keys):return []
        data={key:row[key] for key in keys}
        return [("학생이 지정한 수업에 대해 요청한 명칭과 코드를 편람 철자 그대로 소개한다. 영문명을 생략하지 않는다.",data,list(data.values()))]
    if re.search("선수|선이수|후수|선행",q):return []
    if re.search("이수구분|전필|전선|필수|선택|분류",q) and not re.search("영문|학년|학기|학점|시수",q):
        if not all(r.get("이수구분") and r.get("학수번호") for r in rows):return []
        together=normalized(rows[0]["이수구분"])==normalized(rows[1]["이수구분"])
        groups=[rows] if together else [[r] for r in rows]
        sections=[]
        for group in groups:
            data=[{k:r[k] for k in ("학수번호","과목명","이수구분")} for r in group]
            anchors=[r["학수번호"] for r in group]+[group[0]["이수구분"]]
            sections.append(("교과목 편성표의 분류를 학생에게 안내한다. 학수번호와 이수구분을 쓰고 선수관계는 추론하지 않는다.",data,anchors))
        return sections
    if "학년" in q and "학기" in q and not re.search("영문|이수구분|학점|시수",q):
        if not all(str(r.get(k,"")).isdecimal() for r in rows for k in ("학년","편성학기")):return []
        dates=[{"학년":str(row["학년"])+"학년","학기":str(row["편성학기"])+"학기"} for row in rows]
        if dates[0]==dates[1]:
            return [("두 수업의 편성 시점이 같다는 점과 공통 학년·학기를 함께 말한다.",
                     {"두 수업의 공통 편성":dates[0]},list(dates[0].values()))]
        sections=[]
        for i,(course,date) in enumerate(zip(rows,dates)):
            facts={"과목명":course["과목명"],"학수번호":course["학수번호"],"편성 시점":date}
            if i:facts["두 과목의 전체 편성 시점이 같음"]=False
            instruction="과목명 또는 학수번호로 이 수업을 지칭하고 이 과목의 편성 학년과 학기를 함께 안내한다."
            if i:instruction+=" 주어진 편성 시점 비교 결과도 간단히 설명한다."
            sections.append((instruction,facts,[(course["과목명"],course["학수번호"]),*date.values()]))
        return sections
    return []


async def stream_source_fields(models, instruction, data, anchors, info):
    """Release the model's own text once all requested source fields have appeared."""
    required=source_labels(anchors)
    if isinstance(data,dict) and any(k in data for k in ("같은 균형교양 영역","성적표와 대조한 과목별 편성값","판정 항목별 결과","성적표의 단일 학점 요건","0학점 필수의 파일상 이수 상태","졸업인증의 공식 결과","공란인 열","유학생 언어 인증",
                                                       "면제까지 추가로 필요한 점수","제출한 전체 내역의 이수 상태","응시한 회차의 결과",
                                                       "파일 전체의 기존 취득학점","이 활동의 이수 기준","영역별 최소학점","선택 가능한 시험별 면제 기준",
                                                       "열별 인원수","중복 이수행 위치","합산 가능한 교양 구분","전체 트랙에 적용할 학기 열","트랙별 전체 과목 수","주전공에서의 자동 전필 인정","조건에 맞는 과목 수","능력별로 요청한 값","목표까지 추가할 학점","계산된 부족학점","다른 사람의 자료 열람 기능","개인 성적표 판정을 지원하는 유일한 학과",
                                                       "제시 조합의 과목수 요건 충족","이 과목 개별 이수 필수","해당 행의 대체 요건 칸","두 결과가 일치")):
        # A qualification at the end of this short clause can reverse the meaning of the opening.
        yield await generated_section(models,instruction,data,anchors,info,budget=190)
        return
    messages=[{"role":"system","content":instruction+" 학생에게 보여줄 자연스러운 한국어 한 문장만 출력한다. 요청 필드를 생략하지 않는다."},
              {"role":"user","content":json.dumps(data,ensure_ascii=False,separators=(",",":"))}]
    pending=""
    visible=False
    code=(data.get("그 과목의 편람 학수번호") or data.get("공통 학수번호")) if isinstance(data,dict) else None
    # Only expose the exact source identifier or course name at the beginning of
    # the model's own sentence. Longer identifiers and titles stay buffered.
    lead=re.compile(r"^\s*"+re.escape(code)+r"(?=[^A-Za-z0-9])") if code else None
    foundation=bool(isinstance(data,dict) and data.get("기초교양 이수 합계"))
    if foundation:
        prefixes=["기초교양","일반 신입생",data["적용 범위"]]
        lead=re.compile(r"^\s*(?:"+"|".join(re.escape(t) for t in sorted(prefixes,key=len,reverse=True))+r")(?=[\s,·]|은|는|의|을|이|에)")
    comparison = data.get("전공능력별 연계성") if isinstance(data, dict) else None
    name = data.get("교과목명") if isinstance(data,dict) and "조회한 원표의 학수번호" in data else None
    if comparison:
        name = next(iter(comparison))
    if name and not lead:
        lead = re.compile(r"^\s*"+re.escape(name)+r"(?=[\s(,.:]|(?:은|는|이|가|의|을|를)(?=\s))")
    count = data.get("제출한 파일에서 확인한 영역 수") if isinstance(data,dict) else None
    if count and not lead:
        lead = re.compile(r"^\s*"+re.escape(count[:-1])+r"\s*개(?=입니다|이고|이며|의\s|[\s.,])")
    file_total=data.get("부분 내역에서 확인된 총 인정학점") if isinstance(data,dict) else None
    if file_total and not lead:
        lead=re.compile(r"^\s*"+re.escape(file_total[:-2])+r"\s*학점(?=입니다|이며|이고|으로|[\s.,])")
    released=0
    async with aclosing(models.stream(messages,budget=190)) as stream:
        async for part in stream:
            if visible:
                yield part
            else:
                pending+=part
                if lead and not released and (prefix:=lead.match(pending)):
                    released=prefix.end()
                    if code:info["verified_first_code"]=code
                    elif comparison:info["verified_first_column"]=name
                    elif name:info["verified_first_course"]=name
                    elif count:info["verified_first_area_count"]=count
                    elif foundation:info["verified_first_scope"]=prefix[0].strip()
                    else:info["verified_first_file_credits"]=file_total
                    yield pending[:released]
                text=normalized(pending)
                if not comparison and all(any(a in text for a in options) for options in required) and identity_numbers_match(data,pending):
                    visible=True
                    info.setdefault("verified_sections",[]).append({"fields":len(required),"generations":1,"streamed":True})
                    if len(pending)>released:yield pending[released:]
    if comparison and source_statement_matches(data, pending):
        info.setdefault("verified_sections", []).append({"fields":len(comparison),"generations":1,"streamed":True})
        if len(pending) > released:
            yield pending[released:]
        return
    if not visible:
        # Any already visible number came directly from the source row.
        info.setdefault("field_stream_retries",0)
        info["field_stream_retries"]+=1
        sentence=await generated_section(models,instruction,data,anchors,info,budget=190)
        if released:
            prefix=lead.match(sentence)
            sentence=sentence[prefix.end():] if prefix else " — "+sentence
        yield sentence


async def generated_section(models, instruction, data, anchors, info, *, budget=135, allow_years=True):
    """A paragraph stays private until its source labels have been covered."""
    anchors=tuple(anchors)
    printed={normalized(v):str(v) for a in anchors for v in (a if isinstance(a,tuple) else (a,)) if v}
    anchors=source_labels(anchors)
    prompt=json.dumps(data,ensure_ascii=False,separators=(",",":"))
    max_length=max(220 if budget>150 else 130,sum(max(map(len,group)) for group in anchors)+65)
    schema={"type":"object","properties":{"문장":{"type":"string","minLength":5,"maxLength":max_length}},
            "required":["문장"],"additionalProperties":False}
    instruction+=" 학생에게 바로 보여줄 간결한 한국어 한 문장을 JSON으로 쓴다. 인사·머리말·목록·마크다운은 생략한다."
    for attempt in range(2):
        messages=[{"role":"system","content":instruction},{"role":"user","content":prompt}]
        pieces=[]
        async with aclosing(models.stream(messages,budget=max(budget,160),schema=schema)) as stream:
            async for part in stream:pieces.append(part)
        try:paragraph=json.loads("".join(pieces))["문장"].strip()
        except (ValueError,KeyError,TypeError,AttributeError):paragraph=""
        compact=normalized(paragraph)
        missing=[group for group in anchors if not any(anchor in compact for anchor in group)]
        inferred_year=not allow_years and re.search(r"\d{2,4}\s*(?:년|학번)",paragraph)
        matches = source_statement_matches(data,paragraph)
        if paragraph and not missing and not inferred_year and identity_numbers_match(data,paragraph+" ") and matches:
            info.setdefault("verified_sections",[]).append({"fields":len(anchors),"generations":attempt+1})
            return paragraph
        if missing:
            values=[printed[group[0]] for group in missing]
            info.setdefault("missing_source_fields",[]).append(values)
            instruction+=" 직전 문장에 빠진 원표 값도 다음 문장에 포함한다. "+json.dumps(values,ensure_ascii=False)
            if isinstance(data,dict) and "비교하는 학과" in data:
                instruction+=" 학과와 시험을 대명사로 대신하지 않는다. 포함할 원표 값은 "+json.dumps(
                    [printed[group[0]] for group in anchors],ensure_ascii=False)
        if not matches:
            instruction+=" 제출 자료가 확정한 관계만 설명한다. 각 항목의 대상과 결과를 짝지어 쓴다."
        if inferred_year:instruction+=" 근거에서 조회하지 않은 연도는 생략한다."
    raise ValueError("교육과정 안내 문단에서 조회한 적용 기준을 확인하지 못했습니다.")


def foundation_waiver_fields(question,facts):
    if not facts:return []
    rules=facts["영역별 이수법"]
    amounts={area:rule["이수학점"] for area,rule in rules.items()}
    fixed={area:rule["지정 과목"] for area,rule in rules.items() if "지정 과목" in rule}
    choices={area:rule["한 묶음에서 택1"] for area,rule in rules.items() if "한 묶음에서 택1" in rule}
    intro={"적용 범위":facts["적용 범위"],"기초교양 이수 합계":str(facts["기초교양 합계"])+"학점",
           "반드시 이수할 지정 과목":{area:{"과목명":names,"학점":amounts[area]} for area,names in fixed.items()}}
    groups={"영역별 최소학점":{area:str(amounts[area])+"학점" for area in choices},"이수방법":"각 영역 안에서 한 과목씩 선택"}
    english=next((area for area,rule in rules.items() if any("대학영어" in n for n in rule["편성표 과목명"])),None)
    if english:groups["영어 면제를 받지 않았을 때 둘 중 택1"]=rules[english]["편성표 과목명"]
    fixed_names=[name for names in fixed.values() for name in names]
    scope_label=("일반신입생","일반입학생","일반학생","일반적인신입생") if "일반 신입생" in facts["적용 범위"] else facts["적용 범위"]
    sections=[("적용 대상(학과명 또는 일반 신입생)을 밝히고 기초교양 합계와 반드시 이수하는 지정 과목의 영역·과목명·학점을 안내한다.",
               intro,[scope_label,intro["기초교양 이수 합계"],*fixed,*fixed_names,*(str(amounts[area])+"학점" for area in fixed)]),
              ("각 영역명 바로 뒤에 학점을 쓰고 영역마다 한 과목씩 골라 이수한다고 학생에게 안내한다. "
               "영어 면제를 받지 않은 경우 선택할 수 있는 두 과목을 '또는'으로 연결한다.",
               groups,[*choices,("선택","택1","하나씩","한과목씩","한과목","한강좌")])]
    detailed=bool(re.search("전체|전부|모두|목록|과목명|이름",normalized(question)))
    if detailed:
        for area in choices:
            rule=rules[area]
            names=rule["편성표 과목명"]
            sections.append(("이 영역에서 선택할 수 있는 모든 과목명을 적고, 별도 대상 조건이 있는 과목은 그 조건을 명시한다.",
                             {"영역":area,"선택 가능한 과목":names,"조건부 선택":rule["대상자만 선택 가능"]},
                             [area,*names,*rule["대상자만 선택 가능"],*rule["대상자만 선택 가능"].values()]))
    exams=facts["면제 시험별 원표 기준"]
    sections.append(("아래 시험 중 하나만 해당 기준 이상이면 대학영어 이수가 면제된다고 쓴다. 시험명은 표의 영문명을 유지하고 "
                     "바로 뒤에 해당 점수·등급을 빠짐없이 적는다. 신·구 시험 점수와 급수별 기준을 구분한다.",
                     {"선택 가능한 시험별 면제 기준":exams},list(exams)))
    if (credits:=facts.get("다른 교양으로 이수할 학점")) is not None:
        sections.append(("이수 면제의 효과를 설명한다. 면제 자체로 학점이 부여되지 않아 다른 교양 과목으로 해당 학점을 "
                         "추가 이수해야 한다고 안내한다. 학과별 교양 총학점 기준은 이 문장에서 생략한다.",
                         {"면제 효과 원문":facts["면제 효과 원문"],"다른 교양으로 이수할 학점":credits},
                         [str(credits)+"학점","교양",("인정되지","인정되는","부여되지","인정받","학점인정","부여되는","취득되는","인정하지")]))
    return sections


def corrected_course_cells(question,evidence):
    text=re.sub(r"\s+","",unicodedata.normalize("NFKC",question))
    if not re.search(r"(?:틀린|잘못(?:된|적은)|고칠|고쳐야할|수정할)(?:칸|항목|값|부분)",text):
        return []
    rows=evidence.get("원문행") or evidence.get("요청 과목의 편성표 값") or []
    if len(rows)!=1 or evidence.get("계산·조회결과"):return []
    row=rows[0]
    number=r"(\d+(?:\.\d+)?)"
    prefixes={"학점":r"(?:편성)?학점","이론시수":r"이론(?:시수|시간)?","실기시수":r"(?:실기|실습)(?:시수|시간)?",
              "실습기간(주)":r"실습기간"}
    entered={}
    for column,prefix in prefixes.items():
        if not isinstance(row.get(column),(int,float)):continue
        amount=re.search(prefix+r"(?:은|는|이|가|을|를|:|：)?"+number,text)
        if not amount and column=="학점":amount=re.search(number+"학점",text)
        if amount:entered[column]=float(amount[1])
    if len(entered)<2:return []
    changed=[column for column,value in entered.items() if row[column]!=value]
    if not changed:
        return [("학생이 옮겨 적은 요청 항목이 모두 편람과 일치하는지 한 문장으로 답한다.",
                 {"대조한 열":list(entered),"기입한 값이 모두 일치":True},[("일치","모두맞","틀린칸이없","수정할필요")])]
    sections=[]
    for column in changed:
        data={"수정할 칸":column,"편람에서 조회한 값":labelled_value(column,row[column])}
        label="이론" if column=="이론시수" else "실기" if column=="실기시수" else column
        sections.append(("수정할 칸의 이름과 편람에 적힌 올바른 값을 단위와 함께 학생에게 알려준다.",data,[label,data["편람에서 조회한 값"]]))
    return sections


def table_headcount_fields(evidence):
    printed=evidence.get("지정한 면에서 확인한 표의 행과 열",[])
    people={"입학정원","선발인원","모집인원","선발정원"}
    sections=[]
    for row in printed:
        fields=row["요청한 열"]
        counts={k:int(v) for k,v in fields.items() if k in people and str(v).isdecimal()}
        if not counts or set(fields)-counts.keys()-{"표시과목"}:return []
        names=["".join(str(n).split()) for n in row["행"] if n]
        data={"표에서 조회한 행":names,"열별 인원수":counts}
        anchors=[*counts]
        if len(printed)>1:anchors.extend(names)
        if subject:=fields.get("표시과목"):
            data["표시과목"]="".join(str(subject).split())
            anchors.append(data["표시과목"])
        instruction="조회한 열마다 그 이름과 해당 인원을 숫자와 명 단위로 짝지어 한 문장으로 답한다."
        if subject:instruction+=" 교직 표시과목은 학과명과 구별되도록 표시과목이라는 항목명과 과목명을 함께 쓴다."
        sections.append((instruction,data,anchors))
    return sections


def general_credit_fields(bounds):
    if not bounds:
        return []
    minimum = bounds.get("최소 이수학점", {})
    caps = bounds.get("졸업에 인정되는 교양학점 상한", {})
    ordinary = {}
    if minimum:
        ordinary["일반 최소 이수학점"] = f"{minimum['일반']}학점"
    for group, value in caps.items():
        ordinary[group + " 졸업 인정 상한"] = f"{value}학점"
    anchors = list(ordinary.values())
    if len(caps) > 1:
        anchors.extend(group for group in caps if group != "일반")
    parts = [("일반 학생의 기준과 단과대학별 인정 상한을 각각의 대상에 연결해 설명한다.", ordinary, anchors)]
    for note in minimum.get("대상별 예외 원문", []):
        # Keep an area exemption distinct from a waiver of all general-education requirements.
        conditions = note.lstrip("* ").strip()
        anchors = re.findall(r"\d+\s*학점", conditions)
        anchors.extend(label for label in ("사범", "간호", "야간", "재직", "성인학습", "계약", "편입", "영역별")
                       if label in conditions)
        parts.append(("원문 각주의 학생 유형과 그 유형에만 해당하는 이수 조건을 간결하게 안내한다.",
                      {"교양 최소학점 각주": conditions}, anchors))
    return parts


async def degree_sections(models, question, facts, info):
    foundation=facts["기초교양 영역별 이수법"]
    fixed=[];choices={}
    all_options=bool(re.search("교양.{0,12}(후보|선택지|과목명|이름|목록)|택1.{0,8}(전부|전체|이름)|후보.{0,10}전부",normalized(question)))
    waiver=facts.get("대학영어 이수면제 규정")
    for area,rule in foundation.items():
        names=rule["편성표 과목명"]
        if waiver and area=="글로벌의사소통":continue
        if "지정 과목" in rule:fixed.extend(names)
        else:
            choices[area]={"필요 학점":rule["이수학점"],"이수 방법":"이 영역에서 한 과목 선택","편성 과목":names}
            if rule["대상자만 선택 가능"]:choices[area]["조건부 선택"]=rule["대상자만 선택 가능"]
    elective=facts["학점배분표상 전공선택 합계"]
    first={"전공선택 합계 학점":elective,"반드시 이수하는 지정 교양 과목":fixed}
    title_anchors=[re.sub(r"\s*\([A-Za-z][^)]*\)$","",name) for name in fixed]
    yield await generated_section(models,"전공선택 학점과 반드시 이수하는 고정 교양 과목을 짧게 안내한다. 두 조건을 구분한다.",
                                  first,[str(elective),*title_anchors],info)
    if choices:
        detail="각 영역명을 밝히고 요청한 과목명도 포함한다." if all_options else "세부 후보의 나열은 생략하고 영역명·학점 및 영역별 택1만 밝힌다."
        yield await generated_section(models,"기초교양에서 영역마다 한 과목을 고르는 조건이다. "+detail,
                                      choices,choices,info,budget=240 if all_options else 135)
    balanced=facts["균형교양"];residual=facts["교양잔여 선택학점"]
    last={"균형교양":{"최소 학점":balanced["학점"],"영역 수":len(balanced["영역"]),"이수방법":balanced["방법"]},
          "교양 안에서 선택할 잔여학점":residual}
    yield await generated_section(models,"균형교양과 교양잔여 조건을 간결하게 설명한다. 각 영역의 이수 방식과 학점을 구분한다.",
                                  last,[str(balanced["학점"]),str(residual)],info)
    if waiver:
        detail=dict(waiver)
        if waiver.get("적용 상태","해당 시 적용")=="해당 시 적용":
            detail["면제받지 않은 학생의 영어 선택 과목"]=foundation["글로벌의사소통"]["편성표 과목명"]
        yield await generated_section(models,"학생이 면제받은 경우 영어 과목 수강 의무가 없어짐을 밝힌다. "
                                      "면제로 받는 학점과 다른 교양으로 이수할 학점을 구분한다. "
                                      "승인 여부가 미확정이면 일반 택1과 면제를 각각 조건부로 설명한다.",
                                      detail,["면제",str(waiver["따로 이수할 교양학점"])],info,budget=128)


async def cohort_sections(models, facts, info):
    policy=facts["학번별 적용 원칙"]
    yield await generated_section(models,"학번이 다른 학생에게 이수학점과 실제 수강과목은 각각 어느 교육과정을 따르는지 "
                                  "원표의 두 속성 그대로 안내한다. 연도를 추측하지 않는다.",policy,policy.values(),info,
                                  allow_years=False,budget=90)
    if exceptions:=facts.get("학과 경과조치"):
        subjects=[m[1].strip() for clause in exceptions if (m:=re.search(r"경과조치=\s*[▸※▶]?\s*([^|.]{2,40}?)의\s*경우",clause))]
        yield await generated_section(models,"학과 경과조치에 명시한 적용 대상과 시행 시점을 학생에게 짧게 알려준다. "
                                      "이 조치가 적용되는 과목 또는 요건 이름을 문장에 쓴다.",
                                      {"해당 요건":subjects,"원문":exceptions},subjects,info,budget=130)


async def recommendation_sections(models, facts, info):
    gaps={k:v["부족학점"] for k,v in facts["계산"]["항목별 이수·부족 학점"].items() if "부족학점" in v}
    choices=facts["학과 권장 교양 예시"]
    target=gaps["교양"]
    course=min(choices,key=lambda c:(c["학점"]<target,abs(c["학점"]-target)))
    credit=f'{course["학점"]:g}'
    yield await generated_section(models,"이 학생의 부족분을 항목별로 간결하게 안내한다. 두 요건에 동시에 인정되는 "
                                  "교양학점은 각 부족분에 함께 반영됨을 설명한다.",gaps,
                                  ["교양",*(f"{v:g}" for v in gaps.values())],info,budget=110)
    data={"선택 예시":{"교과목":course["과목"],"편성학점":credit+"학점"},
          "이 예시가 적용되는 조건":"아직 이수하지 않았고 해당 영역에 인정되는 경우"}
    yield await generated_section(models,"예시 과목명 바로 옆에 편성학점을 쓰고 아직 이수하지 않았고 해당 영역에 "
                                  "인정되는 경우의 선택지로 안내한다. 예시 한 개만 짧게 답한다.",data,
                                  [course["과목"],credit+"학점"],info,budget=116)


def ledger_extra_fields(extra):
    if not extra:
        return []
    anchors=[*extra,*(value for fields in extra.values() for value in fields.values())]
    if any("이수구분" in field for fields in extra.values() for field in fields):
        return [("각 과목의 편성표 이수구분과 표시된 값을 그대로 설명한다. 이수 의무를 추론하지 않는다.",{"성적표와 대조한 과목별 편성값":extra},anchors)]
    return [("추가로 질문한 편성표 값을 각 교과목과 연결해 짧게 답한다.",extra,anchors)]


def partial_file_sections(requested):
    scope=requested.get("제출 범위와 전체 이수 판정",{})
    excluded=requested.get("함께 물은 제외 과목의 처리",{})
    total=requested.get("파일 전체 졸업 인정 총학점",{}).get("인정학점")
    supported={"제출 범위와 전체 이수 판정","함께 물은 제외 과목의 처리","파일 전체 졸업 인정 총학점",
               "제출 내역에서 확인을 요청한 과목","지정한 과목만의 인정학점 소계","질문한 과목별 값"}
    if (not excluded or total is None or set(requested)-supported or scope.get("자료 범위")!="부분 이수내역"
            or any(scope.get(k)!="확인 필요" for k in ("학점·과목 이수요건","졸업인증"))):
        return []
    rows={}
    for name,record in requested.get("제출 내역에서 확인을 요청한 과목",{}).items():
        if record.get("인정") is not True or record.get("인정학점") is None:return []
        rows[name]={"제출 파일 인정학점":f'{record["인정학점"]:g}학점'}
    for name,fields in requested.get("질문한 과목별 값",{}).items():
        for label,value in fields.items():
            if not isinstance(value,(int,float,str)) or isinstance(value,bool):return []
            if isinstance(value,(int,float)) and "학점" in label:value=f"{value:g}학점"
            rows.setdefault(name,{})[label]=value
    sums=requested.get("지정한 과목만의 인정학점 소계",[])
    if any(r.get("미확정 행 존재") or r.get("합계") is None or not r.get("과목별 인정학점") for r in sums):
        return []
    if any(r.get("인정학점")!=0 or not r.get("파일의 이수 상태") for r in excluded.values()):return []
    amount=f"{total:g}학점"
    states={name:r["파일의 이수 상태"] for name,r in excluded.items()}
    header={"부분 내역에서 확인된 총 인정학점":amount,"제외 과목별 이수 상태":states,"각 제외 과목의 인정학점":"0학점",
            "부분 자료의 학점·과목 이수요건":"확인 필요","졸업인증":"확인 필요"}
    sections=[("전체 인정학점 숫자와 학점 단위로 문장을 시작한다. 어느 과목이 어떤 상태로 제외됐는지와 부분 자료의 판정 범위를 짧게 설명한다.",
               header,[amount,*states,*states.values(),"0학점",("부분","일부"),"졸업인증",("확인","확정할수없","판정할수없","판정이어렵")])]
    extra={"교과목별로 확인한 값":rows} if rows else {}
    anchors=[*rows,*(value for fields in rows.values() for value in fields.values())]
    for subtotal in sums:
        names=list(subtotal["과목별 인정학점"])
        value=f'{subtotal["합계"]:g}학점'
        extra.setdefault("학생이 별도로 물은 소계",[]).append({"과목":names,"합계":value})
        anchors.extend([*names,value])
    if extra:
        sections.append(("교과목명과 해당 과목에서 질문한 값을 각각 짝지어 짧게 적는다. 따로 물은 소계가 있으면 같이 밝힌다.",extra,anchors))
    return sections


def changed_ledger_totals(q,facts):
    """Read both already calculated states before describing a personal what-if."""
    if (not facts.get("가정과목") or not all(x in q for x in ("교양","총"))
            or re.search("전공필수|전공합계|부족|면제|영역|균형|기초교양",q)):
        return []
    sections=[]
    for phase in ("현재","가정후"):
        values={r["요건"]:r["인정학점"] for r in facts.get(phase,[]) if r.get("인정학점") is not None}
        if not {"교양 인정학점","졸업 인정 총학점"}<=values.keys():
            return []
        data={k:f"{values[k]:g}학점" for k in ("교양 인정학점","졸업 인정 총학점")}
        anchors=[*data.values(),"교양",("총","전체")]
        data["적용 시점"]="현재" if phase=="현재" else "질문의 이수 변화를 적용한 후"
        if phase=="가정후":
            changes = facts.get("과목별처리") or []
            if changes and all("철회 가정에서 제외한 인정학점" in change for change in changes):
                data["이수 철회를 가정한 과목"]=facts["가정과목"]
                anchors.append(("철회","취소","제외","빠지","빼면","가정후","가정한후","가정하면","가정한경우","변경후"))
            else:
                data["이수 변화를 가정한 과목"]=facts["가정과목"]
                anchors.append(("가정","변경","이수하면","이수한후","수강하면"))
        sections.append(("시점을 먼저 밝히고 그때의 교양 인정학점과 전체 인정 총학점을 함께 안내한다.",data,anchors))
    if "졸업인증" in q:
        if not facts.get("졸업인증"):
            return []
        sections.append(("졸업인증 항목의 현재 상태를 학생에게 자연스러운 한 문장으로 알려준다.",
                         {"졸업인증의 공식 결과":facts["졸업인증"]},["졸업인증"]))
    return sections


def duplicate_ledger_sections(requested, issues, question):
    permitted={"지정한 과목만의 인정학점 소계","파일 전체 졸업 인정 총학점","제출 내역에서 확인을 요청한 과목","질문한 과목별 값"}
    if not issues or set(requested)-permitted or re.search("부족|충족|인증|가정|잔여|이수구분|학수번호|영역",question):
        return []
    if not all(i.get("과목") and (i.get("미확정근거") or {}).get("두행동시산입") is False for i in issues):
        return []
    total=requested.get("파일 전체 졸업 인정 총학점",{}).get("인정학점")
    subtotals=requested.get("지정한 과목만의 인정학점 소계",[])
    if not isinstance(total,(int,float)) or len(subtotals)!=1 or subtotals[0].get("미확정 행 존재"):
        return []
    subtotal=subtotals[0]
    courses=subtotal.get("과목별 인정학점") or {}
    if not courses or not all(isinstance(v,(float,int)) for v in courses.values()) or sum(courses.values())!=subtotal.get("합계"):
        return []
    if (set(requested.get("제출 내역에서 확인을 요청한 과목",{}))-courses.keys() or
            any(name not in courses or set(fields)-{"제출 파일 인정학점"} for name,fields in requested.get("질문한 과목별 값",{}).items())):
        return []
    selected={name:f"{amount:g}학점" for name,amount in courses.items()}
    data={"지정한 과목별 확정 학점":selected,"지정한 과목 소계":f'{subtotal["합계"]:g}학점',
          "제출 내역에서 현재 확정된 전체 학점":f"{total:g}학점"}
    unresolved={"최종 인정 행이 미확정인 과목":list(dict.fromkeys(i["과목"] for i in issues)),"두 행 동시 산입":False}
    return [("지정한 과목들의 학점 합과 현재 파일에서 확정된 전체 학점을 짧게 구분해 밝힌다.",data,
             [*selected,data["지정한 과목 소계"],data["제출 내역에서 현재 확정된 전체 학점"]]),
            ("같은 과목의 중복 기록 중 최종 인정 행을 확인해야 하며 한꺼번에 산입할 수 없다고 설명한다.",
             unresolved,[*unresolved["최종 인정 행이 미확정인 과목"],("최종","어느행","어떤행")])]


RECORD_FIELD_NAMES={
    "과목코드":("과목코드","학수번호","과목번호","코드"),
    "원래 과목명":("과목명","수업명","과목이름","교과목명"),
    "학교의 공식 인정구분":("공식인정구분","공식인정분류","공식이수구분","공식적이수구분","공식적인정구분"),
    "졸업 잔여학점 배정":("잔여학점배정","잔여학점의배정","잔여학점으로배정","잔여학점에배정","잔여배정"),
}


def course_and_verdict_sections(question, facts):
    """Project the named course and the two distinct decisions from a submitted ledger."""
    q = normalized(question)
    if (not re.search(r"졸업.{0,14}(?:판정|확정|막히|가능|충족)", q)
            or facts.get("질문에서 지정한 항목") or facts.get("가정과목")
            or re.search(r"전부|상세|목록|모든|항목별|각각|전공필수.{0,5}몇개", q)):
        return []
    decisions = {k:facts.get(k) for k in ("학점·과목 이수요건","졸업인증")}
    if not all(v in ("충족","미충족","확인 필요") for v in decisions.values()):return []
    decision_section = ("학점·과목 이수요건과 졸업인증의 상태를 계산값과 일치하게 한 문장으로 구분한다.",
                        {"판정 항목별 결과":decisions}, ["이수요건","졸업인증"])
    accepted = facts.get("인정과목",[])
    issues = facts.get("확인사항",[])
    if (facts.get("전체내역") is False and len(accepted)==1 and not issues and not facts.get("제외")
            and re.search("몇학점|학점으로인정|인정학점",q)
            and not re.search("총학점|전체학점|부족|최소|합계|소계|영역|미이수",q)):
        row = accepted[0]
        if row.get("명칭") and normalized(row["명칭"]) in q and isinstance(row.get("학점"),(int,float)):
            data = {"파일에서 확인한 과목":row["명칭"],"그 과목에서 인정된 학점":f'{row["학점"]:g}학점',
                    "제출한 범위":"일부 이수내역"}
            return [("일부 이수내역에서 확인한 질문 과목의 인정학점을 한 문장으로 답한다.",
                     data,[row["명칭"],data["그 과목에서 인정된 학점"]]),decision_section]
    if (len(issues)==1 and not re.search("학점|합계|총량|영역|횟수|몇개",q)
            and (details:=issues[0].get("미확정근거")) and details.get("같은과목의기록수",0)>1
            and details.get("두행동시산입") is False and details.get("확인항목") and issues[0].get("과목")
            and normalized(issues[0]["과목"]) in q):
        name=issues[0]["과목"]
        refs=details.get("중복행위치")
        if refs is None:
            # Older uploaded sessions already store locations together in display order.
            refs=re.split(r"(?<=\d),\s*(?=[^!]+!\d+)",issues[0].get("성적표행",""))
        locations=[r.rsplit("!",1) for r in refs if isinstance(r,str) and re.search(r"!\d+$",r)]
        if len(locations)!=details["같은과목의기록수"]:return []
        data={"교과목명":name,"중복 이수행 위치":[{"시트":s,"행":int(n)} for s,n in locations],
              "두 행 동시 산입":False,"확인할 사항":details["확인항목"]}
        return [("과목명과 성적표 시트·행 번호를 알려주고, 두 기록 중 어느 것이 최종 인정되는지 확인해야 한다고 짧게 답한다.",
                 data,[name,*dict.fromkeys(s for s,_ in locations)]),decision_section]
    missing = [r["과목"] for r in facts.get("미이수필수과목상세",[]) if r.get("과목")]
    excluded = {r["과목"]:r for r in facts.get("해당과목의제외행",[]) if r.get("과목")}
    if (not facts.get("전체내역") or len(missing)!=1 or missing[0] not in excluded or normalized(missing[0]) not in q
            or issues or not re.search("필수|전필",q) or not re.search("철회|취소|제외",q)):
        return []
    amounts={}
    general_question = re.sub("기초교양|균형교양|확대교양", "", q)
    for label,amount in facts.get("질문한항목의인정학점",{}).items():
        area=label.split()[0]
        if label=="졸업 인정 총학점":asked=re.search("총학점|총량|총합",q)
        elif area=="교양":asked="교양" in general_question
        else:asked=area in q
        if asked and isinstance(amount,(int,float)):amounts[label]=f"{amount:g}학점"
    if not amounts:return []
    name=missing[0]
    data={"미이수 전공필수":name,"제외한 성적 상태":excluded[name].get("성적상태"),
          "해당 행의 인정 기여":facts.get("제외행의인정학점기여")}
    return [("질문한 항목과 파일에 실제로 인정된 학점을 대응시킨다.",amounts,list(amounts.values())),
            ("제외 행의 상태를 근거로 빠진 전공필수 과목을 짧게 설명한다.",data,[name,"전공필수"]),
            decision_section]


def zero_credit_ledger_sections(question, facts, requested):
    statuses=requested.get("0학점 전공필수의 개별 이수 상태")
    allowed={"0학점 전공필수의 개별 이수 상태","질문한 과목별 값","제출 내역에서 확인을 요청한 과목","파일 전체 졸업 인정 총학점"}
    if not statuses or set(requested)-allowed or not re.search("0학점|영학점|학점이0",question):
        return []
    only_missing=bool(re.search("빠[지진졌져]|누락",question) and not re.search("통과한|이수한",question))
    selected={name:state for name,state in statuses.items() if not only_missing or state!="이수 인정"}
    if not selected:return []
    extras={name:dict(row) for name,row in requested.get("질문한 과목별 값",{}).items()}
    for name,record in requested.get("제출 내역에서 확인을 요청한 과목",{}).items():
        if name not in extras or not isinstance(record,dict) or record.get("인정") is not True or record.get("인정학점") is None:return []
        extras[name]["제출 파일 인정학점"]=f'{record["인정학점"]:g}학점'
    options={"이수 인정":("통과","인정","이수"),"성적표에서 인정 제외":("제외","미통과","미이수","통과하지","인정되지"),
             "이수 기록 없음":("기록이없","기록없","확인되지","누락","빠","미이수","미기재","내역에없","찾을수없"),
             "최종 인정행 확인 필요":("확인","미확정","보류")}
    sections=[]
    for name,state in selected.items():
        if state not in options:return []
        data={"0학점 필수 과목":name,"0학점 필수의 파일상 이수 상태":state}
        instruction="파일에서 확인한 과목명과 그 이수 상태만 한 문장으로 답한다."
        if state=="이수 기록 없음":
            if facts.get("전체내역"):
                data["제출한 전체 이수 내역에서의 결과"]="미이수"
                instruction+=" 전체 성적표에서 어느 과목이 미이수인지 쓴다."
            else:
                data["제출한 성적표의 범위"]="부분 내역"
                instruction+=" 부분 내역에서 확인되지 않았음을 밝힌다."
        sections.append((instruction,data,[name,options[state]]))
    total=requested.get("파일 전체 졸업 인정 총학점",{}).get("인정학점")
    if total is not None:
        amount=f"{total:g}학점"
        sections.append(("이 파일 안에서 인정된 전체 학점을 짧게 답한다.",{"파일의 인정 총학점":amount},[amount]))
    if "졸업인증" in question:
        decisions={name:facts.get(name) for name in ("학점·과목 이수요건","졸업인증")}
        if not all(decisions.values()):return []
        sections.append(("학점·과목 이수요건 결과와 졸업인증 상태를 각각 밝힌다.",{"판정 항목별 결과":decisions},[("이수요건","이수조건"),"졸업인증"]))
    return sections+ledger_extra_fields(extras)


def confirmed_ledger_sections(question,facts):
    requested=facts.get("질문에서 지정한 항목",{})
    q=normalized(question)
    if (facts.get("학점·과목 이수요건")=="충족" and facts.get("졸업인증")=="확인 필요"
            and not facts.get("확인할요건") and facts.get("인증자료")
            and set(facts)<={"범위","판정","확인할요건","학점·과목 이수요건","졸업인증","인증자료"}):
        decisions={k:facts[k] for k in ("학점·과목 이수요건","졸업인증")}
        return [("두 판정 항목을 자료의 순서대로 짧게 답한다. 각 항목명 바로 뒤에 해당 판정값을 자료의 어휘 그대로 써서 한 문장으로 연결한다.",
                 {"판정 항목별 결과":decisions,"제출된 인증 근거":facts["인증자료"]},[("이수요건","이수조건"),"졸업인증"])]
    if (facts.get("파일에행없음") is True and facts.get("과목") and not requested
            and set(facts)<={"과목","파일에행없음","파일에서인정학점","전체내역"}):
        data={"질문한 과목":facts["과목"],"제출 파일의 이수행":"미기재"}
        anchors=[facts["과목"],("미기재","기재되지","기재되어있지","기재돼있지","기록이없","내역이없","행이없","확인되지","찾을수없","없어","없습니다")]
        if re.search("몇학점|인정학점|학점으로|몇점|학점이얼마",q) and facts.get("파일에서인정학점") is not None:
            data["이 파일에서 산입한 학점"]=f'{facts["파일에서인정학점"]:g}학점'
            anchors.append(data["이 파일에서 산입한 학점"])
        return [("제출한 엑셀에서 이 과목의 이수 행을 찾을 수 있는지 간결하게 답한다. 질문한 경우에는 파일에서 인정한 학점도 함께 읽는다. 기록 부재만으로 낙제나 학교의 인정 거절을 추정하지 않는다.",data,anchors)]
    if compact_outcome := course_and_verdict_sections(question,facts):
        return compact_outcome
    total=facts.get("미확정 행을 제외하고 현재 확정된 총학점")
    issues=facts.get("확인사항",[])
    earned=facts.get("현재인정학점",{})
    if (not requested and total is not None and len(issues)==1 and earned and facts.get("확인할항목")
            and issues[0].get("과목") and (issues[0].get("미확정근거") or {}).get("외부이수시확인항목")
            and not any(facts.get(k) for k in ("제외","가정과목","미이수필수과목상세","인정과목"))):
        pending=issues[0]["과목"]
        data={"현재까지 합계에 넣지 않은 외부 과목":pending,"해당 행의 확인 항목":facts["확인할항목"]}
        amounts={"미확정 행 제외 후 인정 총학점":f"{total:g}학점",**{key:f"{n:g}학점" for key,n in earned.items()}}
        statuses={k:facts[k] for k in ("학점·과목 이수요건","졸업인증") if k in facts}
        if len(statuses)==2:
            return [("이 외부 과목이 아직 산입되지 않았다는 점과 확인할 자료를 한 문장으로 알려준다.",data,[pending,*(RECORD_FIELD_NAMES.get(k,k) for k in facts["확인할항목"])]),
                    ("확정된 전체 학점과 질문한 구분의 인정학점을 한 문장으로 함께 답한다.",amounts,list(amounts.values())),
                    ("학점·과목 이수요건과 졸업인증 각각의 계산된 상태를 짧게 알려준다.",{"판정 항목별 결과":statuses},[("이수요건","이수조건"),"졸업인증"])]
    if zero:=zero_credit_ledger_sections(q,facts,requested):return zero
    compare=requested.get("총학점 및 전공필수 충족 비교")
    if compare and set(requested)<={"총학점 및 전공필수 충족 비교","파일 전체 졸업 인정 총학점","질문한 과목별 값"}:
        details={name:{**row,"인정학점":f'{row["인정학점"]:g}학점',"필요학점":f'{row["필요학점"]:g}학점'}
                 for name,row in compare.items() if isinstance(row,dict)}
        missing=compare["미이수 필수 과목"]
        sections=[]
        for name,row in details.items():
            label="전공필수" if name.startswith("전공필수") else name
            absent=missing if label=="전공필수" else []
            verdict=(("미충족","부족","미달","충족하지","충족되지","충족할수없","못했","충족못") if row["판정"]=="미충족"
                     else ("충족","달성","채웠","채웠습","만족","맞췄","충분"))
            data={"성적표의 단일 학점 요건":label,**row}
            instruction="이 한 학점 요건의 인정학점, 필요학점과 판정을 연결해 설명한다."
            if absent:
                data["해당 요건에서 빠진 필수 과목"]=absent
                instruction+=" 이 요건에서 빠진 필수 과목 이름도 밝힌다."
            sections.append((instruction,
                             data,[label,row["인정학점"],row["필요학점"],verdict,*absent]))
        return sections+ledger_extra_fields(requested.get("질문한 과목별 값",{}))
    balance=requested.get("파일 전체 졸업 인정 총학점",{})
    required=next((r for r in facts.get("요건",()) if r.get("미이수항목") and "필수" in r.get("요건","")),None)
    if (set(requested)=={"파일 전체 졸업 인정 총학점"} and required and facts.get("전체내역")
            and re.search("총학점|전체학점",q) and re.search("필수과목|전공필수|전필",q)
            and balance.get("인정학점") is not None):
        data={"파일의 인정 총학점":f'{balance["인정학점"]:g}학점',"미이수 전공필수":required["미이수항목"],
              "필수과목 이수요건":required["판정"]}
        return [("총 인정학점과 별도로 미이수 필수과목을 모두 밝히고, 계산된 필수과목 이수요건 판정을 설명한다.",
                 data,[data["파일의 인정 총학점"],*required["미이수항목"],required["판정"]])]
    if not requested and "자동" in q and re.search("이수|인정|통과",q) and not re.search("총학점|전체|몇학점|각각|전부|인증",q):
        absent=[r for r in facts.get("미이수필수과목상세",[]) if r.get("편성학점")==0 and
                r.get("과목") and normalized(r["과목"]) in q and r.get("이수구분")=="전공필수"]
        if len(absent)==1 and facts.get("전체내역") is True:
            row=absent[0]
            data={"과목":row["과목"],"편성학점":"0학점","이수구분":row["이수구분"],"제출한 전체 내역의 이수 상태":"미이수"}
            return [("0학점 전공필수의 개별 이수 여부를 제출 내역대로 안내한다. 과목에 배정된 학점과 이수 사실을 구분한다.",
                     data,[row["과목"],data["편성학점"],("미이수","미충족","이수하지않","이수되지않","이수한것이아")])]
    area=facts.get("과목 이수와 기초교양 영역 충족 대조")
    if (area and not requested and not any(facts.get(k) for k in ("가정과목","미이수필수과목상세","확인사항","제외"))
            and re.search("최종|졸업판정|졸업여부",q) and not re.search("전부|전체목록|모든과목",q)
            and all(facts.get(k) in ("충족","미충족","확인 필요") for k in ("학점·과목 이수요건","졸업인증"))):
        sections=[]
        for row in area.get("학점이 인정된 과목",[]):
            field=row["편성 영역"]
            courses=area.get("해당 학생의 영역별 이수 대상 과목",{}).get(field,[])
            if row.get("이 학생의 해당 영역 필수 요건 충족") is not False or not courses:
                return []
            credits=f'{row["인정학점"]:g}학점'
            data={"학생이 이수한 과목":row["과목"],"인정학점":credits,"해당 필수 영역":field,
                  "이 학생의 영역 요건":"미충족","소속 계열에서 이수 가능한 과목 예시":courses[0]}
            sections.append(("이수한 과목의 학점 인정과 소속 계열의 필수 영역 미충족을 구분하고 대안 한 과목을 안내한다.",
                             data,[row["과목"],credits,field,"미충족",courses[0]]))
        if not sections:
            return []
        earned={k:f"{v:g}학점" for k,v in (facts.get("현재인정학점") or {}).items()}
        if earned:
            sections.append(("학생이 함께 물어본 항목별 인정학점을 해당 숫자와 짝지어 설명한다.",
                             earned,[*earned,*earned.values()]))
        statuses={k:facts[k] for k in ("학점·과목 이수요건","졸업인증")}
        sections.append(("두 판정 항목명을 그대로 사용하고 각각의 상태를 바로 뒤에 밝혀 한 문장으로 안내한다.",
                         {"판정 항목별 결과":statuses},[("이수요건","이수조건"),"졸업인증"]))
        return sections
    if not requested:
        return []
    if partial:=partial_file_sections(requested):
        return partial
    if duplicate_sections:=duplicate_ledger_sections(requested, facts.get("확인사항",[]), q):
        return duplicate_sections
    extra=requested.get("질문한 과목별 값",{})
    if any(set(values)-{"편성표 학수번호","편성표 이수구분"} for values in extra.values()):
        return []
    simple=set(requested)<={"파일 전체 졸업 인정 총학점","질문한 과목별 값"}
    if simple and (changed:=changed_ledger_totals(q,facts)):
        if len(extra)==1 and "졸업인증의 공식 결과" in changed[-1][1]:
            _,data,anchors=changed[-1]
            _,additional,fields=ledger_extra_fields(extra)[0]
            changed[-1]=("현재 졸업인증 상태와 질문한 과목의 편성표 값을 각각 한 절로 짧게 답한다.",
                         {**data,"추가로 확인한 편성 값":additional},[*anchors,*fields])
            return changed
        return changed+ledger_extra_fields(extra)
    if re.search("졸업인증|졸업가능|최종졸업|부족|충족|면제|가정",q):
        return []
    area_field="파일에서 확인되는 균형교양 영역"
    if area_field in requested and set(requested)<={area_field,"질문한 과목별 값"}:
        summary=requested[area_field]
        if "영역별 이수요건 판정" in summary:
            return []
        count=f'{summary["서로 다른 영역 수"]}개'
        absent=summary["파일에서 확인되지 않은 영역"]
        data={"제출한 파일에서 확인한 영역 수":count,"확인된 영역":summary["확인된 영역"],"파일에서 보이지 않는 영역":absent}
        sections=[("제출한 파일에서 확인되는 영역 수를 숫자와 개 단위로 맨 앞에 쓴다. "
                   "확인된 영역과 파일에 보이지 않는 영역을 구분해 간결히 답한다.",data,[count,*absent])]
        if re.search("겹치|중복|같은영역|다른영역",q):
            by_area={}
            for name,area in summary.get("질문에 나온 이수 과목의 영역",{}).items():
                by_area.setdefault(area,[]).append(name)
            for area,names in by_area.items():
                if len(names)>1:
                    sections.append(("파일에서 각각 이수한 과목명과 이들이 속한 같은 영역을 짧게 설명한다. 이수 내역을 서술한다.",
                                     {"같은 균형교양 영역":area,"파일에서 각각 인정된 과목":names,
                                      "이 과목들이 차지한 서로 다른 영역 수":1},[area,*names]))
                elif len(by_area)>1 and all(len(group)==1 for group in by_area.values()):
                    sections.append(("질문한 과목들이 서로 다른 영역일 때 이 과목과 그 영역을 짝지어 설명한다.",
                                     {"인정 과목":names[0],"균형교양 영역":area},[names[0],area]))
        return sections+ledger_extra_fields(extra)
    if simple and all(x in q for x in ("잔여","전공","교양","총")):
        amounts=facts.get("현재인정학점",{})
        total=requested.get("파일 전체 졸업 인정 총학점",{}).get("인정학점")
        labels=("졸업 잔여학점","전공 합계","교양 인정학점")
        if total is not None and all(k in amounts for k in labels):
            data={k:f"{amounts[k]:g}학점" for k in labels}
            data["파일 전체 합계"]=f"{total:g}학점"
            return [("졸업잔여·전공·교양 인정분을 각각 해당 수치와 짝지어 적고 전체 합계를 안내한다.",
                     data,["잔여","전공","교양",*data.values()])]+ledger_extra_fields(extra)
    if "미확정 행을 제외한 인정학점 합계" in requested:
        if set(requested)-{"미확정 행을 제외한 인정학점 합계","파일 전체 졸업 인정 총학점","질문한 과목별 값"}:
            return []
        issues=facts.get("확인사항",[])
        if not issues or not all(row.get("과목") and (row.get("미확정근거") or {}).get("확인항목") for row in issues):
            return []
        amount=f'{requested["미확정 행을 제외한 인정학점 합계"]:g}학점'
        sections=[("미확정 행을 빼고 현재 확정할 수 있는 나머지 과목의 합계를 한 문장으로 안내한다.",
                   {"미확정 행을 제외한 나머지 과목의 인정학점 합계":amount},[amount])]
        fields=[{"과목":row["과목"],**row["미확정근거"]} for row in issues]
        if all(isinstance(row.get(k),(int,float)) for row in fields for k in ("성적표학점","편성학점")):
            for row in fields:
                data={"과목":row["과목"],"성적표에 적힌 학점":f'{row["성적표학점"]:g}학점',
                      "편람 편성학점":f'{row["편성학점"]:g}학점',"최종 인정 상태":"확인 필요"}
                anchors=[row["과목"],data["성적표에 적힌 학점"],data["편람 편성학점"],("확인","미확정","보류")]
                sections.append(("제출한 성적표와 편람의 학점을 각각 수치로 대조하고 확정 전의 상태를 말한다.",data,anchors))
        else:
            checks=facts.get("확인할항목") or list(dict.fromkeys(k for row in fields for k in row["확인항목"]))
            data={"원본 대조 전이라 인정 보류인 과목":[r["과목"] for r in fields],"각 행에서 대조할 항목":checks}
            anchors=[RECORD_FIELD_NAMES.get(label,label) for label in checks]
            anchors.append(("보류","미확정","제외","대조해야","대조가필요","확인해야","확인이필요","대조해","확인해"))
            sections.append(("각 행에서 무엇을 원본과 대조해야 하는지와 확인 전 인정이 보류된다는 점을 설명한다.",data,anchors))
        return sections+ledger_extra_fields(extra)
    elif {"파일 전체의 이수구분별 인정학점","파일에서 해당 편성학점으로 인정된 과목"}<=requested.keys():
        if set(requested)-{"파일 전체의 이수구분별 인정학점","파일에서 해당 편성학점으로 인정된 과목","질문한 과목별 값"}:
            return []
        totals={k:f"{v:g}학점" for k,v in requested["파일 전체의 이수구분별 인정학점"].items()}
        sections=[("각 이수구분과 해당 인정학점을 한 문장에 짝지어 답한다.",totals,
                   [*(k.split()[0] for k in totals),*totals.values()])]
        match=requested["파일에서 해당 편성학점으로 인정된 과목"]
        if not match["과목명"]:return []
        amount=f'{match["편성학점"]:g}학점'
        data={"조회한 편성학점":amount,"파일에서 이 학점으로 인정된 과목":match["과목명"]}
        sections.append(("제출한 이수내역에서 이 학점으로 편성된 과목명을 모두 적고 편성학점을 함께 안내한다.",
                         data,[amount,*match["과목명"]]))
        return sections+ledger_extra_fields(extra)
    else:return []


async def ledger_subtotal_sections(models, facts, question, info):
    requested=facts["질문에서 지정한 항목"]
    subtotal=requested["교양과 전공의 개별 인정학점 및 두 항목의 합"]
    data=dict(subtotal)
    if total:=requested.get("파일 전체 졸업 인정 총학점"):
        data["파일 전체 졸업 인정 총학점"]=total["인정학점"]
    data={name:f"{value:g}학점" if isinstance(value,(int,float)) else str(value) for name,value in data.items()}
    yield await generated_section(models,"교양 인정학점, 전공 인정학점, 두 항목의 합과 별도 졸업 총학점을 각각 "
                                  "학점 단위로 밝혀 한 문장으로 답한다.",data,["교양","전공",*data.values()],info,budget=150)
    facts_to_explain={}
    if re.search("판정|졸업|충족",question):
        for key in ("학점·과목 이수요건","졸업인증"):
            if key in facts and (key!="졸업인증" or re.search("인증|졸업여부|최종졸업",normalized(question))):
                facts_to_explain[key]=facts[key]
        if "미이수 전공필수 과목" in requested:facts_to_explain["미이수 전공필수 과목"]=requested["미이수 전공필수 과목"]
    fields=requested.get("질문한 과목별 값",{})
    if fields:facts_to_explain["추가로 질문한 과목별 값"]=fields
    if facts_to_explain:
        anchors=[*fields,*(str(v) for vs in fields.values() for v in vs.values()),*facts_to_explain.get("미이수 전공필수 과목",[])]
        decisions = {k: facts_to_explain.pop(k) for k in ("학점·과목 이수요건", "졸업인증") if k in facts_to_explain}
        if decisions:
            facts_to_explain["판정 항목별 결과"] = decisions
        yield await generated_section(models,"학점 수치는 앞 문장에서 안내했다. 이수요건·졸업인증 중 조회된 각 항목명을 먼저 쓰고 "
                                      "그 판정을 바로 이어서 설명한다. 미충족 사유와 학생이 "
                                      "추가로 물은 과목의 값을 빠짐없이 한국어로 안내한다.",facts_to_explain,anchors,info,budget=210)
