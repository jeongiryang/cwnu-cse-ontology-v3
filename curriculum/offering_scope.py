"""Compare only the requested columns across homonymous catalogue offerings."""
import re
from itertools import groupby
from collections import defaultdict
import json

from .university_graph import norm, printed_course_fields


MERGED_COURSE_CODES="""MATCH (t:UniversityTable)-[:HAS_ROW]->(start:UniversityEvidence)-[:STARTS_CELL]->(c:UniversityCell)
WHERE c.r1>c.r0+1 AND c.text =~ '[A-Z]{2,6}[0-9]{3,5}'
MATCH (t)-[:HAS_ROW]->(r:UniversityEvidence)
WHERE r.row>=c.r0 AND r.row<c.r1
WITH c, r ORDER BY r.row
WITH c, collect(r{.id,.kind,.code,cells:r.values,.credits,.theory_hours,.practical_hours,.practical_weeks,.english,.area}) AS strips
WHERE any(u IN strips WHERE u.kind='교과목' AND u.code=c.text)
RETURN c.text AS code,strips"""


def registration_notes(text):
    """Read the quoted course names and the eligibility note printed beside them."""
    found={}
    for part in re.split(r"[∙•▪|\n]",text):
        clause=part.rsplit("=",1)[-1].strip()
        if not re.search(r"(?:신청|수강)\s*가능",clause) or not re.search("학년|학기",clause):
            continue
        for title in re.findall(r"[‘“「『]([^’”」』]+)[’”」』]",clause):
            numbers=re.fullmatch(r"(.+?)(\d+(?:\s*[,·]\s*\d+)+)",title)
            names=[numbers[1]+n for n in re.findall(r"\d+",numbers[2])] if numbers else [title]
            for name in names:found.setdefault(norm(name),[]).append(clause)
    return {name:list(dict.fromkeys(clauses)) for name,clauses in found.items()}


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
        if not pieces or len(pieces)==1 and len(fragments)==len(strips):
            continue
        entry=("".join(pieces),tuple(key for _,key in fragments))
        for row in strips:
            if row["code"]==group["code"]:
                joined[row["id"]]=entry
    return joined


def merged_offering_fields(groups):
    """Recover a column only inside the physical bounds of a single printed code cell."""
    joined={}
    for group in groups:
        strips=group["strips"]
        if any(r["kind"]!="교과목" or r["code"]!=group["code"] for r in strips):continue
        parsed={r["id"]:{**r,**printed_course_fields(json.loads(r["cells"]))} for r in strips}
        # In a narrow semester cell the two season names can occupy separate lines.
        # Combine them only when the code cell, year and numerical conditions agree.
        def values(key):
            return {field_value(key,r.get(key)) for r in parsed.values()}-{None}
        if len(values("year"))>1:continue
        terms=values("term")
        if len(terms)>1:
            if terms!={"하계","동계"} or any(len(values(key))>1 for key in
                   ("credits","theory_hours","practical_hours","practical_weeks")):continue
            support=tuple(dict((r.get("term"),k) for k,r in parsed.items() if r.get("term")).values())
            for ident in parsed:joined.setdefault(ident,{})["term"]=("하계 동계",support)
        for key in ("year","term","credits","theory_hours","practical_hours","practical_weeks","english","related_department","area"):
            filled={field_value(key,r.get(key)):ident for ident,r in parsed.items() if field_value(key,r.get(key)) is not None}
            if len(filled)!=1:continue
            source=next(iter(filled.values()))
            if key in ("practical_hours","practical_weeks"):
                other="practical_weeks" if key=="practical_hours" else "practical_hours"
                if any(r.get(other) is not None for r in parsed.values()):continue
            for ident,r in parsed.items():
                if field_value(key,r.get(key)) is None:
                    joined.setdefault(ident,{})[key]=(parsed[source][key],(source,))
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
        if key in ("competency","category") or (key=="term" and re.fullmatch(r"[가-힣]+",text)):
            return text
    return " ".join(value.split()) if isinstance(value,str) else value


def student_year(question):
    if not re.search("신청|대상|수강|들을수|가능",question):
        return None
    years={int(v) for v in re.findall(r"(?<!\d)([1-6])학년",question)}
    if re.search("새내기|신입생",question):years.add(1)
    return years.pop() if len(years)==1 else None


def year_placement(rows,year,session_labels=None):
    included=set()
    matching_terms=defaultdict(set)
    school_rows=defaultdict(set)
    for row in rows:
        value=field_value("year",row.get("year"))
        if value=="전 학년":
            applies=True
        elif value is not None and re.fullmatch(r"[1-6](?:, [1-6])*",str(value)):
            applies=str(year) in str(value).split(", ")
        else:
            applies=None
        included.add(applies)
        school=(session_labels or {}).get(row.get("id")) or row.get("department") or "공통 교양"
        school_rows[school].add(applies)
        if applies:
            term=field_value("term",row.get("term"))
            label = labelled_value("편성학기",term) if term is not None else "학기 미기재"
            matching_terms[label].add(school)
    if included=={True}:conclusion="모든 편성행의 대상 학년에 포함"
    elif included=={False}:conclusion="모든 편성행의 대상 학년에 미포함"
    else:conclusion="개설 구분별로 다르거나 미기재"
    placement={"학생이 말한 학년":year,"해당 연도 교육과정의 배치":conclusion}
    if len(included)>1:
        for label, schools in (
                ("이 학년을 편성한 개설 구분", [s for s,flags in school_rows.items() if True in flags]),
                ("다른 학년만 편성한 개설 구분", [s for s,flags in school_rows.items() if flags=={False}]),
                ("학년 판정이 미확정인 개설 구분", [s for s,flags in school_rows.items() if True not in flags and None in flags])):
            if schools:
                placement[label]={"개설 구분 수":len(schools),"예시":schools[0]}
    if matching_terms:
        placement["그 학년을 포함하는 행의 편성학기"]=sorted(matching_terms)
        if len(included)>1:
            placement["대상 학년의 학기별 편성"] = [
                {"해당 행의 편성학기":term, "개설 구분 수":len(schools),
                 **({"유일한 개설 구분":next(iter(schools))} if len(schools)==1 else {})}
                for term,schools in sorted(matching_terms.items())]
    return placement


