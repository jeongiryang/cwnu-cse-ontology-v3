"""Project distinct program-level facts when one student question combines their scopes."""
import re
from .distilled import Answer, course_rows


def guidance(knowledge, question, q):
    rules=knowledge.rules
    def answer(facts, rows, *fields):
        return Answer(facts,rows,list(fields),route="scoped_table")
    if "교양" in q and "운영" in q and re.search("주관|교양교육원|관련학과|(?:어느|어떤)기관|기관이맡",q):
        row=next((x for x in rules if x["kind"]=="SourceStatement" and "교양교과목 운영" in x["text"] and "주관" in x["text"]),None)
        if row:return answer({},[row],"text")
    if "창업" in q and re.search("공공|공무원|공직",q) and re.search("진로|예시|진출",q):
        cases=[r for r in rules if r["kind"]=="CareerField" and re.search("창업|공무원",r["text"])]
        if len(cases)>=2:
            subjects=[r["text"].split(" - ")[-1].lstrip("- ").split(",")[0] for r in cases]
            return answer({},cases,"career_examples")
    if re.search("구성원|팀프로젝트",q) and re.search("문제.{0,6}체계적|체계적.{0,6}문제",q) and "전공능력" in q:
        subjects=("팀워크 능력","문제해결 능력")
        defs=[r for r in rules if r["kind"]=="MajorAbilityDefinition" and any(t in r["name"] for t in subjects)]
        if len(defs)==2:
            return answer({},defs,"definition")
    if re.search("능력별|편성총계|편성학점",q) and re.search("1인당|개인|제가채울",q) and "전공" in q:
        tracks=[r for r in rules if r["kind"]=="CurriculumTrack" and r["degree_track"] in q]
        row=next((r for r in rules if r["kind"]=="TableAggregate" and r["name"]=="전공과목(학점)"),None)
        if len(tracks)==1 and row:
            total=next((v for k,v,_ in knowledge.aggregates.get(row["id"],[]) if k=="합계"),"")
            digits=re.fullmatch(r"(\d+)\((\d+)\)",total)
            if digits:
                track=tracks[0]
                return answer({},[row,track],"total_count","major_total_credits")
    if "계열통합글쓰기" in q and re.search("대상|유학생|일반신입생|제한없이",q) and not re.search("학수번호|코드|시수|영문명",q):
        row=next((r for r in rules if r["kind"]=="Requirement" and "유학생대상강좌" in re.sub(r"\s+","",r.get("method",""))),None)
        if row:
            return answer({},[row],"method")
    if "제한" in q and re.search("대상|근거",q) and not re.search("학점|시수|정원|전체목록",q):
        found=[r for r in rules if r["kind"]=="CourseRestriction" and (r.get("course_code","").lower() in q or re.sub(r"\s+","",r["course_name"]) in q)]
        if found:
            return answer({},found,"course_name","restricted_department")
    if "균형교양" in q and re.search("네영역|4개영역|영역네개|영역4개",q) and re.search("이미.{0,6}채|이미.{0,6}충족",q) and re.search("이미들은영역|같은영역",q) and re.search("총량|총학점|부족",q):
        group=next(r for r in rules if r["kind"]=="RequirementCreditGroup" and r.get("credit_role")=="required" and "균형교양" in r.get("categories",[]))
        short=re.search(r"(\d{1,2})학점(?:이)?(?:모자|부족)",q)
        extra=re.search(r"(\d{1,2})학점짜리(?:의)?(?:다른|새로운|별도)",q)
        facts={"필요영역수":len(group["areas"]),"균형교양필요학점":group["credits"]}
        if short and extra and len(group["areas"])==4 and "재수강" not in q:
            deficit=max(0,int(short[1])-int(extra[1]))
            facts.update(서로다른과목=True,영역수충족=True,현재부족=int(short[1]),추가학점=int(extra[1]),
                         추가이수후부족학점=deficit,총량충족=deficit==0)
        return answer(facts,[group],"credits","areas","method")
    if re.search("주당|확률|시간표",q):return None
    if re.search("성적표에서도|성적표에서사라|성적과총|성적도받",q) and "초과" in q and "잔여" in q and not re.search("경과|소급|이전과정|예술대",q):
        cap=next((r for r in rules if r["kind"]=="CreditRecognitionCap"),None)
        if cap:
            return answer({},[cap],"credits","excess_graduation_recognition")
    if "0학점" in q or re.search("학점이0|학점은0",q):
        if re.search("만들|만이수|하나만|하나로",q) and re.search("체크|대신|충족|채울",q):
            named=course_rows(knowledge,question)
            if len(named)>=2 and all(r["category"]=="전공필수" and not r["credits"] for r in named):
                return answer({},named,"category","credits")
    return None
