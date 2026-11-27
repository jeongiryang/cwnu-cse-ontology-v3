"""Bind handbook-wide policy questions to their defining clauses before using course tables."""
from collections import defaultdict
from decimal import Decimal, ROUND_CEILING, ROUND_FLOOR, ROUND_HALF_UP
import re

from .university_graph import norm


DISCLOSED_COURSE = re.compile(r"학과별\s*개설\s*([가-힣A-Za-z0-9]+)\s*교과목\s*대학정보공시\s*인정\s*교과목에\s*한함[.。]?")


def policy_subject(question):
    q=norm(question)
    if re.search("로마자|선후수",q) and re.search("과목명|강좌이름|과목이름|숫자|표기|단계",q):
        return "강좌 단계 표기"
    if re.search("학수번호|교과목코드|과목번호|과목.{0,10}(?:숫자|영문)",q) and re.search("몇자리|네자리|일곱자리|자리수|형식|구성|자리로만",q):
        return "학수번호 구성"
    if "교직" in q and re.search("졸업소요학점|일반졸업|학위요건",q) and re.search("전공|자격",q):
        return "교원자격과 졸업소요학점"
    if re.search("전적대|전적교|편입",q) and re.search("전공필수|전필|필수과목",q) and re.search("동일|같은과목|같다고",q) and re.search("지정|대체|대신",q):
        return "전적대 동일과목과 전공필수"
    if re.search("자율전공|자전|융합학부",q) and re.search("배정|선택",q) and re.search("정원|반올림|소수점|절사|절상|버림",q):
        return "입학정원 기반 배정 인원"
    if re.search("자율전공|자전|융합학부",q) and re.search("배정|선택|지망",q) and re.search("제한|불가|야간",q):
        return "학부 배정 제한"
    if "편입" in q and "복수전공" in q and re.search("신청|자격|이수가능|이수불가|할수있",q):
        return "복수전공 지원 자격"
    if "공시" in q and "산학협력인증" in q and not re.search("조합|중복|합산|과목수|몇과목|학점", q):
        return "산학협력인증 교과목의 공시 인정 기준"
    if "논문" in q and re.search("교과학점|이수학점|학점",q) and re.search("외에|이외|말고|또뭐",q) and not re.search("대체|면제|특정시험",q):
        return "졸업의 공통 요건"
    if "교양" in q and re.search("상한|한도|최대",q) and re.search("예대|예술대",q) and re.search("일반|다른학과|타학과",q) and not re.search("최소|하한|잔여",q):
        return "교양 인정 상한"
    if re.search("배정|전공.{0,5}(?:고르|고를|골라|정할|정하|선택)",q) and re.search("단과대|지망|진급|계열|전공선택",q) and not re.search("외국인|유학생|topik|사회통합|야간|재직",q):
        return "학부에서 전공 배정"
    return ""


