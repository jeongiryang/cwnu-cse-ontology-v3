"""Distinguish day and evening tracks when a handbook department contains both."""
from collections import defaultdict
import re


def study_session(text):
    # The Korean parenthesized stock-company glyph is also used for 주 in the handbook.
    day=bool(re.search(r"주간|㈜|\(주\)",text or ""))
    night=bool(re.search(r"야간|\(야\)",text or ""))
    if day==night:return None
    return "주간" if day else "야간"


def index_sessions(units,by_department):
    options={};assigned={}
    for dep,keys in list(by_department.items()):
        pairs=defaultdict(list)
        for k in keys:
            r=units[k]
            if r["kind"]=="학점구조" and (shift:=study_session(r["name"])):
                pairs[shift].append(k)
        if set(pairs)!={"주간","야간"}:continue
        courses=[k for k in keys if units[k]["kind"]=="교과목"]
        def order(key):
            return tuple(map(int,re.search(r":p(\d+):t(\d+):r(\d+)$",key).groups()))
        current=None
        for key in sorted(courses,key=order):
            current=study_session(units[key]["caption"]) or current
            if current:pairs[current].append(key)
        root=re.sub(r"\s*\(주\s*/\s*야\)\s*$","",dep)
        for shift,ids in pairs.items():
            title=f"{root}({shift})"
            options[title]=(dep,shift)
            assigned.update((k,title) for k in ids)
            by_department[title]=ids
    return options,assigned
