"""Recheck short, unambiguous answers against the original rubric and submitted ledger."""
import argparse
import json
from pathlib import Path
import re

from .review import digest, read_jsonl, references


def check(row, ref, books):
    rubrics=ref["references"]
    if len(rubrics)!=1 or not isinstance(rubrics[0],str):
        return None
    rubric=rubrics[0].strip()
    question=row["question"]
    statement=re.sub(r"\s+|\*\*|(?<!\d)[.!]|[.!](?!\d)","",row["answer"])
    hours=re.fullmatch(r"(\d+)시수[.]?",rubric)
    numeric=re.fullmatch(r"(\d+)(?:시간|시수)?(?:입니다|이에요)?",statement)
    if hours and numeric and re.search("시간|시수",question) and re.search("차이|더 (?:긴|드|걸)",question):
        expected,actual=int(hours[1]),int(numeric[1])
        grade="P" if expected==actual else "F"
        reason=f"차이만 묻는 질문의 기준은 {expected}시수이고 실제 답은 {actual}이다."
        return grade,reason
    change=re.fullmatch(r"(\d+)에서\s*(\d+)학점[.]\s*(\d+)학점\s*(증가|감소)[.]?",rubric)
    stated=re.fullmatch(r"(?:(?:네|아니요),?)?(?:학점이)?(늘어납니다|늘어요|증가합니다|줄어듭니다|줄어요|감소합니다)(?:차이는)?([-−+]?\d+)학점(?:입니다|이에요)?",statement)
    if change and stated and "늘어요 줄어요" in question and "차이" in question:
        before,after,delta=map(int,change.groups()[:3])
        direction="증가" if after>before else "감소"
        if abs(after-before)!=delta or direction!=change[4]:
            return None
        observed="증가" if stated[1] in ("늘어납니다","늘어요","증가합니다") else "감소"
        quantity=int(stated[2].replace("−","-"))
        if observed==direction and abs(quantity)==delta and not (observed=="증가" and quantity<0):
            return "P",f"질문한 교체 방향과 차이가 기준인 {delta}학점 {direction}와 일치한다."
    strength=re.search(r"연계성\s*(높음|적음|없음)[.]?$",rubric)
    if strength and "strength" in row.get("fields",[]) and len(row.get("evidence_ids",[]))==1:
        simple=re.sub(r"[‘’'\"*\s.,]","",row["answer"]).lower()
        labels={"높음":r"(?:높음|높습니다|높아요|high)","적음":r"(?:적음|낮음|낮습니다|적습니다|low)",
                "없음":r"(?:없음|없습니다|none)"}
        expected=strength[1]
        pattern=labels[expected]
        prefix=r"(?:네)?(?:(?:표시된)?(?:관계강도|연계성(?:수준)?)(?:는|은|이|가)?)?"
        if re.fullmatch(prefix+pattern+r"(?:\((?:high|low|none)\))?(?:수준)?(?:입니다)?",simple):
            english={"높음":"high","적음":"low","없음":"none"}[expected]
            if all(word==english for word in re.findall(r"high|low|none",simple)):
                return "P",f"질문한 표 한 칸의 연계 강도가 원래 채점 기준 {expected}과 뜻이 같다."
    approved=re.fullmatch(r"(.+?)(?:은|는) 이 파일에서 인정됨[.]?",rubric)
    if row.get("fixture") and approved and "인정됐는지만" in question and statement in {"네,확인됩니다","네,인정됐습니다","네,인정되었습니다","이수가확인됩니다"}:
        source=books[row["fixture"]]["actual"]["recognized"]
        if any(r["name"]==approved[1] for r in source):
            return "P",f"제출 파일에서 {approved[1]} 이수가 인정됐다. 질문은 인정 여부만 요구했다."
    return None


def inspect(directory, output):
    refs=references()
    books={r["id"]:r for r in read_jsonl(directory/"workbooks.jsonl")}
    results={}
    for row in read_jsonl(directory/"responses.jsonl"):
        found=check(row,refs[row["key"]],books)
        if found:
            grade,reason=found
            record={"id":row["id"],"answer_sha256":digest(row["answer"]),"grade":grade,"reason":reason}
            results[row["key"]]=record
    output.write_text(json.dumps(results,ensure_ascii=False,indent=2)+"\n",encoding="utf8")
    return results


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("capture",type=Path);parser.add_argument("output",type=Path)
    args=parser.parse_args()
    print("원자료와 직접 대조한 단답",len(inspect(args.capture,args.output)))
