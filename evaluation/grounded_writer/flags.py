"""Select semantic pitfalls for direct inspection independently of either model's rating."""
from collections import defaultdict
import argparse
import json
from pathlib import Path
import re
import unicodedata

from .review import read_jsonl, references


def source_text(value):
    return re.sub(r"[^가-힣a-z0-9]", "", unicodedata.normalize("NFKC", value).casefold())


def flags(row, reference):
    text=row["answer"]
    q=re.sub(r"\s+","",row["question"])
    a=re.sub(r"[\s*]+","",text)
    notes=[]
    for rubric in reference["references"]:
        if not isinstance(rubric, dict):
            continue
        for field, value in rubric.items():
            if isinstance(value, (int, float)):
                pattern = r"(?<![\d.])" + re.escape(str(value)) + r"(?:\.0)?(?![\d.])"
                if not re.search(pattern, text):
                    notes.append("질문한 학점 합계의 숫자 확인" if field == "sum" else f"원래 채점 기준의 표 값 확인 · {field} {value}")
            elif isinstance(value, str):
                expected = source_text(value)
                if expected and expected not in source_text(text):
                    notes.append(f"원래 채점 기준의 표 값 확인 · {field} {value}")
    if row.get("fixture") and re.search("0학점|영학점",q) and re.search("이수|인정|잡히",q):
        if re.search("교과목|전공필수|교육과정",a) and not re.search("제출|성적표|이력|기록|파일|완료|이수(?:했|됐|되었|한것|한과목)|인정(?:됐|되었|됩|되며|된|됩)",a):
            notes.append("개인 이수 여부와 편성표 분류 구별")
    if re.search("잔여학점|졸업잔여",a) and re.search("총(?:이수)?학점.{0,28}(?:뺀|빼면|차감)|총학점.{0,15}(?:차이|나머지).{0,13}(?:뜻|의미)|부족분을의미",a):
        notes.append("졸업 잔여 항목과 총학점 부족의 정의 확인")
    if re.search(r"^(?:네|예)[,.，\s]",text) and re.search("신청(?:이)?불가|대상이아닙|포함되지않|해당하지않|대체할수없|이수할수없|대체.{0,14}(?:사용할수없|불가)",a):
        notes.append("긍정·부정 결론의 일관성 확인")
    if re.search(r"^(?:아니요|아닙니다)[,.，\s]",text) and re.search("가능합니다|해당합니다|허용됩니다",a):
        notes.append("부정·긍정 결론의 일관성 확인")
    if re.search("복학|편성학기",q) and re.search("바꾸|교체",q) and re.search(r"^.{0,35}(?:맞지않|일치하지않)",a):
        if re.search("수강.{0,3}(?:가능|할수)|편성학기와일치|조건.{0,3}충족|선택해야|변경하는것은적절",a):
            notes.append("바꾼 과목의 학기와 첫 결론 확인")
    if "면제선" in q and re.search("남|부족",q) and re.search("남는점수는없|추가점수가필요하지않",a):
        if re.search(r"(?<!\d)[1-9]\d*점(?:이)?(?:부족|낮)",a):
            notes.append("면제선까지 남은 점수의 상충 확인")
    if re.search("의무|요건|규정",q) and re.search(r"^.{0,45}(?:남아있|모두유지|계속충족해야|졸업이막힙)",a):
        if re.search("이수.{0,4}해제|의무.{0,4}해제",a):
            notes.append("의무 유지와 해제 결론 확인")
    if re.search("몇학끼|몇학기|편성학기",q) and "학년" in a and "학기" not in a:
        notes.append("편성 학기 질문에 학년으로 답했는지 확인")
    if "학년" not in q and re.search("같은정규학기|정규학기를전부|겹치는학기|공통편성",q) and re.search(r"\d학년",a):
        notes.append("공통 편성학기에 근거 없는 수강 학년을 덧붙였는지 확인")
    if re.search("과목|학기|학점",q) and re.search("권의책|권의교재",a):
        notes.append("강의명과 책의 제목을 혼동했는지 확인")
    if re.search("동일한목록|같은목록|동일한과목목록",a) and re.search("목록(?:이다르|이다릅|이다른|은다릅)",a):
        notes.append("같은 목록과 다른 목록이라는 진술 확인")
    return notes


def ledger_flags(row, recorded):
    if not row.get("fixture") or not recorded.get("match"):
        return []
    rules = (recorded.get("packet") or {}).get("제출한 파일의 판정", {}).get("요건", [])
    question = re.sub(r"\s+", "", row["question"])
    answer = row["answer"]
    notes = []
    if ("0학점" in question and re.search("빠진|미이수|보완할", question)
            and re.search("없습니다|없으며", answer) and any(rule.get("미이수항목") for rule in rules)):
        notes.append("0학점 미이수 과목이 없다는 답과 파일의 미이수 목록 대조")
    if "인정총학점과" in question:
        expected = {"교양 인정학점"} if "교양인정총학점과" in question else {"졸업 인정 총학점"}
        if "공식졸업잔여" in question:
            expected.add("졸업 잔여학점")
        if "전공합계학점" in question:
            expected.add("전공 합계")
        for rule in rules:
            value = rule.get("인정학점")
            if rule.get("요건") in expected and isinstance(value, (int, float)):
                pattern = r"(?<![\d.])" + re.escape(format(value, "g")) + r"(?:\.0)?(?![\d.])"
                if not re.search(pattern, answer):
                    notes.append(f"{rule['요건']}의 인정학점 {value}와 답변 대조")
    return notes


def forecast_flags(row, recorded):
    if not recorded.get("match"):
        return []
    data=(recorded.get("packet") or {}).get("제출한 파일의 판정",{})
    q=re.sub(r"\s+","",row["question"])
    if not data or not (re.search("가정|예상|다시이수|또들",q) and re.search("총학점|합계|총인정",q)):
        return []
    total=data.get("예상인정총학점")
    if total is None:
        total=next((r.get("인정학점") for r in data.get("가정후",[]) if r.get("요건")=="졸업 인정 총학점"),None)
    if not isinstance(total,(int,float)):
        return []
    amount=str(int(total)) if float(total).is_integer() else str(total)
    a=re.sub(r"[\s*]","",row["answer"])
    if not re.search(r"(?<![\d.])"+re.escape(amount)+r"(?:\.0)?(?![\d.])",a):
        return [f"코드가 계산한 가정 후 총학점 {amount}의 전달 여부 확인"]
    opening=re.search(r"^(?:네|아니요)?[,，.]?(?:예상(?:총|인정총)학점(?:은|이)?)?(\d+)학점(?:입|이됩)",a)
    if opening and float(opening[1])!=total:
        return [f"첫 결론 {opening[1]}학점과 가정 후 총학점 {amount}의 일치 확인"]
    return []


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("responses",type=Path);parser.add_argument("out",type=Path)
    args=parser.parse_args();refs=references();result=defaultdict(list)
    for r in read_jsonl(args.responses):
        for reason in flags(r,refs[r["key"]]):result[reason].append(r["key"])
    args.out.write_text(json.dumps(result,ensure_ascii=False,indent=2)+"\n",encoding="utf8")
    print({k:len(v) for k,v in result.items()})
