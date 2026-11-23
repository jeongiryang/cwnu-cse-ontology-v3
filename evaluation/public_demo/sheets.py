"""Compare layout variants with their unchanged, independently labelled synthetic records."""
import json
import sys
from pathlib import Path
from time import perf_counter
import httpx

root = Path(__file__).resolve().parents[2]
directory = root / "evaluation/public_demo"
cases = {c["id"]: c for c in json.loads((root/"evaluation/transcripts/cases.json").read_text(encoding="utf-8"))}
def post(client, path, form):
    with path.open("rb") as f:
        return client.post("/api/audit", data=form, files={"workbook":(path.name, f)})
def rules(data):
    return {r["key"]: {k: r[k] for k in ("status","earned","required","shortfall","missing_items") if k in r}
            for r in data["rules"]}
with httpx.Client(base_url=sys.argv[1],trust_env=False,timeout=45,
                  headers={"ngrok-skip-browser-warning":"demo-evaluation"}) as conn, Path(sys.argv[2]).open("x",encoding="utf-8") as out:
    build=conn.get("/api/health").json()["build"]
    labels={}
    for c in json.loads((directory/"sheets.json").read_text(encoding="utf-8")):
        original=cases[c["canonical"]]
        if c["canonical"] not in labels:
            response=post(conn,root/"evaluation/transcripts"/original["file"],original["form"])
            response.raise_for_status()
            value=response.json()
            if value["status"]!=original["expected"] or any(rules(value)[k].get(field)!=expected for k,rule in original["rules"].items() for field,expected in rule.items()):
                raise RuntimeError("Labelled canonical transcript failed")
            labels[c["canonical"]]=rules(value)
        start=perf_counter()
        response=post(conn,directory/"sheets"/(c["id"]+".xlsx"),original["form"])
        elapsed=perf_counter()-start
        data=response.json()
        passed=response.is_success and data["status"]==original["expected"] and rules(data)==labels[c["canonical"]] and len(data["issues"])==0
        payload={**c,"build":build,"http":response.status_code,"elapsed_s":round(elapsed,3),"expected":original["expected"],"passed":passed,
                 "actual":data.get("status",data.get("detail")),"rules":rules(data) if response.is_success else {},
                 "issues":data.get("issues",[])}
        if response.is_success:
            q="성적표에서 제 졸업논문이 이수됐는지 확인해 주세요."
            start=perf_counter(); first=None; event=""; text="";done=False
            with conn.stream("POST","/api/chat",json={"question":q,"audit_id":data["audit_id"]}) as follow:
                follow.raise_for_status()
                for line in follow.iter_lines():
                    if line.startswith("event: "):event=line[7:]
                    elif line.startswith("data: "):
                        item=json.loads(line[6:])
                        if event=="delta" and item["text"]:
                            text+=item["text"]
                            if first is None:first=perf_counter()-start
                        if event=="done":done=True
            payload["followup"]={"question":q,"answer":text,"first_s":round(first,3) if first is not None else None,
                                 "done_s":round(perf_counter()-start,3),"done":done}
        out.write(json.dumps(payload,ensure_ascii=False)+"\n");out.flush()
