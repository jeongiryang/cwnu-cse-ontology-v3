"""Generate several related catalogue sections in one stream and validate each before release."""
from contextlib import aclosing
from dataclasses import dataclass, field
import json
import re

from .answer_claims import zero_credit_titles_match
from .catalogue_writer import normalized


CHOICE = r"택1|택일|선택|한(?:개|강좌|과목)|1과목|하나|중1"
MANDATORY = r"필수|지정|반드시|꼭|의무|이수해야"
ONE_EACH = r"(?:각|영역별|마다).{0,20}(?:한과목|1과목|하나|택1|한개|한강좌|택일)"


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


SYSTEM = ("교육과정 조교다. 요청한 제목마다 학생에게 보일 한국어 설명을 하나의 JSON 문자열에 쓴다. "
          "각 값에는 해당 제목의 데이터만 빠짐없이 설명한다. 과목명은 원표 표기를 유지한다. "
          "학과·이수유형, 지정 필수와 택1, 조건부 과목은 구별한다. 숫자는 아라비아 숫자로 쓴다. "
          "영역명 바로 뒤에 그 학점을 붙인다. 중복을 줄이고 표제나 인삿말은 본문에서 생략한다.")


async def generated_properties(models, sections, retry=False):
    """Yield the model's field names and completed JSON strings separately across token boundaries."""
    facts={s.title:s.facts for s in sections}
    schema={"type":"object","properties":{name:{"type":"string"} for name in facts},
            "required":list(facts),"additionalProperties":False}
    instruction=SYSTEM
    if retry:
        instruction+=" 앞선 출력에서 조회값 하나 이상이 빠졌다. 각 과목의 이름·수치·해당 대상을 빠짐없이 함께 쓴다."
    messages=[{"role":"system","content":instruction},{"role":"user","content":json.dumps(facts,ensure_ascii=False,separators=(",",":"))}]
    decoder=json.JSONDecoder()
    buffer="";current=None
    async with aclosing(models.stream(messages,budget=min(1600,160+len(messages[1]["content"])*2),schema=schema)) as stream:
        async for piece in stream:
            buffer+=piece
            while buffer:
                if current is None:
                    buffer=buffer.lstrip(" \t\r\n{,")
                    if buffer.startswith("}"):
                        return
                    try:
                        key,end=decoder.raw_decode(buffer)
                    except ValueError:
                        break
                    rest=buffer[end:].lstrip()
                    if not isinstance(key,str) or key not in facts or (rest and rest[0]!=":"):
                        return
                    if not rest:
                        break
                    current=key
                    buffer=rest[1:]
                    yield key,None
                buffer=buffer.lstrip()
                try:
                    value,end=decoder.raw_decode(buffer)
                except ValueError:
                    break
                if not isinstance(value,str):
                    return
                yield current,value.strip()
                buffer=buffer[end:]
                current=None


async def stream_catalogue_sections(models, sections, info):
    """Keep checked paragraphs across a retry and release the verified first heading immediately."""
    progress=info["catalogue_stream"]={"calls":0,"verified_sections":0,"retries":0}
    ready={}; attempts={s.title:0 for s in sections}
    by_title={s.title:s for s in sections}
    heading_shown=False
    pos=0
    while pos<len(sections):
        remaining=[s for s in sections[pos:] if s.title not in ready]
        target=remaining[:1] if attempts[remaining[0].title] else remaining
        progress["calls"]+=1
        async with aclosing(generated_properties(models,target,retry=bool(attempts[target[0].title]))) as fields:
            for s in target:attempts[s.title]+=1
            async for title,value in fields:
                if value is None:
                    if title==sections[0].title and not heading_shown and pos==0:
                        # This is the actual model-generated property name, matched to the requested graph group.
                        yield title+":"
                        heading_shown=True
                    continue
                section=by_title[title]
                body=re.sub(r"^\s*"+re.escape(title)+r"\s*[:：]\s*","",value,count=1)
                if section.accepts(title+": "+body):
                    ready[title]=body
                while pos<len(sections) and sections[pos].title in ready:
                    section=sections[pos]
                    prefix=" " if pos==0 and heading_shown else ("\n\n" if pos else "")+section.title+": "
                    yield prefix+ready[section.title]
                    if section.zero:
                        info["verified_required_course_count"]=len(section.names)
                    pos+=1
                    progress["verified_sections"]=pos
                if pos==len(sections):
                    return
        missed=[s.title for s in target if s.title not in ready]
        if missed:
            progress["retries"]+=1
            progress["unverified_sections"]=missed
            if any(attempts[title]>=3 for title in missed):
                raise ValueError("과목 목록의 이름이나 이수 조건을 그래프와 대조하지 못했습니다.")
