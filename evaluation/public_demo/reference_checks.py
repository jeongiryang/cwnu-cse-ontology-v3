"""Exercise professor/TA questions and all original synthetic workbook fixtures."""
import json
import sys
from pathlib import Path
from time import perf_counter
import httpx

root = Path(__file__).resolve().parents[2]
bank = root / "evaluation/benchmark630"
old = {}
for line in (root / "reports/student-field/clinic-v2-630.jsonl").read_text(encoding="utf-8").splitlines():
    r = json.loads(line)
    if r.get("event") == "result":
        old[r["id"]] = r["text"]
with httpx.Client(base_url=sys.argv[1], headers={"ngrok-skip-browser-warning":"demo-evaluation"},
                  trust_env=False, timeout=120) as client, Path(sys.argv[2]).open("x",encoding="utf-8") as out:
    build=client.get("/api/health").json()["build"]
    def record(value):
        out.write(json.dumps({"build":build,**value},ensure_ascii=False)+"\n")
        out.flush()
    for q in json.loads((bank/"cases.json").read_text(encoding="utf-8")):
        if q["group"] not in ("교수","조교"):
            continue
        start=perf_counter()
        text="";event="";done=False;first=None;pages=[]
        with client.stream("POST","/api/chat",json={"question":q["question"]}) as response:
            response.raise_for_status()
            for line in response.iter_lines():
                if line.startswith("event: "):event=line[7:]
                if not line.startswith("data: "):continue
                data=json.loads(line[6:])
                if event=="delta" and data["text"]:
                    if first is None:first=perf_counter()-start
                    text+=data["text"]
                if event=="sources":pages=data["pages"]
                if event=="done":done=True
        record({**q,"answer":text,"seen_pages":pages,"matches_graded_answer":done and text==old[q["id"]],
                "first_s":round(first,3) if first is not None else None,"done_s":round(perf_counter()-start,3),"done":done})
    for sheet in json.loads((bank/"sheets/cases.json").read_text(encoding="utf-8")):
        start=perf_counter()
        with (bank/"sheets"/sheet["file"]).open("rb") as f:
            response=client.post("/api/audit",data=sheet["form"],files={"workbook":(f.name.split("/")[-1].split("\\")[-1],f)})
        response.raise_for_status()
        data=response.json();errors=[]
        actual={r["key"]:r for r in data["rules"]}
        if data["status"]!=sheet["expected"]:errors.append("status")
        for key,values in sheet.get("rules",{}).items():
            for field,v in values.items():
                if actual.get(key,{}).get(field)!=v:errors.append(key+"/"+field)
        if sheet.get("issue") and not any(sheet["issue"] in str(v) for v in data["issues"]):errors.append("issue")
        record({"id":sheet["id"],"title":sheet["title"],"group":"원본 성적표","expected":sheet["expected"],"answer":data["status"],
                "rules":data["rules"],"issues":data["issues"],"errors":errors,"done_s":round(perf_counter()-start,3)})
