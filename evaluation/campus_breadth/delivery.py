"""Deliver the completed supplemental comparisons and merge answer-bound records into the private ledger."""
import argparse
from contextlib import closing
from hashlib import file_digest
import json
from pathlib import Path
import re
import shutil
import sqlite3
import subprocess
import tarfile
from tempfile import TemporaryDirectory
from time import sleep

from evaluation.internal_followup.receive import REMOTE, WATCH, WSL


def digest(path):
    with path.open("rb") as f:return file_digest(f,"sha256").hexdigest()


def pack(assets,left,right,history_only=False):
    out=assets/(("history-comparison-" if history_only else "comparison-")+right)
    files={p.name:p for p in out.iterdir() if p.name in ("metrics.json","오답과-지연.csv","item-evidence.jsonl.gz","paired-latency.jsonl.gz","independent-review.json")}
    review_dir=assets/("history-comparison-"+right)
    if (review_dir/"historical-review.json").exists():
        files["historical-review.json"]=review_dir/"historical-review.json"
    if not history_only and (review_dir/"source-review.json").exists():
        files["source-review.json"]=review_dir/"source-review.json"
    if not {"metrics.json","item-evidence.jsonl.gz","paired-latency.jsonl.gz"}<=files.keys():raise ValueError("Incomplete comparative report")
    if history_only and (assets/"isolation-boundary.json").exists():
        replay=assets/("isolated-timing-"+left)
        files["isolated-paired-latency.jsonl.gz"]=out/"isolated-paired-latency.jsonl.gz"
        for name in ("isolation-boundary.json","isolation-boundary-keys.json.gz"):
            files[name]=assets/name
        for name in ("start.json","end.json","receipt.json","observations.sqlite3"):
            files["timing-replay/"+name]=replay/name
        for name in ("start.json","end.json"):
            files["timing-corrected/"+name]=assets/"runs"/right/"timing-hardware"/name
    for build in (left,right):
        base=assets/"runs"/build
        files[build+"/supplement.sqlite3"]=base/"supplement.sqlite3"
        files[build+"/workbook-review.json"]=base/"workbook-review.json"
        files[build+"/historical-room-evidence.jsonl.gz"]=base/"historical-room-evidence.jsonl.gz"
        for name in ("responses.jsonl","cases.json","judgments.json","diagnoses.jsonl"):
            files[f"{build}/historical-room-review/{name}"]=base/"historical-room-review"/name
        for suite in (("room-limit",) if history_only else ("room-limit","breadth")):
            for name in ("context-reader-inputs.jsonl","room-evidence.jsonl.gz"):
                files[f"{build}/{suite}/{name}"]=base/suite/name
        suites=("primers","scope","room-limit") if history_only else ("breadth","replacements","primers","breadth-primers","scope","room-limit")
        for name in suites:
            for filename in ("cases.json","responses.jsonl","capture-seal.json","reader4.jsonl","reader27.jsonl","judgments.json"):
                files[f"{build}/{name}/{filename}"]=base/name/filename
        files[f"{build}/room-limit/protocol.json"]=base/"room-limit/protocol.json"
        if not history_only:
            for filename in ("workbooks.jsonl","issued.jsonl","intervals.json"):
                files[f"{build}/breadth/{filename}"]=base/"breadth"/filename
            for filename in ("issued.jsonl","intervals.json"):
                files[f"{build}/replacements/{filename}"]=base/"replacements"/filename
        for filename in ("shift-주간.json","shift-야간.json"):
            files[f"{build}/history-uploads/{filename}"]=base/"history-uploads"/filename
    study=assets.parent
    files["matched-retest.sqlite3"]=study/("retest-internal-report-"+right)/"evaluation.sqlite3"
    if not history_only:
        for filename in ("earlier-results.sqlite3","closed.json"):
            files["deferred-unseen/"+filename]=assets/"deferred-unseen"/filename
        closed=json.loads((assets/"deferred-unseen/closed.json").read_bytes())
        for build in closed:
            files["deferred-unseen/"+build+"/unseen-500.json"]=study.parent/("unseen-extra-"+build)/"report/unseen-500.json"
    listing={k:{"sha256":digest(v),"size":v.stat().st_size} for k,v in files.items()}
    index=out/"index.json"
    index.write_text(json.dumps({"builds":[left,right],"members":listing},ensure_ascii=False,indent=2),encoding="utf8")
    recent=out/"delivery.pending";package=out/"delivery.tgz"
    with tarfile.open(recent,"w:gz",compresslevel=3) as tar:
        for k,path in files.items():tar.add(path,k,recursive=False)
        tar.add(index,"index.json",recursive=False)
    recent.replace(package)
    # One event after all referenced files have been closed.
    flag=assets/("historical-finished" if history_only else "independent-results");flag.mkdir(exist_ok=True)
    pending=flag/"delivery.pending"
    proof=json.dumps({"candidate":right,"sha256":digest(package),"size":package.stat().st_size})
    local=out/"delivery.pending.json"
    local.write_text(proof,encoding="ascii")
    local.replace(out/"delivery.json")
    pending.write_text(proof,encoding="ascii")
    pending.replace(flag/"delivery.json")


