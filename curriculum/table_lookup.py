"""Resolve the requested table, its row scope and then all requested columns."""
import re

from .distilled import Answer, canonical, course_rows
from .distilled_rules import LABEL, history_answer, track_fields
from .retrieval import norm


def table_answer(text, rows, fields):
    return Answer(text, rows, fields, route="scoped_table")


def recommendation(knowledge, question, courses):
    q=canonical(question)
    candidates=[r for r in knowledge.rules if r["kind"]=="Recommendation"]
    rows=[r for r in candidates if any(c["course_code"]==r["course_code"] for c in courses)]
    if not rows and "권장" in q and re.search("세과목|3과목|목록",q):
        rows=candidates
    if not rows:
        return None
    obligation=re.search("필수|반드시|꼭들|안들|이수의무|이수해야|졸업가능",q)
    timing = re.search("언제|몇학년|어느학기|몇학기",q) and re.search("들으|듣|학과에서|컴공이면",q)
    if not obligation and "권장" not in q and not timing:
        return None
    parts=[]; fields=[]
    for r in rows:
        cols=[]
        if re.search("학점|몇점",q):
            cols.append(f"{r['credits']}학점");fields.append("credits")
        if "시수" in q or "수업시간" in q:
            hours=knowledge.recommendation_hours.get(r["id"])
            if hours is None:return None
            cols.append(f"{hours}시수");fields.append("hours")
        if re.search("학년|학기|시기|언제|몇학끼",q):
            year,term=r["suggested_year_term"].split("-")
            cols.append(f"{year}학년 {term}학기 권장");fields.append("suggested_year_term")
        parts.append(f"{r['course_name']}({r['course_code']})"+(" — "+", ".join(cols) if cols else ""))
    tail="모두 균형교양에 속하는 학과 권장 과목이며 졸업을 위한 개별 필수 과목은 아닙니다." if len(rows)>1 else "균형교양에 속하는 학과 권장 과목이며 졸업을 위한 개별 필수 과목은 아닙니다."
    return table_answer(" / ".join(parts)+". "+tail,rows,list(dict.fromkeys(fields+["area_literal","modality"])))


def obligation(knowledge, question, courses):
    q=canonical(question)
    ask=canonical(question.rsplit(" / ",1)[-1])
    if not re.search("이수해야|들어야|안들|않아도|필수|반드시|꼭듣|의무|졸업못",ask):
        return None
    if re.search("소급|경과|부전공|대체|시수|영문|학수번호|전공능력|개설|선수|코드|각각|비교|이수구분",ask):
        return None
    required=[r for r in knowledge.courses if r["category"]=="전공필수"]
    if "전공필수" in q and re.search("9과목|아홉과목|지정.*모두|전부.*이수",q) and re.search("모두|전부|전과목",ask):
        tracks=[r for r in knowledge.rules if r["kind"]=="CurriculumTrack" and r["degree_track"]=="단일전공"]
        return table_answer(f"지정된 전공필수 {len(required)}과목을 모두 이수해야 합니다. 전공필수 기준은 {tracks[0]['major_required_credits']}학점이며 0학점 과목도 포함됩니다.",
                            required+tracks,["category","major_required_credits"])
    # A section can list nine course codes even if only one is asked about.
    targets=course_rows(knowledge,ask) if " / " in question else courses
    if 1<=len(targets)<=3 and all(c["category"] in ("전공필수","전공선택") for c in targets):
        return table_answer(" ".join(f"{c['course_name']}({c['course_code']}) — {c['credits']}학점 {c['category']} 과목으로 "+
                           ("반드시 이수해야 합니다." if c["category"]=="전공필수" else "개별 졸업필수 과목은 아닙니다.") for c in targets),
                           targets,["course_name","category","credits"])
    return None


