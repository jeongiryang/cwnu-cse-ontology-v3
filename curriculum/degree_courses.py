"""Join a department's degree table, catalogue and campus-wide course requirements."""
from collections import defaultdict
import json
import operator
import re

from .graduation_overview import requested_tracks
from .university_graph import DOC, norm


def catalogue_categories(units):
    """Read major-catalogue categories with their printed table scope."""
    groups=defaultdict(list)
    for key,row in units.items():
        if row["kind"]!="교과목" or row["chapter"]!="전공 교육과정":continue
        table,sep,number=key.rpartition(":r")
        if sep and number.isdecimal():
            groups[table,row["code"]].append((int(number),key,norm(row.get("category") or "")))
    pairs={}
    for fragments in groups.values():
        fragments.sort()
        for (n,left,a),(m,right,b) in zip(fragments,fragments[1:]):
            if m==n+1 and a=="전공" and b in ("필수","선택","기초"):
                pairs[left]=pairs[right]=(a+b,(left,right))
        for _,key,value in fragments:
            row=units[key]
            # Some department catalogues print the short category in a complete
            # cell. Its chapter and heading qualify the value; keep the original
            # graph row as the witness and never apply this to general education.
            if (key not in pairs and value in ("필수","선택") and row.get("department")
                    and re.search(r"(?:^|\|)이수구분="+value+r"(?:\||$)",norm(row.get("text","")))):
                pairs[key]=("전공"+value,(key,))
    return pairs


def cohort_comparison(question):
    q=norm(question)
    years={int(y)%100 for y in re.findall(r"(?<!\d)((?:19|20)?\d{2})(?=학번|학년도)",q)}
    return len(years)>1 and bool(re.search("적용|그대로|따라|따르|따르나",q)) and not re.search("성적표|이수내역|부족|엑셀|취득",q)


def cohort_policy(rows):
    rules=[r["text"] for r in rows if r["kind"]=="본문"]
    columns={}
    for text in rules:
        match=re.search(r"졸업학점\s*및\s*영역별\s*이수학점은\s*([^.,]*?)을\s*적용하며\s*이수교과목은\s*([^.,]*?)을\s*적용한다",text)
        if match:columns={"졸업학점 및 영역별 이수학점":match[1].strip(),"실제 이수할 교과목":match[2].strip()}
    return {"학번별 적용 원칙":columns or rules,"학과 경과조치":[r["text"] for r in rows if r["kind"]=="표행"]}


def language_waiver_topic(text):
    q=norm(text)
    return bool(re.search("대학영어|대영|글로벌의사소통",q) and re.search("면[제재]",q))


def foundation_and_waiver(question):
    q=norm(question)
    return bool("기초교양" in q and language_waiver_topic(q) and re.search("조건|요건|기준",q)
                and re.search("들어야|이수할|이수해야|필수|과목|영역|수강할",q)
                and not re.search(r"성적표|엑셀|부족|편입|야간|계약학과|재직|성인학습|전공필수|균형교양|졸업인증|경과|소급|학수번호|영문명|\d\s*점",q)
                and all(y in ("26","2026") for y in re.findall(r"(?<!\d)((?:19|20)?\d{2})(?:학년도|학번)",q)))


def waiver_context(questions):
    """A question about eligibility alone does not establish an approved exemption."""
    mentioned=False
    for text in reversed(questions):
        if not language_waiver_topic(text):continue
        q=norm(text)
        mentioned=True
        if re.search("친구|다른학생|동기|예를들어|받는다면|받았다고가정|받을경우|받으면",q):continue
        if re.search("면[제재].{0,8}(?:아니|취소|철회|못받|안받|받지못|받지않|안됐|거절|불승인)",q):
            return "면제 미적용"
        if re.search("면[제재].{0,5}(?:받[았앗은]|승인받|승인됐|처리됐|됐|되었|대상자입니다)",q):
            return "면제 적용"
    return "해당 시 적용" if mentioned else None


