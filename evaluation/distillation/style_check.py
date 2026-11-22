"""Check how the running app displays each adopted training answer."""
import argparse
import hashlib
import json
import re
from urllib.request import Request, urlopen

from .collect import ROOT, OUT, read


def displayed(url, question):
    request = Request(url.rstrip("/") + "/api/chat",
                      data=json.dumps({"question": question}, ensure_ascii=False).encode(),
                      headers={"Content-Type": "application/json"})
    parts = []
    event = ""
    trace = {}
    with urlopen(request, timeout=85) as reply:
        for line in reply:
            line = line.decode("utf8").strip()
            if line.startswith("event:"):
                event = line[6:].strip()
            if not line.startswith("data:"):
                continue
            payload = json.loads(line[5:].strip())
            if event == "delta":
                parts.append(payload["text"])
            elif event == "done":
                trace = payload["trace"]
            elif event == "error":
                raise RuntimeError(str(payload.get("type")))
    return "".join(parts), trace


def main(url):
    raw = {d["id"]: d["text"] for d in map(json.loads, (OUT / "teacher.jsonl").read_text(encoding="utf8").splitlines())}
    rows = []
    for example in read(ROOT / "data/distilled-evidence.json"):
        key = example["id"]
        text, trace = displayed(url, example["question"])
        teacher = raw[key]
        suffix = text[len(teacher):]
        identical = text.startswith(teacher) and bool(re.fullmatch(r"(?:\s*\[(?:발췌 \d+쪽|조교 인터뷰)\])*\s*", suffix))
        rows.append({"id": key, "teacher_characters": len(teacher), "displayed_characters": len(text),
                     "teacher_sha256": hashlib.sha256(teacher.encode()).hexdigest(),
                     "displayed_sha256": hashlib.sha256(text.encode()).hexdigest(),
                     "teacher_body_identical": identical, "routes": trace.get("routes", [])})
    (OUT / "style-identity.json").write_text(json.dumps(rows, ensure_ascii=False, indent=2)+"\n", encoding="utf8", newline="\n")
    print(f"{sum(r['teacher_body_identical'] for r in rows)}/{len(rows)} teacher bodies preserved")


if __name__ == "__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("url")
    main(parser.parse_args().url)
