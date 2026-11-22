"""Package only training-set demonstrations and their verified source facts."""
from .collect import ROOT,OUT,read
import json
import gzip
import re

def surface(ex, row):
    text=ex["answer"]
    keys=ex["fields"]
    if len(text)>230 or "\n" in text or text.count("입니다.")>1:
        return None
    for key in ("course_code","course_name"):
        text=text.replace(row[key],"{"+key+"}")
    for key in keys:
        if key in ("course_code","course_name"):continue
        value=row[key]
        if key=="offering_terms" and all(str(t).isdigit() for t in value):
            pattern=r"\s*[,·]\s*".join(map(str,value))+r"(?=\s*학기)"
        elif isinstance(value,int):
            unit="학점" if key=="credits" else "(?:시간|시수)"
            pattern=r"(?<!\d)"+str(value)+r"(?=\s*"+unit+")"
        elif isinstance(value,str):
            pattern=r"\s*".join(re.escape(c) for c in value if not c.isspace())
        else:return None
        text,n=re.subn(pattern,"{"+key+"}",text,count=1)
        if n!=1:return None
    if any("{"+k+"}" not in text for k in keys):return None
    residue=re.sub(r"\{\w+\}","",text)
    if re.search(r"[0-9A-Za-z]|하계|동계",residue):return None
    for key,labels in {"theory_hours":"이론","practical_hours":"실기|실습","credits":"학점","english_name":"영문|영어","offering_terms":"학기"}.items():
        if key not in keys and re.search(labels,residue):return None
    return text

def main():
    training=read(ROOT/"lab/distilled/artifact/training.json")
    allowed=set(training["train"])
    interviews={q["id"]:q for q in read(ROOT/"evaluation/questions.json") if "interview_answer" in q}
    graph={n["id"]:n["properties"] for n in json.load(gzip.open(ROOT/"data/curriculum.json.gz"))["nodes"]}
    compact=[]
    for ex in read(OUT/"verified.json"):
        if ex["id"] not in allowed:
            continue
        item={key:ex[key] for key in ("id","kind","question","answer","source_ids","fields")}
        if ex["kind"]=="catalog":
            item["template"]=surface(ex,graph[ex["source_ids"][0]])
        # An interview citation is a human source. Do not report it as a PDF page.
        item["interview_facts"]=[ex["answer"]] if ex["kind"]=="ta" and any(k in interviews for k in ex["source_ids"]) else []
        compact.append(item)
    (ROOT/"data/distilled-evidence.json").write_text(json.dumps(compact,ensure_ascii=False,indent=2)+"\n",encoding="utf8",newline="\n")

if __name__=="__main__":main()