def required_credit_condition(question):
    q=re.sub(r"\s+","",question)
    if not re.search("전공필수|전필",q) or not re.search("과목|수업|이름|뭐|어떤",q):
        return None
    if re.search("요건|대체|면제|이수했|성적표|부족|학번이전",q):return None
    if re.search(r"학점(?:이|은|을)?(?:안붙|붙지않|안주|주지않|없는)|(?:영|무)학점",q):
        return ("같음",0)
    match=(re.search(r"(\d+(?:\.\d+)?)학점(이상|이하|초과|미만|짜리|인|과목)",q)
           or re.search(r"(?:취득|편성|교과목|이수)?학점[이가은는](\d+(?:\.\d+)?)(이상|이하|초과|미만|인|짜리)",q)
           or re.search(r"(\d+(?:\.\d+)?)학점(?:짜리|인)?(전필|전공필수)",q))
    if not match:return None
    return (match[2] if match[2] in ("이상","이하","초과","미만") else "같음",float(match[1]))


def credit_filtered_required(plan,rows):
    relation,limit=plan["credit_condition"]
    compare={"같음":operator.eq,"이상":operator.ge,"이하":operator.le,"초과":operator.gt,"미만":operator.lt}[relation]
    groups=defaultdict(list)
    for row in rows:groups[row["code"]].append(row)
    hits=[];unknown=[];unresolved_rows=[]
    for offerings in groups.values():
        values={r["credits"] for r in offerings if r.get("credits") is not None}
        if len(values)!=1:
            unknown.append(offerings[0]["name"])
            unresolved_rows.extend(offerings)
        elif compare(next(iter(values)),limit):
            hits.append(next(r for r in offerings if r.get("credits") is not None))
    data={"학과":plan["subjects"],"이수구분":"전공필수","과목별 학점 조건":{relation:limit},
          "해당 과목":[{"과목":r["name"],"학점":r["credits"]} for r in hits],"해당 과목 수":len(hits)}
    if unknown:data["편성학점 미확인 과목"]=unknown
    return {"조건으로 조회한 전공필수":data},hits+unresolved_rows if hits else rows


def checklist_question(question):
    q=norm(question)
    years=re.findall(r"(?<!\d)((?:19|20)?\d{2})(?=학번|학년도)",q)
    if any(year not in ("26","2026") for year in years):return False
    obligation=re.search("들어야|이수해야|수강해야|필수|필요한|꼭들|반드시",q)
    if not obligation:return False
    if re.search("성적표|이수내역|대체|수강제한|선수|편입|경과조치|재수강|이수했|남은과목|내가들은|학번이전",q):return False
    if re.search("(?:학과|학부)(?:의|가|에서)?(?:지정|권장)",q) and not re.search("전공필수|전필|교양전체",q):return False
    implicit=re.search(r"졸업.{0,8}(?:들어야|수강해야|이수해야)(?:하|되)는?(?:거|것|건|게|뭐|뭘)",q)
    if not implicit and not re.search("과목|수업|뭘|뭐뭐",q):return False
    if "졸업" not in q and (re.search("전공필수|전공선택|전필|전선|교양|더|추가|추천|권장|개설|다음학기|이번학기|신청|계획",q) or not re.search("목록|과목명|과목이름|수업이름|명단",q)):return False
    asks_for_names=re.search("이름|명단|목록|과목명|전부|모두|어떤과목|무슨과목|뭐뭐|뭘들|무슨수업",q)
    return bool((asks_for_names or implicit)
                and not re.search("전공필수만|전공선택만|교양만|교양과목만|전필만",q))


def asks_collective_obligation(question):
    q=norm(question)
    years=re.findall(r"(?<!\d)((?:19|20)?\d{2})(?=학번|학년도)",q)
    return (all(y in ("26","2026") for y in years)
            and bool(re.search("(?<!부)전공필수|전필",q) and re.search("모두|전부|전과목|빠짐없이",q)
                     and re.search("이수해야|들어야|수강해야|반드시이수|빠짐없이이수",q))
            and not re.search("부전공필수|부전공표시|부전공하는|부전공학생|성적표|내이력|내성적|이수목록|이수내역|이수했|미이수|선수|대체|면제|학번이전|경과|몇학년|학기에|교양|학점짜리",q))


