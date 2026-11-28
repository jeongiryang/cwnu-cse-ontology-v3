"""Optionally add model-selected columns to a uniquely identified handbook course."""
import re
from .field_labels import FIELDS


async def advise(university, models, question, plan, subjects, trace, timings, clock):
    if getattr(models,"field_mode","none") not in ("basic","distilled"):
        return plan
    if plan and plan.get("op") not in ("courses","search"):
        return plan
    if len(question)>260 or re.search(r"면제|인증|졸업|대체|재수강|선수|내\s*성적|이번\s*학기|담당\s*교수|강의실|폐강|예외|주전공|부전공|페이지|원본.{0,4}쪽",question):
        return plan
    if plan and any(plan.get(key) for key in ("course_obligation","home_recognition","verify_offering","bound_catalogue_field")):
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
