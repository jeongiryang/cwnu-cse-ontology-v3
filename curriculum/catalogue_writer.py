"""Generate short source-bound sections for a checklist or a change of curriculum."""
from contextlib import aclosing
import json
import re
import unicodedata


def normalized(value):
    return re.sub(r"[\s·._*()-]", "", unicodedata.normalize("NFKC",str(value)).casefold())


async def generated_section(models, instruction, data, anchors, info, *, budget=135, allow_years=True):
    """A paragraph stays private until its source labels have been covered."""
    anchors=[normalized(anchor) for anchor in anchors if anchor]
    prompt=json.dumps(data,ensure_ascii=False,separators=(",",":"))
    for attempt in range(2):
        messages=[{"role":"system","content":instruction},{"role":"user","content":prompt}]
        pieces=[]
        async with aclosing(models.stream(messages,budget=budget)) as stream:
            async for part in stream:pieces.append(part)
        paragraph="".join(pieces).strip()
        compact=normalized(paragraph)
        missing=[anchor for anchor in anchors if anchor not in compact]
        inferred_year=not allow_years and re.search(r"\d{2,4}\s*(?:년|학번)",paragraph)
        if paragraph and not missing and not inferred_year:
            info.setdefault("verified_sections",[]).append({"fields":len(anchors),"generations":attempt+1})
            return paragraph
        instruction+=" 주어진 각 항목명을 빠짐없이 쓰고 조회하지 않은 연도와 예시는 생략한다."
    raise ValueError("교육과정 안내 문단에서 조회한 적용 기준을 확인하지 못했습니다.")


async def degree_sections(models, question, facts, info):
    foundation=facts["기초교양 영역별 이수법"]
    fixed=[];choices={}
    all_options=bool(re.search("교양.{0,12}(후보|선택지|과목명|이름|목록)|택1.{0,8}(전부|전체|이름)|후보.{0,10}전부",normalized(question)))
    for area,rule in foundation.items():
        names=rule["편성표 과목명"]
        if "지정 과목" in rule:fixed.extend(names)
        else:
            choices[area]={"필요 학점":rule["이수학점"]}
            if all_options or len(names)<=2:
                choices[area]["선택 가능한 과목"]=names
                if rule["대상자만 선택 가능"]:choices[area]["조건부 선택"]=rule["대상자만 선택 가능"]
    elective=facts["학점배분표상 전공선택 합계"]
    first={"전공선택 합계 학점":elective,"반드시 이수하는 지정 교양 과목":fixed}
    title_anchors=[re.sub(r"\s*\([A-Za-z][^)]*\)$","",name) for name in fixed]
    yield await generated_section(models,"전공선택 학점과 반드시 이수하는 고정 교양 과목을 짧게 안내한다. 두 조건을 구분한다.",
                                  first,[str(elective),*title_anchors],info)
    if choices:
        yield await generated_section(models,"기초교양에서 영역마다 한 과목을 고르는 조건이다. 각 영역명을 빠짐없이 쓰고 "
                                      "조회된 학점과 과목명이 있으면 그 선택지를 한 단락으로 설명한다.",
                                      choices,choices,info,budget=240 if all_options else 135)
    balanced=facts["균형교양"];residual=facts["교양잔여 선택학점"]
    last={"균형교양":balanced,"교양 안에서 선택할 잔여학점":residual}
    yield await generated_section(models,"균형교양과 교양잔여 조건을 간결하게 설명한다. 각 영역의 이수 방식과 학점을 구분한다.",
                                  last,[str(balanced["학점"]),str(residual)],info)
    if waiver:=facts.get("대학영어 이수면제 규정"):
        yield await generated_section(models,"학생이 말한 대학영어 면제를 적용할 때 따로 이수해야 하는 학점과 "
                                      "면제로 취득하는 학점을 한국어 한 문장으로 구분한다.",
                                      waiver,[str(waiver["따로 이수할 교양학점"])],info,budget=84)


async def cohort_sections(models, facts, info):
    policy=facts["학번별 적용 원칙"]
    yield await generated_section(models,"학번이 다른 학생에게 이수학점과 실제 수강과목은 각각 어느 교육과정을 따르는지 "
                                  "원표의 두 속성 그대로 안내한다. 연도를 추측하지 않는다.",policy,policy.values(),info,
                                  allow_years=False,budget=90)
    if exceptions:=facts.get("학과 경과조치"):
        yield await generated_section(models,"학과 경과조치에 명시한 적용 대상과 시행 시점을 학생에게 짧게 알려준다. "
                                      "다른 과목으로 일반화하지 않는다.",exceptions,[],info,budget=130)