def catalogue_owners(university, subjects, codes):
    if subjects or not codes:
        return subjects
    owners = [{university.units[k]["department"] for k in university.by_code.get(code,())
               if university.units[k].get("department")} for code in codes]
    return sorted(set.intersection(*owners))


def minor_mark_plan(university, question, subjects, codes):
    q=norm(question)
    compare_tracks=bool(re.search("단일전공|주전공|본전공",q))
    if ("부전공" not in q or not re.search("필수|의무|반드시|※" if compare_tracks else "부전공필수|부전공표시|부전공(?:학생|하는)|※",q)
            or any(y not in ("26","2026") for y in re.findall(r"(?<!\d)((?:19|20)?\d{2})(?=학번|학년도)",q))
            or re.search("대체|면제|성적표|부전공능력|학년|학기|학점|시수|폐지|경과",re.sub(r"(?:20)?26학년도", "", q))):
        return None
    if compare_tracks:
        names=university.named_courses(question)
        if len(names)>1 or (not names and not codes):return None
        rows=university.course_evidence(question,subjects,include_common=False)
        bound={university.units[k].get("code") for k in rows}
        if len(bound)!=1 or None in bound or not set(codes)<=bound:return None
        codes=bound
    subjects=catalogue_owners(university,subjects,codes)
    if len(subjects)!=1:return None
    local=[university.units[k] for k in university.by_dept[subjects[0]]]
    legends=[]
    for row in local:
        if row["kind"]!="본문":continue
        for line in row["text"].splitlines():
            if re.search(r"※표시(?:과목)?[은는]?부전공필수이수(?:교)?과목",norm(line)):
                track=re.search(r"([^\s❚]+트랙)\s*※",line)
                legends.append((row["page"],row["id"],track[1] if track else ""))
    if not legends:return None
    legends.sort()
    selected={label for _,_,label in legends if label and norm(label) in q}
    asked=set(codes)
    if not asked:
        asked.update(university.units[k]["code"] for k in university.course_evidence(question,subjects,include_common=False))
    ids=[];track_for={}
    for row in local:
        if row["kind"]!="교과목" or row["chapter"]!="전공 교육과정" or not row.get("code"):continue
        if row["code"] not in asked and (compare_tracks or "※" not in row["name"]):continue
        header=next((entry for entry in reversed(legends) if entry[0]<=row["page"]),None)
        if not header or selected and header[2] not in selected:continue
        ids.extend((header[1],row["id"]))
        track_for[row["id"]]=header[2]
    if not ids or not asked.issubset(university.units[k].get("code") for k in track_for):return None
    return {"op":"minor_mark","ids":list(dict.fromkeys(ids)),"subjects":subjects,"given_codes":sorted(asked),
            "track_for":track_for,"compare_tracks":compare_tracks}


def minor_mark_packet(plan, rows):
    entries={}
    for row in rows:
        if row["kind"]!="교과목":continue
        group=plan["track_for"][row["id"]]
        key=(group,row["code"])
        marked="※" in row["name"]
        if key not in entries or marked:
            entry={"학수번호":row["code"],"과목명":row["name"].rstrip(" ※"),"부전공 필수 표시":marked}
            if plan.get("compare_tracks"):entry["주전공 편성표 이수구분"]=row["category"]
            if group:entry["트랙"]=group
            entries[key]=entry
    return {"부전공 편성표 표시 대조":{"학과":plan["subjects"][0],"범례":[r["text"] for r in rows if r["kind"]=="본문"],
            "표시된 전체 과목":[e for e in entries.values() if e["부전공 필수 표시"]],
            "질문에 지정된 과목":[e for e in entries.values() if e["학수번호"] in plan["given_codes"]]}}


