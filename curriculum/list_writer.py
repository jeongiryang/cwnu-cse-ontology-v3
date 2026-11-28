"""Generate several related catalogue sections in one stream and validate each before release."""
from contextlib import aclosing
from dataclasses import dataclass, field
import json
import re
import unicodedata

from .answer_claims import zero_credit_titles_match
from .catalogue_writer import normalized


CHOICE = r"택1|택일|선택|한(?:개|강좌|과목)|1과목|하나|중1"
MANDATORY = r"필수|지정|반드시|꼭|의무|이수해야"
ONE_EACH = r"(?:각|영역별|마다).{0,20}(?:한과목|1과목|하나|택1|한개|한강좌|택일)"
COUNT = r"(?:\d{1,2}개?영역|[네세두]개?영역)"


@dataclass
class CatalogueSection:
    title: str
    facts: dict
    names: list = field(default_factory=list)
    checks: list = field(default_factory=list)
    restricted: dict = field(default_factory=dict)
    zero: list = field(default_factory=list)
    pairs: dict = field(default_factory=dict)

    def accepts(self, line):
        value = normalized(line)
        if normalized(self.title) not in value or any(not re.search(pattern,value) for pattern in self.checks):
            return False
        if self.names:
            titles = {normalized(n) for n in self.names}
            pattern = "|".join(map(re.escape, sorted(titles,key=len,reverse=True)))
            if set(re.findall(pattern,value)) != titles:
                return False
        for name, audience in self.restricted.items():
            if not any(normalized(name) in normalized(part) and normalized(audience) in normalized(part)
                       for part in re.split(r"[.;。\n]",line)):
                return False
        if self.zero and not zero_credit_titles_match(self.zero,line):
            return False
        for label,amount in self.pairs.items():
            if not re.search(re.escape(normalized(label)) + r"(?:은|는|이|가|의|최소|기준|[,:：])*" +
                             rf"{amount}(?:학점|점)",value):
                return False
        return True


def choice_sections(rules):
    result=[]
    for area,rule in rules.items():
        optional="한 묶음에서 택1" in rule
        names=rule["편성표 과목명"]
        conditions=rule["대상자만 선택 가능"]
        if not (names or conditions):
            return []
        facts={"편성표의 대상에 맞는 과목명":names,"이수방법":"택1" if optional else "지정 필수"}
        if conditions:
            facts["대상자 한정 과목명과 대상"]=conditions
        result.append(CatalogueSection(area,facts,[*names,*conditions],[CHOICE if optional else MANDATORY],conditions))
    return result


def checklist_sections(question, facts):
    """Only compact a complete, ordinary track. Other exceptions retain their full explanation."""
    if ("학점배분표상 전공선택 합계" not in facts or not facts.get("과목별 전공필수 전체") or
            facts.get("교양잔여 선택학점") is None or not facts.get("기초교양 영역별 이수법") or
            not facts["균형교양"]["학점"] or any(facts.get(k) for k in
            ("학과 권장 교과목","교양 적용 예외 원문","대학영어 이수면제 규정")) or
            re.search("배분|심화|총학점|졸업학점|잔여학점|구성|교양.{0,12}(후보|선택지|과목명|이름|목록)|택1.{0,8}(전부|전체|이름)|후보.{0,10}전부",normalized(question))):
        return []
    required=facts["과목별 전공필수 전체"]
    zero=facts["이수해야 하는 0학점 전공필수"]
    credit=facts["전공필수 이수학점"]
    if credit is None:
        return []
    scope = (facts["조회 학과"],facts["적용 이수유형"])
    first=CatalogueSection("전공필수",{"학과·이수유형":scope,"전공필수 합계":f"{credit}학점",
                           "이수 필수 과목 전체":required,"그중 0학점인 필수 과목":zero},required,
                           [rf"(?<!\d){credit}학점",*(re.escape(normalized(s)) for s in scope)],zero=zero)
    fixed=[];choices={}
    for area,rule in facts["기초교양 영역별 이수법"].items():
        if "지정 과목" in rule:
            fixed.extend(rule["편성표 과목명"])
        else:
            if rule["이수학점"] is None:
                return []
            choices[area]=rule["이수학점"]
    elective=facts["학점배분표상 전공선택 합계"]
    second=CatalogueSection("전공선택·기초교양",{"전공선택":f"{elective}학점","지정 필수 교양":fixed,
                            "각 영역에서 하나씩 선택할 영역과 학점":choices},fixed,
                            [rf"(?<!\d){elective}학점",MANDATORY,*([ONE_EACH] if choices else [])],pairs=choices)
    balanced=facts["균형교양"]; residual=facts["교양잔여 선택학점"]
    count=len(balanced["영역"])
    last=CatalogueSection("균형교양·교양잔여",{"균형교양 최소 학점":balanced["학점"],
                          "영역 수":count,"이수 방법":balanced["방법"],"교양 잔여 선택 학점":residual},checks=[
                          rf"(?<!\d){balanced['학점']}학점",rf"(?<!\d){residual}학점",
                          rf"(?<!\d){count}(?:개)?영역",ONE_EACH])
    return [first,second,last]


