"""Compare content and real student conditions with already graded historical releases."""
import argparse
import csv
import gzip
from hashlib import sha256
import json
from pathlib import Path


def read(path):
    return json.loads(path.read_bytes())


def rows(path):
    return [json.loads(line) for line in path.read_bytes().splitlines()]


def reviewed(path):
    data=rows(path/"responses.jsonl");grades=read(path/"judgments.json")
    if len(data)!=len(grades) or set(grades)!={r["key"] for r in data}:
        raise ValueError("Missing historic grading rows in "+str(path))
    for r in data:
        if sha256(r["answer"].encode()).hexdigest()!=grades[r["key"]]["answer_sha256"]:
            raise ValueError("Different historic answer "+r["id"])
    books=path/"workbooks.jsonl"
    specs={r["id"]:(r["sha256"],r["form"]) for r in rows(books)} if books.exists() else {}
    return [(r,grades[r["key"]],specs.get(r.get("fixture"))) for r in data]


def pair_check(current,past):
    a,_,af=current;b,_,bf=past
    fields=("key","id","question","fixture","primer","prior_keys")
    if any(a.get(k)!=b.get(k) for k in fields) or af!=bf or a.get("fixture") and af is None:
        raise ValueError("Historical room or workbook differs at "+a["id"])


def cell(value):
    if isinstance(value,str) and value.lstrip().startswith(("=","+","-","@")):return "'"+value
    return value


