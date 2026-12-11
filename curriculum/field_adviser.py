"""Optionally add model-selected columns to a uniquely identified handbook course."""
import re
from .field_labels import FIELDS, exclusively_requested_columns


def contrasted_hours(question, plan, university):
    if not plan or plan.get("op") not in ("courses","course_scope") or not plan.get("ids") or plan.get("course_obligation"):
        return None
    text=re.sub(r"\s+","",question)
    if not re.search("제외|말고|빼고|지우고|됐어|필요없|외에|이미(?:메모|기록)",text):return None
    # Wording that explicitly contrasts two columns applies to every matching offering.
    # The graph lookup retains each offering's own value when names are shared.
    for key in plan["ids"]:
        title=re.sub(r"\s+","",university.units[key].get("name") or "")
        if title:text=text.replace(title,"")
    match=re.search(r"(?P<column>이론|강의|실기|실습|학점)(?:강의|시수|시간|수업|쪽|칸|란|수)?(?:은|는|을|를)?"
                    r"(?:제외(?:하고|한|해)?|말고|빼고|지우고|됐어|필요없|외에|이미(?:메모|기록)했)",text)
    if not match:return None
    excluded={"이론":"theory_hours","강의":"theory_hours","실기":"practical_hours","실습":"practical_hours","학점":"credits"}[match["column"]]
    rest=text[:match.start()]+text[match.end():]
    requests={"category":r"이수구분|분류(?:칸|란|명)|전필|전선",
              "theory_hours":r"이론|강의식|설명식(?:수업|강의)|(?:강의|설명)(?:를|을)?듣는",
              "practical_hours":r"실[기습](?:실|수업|시수|시간|분량|칸|쪽|로|에|은|는|이|가)|직접(?:해보|연습|실습|제작)",
              "year":r"학년","term":r"학기"}
    requested=[field for field,pattern in requests.items() if field!=excluded and re.search(pattern,rest)]
    if not requested:return None
    remove={excluded}
    if excluded=="practical_hours" and not re.search("기간|몇주|주수",rest):remove.add("practical_weeks")
    fields=[field for field in plan.get("fields",[]) if field not in remove]
    return list(dict.fromkeys([*fields,*requested]))


async def advise(university, models, question, plan, subjects, trace, timings, clock):
    if fields:=contrasted_hours(question,plan,university):
        trace["explicit_column_contrast"]={"fields":fields}
        return {**plan,"fields":fields}
    if getattr(models,"field_mode","none") not in ("basic","distilled"):
        return plan
    if plan and plan.get("op") not in ("courses","search"):
        return plan
    if len(question)>260 or re.search(r"면제|인증|졸업|대체|재수강|선수|내\s*성적|이번\s*학기|담당\s*교수|강의실|폐강|예외|주전공|부전공|페이지|원본.{0,4}쪽",question):
        return plan
    if plan and any(plan.get(key) for key in ("course_obligation","home_recognition","verify_offering","bound_catalogue_field")):
        return plan
    if plan and plan.get("op")=="courses" and plan.get("fields") and exclusively_requested_columns(question):
        return plan
    ids=university.course_evidence(question,subjects)
    if not ids or len({university.units[k]["code"] for k in ids})!=1:
        return plan
    start=clock()
    outcome=await models.predict_fields(question)
    timings["field_planner_ms"]=round((clock()-start)*1000,1)
    trace["field_planner"]={**outcome,"entity":university.units[ids[0]]["code"],"subjects":subjects,"applied":False}
    label=outcome.get("label","other")
    suggested=FIELDS.get(label,())
    if not suggested or outcome.get("confidence",0)<0.55:
        return plan
    if any(not any(university.units[k].get(field) not in (None,"") for k in ids) for field in suggested):
        return plan
    old=plan.get("fields",[]) if plan and plan["op"]=="courses" else []
    fields=list(dict.fromkeys([*old,*suggested]))
    if plan and plan["op"]=="courses" and set(fields)==set(old):
        return plan
    base=plan if plan and plan["op"]=="courses" else {"op":"courses","ids":ids,"subjects":subjects}
    trace["field_planner"]["applied"]=True
    return {**base,"fields":fields}
