"""Read labelled Korean credit figures without confusing thresholds, earned credits and shortfalls."""
from collections import defaultdict
import re
import unicodedata


LABELS = {
    "교양": r"교양(?:이수|인정|합계|총|최소)?(?:학점)?",
    "총학점": r"졸업(?:인정|이수)?총학점|졸업(?:인정)?학점|전체(?:이수|인정)?학점|총(?:이수|인정|취득)?학점|총(?=은|는|이|도|[:：\d])",
    "전공": r"전공(?:이수|인정|합계|총|최소)?(?:학점)?",
    "잔여": r"졸업잔여(?:학점)?|잔여학점",
}
LABEL = re.compile("|".join(f"(?P<{k}>{v})" for k, v in LABELS.items()))
AMOUNT = r"(?<![\d./])(?:\d+(?:\.\d+)?)(?![\d./])"
UNITS = r"(?:학점|점)"
GAP = r"(?:부족|모자[라랐란]?|미달|추가(?:로)?(?:이수|필요)|더(?:이수|필요|채워|들어)|남았|남습)"
ZERO = re.compile(r"(?:부족분|부족(?:한)?학점)(?:이|은|는|도|이전혀)?없|부족하지(?:는)?않|"
                  r"(?:이미|기준을?|요건을?)(?:모두)?충족(?:했|합|됐|됩|하였|한상태)|충분합")
CONNECTOR = re.compile(r"(?:과|와|이?랑|하고|및|그리고|은|는|도|[·,/()])*")
SHARED = re.compile(r"각각|모두|둘다|양쪽|똑같|동일|같이|씩")
LEADING_NUMBERS = re.compile(r"^(?:[():：,|*=\-]|은|는|의|이|가|모두|각각|둘다|양쪽|"
                             r"부족(?:분|학점|량)?|남은학점|필요한학점|이수기준|최소|합계|기준)*(" +
                             AMOUNT + r"(?:" + UNITS + r")?(?:(?:과|와|[,/·])" + AMOUNT + r"(?:" + UNITS + r")?)*)(?![/\d.])")
AFTER = re.compile(r"(" + AMOUNT + r")" + UNITS + r"(?:씩|이|가|을|를|만|이나|정도|만큼|더|이각각|씩더)*" + GAP)
# A labelled deficit can omit the unit at the end of a field, e.g. "(부족 2)".
# Keep the boundary strict so that a course count or a ratio cannot become credits.
BEFORE = re.compile(
    GAP + r"(?:한|한학점|분|한양|량|학점|한점수|은|는|이|가|각각|모두|[:：=])*"
    + r"(" + AMOUNT + r")(?:" + UNITS + r"|(?=[)\],|]|$))"
)


def readable_numbers(text):
    value = unicodedata.normalize("NFKC", text)
    value = re.sub(r"(?<![가-힣])두\s*(?=학점)", "2", value)
    return re.sub(r"""[\s*_\x60'"‘’“”「」『』〈〉《》]""", "", value)


def quantities(part, shortfall, implied_gap):
    """An explained target or earned figure is not evidence of a deficit."""
    if shortfall:
        part = re.sub(r"^(?:은|는|이|가)?\d+(?:\.\d+)?/\d+(?:\.\d+)?(?:학점)?(?:이므로|이라|라서|여서|이어서|라|로|으로|,|:)+","",part)
    lead = LEADING_NUMBERS.match(part)
    if shortfall:
        if ZERO.search(part):
            return [0]
        if not (implied_gap or re.search(GAP, part)):
            return []
        # A shared list is ordered as the preceding field names.
        if lead and re.search(r"[,·과와]", lead[1]):
            return [float(n) for n in re.findall(AMOUNT, lead[1])]
        explicit = [float(m[1]) for pattern in (AFTER, BEFORE) for m in pattern.finditer(part)]
        if explicit:
            return explicit
        if not lead or re.match(r"(?:을|를|이|가)?(?:들었|이수|인정|취득|기준|중|에서|으로|이라서|까지|/)",part[lead.end():]):
            return []
    if not lead:
        return []
    if not re.search(UNITS,lead[1]) and re.match(r"년|학기|학번|과목|회|명|개",part[lead.end():]):
        return []
    return [float(n) for n in re.findall(AMOUNT, lead[1])]