def collective_obligation_plan(university,question,subjects,codes):
    subjects=catalogue_owners(university,subjects,codes)
    if len(subjects)!=1:
        return None
    local,explicit,tracks=department_track_rows(university,norm(question),subjects[0])
    if len(tracks)!=1:
        return None
    offerings=[r for r in local if r["kind"]=="교과목" and r["chapter"]=="전공 교육과정"
               and (norm(r.get("category") or "") in ("전공필수","필수") or r.get("code") in codes)]
    if not offerings or not set(codes).issubset(r["code"] for r in offerings):
        return None
    return {"op":"collective_required","ids":[tracks[0]["id"],*(r["id"] for r in offerings)],"given_codes":codes,
            "subjects":subjects,"track":tracks[0]["track"],"assumed_track":not explicit,
            "names_requested":bool(re.search("이름|명단|목록|과목명|나열",norm(question)))}


def collective_obligation_packet(plan, rows, track_values):
    rule=next(r for r in rows if r["kind"]=="학점구조")
    catalogue={r["code"]:r for r in rows if r["kind"]=="교과목" and r.get("code")}
    required={k:r for k,r in catalogue.items() if norm(r.get("category") or "") in ("전공필수","필수")}
    values={"학과":plan["subjects"][0],"이수유형":plan["track"],"편성표 전공필수 수":len(required),
            "이수유형의 전공필수 기준학점":track_values(rule).get("전공필수"),
            "0학점이어도 필수인 과목":[r["name"].rstrip(" ※*†‡") for r in required.values() if r.get("credits")==0]}
    if all(r.get("credits") is not None for r in required.values()):
        values["편성표 전공필수의 학점 합"]=sum(r["credits"] for r in required.values())
    if plan.get("names_requested"):
        values["전체 지정 전공필수 과목명"]=[r["name"].rstrip(" ※*†‡") for r in required.values()]
    if codes:=plan["given_codes"]:
        values["제시된 번호 중 편성표의 전공필수"]=sorted(set(codes)&required.keys())
        values["제시된 번호 중 전공필수로 확인되지 않음"]=sorted(set(codes)-required.keys())
        values["제시된 번호와 전체 전공필수 집합 일치"]=set(codes)==required.keys()
    return {"편성표 전공필수와 이수유형의 의무 대조":values}


def general_rule_source(row):
    if row["chapter"]!="교양 교육과정":return False
    text=norm(row["text"])
    if row["kind"]=="표행":return "이수방법=" in text and "최소이수학점" in text and "교양" in text
    return row["kind"]=="본문" and ("영역별최소이수학점적용제외" in text or
                                    "이수면제" in text and "학점인정" in text)


def college_fields(row):
    """Read named college/field pairs from the handbook's division overview."""
    if row["kind"]!="본문" or row["chapter"]!="자율전공학부":return []
    return [(college,field) for field,college in re.findall(
        r"([가-힣]+)계열\s*자율전공학부\s*/\s*([가-힣]+대학)",row["text"])]


RECOMMENDATION = re.compile(r"(?:학과|학부)(?:의|가|에서)?(?:지정|권장)|(?:지정|권장)(?:교양)?교과목표|"
                            r"(?:학과|학부)(?:에서|가).{0,16}(?:들으래|들으라|수강하라|권하는)")
RECOMMENDATION_COLUMNS = {
    "학수번호": r"학수번호|과목코드|코드|수업번호",
    "학점": r"학점|학쩜",
    "시수": r"시수|수업시간",
    "이수학기": r"학년|학기|시점|시기|언제",
    "구분(영역)": r"영역|이수구분",
    "개설학과": r"개설학과|담당학과",
}


def recommendation_row(row):
    if row["chapter"] != "전공 교육과정" or row["kind"] not in ("교과목", "표행"):
        return False
    text = norm(row["text"])
    # A continued table can carry a running page title in place of its section caption.
    return "학수번호=" in text and ("권장교과목" in norm(row["caption"]) or
            all(key in text for key in ("구분영역=", "교과목명=", "이수학기=", "개설학과=")))


def recommended_rows(university,department):
    return [key for key in university.by_dept[department] if recommendation_row(university.units[key])]


