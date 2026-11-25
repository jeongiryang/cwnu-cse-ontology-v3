"""Verify the qualified build through the public URL with two original student conditions."""
import argparse
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import re
from urllib.parse import urlsplit

import httpx
from evaluation.history_replay.replay import append, ask
from evaluation.public_demo.cloudflare_transport import quick_origin, StudentTransport


def verify(url, expected_build, exam, output, browser=False, archive=None, api_origin=None, socket=None):
    if socket and (browser or api_origin or url != "http://slot"):
        raise ValueError("Standby socket checks must use the local slot")
    cases=json.loads((exam/"cases.json").read_bytes())
    files=json.loads((exam/"sheets.json").read_bytes())
    selected=[next(c for c in cases if c["fixture"]==fx) for fx in ("CSE-J001","CSE-J002")]
    records=[]
    if archive:
        archive.mkdir(parents=True,exist_ok=True)
        (archive/"cases.json").write_text(json.dumps(selected,ensure_ascii=False),encoding="utf8")
    headers={"User-Agent":"Mozilla/5.0 (compatible; CWNU public demo check)"} if browser else {"ngrok-skip-browser-warning":"demo-check"}
    if api_origin:
        from ops.demo.student_site import StudentPage, https_url
        api_origin=https_url(api_origin,origin_only=True)
        address=urlsplit(https_url(url))
        home=httpx.get(url.rstrip("/")+"/",headers=headers,timeout=15,trust_env=False,follow_redirects=True).raise_for_status()
        if not StudentPage(home.text).matches(expected_build,api_origin):
            raise ValueError("The public student screen points to a different API or product")
        headers={**headers,"ngrok-skip-browser-warning":"student-client","Origin":f"{address.scheme}://{address.netloc}"}
    cloudflare = quick_origin(url) if browser and not api_origin else None
    transport = httpx.HTTPTransport(uds=str(socket)) if socket else (StudentTransport(cloudflare) if cloudflare else None)
    with httpx.Client(base_url=api_origin or url,timeout=55,follow_redirects=True,trust_env=False,
                      headers=headers,transport=transport) as client:
        if api_origin:
            for path in ("/api/chat","/api/audit"):
                preflight=client.options(path,headers={"Access-Control-Request-Method":"POST",
                    "Access-Control-Request-Headers":"content-type,ngrok-skip-browser-warning"}).raise_for_status()
                if preflight.headers.get("access-control-allow-origin")!=headers["Origin"]:
                    raise ValueError("The student origin cannot call "+path)
        elif browser:
            home=client.get("/").raise_for_status()
            if "text/html" not in home.headers.get("content-type","") or not re.search(r'''id=["']q["']''',home.text):
                raise ValueError("Public URL did not return the student chat page")
            if cloudflare:
                from ops.demo.student_site import StudentPage
                if not StudentPage(home.text).matches(expected_build,cloudflare) or '"transport":"websocket"' not in home.text:
                    raise ValueError("Cloudflare did not serve the measured student interface")
        health=client.get("/api/health").raise_for_status().json()
        if health["build"]!=expected_build or health["source_pages"]!=615 or health["answer_mode"]!="grounded_llm_stream":
            raise ValueError("Public URL does not serve the qualified build")
        writer=health["models"]["answer"]
        if writer!="qwen3.8:27b-q4_K_M":raise ValueError("Different answer model on the public URL")
        if archive:(archive/"health.json").write_text(json.dumps(health,ensure_ascii=False),encoding="utf8")
        for case in selected:
            spec=files[case["fixture"]];file=exam/spec["file"]
            if hashlib.sha256(file.read_bytes()).hexdigest()!=spec["sha256"]:
                raise ValueError("Public check workbook no longer matches the sealed input")
            with file.open("rb") as stream:
                result=client.post("/api/audit",data=spec["form"],files={"workbook":(file.name,stream)})
            data=result.raise_for_status().json()
            if archive:
                append(archive/"workbooks.jsonl",{"id":case["fixture"],"build":expected_build,"sha256":spec["sha256"],
                       "form":spec["form"],"expected":spec["expected"],"actual":{k:v for k,v in data.items() if k!="audit_id"},
                       "differences":[] if data.get("coursework_status")==spec["coursework_status"] and
                       (data.get("graduation_certification") or {}).get("status")==spec["certification_status"] else ["decision"]})
            course=data.get("coursework_status")
            certification=(data.get("graduation_certification") or {}).get("status")
            if (course,certification)!=(spec["coursework_status"],spec["certification_status"]):
                raise ValueError(f"Public transcript decisions differ for {case['id']}")
            entry={k:case[k] for k in ("id","key","question","primer","fixture","expected")}
            entry.update(build=expected_build,recorded_utc=datetime.now(timezone.utc).isoformat())
            if archive:append(archive/"issued.jsonl",entry)
            try:
                response=ask(client,case["question"],data["audit_id"],room_mode=True)
            except Exception as exc:
                if archive:append(archive/"responses.jsonl",{**entry,"done":False,"error":type(exc).__name__})
                raise
            if archive:append(archive/"responses.jsonl",{**entry,**{k:v for k,v in response.items() if k!="_room"}})
            generation=response.get("writer") or {}
            if not (response["done"] and response["first_s"] is not None and
                    generation.get("source")=="model_stream" and generation.get("model")==writer and
                    re.search("[가-힣]",response["answer"])):
                raise ValueError("Missing Korean model stream for "+case["id"])
            records.append({"id":case["id"],"question":case["question"],"fixture":case["fixture"],
                            "fixture_sha256":spec["sha256"],"coursework_status":course,"certification":certification,
                            "expected":case["expected"],"answer":response["answer"],"source_pages":response.get("source_pages"),
                            "first_s":response["first_s"],"done_s":response["done_s"],"writer":writer})
        end=client.get("/api/health").raise_for_status().json()
        if end.get("build")!=expected_build:raise ValueError("Release changed during public smoke")
    result={"url":url,"build":expected_build,"checks":records}
    if api_origin:result["api_origin"]=api_origin
    if cloudflare:result["chat_transport"]="websocket"
    output.write_text(json.dumps(result,ensure_ascii=False,indent=2)+"\n",encoding="utf8")


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("url");parser.add_argument("expected_build")
    parser.add_argument("exam",type=Path);parser.add_argument("output",type=Path)
    parser.add_argument("--browser",action="store_true")
    parser.add_argument("--archive",type=Path)
    parser.add_argument("--api-origin")
    parser.add_argument("--socket",type=Path,help="Run the two workbook checks on a standby Unix socket")
    verify(**vars(parser.parse_args()))