def labelled_credits_match(expected, text, *, shortfall=False):
    """Bind amounts to named fields, including a shared or ordered Korean enumeration."""
    found = defaultdict(set)
    for sentence in re.split(r"(?<!\d)[.!?。;\n]|[.!?](?!\d)|\n", text):
        sentence = readable_numbers(sentence)
        labels = [m for m in LABEL.finditer(sentence)
                  if not (m.lastgroup=="전공" and m[0]=="전공" and
                          re.search(r"(?:단일|복수|다중|연계|융합|심화|부)$",sentence[:m.start()]))]
        pending = []
        shared_gap = bool(re.search(GAP,sentence))
        for i, label in enumerate(labels):
            field = label.lastgroup
            if field not in expected:
                pending.clear()
                continue
            pending.append(field)
            end = labels[i + 1].start() if i + 1 < len(labels) else len(sentence)
            part = sentence[label.end():end]
            if i + 1 < len(labels) and CONNECTOR.fullmatch(part) and part not in ("은","는","이","가"):
                continue
            amounts = quantities(part, shortfall, shared_gap)
            if not amounts and len(pending)>1 and SHARED.search(sentence[:labels[0].start()]):
                amounts = quantities(sentence[:labels[0].start()], shortfall, shared_gap)
            if len(pending)>1 and len(amounts)==1 and (SHARED.search(sentence) or CONNECTOR.fullmatch(sentence[labels[0].end():label.start()])):
                amounts *= len(pending)
            if amounts and len(pending)==1:
                found[pending[0]].update(amounts)
            elif amounts and len(amounts)==len(pending):
                for key, amount in zip(pending, amounts):
                    found[key].add(amount)
            elif amounts:
                return False
            pending.clear()
    return all(found[k]=={v} for k, v in expected.items())


HOUR_LABEL = re.compile(r"(?P<theory>이론|강의)|(?P<practical>실기|실습)")
HOUR_NUMBER = re.compile(r"\d+(?:\.\d+)?")
HOUR_UNIT = re.compile(r"(?:시수|수업|시간|강의|비중|비율|배정|주당|매주|시간수|은|는|이|가|의|과|와|및|랑|:|,|·|/)*")


def teaching_hours_match(expected, text, course_name=""):
    """Match the two timetable columns, including an ordered pair or a stated ratio."""
    found=defaultdict(set)
    clean=readable_numbers(text)
    if course_name:
        # Course titles themselves can contain a numbered 실기/실습 or 강의.
        clean=clean.replace(readable_numbers(course_name),"")
    clean=re.sub(r"(?<![\d.])\d+(?:\.\d+)?(?:학점|학년|학기)|[a-zA-Z]{2,6}\d{3,5}", "", clean)
    for clause in re.split(r"(?<!\d)[.!?。;\n]|[.!?](?!\d)|\n",clean):
        labels=list(HOUR_LABEL.finditer(clause))
        pending=[]
        for i,match in enumerate(labels):
            field="이론시수" if match.lastgroup=="theory" else "실기시수"
            if field not in pending:
                pending.append(field)
            end=labels[i+1].start() if i+1<len(labels) else len(clause)
            part=clause[match.end():end]
            if i+1<len(labels) and HOUR_UNIT.fullmatch(part):
                continue
            amounts=[float(n) for n in HOUR_NUMBER.findall(part)]
            if not amounts and re.search(r"없|미배정|편성되지않",part):
                amounts=[0]
            if len(pending)==2 and len(amounts)==1 and re.search(r"각각|모두|둘다|각|동일|같",part):
                amounts*=2
            if len(amounts)!=len(pending):
                if amounts:
                    return False
            else:
                for label,amount in zip(pending,amounts):
                    found[label].add(amount)
            pending.clear()
    return all(found[key]=={value} for key,value in expected.items())


def zero_credit_titles_match(names, text):
    """Match the names grouped with zero credits, in either word order."""
    if not names:
        return True
    clean=readable_numbers(text)
    titles=[readable_numbers(n) for n in names]
    group="(?:"+"|".join(map(re.escape,sorted(titles,key=len,reverse=True)))+")"
    join=r"(?:[,·/]|및|와|과|이?랑|하고|그리고|은|는|도|모두|각각|두과목|두강좌|두개|(?:이)?과목|의|[()\[\]\"'])"
    groups=group+"(?:"+join+"+"+group+")*"
    zero=r"(?:0(?:\.0+)?|영)학점"
    connector=r"(?:은|는|이|가|도|만|모두|각각|씩|으로|인|이라는|라는|짜리|의|에|인정|편성|지정|필수|전필|전공필수|교과목|과목|수업|인경우|영역|묶음|구분|해당하는|[:：=()·,\[\]\"'])*"
    direct_amount=groups+r"(?:은|는|이|가|도|만|모두|각각|이라는|라는|[():：])*("+AMOUNT+r")학점"
    if any(float(m[1])!=0 for m in re.finditer(direct_amount,clean)):
        return False
    if re.search(groups+connector+zero+r"(?:은|는|이|가|이지)?(?:아니|아닙|않)",clean):
        return False
    matched=set()
    count=r"(?P<count>\d+|한|두|세)(?:개(?:의)?(?:과목|강좌)?|과목|강좌)"
    counted_bridge=connector+f"(?:{count}{connector})?"
    named=f"(?P<names>{groups})"
    for pattern in (f"{named}{counted_bridge}{zero}",f"{zero}{counted_bridge}{named}"):
        for hit in re.finditer(pattern,clean):
            if re.match(r"(?:은|는|이|가|도)?(?:포함되지|해당하지|속하지)않",clean[hit.end():]):
                continue
            members=set(re.findall(group,hit["names"]))
            if counted:=hit["count"]:
                size={"한":1,"두":2,"세":3}.get(counted) if not counted.isdigit() else int(counted)
                if size!=len(members):
                    continue
            matched.update(members)
    return matched==set(titles)