def recommended_course_plan(university, question, subjects, *, page=None):
    q = norm(question)
    if not RECOMMENDATION.search(q) or re.search("경과|해제|예전|소급|필수|의무|대체|전부이수|모두이수", q):
        return None
    edition_year = int(DOC.rsplit(":", 1)[1]) % 100
    if any(int(year) % 100 != edition_year for year in re.findall(r"(?<!\d)((?:19|20)?\d{2})(?:학번|학년도)", q)):
        return None
    fields = [name for name, pattern in RECOMMENDATION_COLUMNS.items() if re.search(pattern, q)]
    codes = re.findall(r"(?<![A-Z0-9])[A-Z]{2,6}\d{3,5}(?![A-Z0-9])", question.upper())
    if codes and "학수번호" not in fields:
        fields.append("학수번호")
    if not fields and not re.search("과목명|교과목명|이름", q):
        return None
    if len(university.named_courses(question)) > 1 and re.search("서로다른|합계|합하면|중복", q):
        return None
    ids = university.course_evidence(question, subjects, include_common=False)
    ids = [key for key in ids if recommendation_row(university.units[key]) and
           (page is None or university.units[key]["page"] == page)]
    if not ids:
        names = university.named_courses(question)
        if not (names or codes) or not subjects:return None
        local = [key for dept in subjects for key in recommended_rows(university, dept)
                 if page is None or university.units[key]["page"] == page]
        if not local:return None
        return {"op":"recommendations", "subjects":list(subjects), "ids":local, "not_listed":[*names,*codes]}
    return {"op":"recommendations", "subjects":list(subjects), "ids":ids, "fields":["교과목명", *fields], "question":question,
            "asks_obligation":bool(re.search("꼭|반드시|해야|생략|건너뛰", q))}


def recommended_course_values(rows, fields, *, asks_obligation=False):
    groups = defaultdict(list)
    for row in rows:
        cells = {norm(label):value for label, value in json.loads(row["values"])}
        values = tuple(cells.get(norm(field), "") for field in fields)
        if row["department"] not in groups[values]:
            groups[values].append(row["department"])
    table = {"표제":"학과 권장 교과목", "조회한 행":[
        {"표의 학과":departments, **dict(zip(fields, values))} for values, departments in groups.items()]}
    if asks_obligation:
        table["이 표의 이수 성격"]="권장"
        table["이 권장표가 개별 과목의 필수 이수를 지정함"]=False
    return table


def department_track_rows(university,q,department,scope=None):
    local=[university.units[k] for k in university.by_dept[department]]
    if scope:local=[r for r in local if scope["start"]<=r["page"]<=scope["end"]]
    tracks=[r for r in local if r["kind"]=="학점구조" and r.get("track")]
    selected_names=requested_tracks(q,tuple(dict.fromkeys(r["track"] for r in tracks)))
    explicit=[r for r in tracks if r["track"] in selected_names]
    selected=explicit or [r for r in tracks if norm(r["track"])=="단일전공"]
    return local,explicit,selected


def checklist_sources(university,question,department,scope=None):
    q=norm(question)
    local,explicit,selected=department_track_rows(university,q,department,scope)
    if len(selected)!=1:return None
    track=selected[0]
    offerings=[r for r in local if r["kind"]=="교과목" and r["chapter"]=="전공 교육과정"
               and norm(r.get("category") or "") in ("전공필수","전공선택")]
    if not offerings:return None
    breakdown=[r["id"] for r in local if r["kind"]=="표행"
               and "학점배분" in norm(r["caption"]) and "전공선택" in norm(r["text"])]
    recommendation=recommended_rows(university,department) if re.search("권장|추천",q) else []
    ids=[track["id"],*(r["id"] for r in offerings),*breakdown,*recommendation,*university.general_rules,*university.foundation_offerings]
    field,field_source=university.college_fields.get(track["college"],("",None))
    if field_source:ids.append(field_source)
    return {"op":"degree_courses","subjects":[department],"track":track["track"],"assumed_track":not explicit,
            "field":field,"ids":list(dict.fromkeys(ids))}


