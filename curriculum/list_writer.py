"""Generate several related catalogue sections in one stream and validate each before release."""
from contextlib import aclosing
from dataclasses import dataclass, field
from time import perf_counter
import json
import re

from .answer_claims import zero_credit_titles_match
from .catalogue_writer import normalized


CHOICE = r"택1|택일|선택|한(?:개|강좌|과목)|1과목|하나|중1"
MANDATORY = r"필수|지정|반드시|꼭|의무|이수해야"
ONE_EACH = (r"(?:각|영역별|마다).{0,26}(?:한과목|1과목|하나|택1|한개|1개|한강좌|택일)"
            r"|(?:한과목|1과목|하나|한개|1개|한강좌)씩(?:선택|택|이수|들어|수강)")


@dataclass
class CatalogueSection:
    title: str
    facts: dict
    names: list = field(default_factory=list)
    checks: list = field(default_factory=list)
    restricted: dict = field(default_factory=dict)
    zero: list = field(default_factory=list)
    pairs: dict = field(default_factory=dict)
    allowed_credits: set = field(default_factory=set)
    title_entry: bool = False

    def missing(self, line):
        # Quoting a title or spelling an integer as 3.0 does not change its source value.
        plain=re.sub(r"""['"‘’“”「」『』〈〉《》\x60]""","",line)
        value=normalized(re.sub(r"(?<=\d)\.0+(?=\s*(?:학점|점))","",plain))
        missing=[p for p in self.checks if not re.search(p,value)]
        if normalized(self.title) not in value:
            missing.append(self.title)
        if self.names:
            titles = {normalized(n) for n in self.names}
            pattern = "|".join(map(re.escape, sorted(titles,key=len,reverse=True)))
            missing.extend(sorted(titles - set(re.findall(pattern,value))))
            if self.title_entry and line.partition(":")[2].strip() not in self.names:
                missing.append("서류에 옮길 공식 명칭과 불일치")
        for name, audience in self.restricted.items():
            parts = [normalized(part) for part in re.split(r"[.;。\n]|(?:하며|하고),\s*",line)]
            eligibility = r"전용|대상|한정|만(?:신청|선택|수강|이수)|(?:가능|할수|고를수|선택지|수도있)"
            if not any(normalized(name) in part and normalized(audience) in part and re.search(eligibility,part)
                       for part in parts):
                missing.append(f"{name}의 선택 가능 대상 {audience}")
        if self.zero and not zero_credit_titles_match(self.zero,line):
            missing.append("0학점: "+", ".join(self.zero))
        if self.allowed_credits:
            stated={float(n) for n in re.findall(r"(?<![\d.])(\d+(?:\.\d+)?)\s*학점",plain)}
            if stated-self.allowed_credits:missing.append("편성표와 합계에 없는 학점")
        for label,amount in self.pairs.items():
            bridge=r"(?:은|는|이|가|의|에서|영역|최소|기준|각|[,:：])*"
            if not re.search(re.escape(normalized(label))+bridge+rf"{amount}(?:학점|점)",value):
                missing.append(f"{label} {amount}학점")
        return missing

    def accepts(self, line):
        return not self.missing(line)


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
            facts["대상자에게만 추가로 열려 있는 선택 과목"]=conditions
            facts["대상 조건의 의미"]="해당 대상이 선택할 수 있는 과목이다. 이 조건만으로 수강 의무가 생기지 않는다."
            if optional:
                facts["학생의 선택 수"]="공통 과목과 본인이 선택 가능한 대상별 과목을 합친 목록에서 총 한 과목"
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
                           "반드시 이수할 유학점 과목":[name for name in required if name not in zero],"반드시 이수할 0학점 과목":zero},required,
                           [rf"(?<!\d){credit}학점",*(re.escape(normalized(s)) for s in scope)],zero=zero)
    per_course=facts.get("전공필수 편성행의 학점",{})
    if set(per_course)==set(required) and all(isinstance(n,(int,float)) for n in per_course.values()):
        groups={}
        for name,amount in per_course.items():
            groups.setdefault(f"{amount:g}학점",[]).append(name)
        first.facts={"학과·이수유형":scope,"전공필수 과목 전체의 학점 합계":f"{credit}학점","편성학점별 필수 과목":groups}
        first.allowed_credits={credit,*per_course.values()}
    fixed=[];choices={}
    for area,rule in facts["기초교양 영역별 이수법"].items():
        if "지정 과목" in rule:
            fixed.extend(rule["편성표 과목명"])
        else:
            if rule["이수학점"] is None:
                return []
            choices[area]=rule["이수학점"]
    elective=facts["학점배분표상 전공선택 합계"]
    major_choice=CatalogueSection("전공선택",{"전공선택 이수 학점":f"{elective}학점"},checks=[rf"(?<!\d){elective}학점"])
    foundation=CatalogueSection("기초교양",{"지정 필수 교양":fixed,
                            "각 영역에서 1과목씩 선택":{name:f"{amount}학점" for name,amount in choices.items()}},fixed,
                            [MANDATORY,*([ONE_EACH] if choices else [])],pairs=choices)
    balanced=facts["균형교양"]; residual=facts["교양잔여 선택학점"]
    count=len(balanced["영역"])
    last=CatalogueSection("균형교양·교양잔여",{"균형교양 최소 학점":balanced["학점"],
                          "영역 수":count,"이수 방법":balanced["방법"],"교양 잔여 선택 학점":residual},checks=[
                          rf"(?<!\d){balanced['학점']}학점",rf"(?<!\d){residual}학점",
                          rf"(?<!\d){count}(?:개)?영역",ONE_EACH])
    return [first,major_choice,foundation,last]


