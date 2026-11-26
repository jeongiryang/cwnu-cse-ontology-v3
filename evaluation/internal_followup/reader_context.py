"""Supply both readers the actual earlier messages without changing a captured response."""
from hashlib import sha256
import json
from pathlib import Path
import sys


def prepare(directory):
    original=(directory/"responses.jsonl").read_bytes()
    seal=json.loads((directory/"capture-seal.json").read_bytes())
    if sha256(original).hexdigest()!=seal["sha256"]:raise ValueError("Changed original stream")
    previous={};prepared=[]
    for line in original.splitlines():
        row=json.loads(line)
        dialogue=[]
        keys=row.get("prior_keys",[])
        for index,key in enumerate(keys):
            earlier=previous[key]
            if (any(earlier.get(k)!=row.get(k) for k in ("scenario","fixture","build"))
                    or earlier.get("prior_keys",[])!=keys[:index]):
                raise ValueError("Reader context crosses rooms or files")
            dialogue.append({"질문":earlier["question"],"실제 답변":earlier["answer"]})
        if not dialogue and row.get("prior"):
            dialogue.append({"질문":row["primer"],"실제 답변":row["prior"]["answer"]})
        packet={**row,"primer":dialogue if dialogue else row["primer"]}
        prepared.append(json.dumps(packet,ensure_ascii=False,separators=(",",":")))
        if row["key"] in previous:raise ValueError("Duplicate conversation turn")
        previous[row["key"]]=row
    if len(prepared)!=seal["rows"]:raise ValueError("Reader packet count mismatch")
    result=("\n".join(prepared)+"\n").encode()
    path=directory/"context-reader-inputs.jsonl"
    if path.exists():
        if path.read_bytes()!=result:raise ValueError("Different conversation supplied to readers")
    elif any(directory.glob("reader*.jsonl")):
        raise ValueError("Previously graded with another context packet")
    else:
        temp=path.with_suffix(".pending");temp.write_bytes(result);temp.replace(path)
    return path


if __name__=="__main__":print(prepare(Path(sys.argv[1])))