def eligible_names(names,methods,field):
    restrictions={}
    for method in methods:
        for scope,title in re.findall(r"\(([^()]*계열)\)\s*([^()]+)",method):
            if norm(title) in {norm(n) for n in names}:restrictions[norm(title)]=scope
    audience={"공학":"이공","이학":"이공","자연":"이공"}.get(field,field)
    eligible=[];conditional={}
    for name in names:
        rule=restrictions.get(norm(name))
        if rule:
            if not audience:conditional[name]=rule
            elif audience in norm(rule):eligible.append(name)
        elif "외국인" in name:conditional[name]="외국인 유학생"
        else:eligible.append(name)
    return eligible,conditional


def general_course_requirements(rows,field):
    general=defaultdict(dict);catalog=defaultdict(list)
    for r in rows:
        if r.get("chapter")!="교양 교육과정":continue
        if r["kind"]=="교과목":
            catalog[norm(r["area"])].append(r["name"])
        elif r["kind"]=="표행":
            columns=defaultdict(list)
            for k,v in json.loads(r["values"]):
                if v:columns[norm(k)].append(v)
            if columns["구분"] and columns["영역"] and columns["이수방법"]:
                area=re.sub(r"^\s*\d+\s*[.]\s*","",columns["영역"][0])
                category=norm(columns["구분"][0])
                rule=general[category].setdefault(area,{"방법":[]})
                rule["방법"]=list(dict.fromkeys([*rule["방법"],*columns["이수방법"]]))
                amounts=next((v for k,v in columns.items() if k.startswith("최소이수학점")),[])
                if category=="기초교양" and amounts and amounts[0].isdecimal():rule["학점"]=int(amounts[0])
    foundation={}
    for area,rule in general.get("기초교양",{}).items():
        methods=rule["방법"]
        choose_one=any("택1" in norm(m) for m in methods)
        options=[m for m in methods if norm(m)!="택1"]
        names,conditional=eligible_names(list(dict.fromkeys(catalog[norm(area)])),methods,field)
        foundation[area]={"이수학점":rule.get("학점"),
                          "한 묶음에서 택1" if choose_one else "지정 과목":options,
                          "편성표 과목명":names,"대상자만 선택 가능":conditional}
    return foundation,general.get("균형교양",{})


def foundation_waiver_packet(plan,rows):
    rows=sorted(rows,key=lambda r:(r["page"],int(r["id"].rsplit(":r",1)[-1]) if ":r" in r["id"] else 0,r["id"]))
    areas,_=general_course_requirements(rows,plan["field"])
    notes=[r["text"] for r in rows if r.get("chapter")=="교양 교육과정" and r["kind"]=="본문"]
    waiver=next((note for note in notes if "이수면제" in norm(note) and "학점인정이아니" in norm(note)),"")
    scores=defaultdict(list)
    for row in rows:
        if row["id"] not in plan["score_ids"]:continue
        pairs=json.loads(row["values"])
        test=next((v for k,v in reversed(pairs) if norm(k)=="구분" and v),"")
        score=next((v for k,v in pairs if norm(k)=="성적점수" and v),"")
        if test and score:scores[test].append(score)
    amounts=[group["이수학점"] for group in areas.values()]
    if not (waiver and scores and amounts and all(isinstance(v,int) for v in amounts)):
        return {"자료범위":"기초교양 영역표와 영어 면제 조건의 연결 근거 미확인"},[]
    scope=plan["subjects"];track=next((r for r in rows if r["kind"]=="학점구조"),{})
    applied=bool(scope and track.get("foundation")==sum(amounts))
    info={"적용 범위":scope[0] if applied else "기초교양 영역별 이수 의무가 적용되는 일반 신입생",
          "기초교양 합계":sum(amounts),"영역별 이수법":areas,"면제 시험별 원표 기준":dict(scores),"면제 효과 원문":waiver}
    english=next((rule for name,rule in areas.items() if name in waiver and "대학영어" in "".join(rule["편성표 과목명"])),None)
    if english:info["다른 교양으로 이수할 학점"]=english["이수학점"]
    if scope and not applied:
        info["학과 이수 기준 확인 필요"]=scope[0]
    elif not scope:
        info["학과·입학구분에 따른 적용 예외 원문"]=[note for note in notes if "편입생" in note]
    if not plan.get("details"):
        rows=[r for r in rows if r["chapter"]!="자율전공학부"]
    return {"기초교양 과목 및 공인영어 면제 조건":info},rows


