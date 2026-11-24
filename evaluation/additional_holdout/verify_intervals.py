"""Check archived first-response windows, including preceding turns, without inspecting answers."""
from datetime import datetime
import json
from pathlib import Path
import sys


def verify(root, fixed=None):
    previous="7a07f95aba2c9fdf89a41816cced4a3e41231825";candidate="a38889cbee4aa19a17962972451c120c8fde25df"
    files=[("predecessor",next(root.glob("frozen-017*/responses.jsonl")))]
    for arm,build,lanes in (("prior",previous,("rooms-legacy","rooms-independent","audit-fresh","audit-extra")),
                            ("candidate",candidate,("audit-legacy","audit-prepared","audit-fresh","audit-extra"))):
        files.extend((arm,root/f"{name}-{build}"/"responses.jsonl") for name in lanes)
    if fixed:
        files.extend(("retest",root/f"retest-{lane}-{fixed}"/"responses.jsonl") for lane in ("legacy","prepared","fresh","extra"))
    intervals=[];counts={};missing=[];no_body=[]
    for arm,file in files:
        if not file.is_file():continue
        data=file.read_bytes();prefix=data[:data.rfind(b"\n")+1]
        rows=prefix.splitlines();counts[file.parent.name]=len(rows)
        for line in rows:
            row=json.loads(line)
            for kind,turn in (("main",row),("primer",row.get("prior"))):
                if not turn:continue
                if turn.get("first_s") is None:
                    if (turn.get("answer") or "").strip():
                        missing.append([arm,row["id"],kind,"first_s"])
                    else:no_body.append([arm,row["id"],kind])
                if turn.get("done_s") is None or turn.get("recorded_utc") is None:
                    missing.append([arm,row["id"],kind,"done_s/recorded_utc"]);continue
                end=datetime.fromisoformat(turn["recorded_utc"]).timestamp()
                intervals.append((end-turn["done_s"],end,arm,row["id"],kind))
    active=[];overlap=[]
    for obs in sorted(intervals):
        active=[v for v in active if v[1]>obs[0]+.010]
        for v in active:
            if v[2]==obs[2]=="predecessor":continue
            overlap.append({"left":v[2:],"right":obs[2:],"seconds":round(min(v[1],obs[1])-obs[0],4)})
        active.append(obs)
    result={"counts":counts,"timed_intervals_including_primers":len(intervals),"missing_timing":missing,
            "no_first_body":no_body,"overlapping_requests":overlap,"tolerance_ms":10}
    target=root/"audit-split-paired"/(f"single-user-retest-{fixed}.json" if fixed else "single-user-readback.json")
    temporary=target.with_suffix(".pending");temporary.write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding="utf8");temporary.replace(target)
    print("student conditions",counts,"overlapping intervals",len(overlap),"missing timing",len(missing))


if __name__=="__main__":verify(Path(sys.argv[1]),sys.argv[2] if len(sys.argv)>2 else None)
