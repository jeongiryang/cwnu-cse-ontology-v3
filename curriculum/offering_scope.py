"""Compare only the requested columns across homonymous catalogue offerings."""
import re
from itertools import groupby
import json

from .university_graph import printed_course_fields


MERGED_COURSE_CODES="""MATCH (t:UniversityTable)-[:HAS_ROW]->(start:UniversityEvidence)-[:STARTS_CELL]->(c:UniversityCell)
WHERE c.r1>c.r0+1 AND c.text =~ '[A-Z]{2,6}[0-9]{3,5}'
MATCH (t)-[:HAS_ROW]->(r:UniversityEvidence)
WHERE r.row>=c.r0 AND r.row<c.r1
WITH c, r ORDER BY r.row
WITH c, collect({id:r.id, kind:r.kind, code:r.code, cells:r.values}) AS strips
WHERE any(u IN strips WHERE u.kind='교과목' AND u.code=c.text)
RETURN c.text AS code,strips"""


def joined_competencies(groups):
    """Read pieces of the competency column within the bounds of one printed course code."""
    joined={}
    for group in groups:
        strips=group["strips"]
        if any(r["code"] and r["code"]!=group["code"] for r in strips):
            continue
        fragments=[]
        for row in strips:
            value=printed_course_fields(json.loads(row["cells"])).get("competency")
            if value:
                fragments.append(("".join(value.split()),row["id"]))
        pieces=[value for value,_ in groupby(v for v,_ in fragments)]
        if len(pieces)<2:
            continue
        entry=("".join(pieces),tuple(key for _,key in fragments))
        for row in strips:
            if row["code"]==group["code"]:
                joined[row["id"]]=entry
    return joined


def field_value(key, value):
    if value is None or value=="":
        return None
    if isinstance(value,str):
        text="".join(value.split())
        if key in ("year","term") and re.fullmatch(r"[1-9](?:[.,·][1-9])+",text):
            return ", ".join(dict.fromkeys(re.findall(r"[1-9]",text)))
        if key=="year" and text in ("전","전학년"):
            return "전 학년"
        if key=="competency" or (key=="term" and re.fullmatch(r"[가-힣]+",text)):
            return text
    return " ".join(value.split()) if isinstance(value,str) else value


def student_year(question):
    if not re.search("신청|대상|수강|들을수|가능",question):
        return None
    years={int(v) for v in re.findall(r"(?<!\d)([1-6])학년",question)}
    if re.search("새내기|신입생",question):years.add(1)
    return years.pop() if len(years)==1 else None


def year_placement(rows,year):
    included=set()
    for row in rows:
        value=field_value("year",row.get("year"))
        if value=="전 학년":
            included.add(True)
        elif value is not None and re.fullmatch(r"[1-6](?:, [1-6])*",str(value)):
            included.add(str(year) in str(value).split(", "))
        else:
            included.add(None)
    if included=={True}:conclusion="모든 편성행의 대상 학년에 포함"
    elif included=={False}:conclusion="모든 편성행의 대상 학년에 미포함"
    else:conclusion="개설 구분별로 다르거나 미기재"
    return {"학생이 말한 학년":year,"해당 연도 교육과정의 배치":conclusion}


def scope_columns(rows, columns, fields, session_labels, *, example_limit=3):
    values={}
    needs_scope=False
    for label,key in columns.items():
        if key not in fields or key=="name":
            continue
        by_value={}
        for row in rows:
            value=field_value(key,row.get(key))
            school=session_labels.get(row["id"],row.get("department")) or "공통 교양"
            by_value.setdefault(value,[]).append(school)
        missing=by_value.pop(None,[])
        if len(by_value)==1 and not missing:
            values[label]={"모든 해당 편성행의 값":next(iter(by_value))}
            continue
        if not by_value:
            values[label]={"이 항목을 명시한 편성행 수":0}
            continue
        needs_scope=True
        examples=[{"편성값":value,"개설 구분 예시":next(iter(schools))}
                  for value,schools in by_value.items()]
        values[label]={"서로 다른 기재값 수":len(by_value),"기재값과 개설 구분 예시":examples[:example_limit]}
        if missing:
            values[label]["미기재인 개설 구분 예시"]=missing[0]
    return {"질문한 항목":values,"학생의 개설 구분 확인 필요":needs_scope}


def labelled_value(column, value):
    """Bind a printed number to its column before the language model sees it."""
    if column in ("학년", "편성학기"):
        text = str(value).strip()
        if column == "편성학기" and (parts := re.fullmatch(r"([1-6])-([12])", text)):
            return f"{parts[1]}학년 {parts[2]}학기"
        if re.fullmatch(r"[1-6](?:, [1-6])*", text):
            unit = "학년" if column == "학년" else "학기"
            return "·".join(item + unit for item in text.split(", "))
        if text == "하계동계":return "하계·동계"
    units = {"학점":"학점","실습기간(주)":"주","실기시수":"시수","이론시수":"시수"}
    if column in units and isinstance(value,(int,float)):
        return f"{value:g}{units[column]}"
    return value


def scoped_writer_values(summary):
    common, grouped = {}, {}
    for column, result in summary["질문한 항목"].items():
        if "모든 해당 편성행의 값" in result:
            common[column] = labelled_value(column, result["모든 해당 편성행의 값"])
            continue
        entries = [{"표의 개설 구분":item["개설 구분 예시"], column:labelled_value(column,item["편성값"])}
                   for item in result.get("기재값과 개설 구분 예시",())]
        if result.get("미기재인 개설 구분 예시"):
            entries.append({"표의 개설 구분":result["미기재인 개설 구분 예시"],column:"이 열은 공란"})
        grouped[column] = entries or "모든 해당 표에서 이 열은 공란"
    values={}
    if common:values["모든 해당 행에 공통인 값"]=common
    if grouped:values["편람의 개설 구분과 해당 열의 기재 예시"]=grouped
    if year:=summary.get("질문한 학년의 편성 여부"):
        values["학생이 제시한 학년의 편성 여부"]=year
    if stated:=summary.get("학생이 적은 수치의 대조"):
        values["학생이 적은 수치의 대조"]=stated
    return values


def stated_duration(question, rows, session_labels):
    if not re.search("적었|적어|써놨|썼|뒤집|바꿔|착각|맞나|맞아",question):
        return None
    match=re.search(r"(?<![\d.])([0-9]+(?:\.[0-9]+)?)\s*주(?!당|관)",question)
    if not match:return None
    entered=float(match[1])
    matching=[];different=[]
    for row in rows:
        weeks=row.get("practical_weeks")
        if not isinstance(weeks,(int,float)):continue
        scope=session_labels.get(row["id"],row.get("department")) or "공통 교양"
        target=matching if weeks==entered else different
        if scope not in target:target.append(scope)
    if not matching and not different:return None
    return {"학생이 적은 실습기간":f"{entered:g}주","편람에서 일치하는 개설 구분 예시":matching[:2],
            "다른 기간을 명시한 개설 구분 예시":different[:2]}
