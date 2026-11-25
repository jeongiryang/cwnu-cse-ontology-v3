"""Join a department's degree table, catalogue and campus-wide course requirements."""
from collections import defaultdict
import json
import re

from .university_graph import norm


def checklist_question(question):
    q=norm(question)
    if "졸업" not in q or not re.search("과목|수업|뭘|뭐뭐",q):return False
    if re.search("성적표|이수내역|대체|수강제한|편입|경과조치|재수강|이수했|남은과목|내가들은|학번이전",q):return False
    asks_for_names=re.search("이름|명단|목록|과목명|전부|모두|어떤과목|무슨과목|뭐뭐|뭘들|무슨수업",q)
    return bool(asks_for_names and re.search("들어야|이수해야|수강해야|필수|필요한|꼭들|반드시",q)
                and not re.search("전공필수만|전공선택만|교양만|교양과목만|전필만",q))


def general_rule_source(row):
    if row["chapter"]!="교양 교육과정":return False
    text=norm(row["text"])
    if row["kind"]=="표행":return "이수방법=" in text and "최소이수학점" in text and "교양" in text
    return row["kind"]=="본문" and ("영역별최소이수학점적용제외" in text or
                                    "이수면제" in text and "학점인정" in text)


def checklist_sources(university,question,department):
    q=norm(question)
    local=[university.units[k] for k in university.by_dept[department]]
    tracks=[r for r in local if r["kind"]=="학점구조" and r.get("track")]
    explicit=[r for r in tracks if norm(r["track"]) in q]
    selected=explicit or [r for r in tracks if norm(r["track"])=="단일전공"]
    if len(selected)!=1:return None
    track=selected[0]
    offerings=[r for r in local if r["kind"]=="교과목" and r["chapter"]=="전공 교육과정"
               and norm(r.get("category") or "") in ("전공필수","전공선택")]
    if not offerings:return None
    breakdown=[r["id"] for r in local if r["kind"]=="표행" and r["page"]==track["page"]
               and "학점배분" in norm(r["caption"]) and "전공선택" in norm(r["text"])]
    recommendation=[r["id"] for r in local if "권장교과목" in norm(r["caption"])
                    and r["kind"] in ("표행","교과목") and "학수번호=" in r["text"]]
    ids=[track["id"],*(r["id"] for r in offerings),*breakdown,*recommendation,*university.general_rules]
    return {"op":"degree_courses","subjects":[department],"track":track["track"],"assumed_track":not explicit,
            "ids":list(dict.fromkeys(ids))}


def checklist_packet(plan,rows,track_values):
    required={};electives=set();general=defaultdict(list);notes=[];recommended=[];breakdown={}
    track=next(r for r in rows if r["kind"]=="학점구조")
    for r in rows:
        if r["kind"]=="본문":
            notes.append(r["text"])
            continue
        if r["kind"] not in ("교과목","표행"):continue
        if r["chapter"]=="전공 교육과정" and r["kind"]=="교과목":
            category=norm(r.get("category") or "")
            if category=="전공필수":
                required[r["code"]]={"이름":r["name"].rstrip(" ※*†‡"),"학점":r.get("credits")}
            elif category=="전공선택":electives.add(r["code"])
        pairs=json.loads(r["values"])
        if "권장교과목" in norm(r["caption"]):
            title=next((v for k,v in pairs if norm(k) in ("과목명","교과목명") and v),"")
            if title:recommended.append(title)
        if r["chapter"]=="교양 교육과정":
            columns=defaultdict(list)
            for k,v in pairs:
                if v:columns[norm(k)].append(v)
            if columns["구분"] and columns["영역"] and columns["이수방법"]:
                area=re.sub(r"^\s*\d+\s*[.]\s*","",columns["영역"][0])
                key=f'{norm(columns["구분"][0])} · {area}'
                general[key]=list(dict.fromkeys([*general[key],*columns["이수방법"]]))
        if "학점배분" in norm(r["caption"]):
            labels=[norm(v) for k,v in pairs if norm(k)=="구분"]
            total=next((int(v) for k,v in pairs if norm(k)=="총계" and v.isdecimal()),None)
            if len(labels)>1 and total is not None:breakdown[" · ".join(dict.fromkeys(labels))]=total
    return {"조회 학과":plan["subjects"][0],"적용 이수유형":plan["track"],"이수유형 미지정으로 단일전공 기준 안내":plan["assumed_track"],
            "학점구조표":track_values(track),"과목별 전공필수 전체":list(required.values()),
            "학점 요건에 맞춰 고르는 전공선택 편성 과목 수":len(electives),
            "학점배분표의 전공선택 구성":breakdown if track.get("advanced") else {},
            "교양 영역별 지정 과목과 선택 방식":dict(general),"교양 적용 예외 근거":notes,
            "학과 권장 교과목":list(dict.fromkeys(recommended))}
