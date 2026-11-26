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
from evaluation.public_demo.workbook_answers import digest, grade_new_wording


def compact(text):
    return re.sub(r"[\s*_·()]", "", unicodedata.normalize("NFKC",text).casefold()).replace("데이타","데이터")


def credits(text, amount):
    literal = format(float(amount), "g")
    trailing_zeroes = "0*" if "." in literal else r"(?:\.0+)?"
    number = rf"(?<![\d.+-]){re.escape(literal)}{trailing_zeroes}(?!\d|\.\d)"
    if re.search(number + r"(?:학점|점)", text):
        return True
    # In Korean the unit can precede the value, as in '학점 합계는 21이며'.
    label = r"(?:학점(?:합계|총계|소계)?|(?:합계|총계|소계)학점)(?:은|는|이|가|[:=])?"
    ending = r"(?=$|[.,/，。]|입니다|이에요|예요|이며|이고|으로|로|이다|점)"
    return bool(re.search(label + number + ending, text))


def inspect(row, kind, reference):
    text=compact(row["answer"])
    if kind in ("list","major"):
        check=reference["졸업과목목록"]
        complete=(all(compact(title) in text for title in check["전공필수명"])
                  and credits(text,0) and credits(text,check["필수학점"]))
        if kind=="major":
            return complete
        return (complete and "교양" in text and bool(re.search("전공선택|전선",text))
                and "대학생활의설계" in text and bool(re.search("택[일1]|한과목|선택|골라",text)))
    if kind=="course":
        ref=reference["대학생활의설계"]
        pages=row.get("source_pages") or []
        bound=ref["원본PDF면"] in pages or bool(pages and ("대학생활의설계" in text or compact(ref["학수번호"]) in text))
        return bound and (credits(text,ref["학점"]) or bool(re.search(rf"학점은{ref['학점']}(?:입니다|이에요)",text)))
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


def check_archived_rooms(client,build,source,out):
    bank=source/"supplemental-observed-rooms.json"
    if not bank.is_file():return
    proof=json.loads((source/("clinical-qualification-"+build+".json")).read_bytes())
    notes=source/("extra-traffic-"+build)/"source-reviews.json"
    for file in (bank,notes):
        if proof["build"]!=build or not proof["passed"] or proof["evidence"].get(file.relative_to(source).as_posix())!=digest(file.read_bytes()):
            raise ValueError("Changed supplemental course or threshold evidence")
    approved={r["id"]:r for r in json.loads(notes.read_bytes())}
    out.mkdir(parents=True,exist_ok=True)
    cases=[];results={};changed=False
    for group in json.loads(bank.read_bytes()).values():
        room=None;prior=""
        for case in group:
            ident=case["request_id"];reference=approved[ident]
            if (reference["question"],reference["expected"],reference["grade"])!=(case["question"],case["expected"],"P"):
                raise ValueError("Unresolved supplemental course answer")
            stamp=datetime.now(timezone.utc).isoformat();reply=ask(client,case["question"],room_mode=True,room_id=room)
            next_room=reply.pop("_room")
            row={**reply,"build":build,"environment":"public","id":ident,"key":ident,"recorded_utc":stamp,"question":case["question"],"primer":prior or None,"fixture":None}
            append(out/"responses.jsonl",row)
            if not next_room or room and room!=next_room:raise ValueError("Public course conversation changed rooms")
            room=next_room
            if not row["done"] or row["first_s"] is None or row["done_s"] is None or (row.get("writer") or {}).get("source")!="model_stream":raise ValueError("Incomplete public course stream")
            cases.append({"id":ident,"key":ident,"question":row["question"],"expected":case["expected"],"primer":row["primer"],"fixture":None})
            checksum=digest(row["answer"].encode());changed |= checksum!=reference["answer_sha256"]
            results[ident]={"grade":"P","id":ident,"reason":"","method":"동일 조건의 원자료 판정","answer_sha256":checksum}
            prior=row["question"]+" / "+row["answer"]
    if set(results)!=set(approved) or not cases:raise ValueError("Incomplete supplemental course coverage")
    (out/"cases.json").write_text(json.dumps(cases,ensure_ascii=False),encoding="utf8")
    if changed:results=grade_new_wording(out)
    (out/"judgments.json").write_text(json.dumps(results,ensure_ascii=False),encoding="utf8")
    if set(results)!=set(approved) or any(r["grade"]!="P" for r in results.values()):raise ValueError("Public course answer differs from the source")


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
            correct=inspect(reply,kind,reference)
            verified=(correct and reply["done"] and reply["first_s"] is not None and reply["done_s"] is not None
                      and (reply.get("writer") or {}).get("source")=="model_stream")
            append(out/"responses.jsonl",{**row,**reply,"passed":bool(verified)})
            if not verified:raise ValueError("Public course regression for "+entry["id"])
        check_archived_rooms(client,build,source,out.parent/"public-extra-courses")


if __name__=="__main__":
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument("url");ap.add_argument("build");ap.add_argument("source",type=Path);ap.add_argument("out",type=Path)
    args=ap.parse_args()
    check(args.url,args.build,args.source,args.out)
