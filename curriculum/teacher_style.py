"""Fill only source-anchored slots in a verified teacher's surface form."""
from functools import lru_cache
from pathlib import Path
import json
import re

@lru_cache(maxsize=1)
def library():
    path=Path(__file__).resolve().parents[1]/"data/distilled-evidence.json"
    if not path.is_file():return []
    return json.loads(path.read_text(encoding="utf8"))

def exact_example(question):
    words=" ".join(question.split())
    return next((r for r in library() if " ".join(r["question"].split())==words),None)

def render_style(row,keys,plan):
    pool=[r for r in library() if r.get("template") and set(r["fields"])==set(keys)]
    if not pool:return None
    # Prefer examples whose field order matches the user's requested projection.
    example=next((e for e in pool if e["fields"]==keys),pool[0])
    values={k:str(row.get(k,"")) for k in (*keys,"course_code","course_name")}
    if "offering_terms" in keys:
        terms=row.get("offering_terms",[])
        if not terms or not all(str(t).isdigit() for t in terms):return None
        values["offering_terms"]=", ".join(map(str,terms))
    if any(row.get(k) is None for k in keys):return None
    text=example["template"]
    def fill(match):
        key=match[1];value=values[key];particle=match[2] or ""
        if particle and value:
            last=value.rstrip()[-1]
            if "가"<=last<="힣":final=(ord(last)-ord("가"))%28!=0
            elif last.isascii() and last.isdigit():final=last in "013678"
            else:return value+particle
            pair=next(chars for chars in ("은는","이가","을를","과와") if particle in chars)
            particle=pair[0 if final else 1]
        return value+particle
    return re.sub(r"\{(\w+)\}([은는가을를과와]|이(?!며|고|다|라|었|니))?",fill,text),example["id"]
