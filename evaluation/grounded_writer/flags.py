"""Select semantic pitfalls for direct inspection independently of either model's rating."""
from collections import defaultdict
import argparse
import json
from pathlib import Path
import re

from .review import read_jsonl, references


def flags(row, reference):
    text=row["answer"]
    q=re.sub(r"\s+","",row["question"])
    a=re.sub(r"[\s*]+","",text)
    notes=[]
    for rubric in reference["references"]:
        if isinstance(rubric,dict) and "sum" in rubric:
            amount=str(rubric["sum"])
            if not re.search(r"(?<![\d.])"+re.escape(amount)+r"(?:\.0)?(?![\d.])",text):
                notes.append("질문한 학점 합계의 숫자 확인")
    if row.get("fixture") and re.search("0학점|영학점",q) and re.search("이수|인정|잡히",q):
        if re.search("교과목|전공필수|교육과정",a) and not re.search("제출|성적표|이력|기록|파일|완료|이수(?:했|됐|되었|한것|한과목)|인정(?:됐|되었|됩|되며|된|됩)",a):
            notes.append("개인 이수 여부와 편성표 분류 구별")
    if re.search("잔여학점|졸업잔여",a) and re.search("총(?:이수)?학점.{0,28}(?:뺀|빼면|차감)|총학점.{0,15}(?:차이|나머지).{0,13}(?:뜻|의미)|부족분을의미",a):
        notes.append("졸업 잔여 항목과 총학점 부족의 정의 확인")
    if re.search(r"^(?:네|예)[,.，\s]",text) and re.search("신청(?:이)?불가|대상이아닙|포함되지않|해당하지않|대체할수없|이수할수없",a):
        notes.append("긍정·부정 결론의 일관성 확인")
    if re.search(r"^(?:아니요|아닙니다)[,.，\s]",text) and re.search("가능합니다|해당합니다|허용됩니다",a):
        notes.append("부정·긍정 결론의 일관성 확인")
    return notes


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("responses",type=Path);parser.add_argument("out",type=Path)
    args=parser.parse_args();refs=references();result=defaultdict(list)
    for r in read_jsonl(args.responses):
        for reason in flags(r,refs[r["key"]]):result[reason].append(r["key"])
    args.out.write_text(json.dumps(result,ensure_ascii=False,indent=2)+"\n",encoding="utf8")
    print({k:len(v) for k,v in result.items()})