def track_answer(knowledge, q):
    tracks=[r for r in knowledge.rules if r["kind"]=="CurriculumTrack"]
    selected=[r for r in tracks if r["degree_track"] in q or (r["degree_track"]=="단일전공" and re.search("컴공단일|단일컴공|단일인데",q))]
    unknown = re.search("모르|모름|몰라|모릅|안말|안적|말씀드리지|알려주지|말하지않",q)
    if unknown and re.search("학번|이수유형|전공유형|단일인지",q):
        if re.search("졸업잔여|잔여학점",q):
            return table_answer("적용 연도와 이수유형을 확인해야 합니다. 2026 기준 졸업 잔여는 "+", ".join(f"{r['degree_track']} {r['graduation_remaining_credits']}학점" for r in tracks)+"입니다.",tracks,["graduation_remaining_credits"])
        if re.search("전공|졸업",q):
            return table_answer("적용 교육과정 연도(학번)와 이수유형(단일·부·복수·연계·융합전공)을 알려주시면 해당 기준을 확인할 수 있습니다.",tracks,["degree_track"])
    keys=track_fields(q)
    if len(selected)>1 and keys==["major_total_credits"] and re.search("어느쪽|더많|두학점",q):
        amounts={row["major_total_credits"] for row in selected}
        parts=", ".join(f"{row['degree_track']} {row['major_total_credits']}학점" for row in selected)
        conclusion="전공 합계는 같습니다." if len(amounts)==1 else "가장 높은 기준은 "+", ".join(row["degree_track"] for row in selected if row["major_total_credits"]==max(amounts))+"입니다."
        return table_answer(parts+"입니다. "+conclusion,selected,keys)
    if len(selected)==1:
        row=selected[0]
        earned_total=re.search(r"(?:총량|총학점)(?:이|은|이현재|은현재)?(\d{1,3})(?!\d)",q)
        if earned_total and re.search("몇학점더|얼마나더|부족|모자",q) and "총량상" in q:
            limit=row["graduation_total_credits"]; held=int(earned_total[1])
            return table_answer(f"졸업 총 {limit}학점까지 {max(0,limit-held)}학점 부족합니다.",selected,["graduation_total_credits","shortfall"])
        components=[k for k in keys if k in ("foundation_credits","balanced_credits")]
        if len(components)==2 and re.search("학점합|합산|합만|더하",q) and not re.search("부족|이수한|취득한|영역",q):
            detail=" + ".join(f"{LABEL[k]} {row[k]}학점" for k in components)
            return table_answer(f"{row['degree_track']}은 {detail} = {sum(row[k] for k in components)}학점입니다.",selected,components+["sum"])
        if len(keys)>1 and re.search("한꺼번에|각항목|각각의기준",q) and not re.search("부족|예외|상한|경과|소급|차이|면제",q) and all(isinstance(row.get(k),int) for k in keys):
            detail=", ".join(f"{LABEL[k]} {row[k]}학점" for k in keys)
            return table_answer(f"{row['degree_track']} 이수 기준은 {detail}입니다.",selected,keys)
        track=selected[0]
        if len(keys)>1 and re.search("두칸|표의칸|바로잡|잘못적|잘못옮|행의값",q) and not re.search("부족|더필요|초과|교체",q):
            if all(isinstance(track.get(k),int) for k in keys):
                return table_answer(track["degree_track"]+"은 "+", ".join(f"{LABEL[k]} {track[k]}학점" for k in keys)+"입니다.",selected,keys)
        if "전공선택" in q and re.search("실질|심화.*합|합.*심화|심화.*포함",q):
            base,advanced=track["major_elective_credits"],track.get("major_advanced_credits") or 0
            return table_answer(f"{track['degree_track']} 전공선택은 최소전공 {base}학점과 심화 {advanced}학점을 합해 {base+advanced}학점입니다.",selected,["major_elective_credits","major_advanced_credits","sum"])
        if re.search("부족|모자|더필요|더채|더들|통과|충족이라고",q) and not re.search("면제|영역|어떤과목|무슨과목|목록",q):
            if not keys and re.search(r"전공(?:만|\d)",q):keys=["major_total_credits"]
            earned=re.findall(r"(?<!\d)(\d{1,3})(?:학점|점|들었|부족|인데|취득|이수)",q)
            if len(set(earned))==1 and len(keys)==1 and isinstance(track.get(keys[0]),int):
                field=keys[0];value=int(earned[0]);limit=track[field];missing=max(0,limit-value)
                status=f"{missing}학점 부족합니다" if missing else "이 항목은 충족합니다"
                return table_answer(f"{track['degree_track']} {LABEL[field]} 기준은 {limit}학점입니다. 취득 {value}학점으로 {status}.",selected,[field,"shortfall"])
    if re.search("졸업요건|주요학점|전체요건|졸업기준.*한번에",q) and len(selected)==1:
        r=selected[0]; cap=next(x for x in knowledge.rules if x["kind"]=="CreditRecognitionCap")
        areas=[x for x in knowledge.rules if x["kind"]=="Requirement" and x.get("category")=="균형교양"]
        electives=r["major_elective_credits"]+(r.get("major_advanced_credits") or 0)
        return table_answer(f"{r['degree_track']} 졸업은 총 {r['graduation_total_credits']}학점입니다. 교양은 최소 {r['general_total_credits']}학점, 인정 상한은 {cap['credits']}학점입니다. "
            f"기초교양 {r['foundation_credits']}학점과 균형교양 {r['balanced_credits']}학점이 필요하며, 균형교양은 "+", ".join(x["area"] for x in areas)+"에서 각각 1과목 이상 이수합니다. "
            f"전공은 {r['major_total_credits']}학점(전공필수 {r['major_required_credits']}, 전공선택 {electives}학점)이며 졸업 잔여는 {r['graduation_remaining_credits']}학점입니다.",
            selected+[cap]+areas,["degree_track","major_total_credits","general_total_credits","graduation_total_credits","graduation_remaining_credits","balanced_credits"])
    if re.search("단일인지|유형.*모르|유형.*몰라",q) and re.search("잔여|남은",q):
        return table_answer("이수유형을 확인해야 합니다. "+" / ".join(r["degree_track"]+f" {r['graduation_remaining_credits']}학점" for r in tracks)+"이 졸업 잔여 기준입니다.",tracks,["graduation_remaining_credits"])
    if len(selected)==1 and keys and not re.search("과목명|편성표|과목수|상한|면제|예외|영역|소급|전공능력|학기|교양만|전공만",q):
        r=selected[0]
        both=re.search("교양과전공|교양전공|교양하고전공",q)
        if both and re.search("합치|합계|더하|합하",q):
            total=r["general_total_credits"]+r["major_total_credits"]
            return table_answer(f"교양 {r['general_total_credits']} + 전공 {r['major_total_credits']} = {total}학점이고, 졸업 총 {r['graduation_total_credits']}학점까지 {r['graduation_total_credits']-total}학점 남습니다.",selected,["general_total_credits","major_total_credits","sum"])
        if len(keys)==1 and isinstance(r.get(keys[0]),int):
            key=keys[0]; limit=r[key]
            if re.search("부족|더들|모자|남아|남았|더채|더필요|추가로필요",q):
                amounts=re.findall(r"(?:전공필수|전공|교양|잔여|취득|이수|학점이)(\d{1,3})(?!\d)|(?<!\d)(\d{1,3})(?:학점|점인데|점이면)",q)
                vals={int(a or b) for a,b in amounts}
                if len(vals)==1:
                    value=vals.pop()
                    return table_answer(f"{r['degree_track']} {LABEL[key]} 기준 {limit}학점에서 취득 {value}학점을 빼면 {max(0,limit-value)}학점 부족합니다.",selected,[key,"shortfall"])
            elif not re.search(r"\d+(?:학점|점)|차이|나머지|졸업가능|어디|어떤|의미|이유|무슨",q):
                return table_answer(f"{r['degree_track']}의 {LABEL[key]} 기준은 {limit}학점입니다.",selected,[key])
    return None


