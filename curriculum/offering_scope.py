"""Compare only the requested columns across homonymous catalogue offerings."""
import re


def field_value(key, value):
    if value is None or value=="":
        return None
    if key in ("year","term") and isinstance(value,str) and re.fullmatch(r"[1-9](?:\s*[.,·]\s*[1-9])+",value):
        return ", ".join(dict.fromkeys(re.findall(r"[1-9]",value)))
    return " ".join(value.split()) if isinstance(value,str) else value


def scope_columns(rows, columns, fields, session_labels):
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
        values[label]={"서로 다른 기재값 수":len(by_value),"기재값과 개설 구분 예시":examples[:3]}
        if missing:
            values[label]["미기재인 개설 구분 예시"]=missing[0]
    return {"질문한 항목":values,"학생의 개설 구분 확인 필요":needs_scope}
