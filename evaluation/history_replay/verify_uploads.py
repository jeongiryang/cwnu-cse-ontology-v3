"""Re-issue recorded uploads without asking an LLM or using a student's generated answer as a reference."""
from hashlib import sha256
import json

from evaluation.history_replay.replay import compare_sheet
from evaluation.student_field.fixture_errata import apply as verified_erratum


def assess(spec, actual, http=200):
    """Compare an upload result with the historical workbook and the current scope."""
    department = spec["form"].get("department", "컴퓨터공학과")
    mismatches = []
    result = {}
    if department == "컴퓨터공학과":
        check = {"fixture": spec["id"], "differences": compare_sheet(spec, actual)}
        checked = verified_erratum({"audit": check})["audit"]
        if checked.get("key_erratum"):
            result["reference_erratum"] = checked["key_erratum"]
        mismatches = checked["differences"]
        for field, expected, observed in (
            ("coursework_status", spec.get("coursework_status") or spec["expected"], actual.get("coursework_status")),
            ("graduation_certification", spec.get("certification_status") or "확인 필요",
             (actual.get("graduation_certification") or {}).get("status")),
        ):
            if observed != expected:
                mismatches.append({"field": field, "expected": expected, "actual": observed})
    elif (actual.get("code") != "audit_department_scope" or actual.get("supported") is not False
          or actual.get("department") != department or actual.get("rules")
          or {"recognized", "excluded", "audit_trace", "coursework_status", "graduation_certification"} & actual.keys()):
        mismatches.append({"field": "scope", "expected": "개인 계산 없이 지원 범위 안내"})
    if http != 200:
        mismatches.append({"field": "http", "expected": 200, "actual": http})
    return {**result, "differences": mismatches}


def verify(client, books, fixture_root, output):
    data=[]
    for name,spec in books.items():
        path=fixture_root/spec["file"]
        if not path.is_file():path=fixture_root/"evaluation/additional_holdout"/spec["file"]
        raw=path.read_bytes()
        if sha256(raw).hexdigest()!=spec["sha256"]:raise ValueError("Wrong workbook bytes for "+name)
        response=client.post("/api/audit",data=spec["form"],files={"workbook":(path.name,raw)})
        info={"id":name,"sha256":spec["sha256"],"form":spec["form"],"http":response.status_code}
        actual=response.json();actual.pop("audit_id",None)
        data.append({**info,"actual":actual,**assess(spec,actual,response.status_code)})
    output.mkdir(parents=True,exist_ok=True)
    (output/"all-upload-results.jsonl").write_text("".join(json.dumps(r,ensure_ascii=False,separators=(",",":"))+"\n" for r in data),encoding="utf8")
    cse=[r for r in data if r["form"].get("department","컴퓨터공학과")=="컴퓨터공학과"]
    summary={"workbooks":len(data),"cse":len(cse),"other_departments":len(data)-len(cse),"correct":sum(not r["differences"] for r in data),
             "failures":[r["id"] for r in data if r["differences"]],"reference_errata":[r["id"] for r in data if r.get("reference_erratum")]}
    (output/"all-upload-summary.json").write_text(json.dumps(summary,ensure_ascii=False,indent=2)+"\n",encoding="utf8")
    return summary
