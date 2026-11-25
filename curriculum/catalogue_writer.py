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
    schema={"type":"object","properties":{"문장":{"type":"string","minLength":5,"maxLength":220 if budget>150 else 130}},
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


async def ledger_subtotal_sections(models, facts, question, info):
    requested=facts["질문에서 지정한 항목"]
    subtotal=requested["교양과 전공의 개별 인정학점 및 두 항목의 합"]
    data=dict(subtotal)
    if total:=requested.get("파일 전체 졸업 인정 총학점"):
        data["파일 전체 졸업 인정 총학점"]=total["인정학점"]
    yield await generated_section(models,"교양 인정학점, 전공 인정학점, 두 항목의 합과 별도 졸업 총학점을 각각 "
                                  "모두 포함하여 한 문장으로 답한다.",data,["교양","전공",*(str(x) for x in data.values())],info,budget=150)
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
        for k in ("학점·과목 이수요건","졸업인증"):
            if k in facts_to_explain:anchors.append(facts_to_explain[k])
        yield await generated_section(models,"학점 수치는 앞 문장에서 안내했다. 조회된 판정 및 미충족 사유와 학생이 "
                                      "추가로 물은 과목의 값을 빠짐없이 한국어로 안내한다.",facts_to_explain,anchors,info,budget=210)
