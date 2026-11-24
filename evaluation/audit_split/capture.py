"""One timed student at a time. Counterbalance the previous and frozen release for every condition."""
import argparse
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
from time import perf_counter, sleep

import httpx
from evaluation.history_replay.replay import append, ask, compare_sheet, read, upload

WRITER="qwen3.8:27b-q4_K_M"


def records(path):
    return [json.loads(line) for line in path.read_bytes().splitlines()] if path.exists() else []


def utc():
    return datetime.now(timezone.utc).isoformat()


class Arm:
    def __init__(self, directory, client, build, fixtures):
        self.directory=directory
        self.client=client
        self.build=build
        self.fixtures=fixtures
        self.sheets=read(directory/"sheets.json")
        self.log=directory/"responses.jsonl"
        self.issued=directory/"issued.jsonl"
        self.done={r["key"] for r in records(self.log)}
        self.started={r["key"] for r in records(self.issued)}
        self.files={r["id"] for r in records(directory/"workbooks.jsonl")}
        self.ticket=None
        self.last_file=None
        self.last_upload=0

    def health(self):
        data=self.client.get("/api/health").raise_for_status().json()
        if (data.get("build")!=self.build or data.get("source_pages")!=615
            or data.get("answer_mode")!="grounded_llm_stream" or data.get("models",{}).get("answer")!=WRITER):
            raise RuntimeError("Staged product or writer changed")
        return data

    def attach(self, fx):
        if not fx:return None
        if self.last_file==fx and perf_counter()-self.last_upload<600:return self.ticket
        ticket,data,elapsed=upload(self.client,self.fixtures,self.sheets[fx],self.directory)
        self.ticket,self.last_file,self.last_upload=ticket,fx,perf_counter()
        if fx not in self.files:
            spec=self.sheets[fx]
            append(self.directory/"workbooks.jsonl",dict(id=fx,build=self.build,form=spec["form"],
                   sha256=spec["sha256"],expected=spec["expected"],actual=data,
                   differences=compare_sheet(spec,data),elapsed_s=elapsed))
            self.files.add(fx)
        return ticket

    def measure(self, case):
        k=case["key"]
        if k in self.done:return
        entry={f:case[f] for f in ("id","key","fixture","question","primer")}
        entry.update(build=self.build,recorded_utc=utc())
        if k in self.started:
            # A machine failure between request and durable response is still a first attempt.
            entry.update(done=False,answer="",first_s=None,done_s=None,error={"stage":"클라이언트","type":"interrupted_first_attempt"})
        else:
            ticket=self.attach(case["fixture"])
            append(self.issued,{"key":k,"issued_utc":utc(),"build":self.build})
            start=perf_counter()
            try:
                room=None
                if case["primer"]:
                    prior=ask(self.client,case["primer"],ticket,room_mode=True)
                    room=prior.pop("_room",None);entry["prior"]=prior
                    if not prior["done"]:raise RuntimeError("선행 대화가 완료되지 않음")
                start=perf_counter()
                answer=ask(self.client,case["question"],ticket,room_mode=True,room_id=room)
                answer.pop("_room",None)
                entry.update(answer)
                output=entry.get("writer") or {}
                if entry["done"] and not (output.get("source")=="model_stream" and output.get("model")==WRITER and output.get("chunks")):
                    raise RuntimeError("27B 본문 스트리밍 기록 없음")
            except (httpx.HTTPError,ValueError,RuntimeError) as exc:
                entry.setdefault("answer","");entry.setdefault("first_s",None)
                entry.setdefault("done_s",round(perf_counter()-start,4))
                entry.update(done=False,error={"stage":"스트림","type":type(exc).__name__,"detail":str(exc)[:220]})
        append(self.log,entry);self.done.add(k)


def matched_dirs(root, old, new):
    return [
        (root/f"rooms-legacy-{old}",root/f"audit-legacy-{new}"),
        (root/f"rooms-independent-{old}",root/f"audit-prepared-{new}"),
        (root/f"audit-fresh-{old}",root/f"audit-fresh-{new}"),
    ]