SYSTEM = ("교육과정 조교다. 요청한 제목마다 학생에게 보일 한국어 설명을 하나의 JSON 문자열에 쓴다. "
          "각 값에는 해당 제목의 데이터만 빠짐없이 설명한다. 과목명은 원표 표기를 유지한다. "
          "학과·이수유형, 지정 필수와 택1, 조건부 과목은 구별한다. 숫자는 아라비아 숫자로 쓴다. "
          "교양 영역별 이수학점은 영역명 뒤에 붙인다. 편성학점별 필수 과목에서는 각 학점에 해당하는 과목명을 함께 쓴다. "
          "짧은 한두 문장으로 쓴다. 각 과목명은 한 번만 쓰고 서론이나 맺음말을 생략한다.")


async def generated_properties(models, sections, retry=False):
    """Yield the model's field names and completed JSON strings separately across token boundaries."""
    facts={s.title:s.facts for s in sections}
    schema={"type":"object","properties":{name:{"type":"string"} for name in facts},
            "required":list(facts),"additionalProperties":False}
    instruction=SYSTEM
    if all(s.title_entry for s in sections):
        instruction="서류의 각 칸에 넣을 공식 과목명을 원표 철자 그대로 적는다. 각 학수번호를 키로 하는 JSON을 출력하고, 각 값에는 요청된 언어의 명칭만 쓴다."
        for section in sections:
            schema["properties"][section.title]["enum"]=section.names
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
    retry_start=None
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
                missing=section.missing(title+": "+body)
                if missing:
                    progress.setdefault("rejected",[]).append({"section":title,"missing":missing,"draft":body})
                else:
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
                    if retry_start is not None:
                        progress["retry_ms"]=round((perf_counter()-retry_start)*1000,1)
                    return
        missed=[s.title for s in target if s.title not in ready]
        if missed:
            if retry_start is None:
                retry_start=perf_counter()
            progress["retries"]+=1
            progress["unverified_sections"]=missed
            if any(attempts[title]>=3 for title in missed):
                raise ValueError("과목 목록의 이름이나 이수 조건을 그래프와 대조하지 못했습니다.")
