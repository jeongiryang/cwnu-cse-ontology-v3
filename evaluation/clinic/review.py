"""Conservative semantic checks on the visible Korean response. Ambiguity goes to review."""
import re
from evaluation.student_field.assess import compact, judged, visible


def correct(reason):
    return judged("P",reason,"원문·성적표 대조")


def simple_result(s):
    return re.sub(r"(?:입니다|이에요|예요|입니다만)[.!]?$","",s.strip()).strip(" .!")


def named_clause(text, name, peers):
    # In prose and in tables, associate attributes with the course that introduces them.
    text=compact(text);tokens=[compact(n) for n in peers]
    key=compact(name);start=text.find(key)
    if start<0:return ""
    start+=len(key)
    end=min([n for p in tokens if p!=key and (n:=text.find(p,start))>=0]+[len(text)])
    return text[start:end]


def check(q,r):
    o=q.get("oracle")
    if not o or not r.get("text"):return None
    text=visible(r["text"]);s=compact(text);kind=o["type"]
    if re.search(r"확인.{0,2}필요|단정.{0,4}없|알려.{0,2}주세요|계산.{0,6}없",text):return None
    if kind=="number":
        unit=o["unit"];amount=o["amount"]
        u={"학점":"학점","시수":"(?:시수|시간)","과목":"(?:개\\s*(?:과목|수업)?|과목)","점":"점"}[unit]
        if re.fullmatch(rf"(?:총\s*|약\s*|합계\s*)?{amount}\s*{u}",simple_result(text)):
            return correct("요청한 수치와 단위가 독립 정답과 일치한다.")
        # Check a named conclusion. Do not accept an operand from an intermediate calculation.
        cues={4:"",5:"",6:r"남은\s*실기(?:\s*시간)?|실기\s*여유|더\s*쓸\s*수\s*있는\s*실기시간",
              7:r"남은\s*과목(?:들)?의?\s*학점\s*합계|취소\s*후\s*합계",10:r"차이",
              11:r"(?:이\s*과목들?의?\s*)?인정학점\s*(?:소계|합계)",13:r"추가(?:로)?\s*(?:산입|반영|인정)되는\s*(?:교양)?학점",
              14:r"부족한?\s*학점|남은\s*학점|부족분",15:r"추가로\s*필요한\s*점수|부족한?\s*점수",
              18:r"인정된?\s*(?:수업|과목)\s*수"}
        cue=cues.get(int(q["id"].split("-")[1]))
        if cue:
            got=re.findall(rf"(?:{cue})\s*(?:은|는|이|가|로|:|·)?\s*(\d+)\s*{u}",text)
            if got and set(got)=={str(amount)}:return correct("답변의 결론에서 요청한 수치·단위를 확인했다.")
        return None
    if kind=="pairnum":
        credit,hours=(a for a,_ in o["values"])
        if (re.search(rf"(?<!\d){credit}\s*학점",text) and re.search(rf"(?<!\d){hours}\s*(?:시간|시수)",text)
            and (len(re.findall(r"\d+\s*(?:학점|시수|시간)",text))==2 or re.search("합계|합치면|총",text))):
            return correct("취득학점 합계와 주당 이론·실기 수업시수 합계를 모두 제시했다.")
        return None
    if kind=="selection":
        head=re.split(r"[.!?](?:\s|$)|\n|(?:입니다|이에요|예요)",text)[0]
        if (not re.search(r"제외|충족하지|불일치|아닙|어렵|불가|가능성",text) and not re.search(r"없|않|아니",head) and all(compact(n) in compact(head) for n in o["include"])
            and not any(compact(n) in compact(head) for n in o["exclude"]) and not any(compact(n) in s for n in o["exclude"])):
            return correct("두 조건 또는 편성 범위에 맞는 후보 전부를 골랐다.")
    if kind=="areas":
        areas=["디지털커뮤니케이션","인문예술","사회와문화","자연·과학·기술의이해"]
        if {a for a in areas if compact(a) in s}==set(o["include"]) and not re.search("아니|미충족|빠진|남은요건",text):
            return correct("겹치는 영역을 포함해 제시한 과목이 실제로 채우는 영역의 이름이 일치한다.")
    if kind in ("states","map","tracks"):
        keys=[p[0] for p in o["pairs"]]
        if kind=="map":
            if all(compact(y) in named_clause(text,x,keys) for x,y in o["pairs"]):return correct("각 행의 대상과 요청한 속성이 원문에서 같은 짝이다.")
            if all(re.fullmatch(r"[A-Z]{3}\d+",x) for x in keys):
                names=[y for _,y in o["pairs"]]
                if all(compact(x) in named_clause(text,y,names) for x,y in o["pairs"]):
                    return correct("과목명과 코드 두 쌍이 화면에서 바르게 대응한다.")
                if not any(compact(x) in s for x in keys) and all(compact(n) in s for n in names) and s.index(compact(names[0]))<s.index(compact(names[1])) and len(s)<sum(len(compact(n)) for n in names)+24:
                    return correct("요청한 번호 순서대로 두 과목명을 제시했다.")
        if kind=="states":
            def matches(name,state):
                t=named_clause(text,name,keys)
                if state=="미기재":return bool(re.search("미기재|행을찾을수없|기록이없|이력이없|기재되지않",t))
                if state=="제외":return "제외" in t and "미기재" not in t
                return "인정" in t and not re.search("제외|미기재|미인정|미확인|인정되지않",t)
            if all(matches(*p) for p in o["pairs"]):return correct("두 과목별 인정·제외·미기재를 실제 서류와 동일하게 구별했다.")
        if kind=="tracks":
            if all(re.search(rf"(?<!\d){v}학점(?:더|부족|필요|남)|(?:부족|필요|남은학점|부족분)(?:은|는|이|가)?{v}학점",named_clause(text,k,keys)) for k,v in o["pairs"]):
                return correct("각 전공유형에 해당하는 잔여 학점이 맞다.")
    return None