SYSTEM = ("교육과정 조교다. 주어진 줄을 순서대로 하나씩 작성한다. 각 줄은 정확한 제목과 콜론으로 시작하고 "
          "학생에게 읽기 쉬운 한국어로 짧게 쓴다. 제목만 쓰고 줄을 바꾸지 않는다. "
          "과목명과 학과·이수유형은 원표 표기를 유지한다. 필수와 선택을 구분하고 숫자는 아라비아 숫자로 쓴다. "
          "영역별 학점은 각 영역명 바로 뒤에 붙인다. 공통 조건은 한 번만 쓰고 예외는 해당 과목에 붙인다. "
          "목록 앞뒤의 설명과 마크다운 장식은 생략한다.")


async def stream_catalogue_sections(models, sections, info):
    """Keep accepted lines across a retry. No unfinished claim is shown to the student."""
    progress=info["catalogue_stream"]={"calls":0,"verified_sections":0,"retries":0}
    pos=0
    emitted_heading=""
    while pos<len(sections):
        remaining=sections[pos:]
        facts=[{"제목":s.title,**s.facts} for s in remaining]
        messages=[{"role":"system","content":SYSTEM},{"role":"user","content":json.dumps(facts,ensure_ascii=False,separators=(",",":"))}]
        budget=min(1500,180+sum(len(json.dumps(s.facts,ensure_ascii=False)) for s in remaining)*2)
        start=pos
        pending=""
        progress["calls"]+=1
        async with aclosing(models.stream(messages,budget=budget)) as stream:
            async for token in stream:
                pending+=token
                if start==0 and pos==0 and not emitted_heading:
                    heading=re.match(r"^\s*(?:[-*]\s*)?"+re.escape(sections[0].title)+r"\s*[:：]",pending)
                    if heading:
                        emitted_heading=heading[0]
                        yield emitted_heading
                while "\n" in pending:
                    line,pending=pending.split("\n",1)
                    if not line.strip():
                        continue
                    if not sections[pos].accepts(line):
                        break
                    yield _remaining_text(line,pos,emitted_heading)
                    if sections[pos].zero:
                        info["verified_required_course_count"]=len(sections[pos].names)
                    pos+=1
                    progress["verified_sections"]=pos
                    if pos==len(sections):
                        return
                else:
                    continue
                break
            else:
                if pending.strip() and sections[pos].accepts(pending):
                    yield _remaining_text(pending,pos,emitted_heading)
                    if sections[pos].zero:
                        info["verified_required_course_count"]=len(sections[pos].names)
                    pos+=1
                    progress["verified_sections"]=pos
        if pos<len(sections):
            progress["retries"]+=1
            if pos==start and progress.get("stalled_at")==pos:
                raise ValueError("과목 목록의 이름이나 이수 조건을 그래프와 대조하지 못했습니다.")
            progress["stalled_at"]=pos


def _remaining_text(line, pos, heading):
    if pos:
        return "\n\n"+line.strip()
    if heading:
        rest=re.sub(r"^\s*(?:[-*]\s*)?"+re.escape(heading.strip().lstrip("-* ").rstrip(":：").strip())+r"\s*[:：]\s*","",line,count=1)
        return " "+rest.strip()
    return line.strip()
