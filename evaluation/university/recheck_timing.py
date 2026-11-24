"""Remeasure only conditions whose original timing window overlaps a documented competing request."""
import argparse
from datetime import datetime, timezone
import json
from pathlib import Path

import httpx

from evaluation.history_replay.replay import append, ask, read, upload


def main():
    parser=argparse.ArgumentParser()
    for label in ("run","release","overlap","output"):
        parser.add_argument(label,type=Path)
    parser.add_argument("--endpoint",required=True)
    args=parser.parse_args()
    cases=read(args.run/"cases.json")
    sheets=read(args.run/"sheets.json")
    flagged=read(args.overlap)
    wanted=set(flagged["keys"])
    selected=[case for case in cases if case["key"] in wanted]
    if len(selected)!=len(wanted):
        raise ValueError("A flagged condition is absent from the sealed run")
    answers={item["key"]:item for item in map(json.loads,(args.run/"responses.jsonl").read_bytes().splitlines())}
    previous=[json.loads(s) for s in args.output.read_bytes().splitlines()] if args.output.exists() else []
    completed={v["key"] for v in previous}
    if len(completed)!=len(previous) or not completed<=wanted:
        raise ValueError("Unexpected prior timing observation")
    with httpx.Client(base_url=args.endpoint,timeout=130,trust_env=False) as client:
        build=client.get("/api/health").raise_for_status().json()["build"]
        for case in selected:
            key=case["key"]
            if answers[key]["build"]!=build:raise ValueError("The serving revision changed")
            if key in completed:continue
            fx=case["fixture"]
            ticket=upload(client,args.release,sheets[fx],args.run)[0] if fx else None
            record={k:case[k] for k in ("id","key","question","fixture","primer")}
            anchor=""
            if case["primer"]:
                record["prior"]=ask(client,case["primer"],ticket)
                if not record["prior"]["done"]:raise RuntimeError("The required prior turn failed")
                anchor=record["prior"]["followup_anchor"]
            result=ask(client,case["question"],ticket,anchor)
            append(args.output,{**record,**result,"build":build,"purpose":"latency_only",
                                "recorded_utc":datetime.now(timezone.utc).isoformat()})
    print("Recorded separate serial timing observations for",len(selected),"flagged cases")


if __name__=="__main__":
    main()