IDENTIFIER=re.compile(r"(?<![A-Za-z0-9])(?:CDA|GEA)\s*[- ]?\s*\d{4}(?![A-Za-z0-9])",re.I)


def check_identifier(knowledge, question, q):
    codes={norm(value).upper() for value in IDENTIFIER.findall(question)}
    if not codes or not re.search("번호|코드|짝|원문에어떤과목|구분돼|어느과목|맞는지|신청서|적었|찍혔|입력",q):
        return None
    if re.search("학점|시수|(?:이론|실기|실습)(?:수업)?시간|영문|선수|면제|권장|전공필수|이수구분|이수대상|학기|학년|영역",q):
        return None
    named=course_rows(knowledge,IDENTIFIER.sub(" ",question))
    coded=[c for c in knowledge.courses if c["course_code"] in codes]
    rows=list({r["id"]:r for r in [*named,*coded]}.values())
    if not rows or len(rows)>6:return None
    lines=[f"{row['course_name']}의 학수번호는 {row['course_code']}입니다." for row in rows]
    unknown=codes-{c["course_code"] for c in coded}
    if unknown:lines.append(", ".join(sorted(unknown))+"은 이 원문에서 확인되지 않습니다.")
    if len({c["course_code"] for c in coded})<len(coded):
        lines.append("같은 학수번호를 쓰는 행이 있어 과목명으로 구분해야 합니다.")
    return table_answer(" ".join(lines),rows,["course_name","course_code"])