def publish(driver,root,results,left,right,mode):
    retest=mode=="retest";report=driver/"reports";context=report/"university-2026/context/verified"
    suites=[
        ("과거 3,443",("audit-legacy" if retest else "rooms-legacy","retest-legacy" if retest else "audit-legacy"),
         {"이전 27B 개선판":[report/"grounded-writer/optimized"],"이전 27B 첫 버전":[report/"grounded-writer/first"],
          "초기 이력 재시험판":[report/"history-replay/after"]}),
        ("과거 대화 64",("historic-rooms","retest-historic-rooms" if retest else "historic-rooms"),
         {"기존 대화 검증판":[context/n for n in ("development","retest","attached")]})]
    summary={};regressions=[];detail=[];previous_fixes=[]
    for label,(one,two),archives in suites:
        runs=(root/f"{one}-{left}",root/f"{two}-{right}")
        arms=[reviewed(s) for s in runs]
        bykey=[{r["key"]:r for r,m,f in arm} for arm in arms]
        specs=read(runs[1]/"cases.json")
        with gzip.open(runs[1]/"report/comparisons.json.gz","rt",encoding="utf8") as f:
            refs={r["key"]:r for r in json.load(f)}
        if label=="과거 3,443":
            positions={c["key"]:i for i,c in enumerate(specs)}
            for old in reviewed(report/"university-2026/remediation"):
                row,mark,_=old;key=row["key"];i=positions[key];ref=refs[key]
                first,second=(arm[i] for arm in arms)
                for observed in (first,second):pair_check(observed,old)
                previous_fixes.append({"문항":row["id"],"질문":row["question"],"첨부":row["fixture"],"선행 질문":row["primer"],
                    "과거 판정":mark["grade"],"과거 실제 답변":row["answer"],"과거 사유":mark["reason"],
                    "왼쪽 판정":first[1]["grade"],"왼쪽 실제 답변":first[0]["answer"],"오른쪽 판정":second[1]["grade"],
                    "오른쪽 실제 답변":second[0]["answer"],"이번 진단 단계":second[1].get("stage",""),
                    "이번 진단 근거":second[1].get("cause") or second[1].get("reason",""),"기준 답변":ref["expected"],
                    "PDF 면":", ".join(map(str,ref["reference_pages"]))})
        prior={label:[v for p in paths for v in reviewed(p)] for label,paths in archives.items()}
        if any(len(v)!=len(specs) for v in (*arms,*prior.values())):raise ValueError("Incomplete historical comparison")
        stats={"전체":len(specs),"과거판 중 한 번 이상 완전정답":0,"그중 왼쪽 미해결":0,"그중 오른쪽 미해결":0}
        for i,c in enumerate(specs):
            recorded=[]
            for name,archive in prior.items():
                obs,mark,_=archive[i]
                for arm in arms:pair_check(arm[i],archive[i])
                if mark["grade"]=="P":
                    recorded.append({"버전":name,"빌드":obs["build"],"실제 답변":obs["answer"],"답변 SHA-256":mark["answer_sha256"]})
            if not recorded:continue
            stats["과거판 중 한 번 이상 완전정답"]+=1
            for index,arm in enumerate(arms):
                row,grade,_=arm[i]
                if grade["grade"]=="P":continue
                side=("왼쪽","오른쪽")[index];stats["그중 "+side+" 미해결"]+=1
                ref=refs[c["key"]]
                item={"문항군":label,"문항":c["id"],"질문":c["question"],"비교 위치":side,"빌드":row["build"],
                      "이전 질문":c["primer"],"첨부":c["fixture"],"과거 정답 버전":recorded[0]["버전"],
                      "과거 실제 답변":recorded[0]["실제 답변"],"이번 실제 답변":row["answer"],"이번 판정":grade["grade"],
                      "원자료 기준":ref["expected"],"기준 자료":ref["reference_edition"],
                      "PDF 면":", ".join(map(str,ref["reference_pages"])),"채점 근거":grade["reason"],
                      "진단 단계":grade.get("stage",""),"진단 근거":grade.get("cause","")}
                regressions.append(item)
                history=[{k:bykey[index][key][k] for k in ("question","answer")} for key in c.get("prior_keys",[])]
                detail.append({**item,"과거 완전정답들":recorded,"앞선 실제 대화":history,"이번 실행 기록":row.get("trace")})
        summary[label]=stats
    fields=["문항군","문항","질문","비교 위치","빌드","이전 질문","첨부","과거 정답 버전","과거 실제 답변","이번 실제 답변","이번 판정",
            "원자료 기준","기준 자료","PDF 면","채점 근거","진단 단계","진단 근거"]
    with (results/"과거에-맞았던-문항.csv").open("w",encoding="utf-8-sig",newline="") as out:
        writer=csv.DictWriter(out,fieldnames=fields);writer.writeheader()
        writer.writerows({k:cell(v) for k,v in item.items()} for item in regressions)
    with (results/"과거-수정대상-55건.csv").open("w",encoding="utf-8-sig",newline="") as out:
        writer=csv.DictWriter(out,fieldnames=list(previous_fixes[0]));writer.writeheader()
        writer.writerows({k:cell(v) for k,v in item.items()} for item in previous_fixes)
    summary["이전 보완 대상"]={"추적 문항":len(previous_fixes),
        "그때 완전정답 미달":sum(r["과거 판정"]!="P" for r in previous_fixes),
        "지금도 완전정답 미달":sum(r["과거 판정"]!="P" and r["오른쪽 판정"]!="P" for r in previous_fixes),
        "그때 완전정답에서 다시 미달":sum(r["과거 판정"]=="P" and r["오른쪽 판정"]!="P" for r in previous_fixes),
        "문항별 결과":previous_fixes}
    (results/"과거정답-이력.jsonl.gz").write_bytes(gzip.compress(
        "".join(json.dumps(r,ensure_ascii=False)+"\n" for r in detail).encode(),mtime=0))
    for prefix,build in (("historic",left),("retest-historic" if retest else "historic",right)):
        d=root/f"{prefix}-boundary-{build}"
        summary[prefix+"-boundary-"+build]=read(d/"result.json")
    (results/"과거문항-비교.json").write_text(json.dumps(summary,ensure_ascii=False,indent=2)+"\n",encoding="utf8")


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    for k in ("driver","root","results"):parser.add_argument(k,type=Path)
    for k in ("left","right","mode"):parser.add_argument(k)
    publish(**vars(parser.parse_args()))