def additional_dirs(root, previous, candidate, assets):
    manifest_bytes=(assets/"manifest.json").read_bytes()
    if hashlib.sha256(manifest_bytes).hexdigest()!=(assets/"READY").read_text().strip():
        raise ValueError("Changed supplementary manifest")
    manifest=json.loads(manifest_bytes)
    if (manifest["previous"],manifest["candidate"])!=(previous,candidate):
        raise ValueError("Wrong supplementary comparison builds")
    pair=[root/f"audit-extra-{build}" for build in (previous,candidate)]
    for name in ("cases.json","sheets.json","manifest.json"):
        data=(assets/name).read_bytes()
        if name!="manifest.json" and hashlib.sha256(data).hexdigest()!=manifest["sha256"][name]:
            raise ValueError(f"Supplementary input differs: {name}")
        for run in pair:
            run.mkdir(parents=True,exist_ok=True)
            path=run/name
            if path.exists():
                if path.read_bytes()!=data:raise ValueError(f"Sealed input changed: {path}")
            else:
                tmp=run/(name+".partial");tmp.write_bytes(data);tmp.replace(path)
    return pair


def main(args):
    old,new=args.previous,args.candidate
    fixtures=args.fixture_root or Path(__file__).resolve().parents[2]
    from contextlib import ExitStack
    with ExitStack() as stack:
        clients=[stack.enter_context(httpx.Client(base_url=url,trust_env=False,timeout=55)) for url in args.urls]
        streams=[]
        def load_stream(pair,count,files):
            for name in ("cases.json","sheets.json"):
                if (pair[0]/name).read_bytes()!=(pair[1]/name).read_bytes():raise ValueError("Different sealed inputs")
            cases=read(pair[0]/"cases.json")
            if len(cases)!=count or len({c["key"] for c in cases})!=count:raise ValueError("Invalid cohort")
            arms=[Arm(d,c,b,files) for d,c,b in zip(pair,clients,(old,new))]
            for a in arms:
                health=a.health();(a.directory/"health.json").write_text(json.dumps(health,ensure_ascii=False),encoding="utf8")
                saved=[r["key"] for r in records(a.log)]
                if saved!=[c["key"] for c in cases[:len(saved)]]:raise ValueError("Archived prefix differs")
            return cases,arms
        for pair,count in zip(matched_dirs(args.root,old,new),(3443,500,1000)):
            streams.append(load_stream(pair,count,fixtures))
        counts=[min(len(a.done) for a in arms) for _,arms in streams]
        while True:
            pending=args.additional is not None and len(streams)==3
            if pending and (args.additional/"READY").is_file():
                pair=additional_dirs(args.root,old,new,args.additional)
                stream=load_stream(pair,1000,args.additional)
                old_inputs={c["question"] for cases,_ in streams for c in cases}
                if any(c["question"] in old_inputs for c in stream[0]):raise ValueError("Added holdout overlaps earlier questions")
                streams.append(stream);counts.append(min(len(a.done) for a in stream[1]))
                print(utc(),"added sealed holdout",counts,flush=True)
                pending=False
            if not any(n<len(s[0]) for n,s in zip(counts,streams)):
                if pending:
                    sleep(10);continue
                break
            schedule=(0,2,0,1,0,2,0) if len(streams)==3 else (0,2,0,1,3,0,2,0,3)
            for index in schedule:
                cases,arms=streams[index]
                n=counts[index]
                if n>=len(cases):continue
                if n%100==0:
                    for arm in arms:arm.health()
                for arm in arms if (n+index)%2==0 else reversed(arms):
                    arm.measure(cases[n])
                counts[index]+=1
            if sum(counts)%100<7:print(utc(),counts,flush=True)
        for cases,arms in streams:
            for arm in arms:
                for fx in arm.sheets:
                    if fx not in arm.files:arm.attach(fx)
                arm.health()
                rows=records(arm.log)
                if [r["key"] for r in rows]!=[c["key"] for c in cases]:raise RuntimeError("Incomplete first responses")
                seal={"build":arm.build,"rows":len(rows),"sheets":len(arm.files),
                      "sha256":hashlib.sha256(arm.log.read_bytes()).hexdigest(),"completed_utc":utc()}
                (arm.directory/"capture-seal.json").write_text(json.dumps(seal),encoding="utf8")


if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("root",type=Path);p.add_argument("previous");p.add_argument("candidate");p.add_argument("urls",nargs=2)
    p.add_argument("--fixture-root",type=Path)
    p.add_argument("--additional",type=Path)
    main(p.parse_args())