def scoped_lookup(knowledge,question):
    q=canonical(question); rules=knowledge.rules
    if re.search("성적표|내파일|내엑셀|포털",q):return None
    historical=re.search(r"20(?:0\d|1\d|2[0-5])|(?<!\d)\d\d(?:학번|교육과정)|경과조치|소급",q)
    if historical and not re.search("26학번|2026학번",q):
        return history_answer(knowledge,q,question)
    identity=check_identifier(knowledge,question,q)
    if identity:return identity
    courses=course_rows(knowledge,question)
    if courses and "부전공" in q and re.search("단일전공|주전공|본전공",q) and re.search("필수|의무|반드시",q) and not re.search("부전공능력|대체|학점합",q):
        fields=knowledge.query_topics.get("program-course-obligations",{}).get("edge_fields",{}).get("PROGRAM_COURSE_RULE",{})
        if all(c["id"] in fields for c in courses):
            parts=[]
            for c in courses:
                condition=fields[c["id"]]
                minor="부전공에서는 ※ 표시가 있어 필수 이수 대상입니다." if condition["minor_marked"] else "부전공 필수 표시(※)는 없습니다."
                parts.append(f"{c['course_name']}({c['course_code']})의 단일전공 이수구분은 {condition['single_category']}입니다. {minor}")
            return table_answer(" ".join(parts),courses,["category","minor_required"])
    if re.search("연계|관계강도|매트릭스",q):
        cells=[r for r in rules if r["kind"]=="Alignment" and norm(r["subject"].split(" (")[0]) in q and norm(r["target"]) in q]
        if cells:
            labels={"high":"높습니다","low":"적습니다","none":"없습니다"}
            return table_answer(" ".join(f"{r['subject'].split(' (')[0]} → {r['target']} 칸은 연계성이 {labels[r['strength']]}." for r in cells),
                                cells,["subject","target","strength"])
    if re.search("부전공필수|부전공표시",q) and courses and re.search("표시|여부|해당",q) and not re.search("단일전공|대체",q):
        return table_answer(" ".join(f"{c['course_name']}({c['course_code']})에는 부전공 필수 표시가 {'있습니다' if c.get('minor_required') else '없습니다'}." for c in courses),
                            courses,["minor_required"])
    if not courses and re.search("과목|전공필수|학수번호",q):
        codes=re.findall(r"(?<![A-Za-z0-9])([A-Za-z]{2,5}[0-9]{4})(?![A-Za-z0-9])",question)
        if codes and all(code.upper() not in {c["course_code"] for c in knowledge.courses} for code in codes):
            return table_answer(", ".join(codes)+" 코드는 이 PDF의 교과목 편성표에서 확인되지 않아 이수구분을 확정할 수 없습니다.",
                                [{"id":ident} for ident in dict.fromkeys(c["id"].split(":table:")[0] for c in knowledge.courses)],
                                ["checked_catalog_codes"])
    if re.search("0학점|영학점|무학점", q) and re.search("따로|별도|반드시|이수.{0,4}기록|기록.{0,4}필요", q) and not re.search("부전공|복수전공|대체|시수", q):
        zero = [r for r in knowledge.courses if r.get("credits") == 0 and r.get("category") == "전공필수"
                and (r in courses or (r["course_name"] == "졸업논문" and "논문" in q))]
        if zero:
            subjects = ", ".join(r["course_name"] for r in zero)
            return table_answer(f"{subjects}은 각각 0학점 전공필수 과목입니다. 단일전공에서는 학점을 더하지 않아도 각 과목의 이수 기록이 필요합니다.", zero, ["credits", "category"])
    if len(courses)==1 and "심층상담" in q and re.search("신청|수강가능",q):
        notes=[r for r in rules if r["kind"]=="OfferingPolicy" and "심층상담" in r["name"]]
        if notes:return table_answer("심층상담은 1학년을 포함한 전 학년이 1·2학기에 신청할 수 있습니다.",notes,["offering_policy"])
    if len(courses)==1 and re.search("선택이라|필수라(?:고|는)|선택으로써|선택이라고|전공필수냐",q) and not re.search("부전공|권장|대체|대신",q):
        c=courses[0]
        if c["category"] in ("전공필수","전공선택"):
            return table_answer(f"{c['course_name']}({c['course_code']})의 이수구분은 {c['category']}이며 {c['credits']}학점입니다.",[c],["category","credits"])
    result=recommendation(knowledge,question,courses) or obligation(knowledge,question,courses)
    if result:return result
    if "전공능력" in q and re.search("총|전체|합계|과목수표의계|능력별계",q) and not re.search("주전공능력|부전공능력",q):
        for r in rules:
            if r["kind"]=="TableAggregate" and r["name"]=="전공과목(학점)":
                for label,val,col in knowledge.aggregates[r["id"]]:
                    if label.strip() in ("합계","계"):
                        match=re.fullmatch(r"(\d+)\s*\((\d+)\)",val)
                        if not match:continue
                        total = f"전공능력별 편성 합계는 {match[1]}과목, {match[2]}학점입니다."
                        tracks = [t for t in rules if t["kind"]=="CurriculumTrack" and t["degree_track"] in q]
                        if tracks and re.search("이수|졸업|채워|실제|전공합계|같|차이|비교", q):
                            needed = " ".join(f"{t['degree_track']} 학생이 졸업하려면 전공 {t['major_total_credits']}학점을 이수해야 합니다." for t in tracks)
                            return table_answer(total+" "+needed,[r]+tracks,[f"column:{col}","major_total_credits"])
                        if not re.search("비교|차이",q):
                            return table_answer(total,[r],[f"column:{col}"])
    if "로드맵" in q and (re.search("별표|별무늬|별모양|별표시|별의|별(?:이)?붙|옆별",q) or "*" in question) and not courses:
        rows=[r for r in rules if r["kind"]=="Requirement" and "필수교과목" in r["text"] and r["excerpt_page"]==15]
        if rows:
            body = "로드맵에서 과목명 뒤 별표(*)는 필수교과목 표시입니다."
            if re.search("선수|앞학기|먼저들",q):
                body+=" 이 표시만으로 선수 과목이나 수강 순서를 정할 수는 없습니다."
            if "부전공" in q or "※" in question:
                minor = [r for r in rules if r["kind"] == "SourceStatement" and "※" in r["text"] and "부전공" in r["text"]]
                if minor:
                    return table_answer(body+" 교과목표에서 ※는 부전공 학생의 필수 이수 교과목을 표시합니다.",rows+minor,["legend","minor_required"])
            return table_answer(body,rows,["legend"])
    if re.search("연계표|연계성|교육목표.*기호",q) and re.search("기호|빈원|공란|이중원|동그라미|범례",q):
        rows=[r for r in rules if r["kind"]=="SourceStatement" and "연계성 높음" in r["text"]]
        if rows:return table_answer(rows[0]["text"]+".",rows[:1],["legend"])
    if re.search("마감|접수일|신청주소|신청링크|접수링크", q):
        programs = [r for r in rules if r["kind"] == "ExtracurricularProgram" and norm(r["name"]) in q]
        if programs:
            names = ", ".join(r["name"] for r in programs)
            return table_answer(f"{names}은 로드맵의 비교과 프로그램입니다. 이 자료에는 접수 날짜나 신청 주소가 기재되어 있지 않습니다.", programs, ["name"])
    if re.search("진로|진출|취업|창업", q) and re.search("비율|퍼센트|실적|통계|몇명|취업률|창업률", q):
        rows = [r for r in rules if r["kind"] == "CareerField"]
        occupations = (("창업|벤처", "창업"), ("공공|공무원|공직|전산직", "공무원"), ("금융|은행", "금융기관"),
                       ("강사|교육기관", "컴퓨터강사"), ("연구소", "연구소"))
        requested = [label for pattern, label in occupations if re.search(pattern, q)]
        matching = [r for r in rows if any(label in r["definition"] for label in requested)]
        rows = matching or rows
        if rows:
            sample = " / ".join(r["definition"].strip("- ") for r in rows)
            return table_answer(f"교육과정은 ‘{sample}’ 등을 진출분야로 제시합니다. 졸업생의 실제 인원이나 비율은 이 자료에서 확인할 수 없습니다.", rows, ["definition"])
    if re.search("진로|진출|졸업후.*일자리|학과안내.*창업",q) and not courses:
        rows=[r for r in rules if r["kind"]=="CareerField"]
        startup=re.search("창업|사업을?시작|회사를?차리|사업을?차리",q)
        if startup and not re.search("전체|전부|모두|또는|말고|이외|외에|포함.*목록",q):
            rows=[r for r in rows if "창업" in r["definition"]]
        elif re.search("하나|한개|한가지",q):
            rows=rows[:1]
        if rows:
            requested=[r for r in rows if "공무원" in q and "공무원" in r["definition"]]
            rows=requested or rows
            body="학과 안내의 졸업 후 진로에는 "+", ".join(r["definition"].strip("- ") for r in rows)+" 등이 있습니다."
            if re.search("공채|채용|취업",q) and re.search("일정|접수일|날짜|기한",q):
                body+=" 실제 접수일과 채용 일정은 해당 기관의 모집 공고를 확인해야 합니다."
            return table_answer(body,rows,["definition"])
    university_goals = [r for r in rules if r["kind"] == "UniversityEducationalGoal"]
    named_goal = any(norm(r["name"].partition("(")[0]) in q for r in university_goals)
    if (named_goal or re.search("대학.*목표|인재상", q)) and not re.search("관계강도|매트릭스|기호|높은연계", q):
        matched = []
        for row in university_goals:
            title, _, detail = row["name"].partition("(")
            for attribute in detail.rstrip(")").split(","):
                parts = attribute.split()
                keys = [norm(attribute), *(norm(p) for p in parts if len(p) >= 3)]
                if any(len(key) >= 3 and key in q for key in keys):
                    matched.append((row, f"{attribute.strip()} → {title.strip()}"))
        if matched:
            return table_answer(" / ".join(sentence for _, sentence in matched), [row for row, _ in matched], ["name", "attributes"])
    if "목표" in q and not re.search("연계|기호|관계|매핑",q):
        m=re.search(r"목표(\d)|(\d)번.*목표",q)
        if m:
            rows=[r for r in rules if r["kind"]=="EducationalGoal" and r["name"].endswith(m[1] or m[2])]
            if rows:return table_answer(rows[0]["text"],rows[:1],["definition"])
    definition_request = re.search("뜻|어떤|말해|무엇|정의|구체적|의미|설명",q)
    quoted_definition = not courses and re.search("뭐라(?:고)?(?:풀|적|되|돼)|어떻게(?:풀|적혀|정의)",q)
    if (definition_request or quoted_definition) and not re.search("로드맵|몇과목|몇학점|연계",q):
        rows=[r for r in rules if r["kind"]=="MajorAbilityDefinition" and norm(r["name"].split(" ",2)[1]).removesuffix("능력") in q]
        if rows:
            body = " / ".join(r["text"] for r in rows)
            if "대학원" in q and re.search("꼭|필수|의무|해야|가야", q):
                body += ". 이 전공능력의 정의에는 대학원 진학 의무가 명시되어 있지 않습니다."
            return table_answer(body, rows, ["definition"])
    if "확대교양" in q and "영역" in q and not courses and re.search("이름|종류|두영역|하위|뭐|무엇",q):
        rows=[r for r in rules if r["kind"]=="Requirement" and r.get("category")=="확대교양" and r.get("area")]
        if rows:return table_answer("확대교양의 영역은 "+", ".join(dict.fromkeys(r["area"] for r in rows))+"입니다.",rows,["area"])
    if not courses and re.search("기초교양",q) and re.search("과목|수업",q):
        rows=[r for r in rules if r["kind"]=="Requirement" and r.get("category")=="기초교양" and r.get("area") and norm(r["area"]) in q and r.get("credits") is not None]
        if len(rows)==1:
            r=rows[0]
            return table_answer(f"{r['area']} 영역은 {r['method']} {r['credits']}학점입니다.",rows,["method","credits"])
    return track_answer(knowledge,q)
