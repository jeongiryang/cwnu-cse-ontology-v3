"""Recheck reported student questions through the actual public chat transport after a rollout."""
import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import re
import unicodedata

import httpx

from evaluation.history_replay.replay import append, ask
from evaluation.public_demo.cloudflare_transport import StudentTransport, quick_origin


def compact(text):
    return re.sub(r"[\s*_·()]", "", unicodedata.normalize("NFKC",text).casefold())


def inspect(row, kind, reference):
    text=compact(row["answer"])
    if kind=="list":
        check=reference["졸업과목목록"]
        return (all(compact(title) in text for title in check["전공필수명"])
                and "0학점" in text and "교양" in text and "전공선택" in text and "대학생활의설계" in text)
    if kind=="course":
        credits=reference["대학생활의설계"]["학점"]
        return bool(re.search(rf"(?<![\d.]){credits}(?:\.0+)?학점|학점은{credits}(?:입니다|이에요)",text))
    if kind=="waiver":
        g=reference["대학영어면제"]["교양"];t=reference["대학영어면제"]["졸업총학점"]
        if not {"general_total_credits","graduation_total_credits"}<=set(row.get("fields") or ()):return False
        correct=lambda value:rf"(?<!\d){value}(?:\.0+)?(?:학점|점)"
        both=(g[2]==t[2] and re.search(r"교양.{0,15}총학점.{0,12}(?:모두|각각|둘다|각|도)?"+correct(g[2])+r".{0,5}부족",text))
        each=(re.search(r"교양.{0,50}?"+correct(g[2])+r".{0,8}?부족|교양.{0,35}?부족.{0,5}?"+correct(g[2]),text)
              and re.search(r"총학점.{0,50}?"+correct(t[2])+r".{0,8}?부족|총학점.{0,35}?부족.{0,5}?"+correct(t[2]),text))
        wrong=re.search(r"총학점.{0,30}(?:부족(?:학점|분)?(?:은|이)?0학점|(?<![\d.])0학점부족)",text)
        return bool((both or each) and not wrong)
    raise ValueError("Unknown observed condition")


def check(url,build,source,out):
    first=[json.loads(l) for l in (source/"original-room-a.jsonl").read_bytes().splitlines()]
    second=[json.loads(l) for l in (source/"original-room-b.jsonl").read_bytes().splitlines()]
    reference=json.loads((source/"source-rubric.json").read_bytes())["판정기준"]
    origin=quick_origin(url)
    transport=StudentTransport(origin) if origin else None
    out.mkdir(parents=True,exist_ok=True)
    with httpx.Client(base_url=url,transport=transport,trust_env=False,timeout=55) as client:
        if client.get("/api/health").raise_for_status().json()["build"]!=build:
            raise ValueError("Wrong public build")
        room=None
        # The public question and its predecessor are kept together. The waiver is sent in a separate room.
        for entry,kind,reset in [(second[0],"list",True),(second[1],"major",False),(second[2],"course",False),(first[0],"waiver",True)]:
            if reset:room=None
            row={"id":entry["id"],"key":entry["id"],"question":entry["question"],"build":build,"environment":"public",
                 "recorded_utc":datetime.now(timezone.utc).isoformat()}
            reply=ask(client,row["question"],room_mode=True,room_id=room)
            room=reply.pop("_room")
            correct=inspect(reply,kind,reference) if kind!="major" else all(compact(n) in compact(reply["answer"]) for n in reference["졸업과목목록"]["전공필수명"])
            verified=(correct and reply["done"] and reply["first_s"] is not None and reply["done_s"] is not None
                      and (reply.get("writer") or {}).get("source")=="model_stream")
            append(out/"responses.jsonl",{**row,**reply,"passed":bool(verified)})
            if not verified:raise ValueError("Public course regression for "+entry["id"])


if __name__=="__main__":
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument("url");ap.add_argument("build");ap.add_argument("source",type=Path);ap.add_argument("out",type=Path)
    args=ap.parse_args()
    check(args.url,args.build,args.source,args.out)
