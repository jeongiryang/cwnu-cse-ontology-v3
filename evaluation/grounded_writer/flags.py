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
    if re.search(r"^(?:네|예)[,.，\s]",text) and re.search("신청(?:이)?불가|대상이아닙|포함되지않|해당하지않|대체할수없|이수할수없",a):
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
