"""Resolve the edition's earlier-admission tables using both levels of their printed headers."""
import json
import re
from collections import defaultdict

from .university_graph import norm


YEAR = re.compile(r"(?<!\d)((?:19|20)?\d{2})(?:학번|년도입학|년입학|학년도입학|학년도적용)")
PERSONAL = re.compile("성적표|엑셀|이수내역|개인판정|졸업(?:이?가능|할수|여부|판정|자격충족)")
FOLLOW = re.compile("그때|그표|해당표|아까|앞서|같은표|그학번|그학과|그기준")


class HistoricalCredits:
    def __init__(self, units):
        self.by_year=defaultdict(lambda: defaultdict(list))
        self.headers={}
        for key,row in units.items():
            if row["chapter"]!="졸업" or row["kind"]!="표행":continue
            text=norm(row["text"])
            if "학년도=" not in text or "교양이수학점=" not in text or "전공이수학점=" not in text:continue
            table=key.rsplit(":r",1)[0]
            if "학년도=학년도" in text and "이수학점=소계" in text:
                self.headers[table]=key
            names=re.findall(r"학과(?:전공)?=([^|]+?)\|",text)
            year=re.search(r"학년도=((?:19|20)\d{2})(?:\||$)",text)
            if year:
                for name in dict.fromkeys(names):self.by_year[int(year[1])][name].append(key)

    def plan(self, question, previous=""):
        q=norm(question)
        if PERSONAL.search(q) or not re.search("학점|소계|이수기준|적용표",q):return None
        years=YEAR.findall(q)
        if not years and previous and FOLLOW.search(q):years=YEAR.findall(norm(previous))
        if len(set(years))!=1:return None
        year=int(years[0]);year=2000+year if year<100 else year
        catalogue=self.by_year.get(year)
        if not catalogue:return None
        def mentioned(text):
            possible=[name for name in catalogue if (name in text if len(name)>1 else bool(re.search(
                r"(?:^|학번|학년도|입학|[12]전공)"+re.escape(name)+r"(?:학(?:과|부|전공|학생|의|은|과|이|$)|전공)",text)))]
            return [name for name in possible if not any(name!=other and name in other for other in possible)]
        names=mentioned(q)
        if not names and previous and FOLLOW.search(q):names=mentioned(norm(previous))
        if len(names)!=1:return None
        ids=catalogue[names[0]]
        if len(ids)!=1:return None
        header=self.headers.get(ids[0].rsplit(":r",1)[0])
        if not header:return None
        # Some old tables print the discipline as a single character (e.g. 사).
        # Preserve the student's unambiguous discipline name without inventing a department suffix.
        name=names[0]
        spelled=re.search(re.escape(name)+r"학(?:과|부|전공)?",question) if len(name)==1 else None
        return {"op":"historical_credits","subjects":names,"year":year,"ids":[header,ids[0]],
                "stated_subject":spelled[0] if spelled else name,"question":question}


def historical_packet(plan, rows):
    header,row=(json.loads(r["values"]) for r in rows)
    if [norm(k) for k,_ in header]!=[norm(k) for k,_ in row]:
        raise ValueError("입학연도별 이수학점표의 두 단 머리글이 일치하지 않습니다.")
    fields={}
    for (group,sub),(_,value) in zip(header,row):
        if value and norm(group) not in ("학과전공","학년도"):
            key=norm(group) if norm(group)==norm(sub) else norm(group)+" "+norm(sub)
            fields[key]=int(value) if value.isdecimal() else value
    facts={"학과":plan.get("stated_subject",plan["subjects"][0]),"입학연도":plan["year"],"단위":"학점","표의 항목":fields}
    q=norm(plan.get("question",""))
    comparisons={}
    for key,value in fields.items():
        if not isinstance(value,int):continue
        label=norm(key)
        names=[label]
        if label.endswith("학점"):names.append(label[:-2])
        if label.endswith("소계"):names.append(label.replace("이수학점",""))
        for name in names:
            if len(name)<2:continue
            match=re.search(re.escape(name)+r"(?:칸|란|항목)?(?:에|은|는|을|를|이|가|으로|로)?(\d{1,3})(?!\d)",q)
            if match:
                comparisons[key]={"학생 기입":int(match[1]),"편람 기준":value,"수정 필요":int(match[1])!=value}
                break
    if comparisons:facts["학생이 적은 값과 원표 대조"]=comparisons
    # A subtotal-only what-if needs the corresponding group, not every other graduation column.
    target=re.search(r"(교양|전공)(?:이수학점)?소계(?:만|에만)",q)
    if target and not comparisons and not re.search(r"빼|제외|재수강|미인정|철회|[0-9]과목",q):
        group=target[1]
        key=next((k for k in fields if norm(k)==group+"이수학점소계"),None)
        earned=re.findall(re.escape(group)+r"(?:학점)?(?:은|는|이|가)도?(\d{1,3})(?:학점|점|이에|예요|이고|이야|입니다|뿐)",q)
        adding=re.findall(r"(?<![\d.])(\d{1,2})(?:\.0)?학점(?:을|짜리를|짜리)?(?:만)?더(?:들|이수|수강|채우|하면)",q)
        if key and isinstance(fields[key],int) and len(earned)==len(adding)==1:
            current,extra=int(earned[0]),int(adding[0])
            facts["한 영역 소계의 추가 이수 가정"]={"영역":group,"편람 소계":fields[key],"학생이 제시한 현재 학점":current,
                                            "해당 영역으로 추가 인정 가정":extra,"가정 후 소계":current+extra,
                                            "목표와 일치":current+extra==fields[key],"가정 후 부족학점":max(0,fields[key]-current-extra)}
    return {"입학연도별 이수학점 원표":facts}