def merge(source, target):
    with closing(sqlite3.connect(target.resolve().as_uri()+"?mode=rw",uri=True,timeout=90)) as db:
        db.execute("PRAGMA foreign_keys=ON")
        db.execute("ATTACH DATABASE ? AS incoming",(source.resolve().as_uri()+"?mode=ro",))
        if db.execute("PRAGMA incoming.quick_check").fetchone()[0]!="ok":raise ValueError("Invalid incoming ledger")
        with db:
            db.execute("BEGIN IMMEDIATE")
            for table,keys in (("runs",("name",)),("attempts",("run","position")),("workbooks",("run","id")),
                               ("queries",("run","position","ordinal")),("workbook_queries",("run","workbook","ordinal")),
                               ("reviews",("run","position","reader"))):
                columns=[r[1] for r in db.execute(f"PRAGMA main.table_info({table})")]
                if columns!=[r[1] for r in db.execute(f"PRAGMA incoming.table_info({table})")]:raise ValueError("Different ledger schema")
                if table=="attempts":proof=("question","answer_sha256","fixture","primer","original_json")
                elif table=="runs":proof=()  # a final capture can add metadata to an already existing run
                else:proof=[c for c in columns if c not in keys]
                if proof:
                    same=" AND ".join(f"a.{k}=b.{k}" for k in keys)
                    differs=" OR ".join(f"a.{k} IS NOT b.{k}" for k in proof)
                    if db.execute(f"SELECT 1 FROM main.{table} a JOIN incoming.{table} b ON {same} WHERE {differs} LIMIT 1").fetchone():
                        raise ValueError("Conflicting captured record in "+table)
                db.execute(f"INSERT OR IGNORE INTO main.{table} SELECT * FROM incoming.{table}")
        if db.execute("PRAGMA quick_check").fetchone()[0]!="ok":raise ValueError("Invalid destination ledger")


def unpack_receipt(destination, ledger, proof, history_only=False):
    relative=REMOTE+"campus-breadth/"
    fixed=proof["candidate"]
    if not re.fullmatch("[0-9a-f]{40}",fixed):raise ValueError("Unexpected candidate identifier")
    destination.mkdir(parents=True,exist_ok=True);final=destination/(("completed-history-" if history_only else "completed-campus-")+fixed[:8])
    if final.is_dir():
        if json.loads((final/"delivery.json").read_bytes())!=proof:raise ValueError("Archived delivery changed")
        return final
    with TemporaryDirectory(dir=destination,prefix="campus-receive-") as td:
        temp=Path(td);package=temp/"delivery.tgz";stage=temp/"unpacked";stage.mkdir()
        wsl="/mnt/"+package.drive[0].lower()+package.as_posix()[2:]
        directory=("history-comparison-" if history_only else "comparison-")+fixed
        subprocess.run([*WSL,"scp","-q","DSW:"+relative+directory+"/delivery.tgz",wsl],check=True)
        if package.stat().st_size!=proof["size"] or digest(package)!=proof["sha256"]:raise ValueError("Incomplete transfer")
        with tarfile.open(package,"r:gz") as tar:
            index=json.load(tar.extractfile("index.json"));members=tar.getmembers()
            builds=index["builds"]
            if (len(builds)!=2 or len(set(builds))!=2 or builds[-1]!=fixed
                    or not all(re.fullmatch("[0-9a-f]{40}",b) for b in builds)):
                raise ValueError("Delivery contains different product builds")
            if (len(members)!=len(index["members"])+1 or {m.name for m in members}!=set(index["members"])|{"index.json"}
                    or any(not m.isfile() for m in members)):raise ValueError("Unexpected delivery members")
            for m in members:
                path=(stage/m.name).resolve()
                if not path.is_relative_to(stage.resolve()):raise ValueError("Unexpected path")
                path.parent.mkdir(parents=True,exist_ok=True)
                with tar.extractfile(m) as source,path.open("wb") as output:
                    shutil.copyfileobj(source,output)
                if m.name!="index.json" and digest(path)!=index["members"][m.name]["sha256"]:raise ValueError("Different member hash")
        for build in index["builds"]:merge(stage/build/"supplement.sqlite3",ledger)
        merge(stage/"matched-retest.sqlite3",ledger)
        if (stage/"timing-replay/observations.sqlite3").is_file():merge(stage/"timing-replay/observations.sqlite3",ledger)
        if not history_only:merge(stage/"deferred-unseen/earlier-results.sqlite3",ledger)
        (stage/"delivery.json").write_text(json.dumps(proof),encoding="utf8")
        stage.rename(final)
    print("Archived private result",final,flush=True)
    return final


def notice(script, *args):
    result=subprocess.run([*WSL,"ssh","-o","BatchMode=yes","-o","ServerAliveInterval=30","DSW","python3","-",*args],
                          input=script.encode(),stdout=subprocess.PIPE,check=True)
    return json.loads(result.stdout)


def receive(destination, ledger,history_only=False):
    flag="historical-finished" if history_only else "finished"
    proof=notice(WATCH,REMOTE+"campus-breadth/"+flag)
    return unpack_receipt(destination,ledger,proof,history_only)


