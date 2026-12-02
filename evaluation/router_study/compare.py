"""Score the same sealed student questions across three actual origins, one request at a time."""
from contextlib import ExitStack
from datetime import datetime,timezone
import argparse
import hashlib
import json
import itertools
from pathlib import Path
import sqlite3
import httpx
from evaluation.student_monitor import capture,evaluate


def verify_model_routes(clients, training, cases, release, directory):
    heldout = {r["question"] for r in cases}
    choices = [r for r in json.loads(Path(training).read_bytes())
               if r["target"] in ("english","practice","credits_schedule") and r["question"] not in heldout]
    attempts = []
    for example in choices[:16]:
        payload = dict(question=example["question"], audit_id=None, conversation_id=None)
        probe, _ = capture(clients["distilled"], payload)
        observed = probe["trace"].get("field_planner") or {}
        attempts.append({"question": example["question"], "arm": "distilled", "observation": observed})
        if not observed:
            continue
        if not (observed.get("active_adapter") == release["adapter_sha256"] and
                observed.get("revision") == release["base_revision"] and not observed.get("fallback")):
            raise ValueError("The distilled origin did not use the release adapter")
        for mode in clients.keys()-{"distilled"}:
            row, _ = capture(clients[mode], payload)
            other = row["trace"].get("field_planner") or {}
            attempts.append({"question": example["question"], "arm": mode, "observation": other})
            if row["error"] or (mode == "none" and other) or (mode == "basic" and (
                other.get("arm") != mode or other.get("active_adapter") is not None or other.get("fallback")
                or other.get("revision") != release["base_revision"] or other.get("entity") != observed.get("entity"))):
                raise ValueError("The control origin did not match its configured arm")
        with (directory/"preflight.json").open("x", encoding="utf8") as out:
            json.dump({"release":release,"attempts":attempts}, out, ensure_ascii=False, indent=2)
        return
    raise ValueError("No supervised warm-up question actually exercised the field model")


def compare(corpus,directory,ports,build,fixtures,preflight_training=None):
    bank=Path(corpus)/"heldout.json"
    spec=json.loads((Path(corpus)/"split.json").read_bytes())["partitions"]["heldout"]
    if hashlib.sha256(bank.read_bytes()).hexdigest()!=spec["sha256"]:raise ValueError("Sealed questions changed")
    cases=json.loads(bank.read_bytes())
    directory=Path(directory);directory.mkdir(exist_ok=True,parents=True)
    sealed=directory/"started.json"
    with sealed.open("x",encoding="utf8") as f:
        json.dump(dict(utc=datetime.now(timezone.utc).isoformat(),bank=spec,build=build,arms=list(ports)),f)
    fixture_root=Path(fixtures)
    books={entry["id"]:entry for entry in json.loads((fixture_root/"cases.json").read_bytes())}
    order=list(itertools.permutations(ports))
    with ExitStack() as stack:
        clients={k:stack.enter_context(httpx.Client(base_url=u,timeout=80,trust_env=False)) for k,u in ports.items()}
        for k,client in clients.items():
            h=client.get("/api/health");h.raise_for_status();h=h.json()
            assert h["build"]==build and h["conversation_mode"]=="independent" and h["course_field_model"]==k
            assert not h.get("distilled_planner",{}).get("configured")
        if preflight_training:
            config=Path(__file__).resolve().parents[2]/"data/field-planner-release.json"
            verify_model_routes(clients,preflight_training,cases,json.loads(config.read_bytes()),directory)
        f=stack.enter_context((directory/"first-answers.jsonl").open("x",encoding="utf8",buffering=1))
        db=stack.enter_context(sqlite3.connect(directory/"study.sqlite3"))
        db.execute("CREATE TABLE IF NOT EXISTS cases(arm TEXT,id TEXT,position INT,raw TEXT,PRIMARY KEY(arm,id))")
        for i,c in enumerate(cases):
            for j,arm in enumerate(order[i%len(order)]):
                client=clients[arm];ticket=None;upload=None
                if c.get("fixture"):
                    form=books[c["fixture"]];raw=(fixture_root/form["file"]).read_bytes()
                    response=client.post("/api/audit",data={**form["form"],"department":"컴퓨터공학과"},files={"workbook":(form["file"],raw)})
                    response.raise_for_status();b=response.json()
                    ticket=b["audit_id"];upload=dict(coursework_status=b["coursework_status"],certification=b["graduation_certification"]["status"],
                                                       sha256=hashlib.sha256(raw).hexdigest())
                row,_=capture(client,dict(question=c["question"],audit_id=ticket,conversation_id=None))
                row.update(arm=arm,build=build,id=c["id"],position=i+1,order=j+1,question=c["question"],
                           expected=c["expect"],target=c["target"],upload=upload)
                row["grade"],row["differences"],row["inspect"]=evaluate(c,row)
                raw=json.dumps(row,ensure_ascii=False);f.write(raw+"\n")
                db.execute("INSERT INTO cases VALUES(?,?,?,?)",(arm,c["id"],i+1,raw));db.commit()
            if i%5==0:print(i+1,len(cases),flush=True)
        count=db.execute("SELECT count(*) FROM cases").fetchone()[0]
        assert count==len(cases)*len(ports)
    print("sealed",count,flush=True)


if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("corpus");p.add_argument("output");p.add_argument("build");p.add_argument("fixtures")
    for arm in ("distilled","basic","none"):p.add_argument("--"+arm,required=(arm!="basic"))
    p.add_argument("--preflight-training")
    a=p.parse_args();compare(a.corpus,a.output,{x:getattr(a,x) for x in ("distilled","basic","none") if getattr(a,x)},a.build,a.fixtures,a.preflight_training)