def checklist_packet(plan,rows,track_values):
    required={};electives=set();notes=[];recommended=[];breakdown={}
    foundation,balanced=general_course_requirements(rows,plan["field"])
    track=next(r for r in rows if r["kind"]=="학점구조")
    for r in rows:
        if r["kind"]=="본문" and r["chapter"]=="교양 교육과정":notes.append(r["text"])
        if r["kind"] not in ("교과목","표행") or (r["chapter"]=="교양 교육과정" and r["kind"]=="교과목"):continue
        if r["chapter"]=="전공 교육과정" and r["kind"]=="교과목":
            category=norm(r.get("category") or "")
            if category=="전공필수":
                required[r["code"]]={"이름":r["name"].rstrip(" ※*†‡"),"학점":r.get("credits")}
            elif category=="전공선택":electives.add(r["code"])
        pairs=json.loads(r["values"])
        if "권장교과목" in norm(r["caption"]):
            title=next((v for k,v in pairs if norm(k) in ("과목명","교과목명") and v),"")
            if title:recommended.append(title)
        if "학점배분" in norm(r["caption"]):
            labels=[norm(v) for k,v in pairs if norm(k)=="구분"]
            total=next((int(v) for k,v in pairs if norm(k)=="총계" and v.isdecimal()),None)
            if len(labels)>1 and total is not None:breakdown[" · ".join(dict.fromkeys(labels))]=total
    values=track_values(track)
    packet={"조회 학과":plan["subjects"][0],"적용 이수유형":plan["track"],"이수유형 미지정":plan["assumed_track"],
            "과목별 전공필수 전체":[r["이름"] for r in required.values()],"전공필수 이수학점":values.get("전공필수"),
            "전공필수 편성행의 학점":{r["이름"]:r["학점"] for r in required.values()},
            "이수해야 하는 0학점 전공필수":[r["이름"] for r in required.values() if r["학점"]==0],
            "전공선택 편성 과목 수":len(electives),"전공선택 최소학점":values.get("전공선택"),"심화전공 학점":values.get("심화전공"),
            "교양 총학점":values.get("교양합계"),"기초교양 영역별 이수법":foundation,
            "균형교양":{"학점":values.get("균형교양"),"영역":list(balanced),"방법":list(dict.fromkeys(m for v in balanced.values() for m in v["방법"]))},
            "교양잔여 선택학점":values.get("교양잔여"),"확대교양 별도 필수학점":values.get("확대교양"),
            "졸업 총학점":values.get("졸업총학점"),"졸업 잔여학점":values.get("졸업잔여학점")}
    # The allocation table can continue on the next page. Its two parts must
    # agree with this student's track before using their sum.
    if (len(breakdown)==2 and track.get("advanced") and track.get("major_elective") is not None and
            sorted(breakdown.values())==sorted((track["major_elective"],track["advanced"]))):
        packet["학점배분표상 전공선택 합계"]=sum(breakdown.values())
    if recommended:packet["학과 권장 교과목"]=list(dict.fromkeys(recommended))
    if any("이수면제" in norm(note) and "학점인정이아니" in norm(note) for note in notes):
        packet["대학영어 이수면제 규정"]={"면제로 취득하는 학점":0,
                                    "따로 이수할 교양학점":foundation.get("글로벌의사소통",{}).get("이수학점")}
    ordinary=next((int(m[1]) for note in notes if (m:=re.search(r"교양과목이수학점은(\d+)학점이상",norm(note)))),None)
    if ordinary!=values.get("교양합계") or not values.get("균형교양"):
        packet["교양 적용 예외 원문"]=notes
    return packet