class HandbookProvisions:
    def __init__(self,units):
        self.sources=defaultdict(list)
        self.disclosed_courses=defaultdict(list)
        self.units=units
        for key,row in units.items():
            chapter=row["chapter"]
            if row["kind"]=="표행" and chapter=="교육과정 개요" and "전적대학" in row["text"] and "동일과목" in row["text"] and "지정" in row["text"]:
                self.sources["전적대 동일과목과 전공필수"].append(key)
            if row["kind"]!="본문":continue
            t=norm(row["text"])
            if chapter == "졸업" and "대학정보공시" in t:
                for match in DISCLOSED_COURSE.finditer(row["text"]):
                    self.disclosed_courses[match[1]].append(key)
            if chapter=="자율전공학부" and "입학정원의" in t and "소수점이하" in t and "학과배정" in t:
                self.sources["입학정원 기반 배정 인원"].append(key)
            if chapter=="자율전공학부" and "선택불가학과" in t and "학과배정" in t:
                self.sources["학부 배정 제한"].append(key)
            if chapter=="교육과정 개요" and "학수번호부여" in t and "선후수" in t:
                self.sources["학수번호 구성"].append(key)
                self.sources["강좌 단계 표기"].append(key)
            elif chapter=="교직 과정" and "졸업소요학점" in t and "교원자격취득을위한" in t and "다름" in t:
                self.sources["교원자격과 졸업소요학점"].append(key)
            elif chapter=="다전공 및 모듈형 교육과정" and ("편입생은복수전공불가" in t or "신청자격" in t and "소속학과" in t and "복수전공" in t):
                self.sources["복수전공 지원 자격"].append(key)
            elif chapter=="졸업" and "졸업요건" in t and "졸업인증제를모두통과" in t:
                self.sources["졸업의 공통 요건"].append(key)
            elif chapter=="교양 교육과정" and "예술대학" in t and "까지인정" in t and "초과" in t:
                self.sources["교양 인정 상한"].append(key)
            elif chapter=="자율전공학부" and "학과배정" in t and "진급" in t and "동일계열" in t:
                self.sources["학부에서 전공 배정"].append(key)

    def plan(self,subject,question,departments):
        keys=self.sources.get(subject,[])
        if subject == "산학협력인증 교과목의 공시 인정 기준":
            q = norm(question)
            names = [name for name in self.disclosed_courses if name in q or
                     len(short := re.sub(r"(?:디자인|교육)$", "", name)) >= 2 and short in q]
            if not names:return None
            keys = list(dict.fromkeys(key for name in names for key in self.disclosed_courses[name]))
            return {"op":"printed_provision","topic":subject,"ids":keys,"subjects":list(departments),
                    "question":question,"공시 대상 구분":names}
        if subject in ("학부에서 전공 배정","학부 배정 제한","입학정원 기반 배정 인원"):
            q=norm(question)
            keys=[k for k in keys if self.units[k]["department"] in departments or
                  (label:=norm(self.units[k]["department"]).removesuffix("학부")) and label in q]
            if len({self.units[k]["department"] for k in keys})!=1:return None
        if keys:return {"op":"printed_provision","topic":subject,"ids":keys,"subjects":list(departments),"question":question}
        return None

    def packet(self,plan,rows):
        subject=plan["topic"]
        clauses=[]
        used=[]
        for row in rows:
            t=" ".join(row["text"].split())
            if requested := plan.get("공시 대상 구분"):
                for item in DISCLOSED_COURSE.finditer(t):
                    if item[1] in requested and item[0] not in clauses:
                        clauses.append(item[0])
                        if row not in used:used.append(row)
                continue
            if subject=="강좌 단계 표기":match=re.search(r"동일과목명의?\s*선후수.*?수\s*있다[.。]?",t)
            elif subject=="학수번호 구성":match=re.search(r"과목번호는.+?구성한다[.。]?",t)
            elif subject=="교원자격과 졸업소요학점":match=re.search(r"졸업소요학점.*?다름",t)
            elif subject=="입학정원 기반 배정 인원":match=re.search(r"해당\s*학과\s*\d{4}학년도\s*입학정원.*?소수점\s*이하\s*(?:절사|절상|반올림)\)?",t)
            elif subject=="학부 배정 제한":match=re.search(r"선택\s*불가\s*학과\s*[:：]\s*.+",t)
            elif subject=="전적대 동일과목과 전공필수":match=re.search(r"학과\s*\(부\).*?동일과목.*?지정하여\s*이수하게\s*할\s*수\s*있음",t)
            elif subject=="복수전공 지원 자격":
                match=re.search(r"(?:최소전공학점제.*?편입생은\s*복수전공\s*불가|\d+개\s*학기\s*이상\s*이수하고.*?추천을\s*받은\s*자)",t)
            elif subject=="졸업의 공통 요건":match=re.search(r"졸업에\s*필요한.*?모두\s*통과하여야\s*함",t)
            elif subject=="교양 인정 상한":match=re.search(r"교양과목의\s*이수학점은.*?까지\s*인정한다",t)
            else:match=re.search(r"\d+학년\s*진급.*?배정(?:가능\s*인원.*?순차적으로\s*배정)?",t)
            if not match:continue
            fact=match[0]
            if subject=="학부에서 전공 배정" and re.search("정원|반올림|소수|산출|절사|내림|계산",norm(plan["question"])):
                quota=re.search(r"해당\s*학과\s*\d{4}학년도\s*입학정원.*?(?:절사|절상|반올림|버림)\)?",t)
                if quota:fact+=". "+quota[0]
            if fact not in clauses:
                clauses.append(fact)
                used.append(row)
        data={"질문한 규정":subject,"편람에서 확인한 조항":clauses}
        if subject == "졸업의 공통 요건" and re.search(r"미확정|미확인|아직.{0,13}(?:안|못|없)|결과.{0,7}(?:안떴|안나|기다)", norm(plan["question"])):
            data["학생이 밝힌 심사·인증 결과 상태"] = "확인 전"
        if subject in ("학부에서 전공 배정","학부 배정 제한"):data["적용 학부"]=list(dict.fromkeys(r["department"] for r in used))
        if subject=="입학정원 기반 배정 인원" and len(used)==1:
            data["적용 학부"]=used[0]["department"]
            qa=norm(plan["question"])
            stated=re.search(r"정원(?:이|은|을|가)?(\d+)명",qa)
            rate=re.search(r"(\d{4})학년도입학정원의(\d+(?:\.\d+)?)%에서입학정원을제외한인원.*?소수점이하(절사|절상|반올림)",norm(clauses[0]))
            if stated and rate:
                original=int(stated[1])
                unrounded=original*(Decimal(rate[2])/100-1)
                method={"절사":ROUND_FLOOR,"절상":ROUND_CEILING,"반올림":ROUND_HALF_UP}[rate[3]]
                data["질문에서 가정한 정원에 적용한 계산"]={"규정의 기준 연도":rate[1]+"학년도","원래 정원":f"{original}명",
                       "반올림 전 인원":format(unrounded.normalize(),"f"),"소수점 처리":rate[3],
                       "이 기준 연도의 정원을 가정한 배정 가능 인원":f"{int(unrounded.to_integral_value(rounding=method))}명"}
        if subject=="교양 인정 상한" and clauses:
            bounds=re.search(r"(\d+)학점\s*\(예술대학은\s*(\d+)학점",clauses[0])
            stated=re.findall(r"(\d+(?:\.\d+)?)\s*학점",plan["question"])
            if bounds and len(stated)==1:
                amount=float(stated[0])
                data["계획한 이수학점"]=amount
                data["계획 중 졸업에 인정되는 최대 학점"]={"일반":min(amount,int(bounds[1])),"예술대학":min(amount,int(bounds[2]))}
        return ({"질문의 대상과 일치한 편람 조항":data},used) if clauses else ({},[])
