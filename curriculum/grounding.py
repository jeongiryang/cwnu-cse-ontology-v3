"""Choose source-backed table cells and applicable conditions before generation."""
from dataclasses import dataclass, field
import re

from .retrieval import norm


@dataclass
class Focus:
    ids: list = field(default_factory=list)
    cells: list = field(default_factory=list)
    writing_sources: bool = False

    def add(self, row):
        if row["id"] not in self.ids:
            self.ids.append(row["id"])


def academic_focus(knowledge, question):
    q = norm(question)
    result = Focus()
    aliases = {"토스":"toeicspeaking","토익스피킹":"toeicspeaking","토익":"toeic","오픽":"opic",
               "토플":"toefl","텝스":"teps","지텔프":"gtelp","플렉스":"flex","예대":"예술대학",
               "대영":"대학영어","팀웍":"팀워크","학쩜":"학점","복전":"복수전공","단전":"단일전공"}
    for short,long in aliases.items():
        q=q.replace(short,long)
    rules=knowledge.rules
    if "인재상" in q and not re.search("대학(?:전체|차원|교육목표|의?인재상)|학교전체", q) and re.search("문장|면접|자기소개|다듬|바꿔|써줘|풀어", q):
        for row in rules:
            if row["kind"] == "TalentProfile":
                result.add(row)
        if result.ids:
            result.writing_sources = True
            return result
    historical=bool(re.search(r"(?:19\d{2}|20(?:0\d|1\d|2[0-5]))|경과|소급|옛날|구교육과정",q))
    if historical:
        years=[int(x) for x in re.findall(r"(?:19|20)\d\d",q)]
        for row in rules:
            if row["kind"]=="TransitionProvision" and (not years or any(row["curriculum_year_from"]<=y<=row["curriculum_year_to"] for y in years)):
                result.add(row)
    if not historical and re.search("교양",q) and re.search("까지|상한|최대|초과|넘[어는긴]|한도|예술대학",q):
        cap=next(row for row in rules if row["kind"]=="CreditRecognitionCap")
        result.add(cap)
        simple=not re.search(r"\d+학점|편입|최소|최저|비교|차이|각각|제외|말고|미술|음악",q)
        if simple:
            is_arts="예술대학" in q
            result.cells=[f"{cap['id']}#{'arts_credits' if is_arts else 'credits'}"]
    if not historical and "교양" in q and re.search("편입|간호|야간|계약|성인|재직|사범",q):
        for row in rules:
            if row["kind"]=="RequirementException":
                result.add(row)
        result.cells=[]
    exams=[r for r in rules if r["kind"]=="Exemption" and norm(r["test"]) in q]
    if "toeicspeaking" in q and not re.search("toeic(?:과|이랑|및|하고|점수)",q):
        exams=[r for r in exams if r["test"]!="TOEIC"]
    if exams or re.search("영어|글로벌의사소통",q) and re.search("면제|대체|공인|컷",q):
        for row in exams or [r for r in rules if r["kind"]=="Exemption"]:
            result.add(row)
        result.add(next(r for r in rules if r["kind"]=="ExemptionCondition"))
        if exams and not historical and not re.search(r"\d|학점|비교|부족|못|모자|졸업|제외",q):
            result.cells=[r["id"]+"#score_literal" for r in exams]
    for row in rules:
        if row["kind"]=="CurriculumTrack" and norm(row["degree_track"]) in q:
            result.add(row)
        if row["kind"]=="CourseRestriction" and (norm(row["course_name"]) in q or norm(row["course_code"]) in q):
            result.add(row)
    for ident,entries in knowledge.aggregates.items():
        row=knowledge.rule_by_id[ident]
        if row["name"]=="전공과목(학점)" and re.search("몇|개수|과목수|학점|합계|몇개|총량",q):
            selected=[(label,value,c) for label,value,c in entries if norm(label).removesuffix("능력") in q and len(norm(label).removesuffix("능력"))>=2]
            if selected:
                result.add(row)
                if not historical and not re.search("로드맵|학기|기호|기준|왜|목록|과목명|학년|연계성|정의|중복|합하면|차이",q):
                    values=[]
                    for label,value,col in selected:
                        m=re.fullmatch(r"(\d+)\s*\((\d+)\)",value)
                        if m: values.append(f"{label}은 {m[1]}과목, {m[2]}학점")
                    if values:
                        result.cells=[f"{ident.split(':aggregate')[0]}:cell:{col:02}" for _,_,col in selected]
        elif norm(row["name"]) in q and len(norm(row["name"]))>=3:
            result.add(row)
    tracks=[r for r in rules if r["kind"]=="CurriculumTrack" and norm(r["degree_track"]) in q]
    simple=not historical and not re.search(r"면제|비교|차이|가능|대신|초과|부족|들었|남았|말고|빼|인정되|해도|\d+학점",q)
    if tracks and simple and not result.cells:
        fields=[(pattern,key,label) for pattern,key,label in (
            ("졸업총|총졸업|졸업최소|졸업학점|총이수학점","graduation_total_credits","졸업 총학점"),
            ("졸업잔여","graduation_remaining_credits","졸업 잔여학점"),
            ("전공합계|전공총|전공최소학점","major_total_credits","전공 합계"),
            ("전공필수|전필","major_required_credits","전공필수"),
            ("교양잔여","general_remaining_credits","교양 잔여학점"),
            ("교양합계|교양최소|교양총","general_total_credits","교양 합계"),
            ("기초교양","foundation_credits","기초교양"),("균형교양","balanced_credits","균형교양")
        ) if re.search(pattern,q)]
        if fields and not re.search("전공선택|심화|이유|과목|학기|영역|경우",q):
            result.cells=[f"{r['id']}#{key}" for r in tracks for _,key,_ in fields]
    course_ids=knowledge.course_ids(question,[])
    courses=[r for r in knowledge.courses if r["id"] in course_ids]
    if len(courses)==1 and simple and not result.ids and not re.search("왜|추천|제한|대체|합계|로드맵|신청|들어|개설되|수강|필수인가|졸업|의무|예외|이수해야",q):
        row=courses[0]
        cols=[(key,label,unit) for pattern,key,label,unit in (
            ("몇학점|편성학점|취득학점|몇점","credits","학점","학점"),("이론","theory_hours","이론","시수"),
            ("실기|실습시수","practical_hours","실기","시수"),("영문명|영어이름","english_name","영문명",""),
            ("관련학과|담당학과","related_department","관련학과",""),("핵심역량","competency","핵심역량",""),
            ("이수구분|교양구분","category","이수구분",""),("교양영역","area","교양영역",""),
            ("학수번호|과목코드","course_code","학수번호","")
        ) if re.search(pattern,q) and row.get(key) is not None]
        if cols and not re.search("학기|전공능력|부전공|선수|학년|주차|차이|또는|목록|종류",q):
            result.add(row)
            result.cells=[f"{row['id']}#{key}" for key,_,_ in cols]
    return result
