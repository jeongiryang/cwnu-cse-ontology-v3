"""Re-issue recorded uploads without asking an LLM or using a student's generated answer as a reference."""
from hashlib import sha256
import json
from pathlib import Path

from evaluation.history_replay.replay import compare_sheet
from evaluation.student_field.fixture_errata import apply as verified_erratum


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
        mismatches=[];dep=spec["form"].get("department","컴퓨터공학과")
        if dep=="컴퓨터공학과":
            mismatches=compare_sheet(spec,actual)
            result=verified_erratum({"audit":{"fixture":name,"differences":mismatches}})["audit"]
            if result.get("key_erratum"):info["reference_erratum"]=result["key_erratum"]
            mismatches=result["differences"]
            expected=spec.get("coursework_status") or spec["expected"]
            if actual.get("coursework_status")!=expected:mismatches.append({"field":"coursework_status","expected":expected})
            if (actual.get("graduation_certification") or {}).get("status")!="확인 필요":
                mismatches.append({"field":"graduation_certification","expected":"확인 필요"})
        else:
            if (actual.get("code")!="audit_department_scope" or actual.get("supported") is not False
                    or actual.get("department")!=dep or actual.get("rules") or
                    {"recognized","excluded","audit_trace","coursework_status","graduation_certification"} & actual.keys()):
                mismatches.append({"field":"scope","expected":"개인 계산 없이 지원 범위 안내"})
        if not response.is_success:mismatches.append({"field":"http","expected":200})
        data.append({**info,"actual":actual,"differences":mismatches})
    output.mkdir(parents=True,exist_ok=True)
    (output/"all-upload-results.jsonl").write_text("".join(json.dumps(r,ensure_ascii=False,separators=(",",":"))+"\n" for r in data),encoding="utf8")
    cse=[r for r in data if r["form"].get("department","컴퓨터공학과")=="컴퓨터공학과"]
    summary={"workbooks":len(data),"cse":len(cse),"other_departments":len(data)-len(cse),"correct":sum(not r["differences"] for r in data),
             "failures":[r["id"] for r in data if r["differences"]],"reference_errata":[r["id"] for r in data if r.get("reference_erratum")]}
    (output/"all-upload-summary.json").write_text(json.dumps(summary,ensure_ascii=False,indent=2)+"\n",encoding="utf8")
    return summary