def scope_columns(rows, columns, fields, session_labels, *, example_limit=3):
    values={}
    needs_scope=False
    scopes={session_labels.get(r["id"],r.get("department")) or "공통 교양" for r in rows}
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
        examples=[{"편성값":value,"개설 구분 예시":schools[0],"해당 값의 개설 구분 수":len(set(schools))}
                  for value,schools in by_value.items()]
        if len(scopes)<=4:
            for example,schools in zip(examples,by_value.values()):
                example["해당 개설 구분"]=list(dict.fromkeys(schools))
        values[label]={"서로 다른 기재값 수":len(by_value),"기재값과 개설 구분 예시":examples[:example_limit]}
        if missing:
            values[label]["미기재인 개설 구분 예시"]=missing[0]
            values[label]["미기재인 개설 구분 수"]=len(set(missing))
    if "실기시수" in values:
        # The practical-hours cell can contain a duration instead of weekly hours.
        weeks = sorted({f'{r["practical_weeks"]:g}주' for r in rows
                        if r.get("practical_hours") is None and isinstance(r.get("practical_weeks"),(float,int))})
        if weeks:
            values["실기시수"]["실기 칸에 기간 단위로 적힌 값"] = weeks
    return {"질문한 항목":values,"학생의 개설 구분 확인 필요":needs_scope,"조회한 개설 구분 수":len(scopes)}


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
        if printed := result.get("실기 칸에 기간 단위로 적힌 값"):
            grouped[column] = {"주당 시수가 적힌 예시":entries[:len(result.get("기재값과 개설 구분 예시",()))],
                               "주당 시수 대신 실기 칸에 기재된 기간":printed}
        else:
            grouped[column] = entries or "모든 해당 표에서 이 열은 공란"
    values={}
    if common:values["모든 해당 행에 공통인 값"]=common
    if grouped:values["편람의 개설 구분과 해당 열의 기재 예시"]=grouped
    if year:=summary.get("질문한 학년의 편성 여부"):
        values["학생이 제시한 학년의 편성 여부"]=year
    if stated:=summary.get("학생이 적은 수치의 대조"):
        values["학생이 적은 수치의 대조"]=stated
    return values


def student_scope_values(summary):
    """When the student's school is unknown, separate exact sets from examples."""
    data=scoped_writer_values(summary)
    if not summary["학생의 개설 구분 확인 필요"]:
        return data
    if "조회한 개설 구분 수" not in summary:
        data["학생에게 확인할 범위"]="소속 학과 또는 해당 과목의 개설 구분"
        return data
    placement=summary.get("질문한 학년의 편성 여부",{})
    if placement.get("해당 연도 교육과정의 배치")=="모든 편성행의 대상 학년에 미포함" and set(summary["질문한 항목"])<={"학년","편성학기"}:
        return {"전체 학과의 편성행 대조 결과":placement}
    data.pop("편람의 개설 구분과 해당 열의 기재 예시",None)
    data["검색한 개설 구분 전체의 수"]=summary["조회한 개설 구분 수"]
    data["학생에게 확인할 범위"]="소속 학과 또는 해당 과목의 개설 구분"
    for column,field in summary["질문한 항목"].items():
        if "모든 해당 편성행의 값" in field:
            continue
        printed_weeks = field.get("실기 칸에 기간 단위로 적힌 값")
        if not field.get("서로 다른 기재값 수"):
            data[column] = ({"주당 시수 기재가 있는 행 수":0,"실기 칸에 적힌 전체 기간":printed_weeks}
                            if printed_weeks else {"모든 해당 편성표에서 이 열은 공란":True})
            continue
        groups=field["기재값과 개설 구분 예시"]
        total=field["서로 다른 기재값 수"]
        options=[labelled_value(column,g["편성값"]) for g in groups]
        detail={"서로 다른 값의 총수":total,"확인한 값 전체" if len(groups)==total else "확인한 값 중 일부":options}
        # One row's school would misleadingly narrow a value shared by many departments.
        if len(groups)==total and groups and all(g.get("해당 개설 구분") for g in groups):
            detail["기재값별 해당 개설 구분"]={str(v):g["해당 개설 구분"] for v,g in zip(options,groups)}
        elif len(groups)==total and all(g["해당 값의 개설 구분 수"]==1 for g in groups):
            detail["기재값별 해당 개설 구분"]={str(v):g["개설 구분 예시"] for v,g in zip(options,groups)}
        if column=="학수번호" and len(groups)<total:
            detail["일부 학수번호의 개설 구분 예시"]={str(v):g["개설 구분 예시"] for v,g in zip(options,groups)}
        if missing:=field.get("미기재인 개설 구분 수"):
            detail["주당 시수를 명시하지 않은 개설 구분 수" if printed_weeks else "빈 칸인 개설 구분 수"]=missing
            if missing==1:
                detail["주당 시수를 명시하지 않은 개설 구분" if printed_weeks else "빈 칸인 개설 구분"]=field["미기재인 개설 구분 예시"]
        if printed_weeks:
            detail["실기 칸에 주당 시수 대신 적힌 전체 기간"]=printed_weeks
        data[column]=detail
    return data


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
