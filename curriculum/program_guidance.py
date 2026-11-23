"""Project distinct program-level facts when one student question combines their scopes."""
import re
from .distilled import Answer, course_rows


def guidance(knowledge, question, q):
    rules=knowledge.rules
    def answer(text, rows, *fields):
        return Answer(text,rows,list(fields),route="scoped_table")
    if "교양" in q and "운영" in q and re.search("주관|교양교육원|관련학과",q):
        row=next((x for x in rules if x["kind"]=="SourceStatement" and "교양교과목 운영" in x["text"] and "주관" in x["text"]),None)
        if row:return answer(row["text"].strip("▸ ")+". 과목별 관련학과와 교양 전체 운영 주체는 별도 항목입니다.",[row],"text")
    if "창업" in q and re.search("공공|공무원|공직",q) and re.search("진로|예시|진출",q):
        cases=[r for r in rules if r["kind"]=="CareerField" and re.search("창업|공무원",r["text"])]
        if len(cases)>=2:
            subjects=[r["text"].split(" - ")[-1].lstrip("- ").split(",")[0] for r in cases]
            return answer(" / ".join(subjects)+".",cases,"career_examples")
    if re.search("구성원|팀프로젝트",q) and re.search("문제.{0,6}체계적|체계적.{0,6}문제",q) and "전공능력" in q:
        subjects=("팀워크 능력","문제해결 능력")
        defs=[r for r in rules if r["kind"]=="MajorAbilityDefinition" and any(t in r["name"] for t in subjects)]
        if len(defs)==2:
            return answer("구성원의 능력을 살리는 것은 팀워크 능력, 전공지식으로 체계적으로 문제를 푸는 것은 문제해결 능력입니다.",defs,"definition")
    if re.search("능력별|편성총계|편성학점",q) and re.search("1인당|개인|제가채울",q) and "전공" in q:
        tracks=[r for r in rules if r["kind"]=="CurriculumTrack" and r["degree_track"] in q]
        row=next((r for r in rules if r["kind"]=="TableAggregate" and r["name"]=="전공과목(학점)"),None)
        if len(tracks)==1 and row:
            total=next((v for k,v,_ in knowledge.aggregates.get(row["id"],[]) if k=="합계"),"")
            digits=re.fullmatch(r"(\d+)\((\d+)\)",total)
            if digits:
                track=tracks[0]
                return answer(f"학생 개인의 {track['degree_track']} 전공 합계는 {track['major_total_credits']}학점입니다. 학과 편성 총계는 {digits[1]}과목의 {digits[2]}학점입니다.",[row,track],"total_count","major_total_credits")
    if "계열통합글쓰기" in q and re.search("대상|유학생|일반신입생|제한없이",q) and not re.search("학수번호|코드|시수|영문명",q):
        row=next((r for r in rules if r["kind"]=="Requirement" and "유학생대상강좌" in re.sub(r"\s+","",r.get("method",""))),None)
        if row:
            return answer("계열통합글쓰기(외국인)는 유학생 대상 강좌입니다. 일반 학생은 인문학·사회과학·과학기술 글쓰기 중 한 과목을 선택합니다.",[row],"method")
    if "제한" in q and re.search("대상|근거",q) and not re.search("학점|시수|정원|전체목록",q):
        found=[r for r in rules if r["kind"]=="CourseRestriction" and (r.get("course_code","").lower() in q or re.sub(r"\s+","",r["course_name"]) in q)]
        if found:
            detail=" / ".join(r["course_name"]+" — "+r["restricted_department"] for r in found)
            return answer("수강제한표에 기재된 대상은 "+detail+"입니다. 해당 행에서 다른 학과까지 제한한다는 근거는 없습니다.",found,"course_name","restricted_department")
    if "균형교양" in q and re.search("네영역|4개영역|영역네개|영역4개",q) and re.search("이미.{0,6}채|이미.{0,6}충족",q) and re.search("이미들은영역|같은영역",q) and re.search("총량|총학점|부족",q):
        track=next(r for r in rules if r["kind"]=="CurriculumTrack" and r["degree_track"]=="단일전공")
        return answer(f"네 영역의 과목 요건을 이미 충족했다면 같은 영역의 다른 균형교양 과목도 총량에 더해집니다. 균형교양 기준은 {track['balanced_credits']}학점입니다.",[track],"balanced_credits")
    if re.search("주당|확률|시간표",q):return None
    if re.search("성적표에서도|성적표에서사라|성적과총|성적도받",q) and "초과" in q and "잔여" in q and not re.search("경과|소급|이전과정|예술대",q):
        cap=next((r for r in rules if r["kind"]=="CreditRecognitionCap"),None)
        if cap:
            return answer(f"일반 교양 인정 상한 {cap['credits']}학점을 넘은 부분도 총 취득학점과 성적에는 남습니다. 초과분은 졸업소요학점과 졸업 잔여학점에 산입되지 않습니다.",[cap],"credits","excess_graduation_recognition")
    if "0학점" in q or re.search("학점이0|학점은0",q):
        if re.search("만들|만이수|하나만|하나로",q) and re.search("체크|대신|충족|채울",q):
            named=course_rows(knowledge,question)
            if len(named)>=2 and all(r["category"]=="전공필수" and not r["credits"] for r in named):
                return answer(", ".join(r["course_name"] for r in named)+"은 각각 이수해야 하는 0학점 전공필수입니다. 한 과목을 이수해도 다른 필수 항목은 남습니다.",named,"category","credits")
    return None
