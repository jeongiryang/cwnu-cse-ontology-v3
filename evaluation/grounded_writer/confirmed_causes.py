"""Check identifier projection against the original graph and the actual writer input."""
import gzip
import json
from pathlib import Path
import re

from curriculum.store import SNAPSHOT
from .review import read_jsonl


def verify(run):
    graph=json.loads(gzip.decompress(SNAPSHOT.read_bytes()))
    offerings={r["id"]:r["properties"] for r in graph["nodes"] if "CourseOffering" in r["labels"]}
    by_code={}
    for ident,props in offerings.items():
        by_code.setdefault(props["course_code"],[]).append(ident)
    path=run/"all-evidence.jsonl"
    if not path.is_file():path=run/"evidence.jsonl"
    evidence={v["key"]:v for v in read_jsonl(path)} if path.exists() else {}
    confirmed={}
    for row in read_jsonl(run/"responses.jsonl"):
        capture=evidence.get(row["key"]) or {}
        if not capture.get("match"):continue
        codes=set(re.findall(r"(?:GEA|CDA)\d{4}",row["question"].upper()))
        if len(codes)!=1:continue
        code=codes.pop()
        if len(by_code.get(code,[]))!=1:continue
        answer=re.sub(r"\s+","",row["answer"])
        denial=re.search(r"(?:정보|원문|자료|표에|근거|학수번호|기재|포함|확인|알수|명시|존재).{0,30}?(?:없|않|어렵|불가)",answer)
        if not denial:continue
        ids=row["evidence_ids"];ident=by_code[code][0];props=offerings[ident]
        packet=capture.get("packet") or {};rows=packet.get("원문행",[])
        if ids==[ident] and len(rows)==1 and rows[0].get("과목")==props["course_name"]:
            name=props["course_name"]
            if code in answer.upper() and rows[0].get("학수번호")==code:
                stage="답변 생성";why=f"{code}와 {name}을 함께 전달했지만 모델이 둘의 대응을 부정했다."
            elif code not in json.dumps(rows[0],ensure_ascii=False).upper():
                stage="근거 행·열 선택";why=f"그래프에서 {code}의 {name} 행을 조회했으나 모델 입력에는 과목명만 있고 학수번호 열이 빠졌다."
            else:continue
        elif (ident not in ids and re.search("영역인지|어느영역|영역일",row["question"].replace(" ",""))
              and "중복" in row["question"] and packet.get("계산·조회결과",{}).get("한과목인정영역수")==1
              and all(r.get("학수번호")!=code for r in rows)):
            stage="근거 행·열 선택";why=f"중복 인정 규정만 전달하고 {code}의 교양영역 {props['area']}가 있는 과목 행을 보내지 않았다."
        else:continue
        confirmed[row["key"]]={"id":row["id"],"stage":stage,"why":why,"graph_id":ident}
    return confirmed