NEXT_HISTORY = """from pathlib import Path
import ctypes, json, os, sys
base=Path.home()/sys.argv[1]
prefix=sys.argv[2]
if prefix not in ('history-comparison-','comparison-'):raise ValueError('Unknown series')
received=set(sys.argv[3:])
lib=ctypes.CDLL(None,use_errno=True)
fd=lib.inotify_init1(os.O_CLOEXEC)
if fd<0:raise OSError(ctypes.get_errno(),"inotify_init1")
def watch(path):
    if lib.inotify_add_watch(fd,os.fsencode(path),0x80|0x100)<0:
        raise OSError(ctypes.get_errno(),str(path))
watch(base)
try:
    while True:
        finished=base/'finished'
        if finished.is_dir():watch(finished)
        for directory in sorted(base.glob(prefix+'*')):
            build=directory.name[len(prefix):]
            if build in received:continue
            watch(directory)
            flag=directory/'delivery.json'
            if flag.is_file():
                proof=json.loads(flag.read_bytes())
                if proof['candidate']!=build:raise ValueError('Different completed build')
                print(json.dumps(proof),flush=True);sys.exit(0)
        if (finished/'delivery.json').is_file():
            final_build=json.loads((finished/'delivery.json').read_bytes())['candidate']
            if final_build not in received and (base/(prefix+final_build)/'delivery.json').is_file():
                continue
            if final_build not in received:raise ValueError('Missing receipt for final build')
            print('null',flush=True);break
        os.read(fd,16384)
finally:
    os.close(fd)
"""


def receive_histories(destination,ledger):
    from evaluation.history_replay.graded_history import delivered
    from evaluation.internal_followup.receive import receive as matched

    seen=set()
    while True:
        try:
            proof=notice(NEXT_HISTORY,REMOTE+"campus-breadth","history-comparison-",*sorted(seen))
            if proof is None:return
            bundle=unpack_receipt(destination,ledger,proof,history_only=True)
            build=proof["candidate"]
            matched(destination,ledger,variant=build)
        except subprocess.CalledProcessError as exc:
            if exc.returncode!=255:raise
            print("Reconnecting to the private report archive.",flush=True)
            sleep(30)
            continue
        matched_dir=destination/("retest-internal-report-"+build)
        for index,arm in enumerate(json.loads((matched_dir/"contents.json").read_bytes())["builds"]):
            result=delivered(destination,matched_dir,index,bundle/"historical-transitions"/arm,bundle/arm/"scope")
            print("Compared archived grades",arm[:8],result["compared"],flush=True)
        seen.add(build)


def receive_independent(destination,ledger):
    from evaluation.campus_breadth.history_status import unresolved
    from evaluation.history_replay.reconcile import reconcile
    seen=set()
    while True:
        try:
            proof=notice(NEXT_HISTORY,REMOTE+"campus-breadth","comparison-",*sorted(seen))
            if proof is None:
                final=notice(WATCH,REMOTE+"campus-breadth/finished")
                directory=unpack_receipt(destination,ledger,final)
                decision=directory/"resolution.json"
                with TemporaryDirectory(dir=directory) as temp:
                    file=Path(temp)/"resolution.json"
                    wsl="/mnt/"+file.drive[0].lower()+file.as_posix()[2:]
                    subprocess.run([*WSL,"scp","-q","DSW:"+REMOTE+"campus-breadth/finished/resolution.json",wsl],check=True)
                    item=json.loads(file.read_bytes())
                    if (item["candidate"]!=final["candidate"] or item["package_sha256"]!=final["sha256"]):
                        raise ValueError("Unrelated final review")
                    for kind in ("historical","independent"):
                        findings=directory/(kind+"-review.json")
                        if (digest(findings)!=item[kind]["findings_sha256"]
                                or unresolved(json.loads(findings.read_bytes()),item[kind]["source_review"])):
                            raise ValueError("Unresolved final review")
                    if decision.exists() and decision.read_bytes()!=file.read_bytes():raise ValueError("Changed final review")
                    file.replace(decision)
                return
            unpack_receipt(destination,ledger,proof)
            reconcile(ledger,destination)
            seen.add(proof["candidate"])
        except subprocess.CalledProcessError as exc:
            if exc.returncode!=255:raise
            sleep(30)


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__);cmd=p.add_subparsers(dest="action",required=True)
    s=cmd.add_parser("pack");s.add_argument("assets",type=Path);s.add_argument("left");s.add_argument("right")
    s.add_argument("--history-only",action="store_true")
    s=cmd.add_parser("receive");s.add_argument("destination",type=Path);s.add_argument("ledger",type=Path)
    s.add_argument("--history-only",action="store_true")
    s=cmd.add_parser("receive-histories");s.add_argument("destination",type=Path);s.add_argument("ledger",type=Path)
    s=cmd.add_parser("receive-independent");s.add_argument("destination",type=Path);s.add_argument("ledger",type=Path)
    a=vars(p.parse_args());action=a.pop("action")
    {"pack":pack,"receive":receive,"receive-histories":receive_histories,"receive-independent":receive_independent}[action](**a)
