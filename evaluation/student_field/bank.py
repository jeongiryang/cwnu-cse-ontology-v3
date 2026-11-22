"""Student decisions with independent PDF-derived answer keys. No application imports."""
from collections import Counter, defaultdict
import gzip
import hashlib
import itertools
import json
from pathlib import Path
import random
import re
import unicodedata

from .teacher import ROOT, HERE, OUT, read, save


def norm(s):
    return re.sub("[^가-힣a-z0-9]", "", unicodedata.normalize("NFKC", str(s)).lower())


def terms(q):
    s=norm(q)
    return {s[i:i+3] for i in range(len(s)-2)}


def particle(s, pair):
    end=s[-1]
    closed=(ord(end)-ord("가"))%28!=0 if "가"<=end<="힣" else end in "013678"
    return s+pair[0 if closed else 1]


def name(r):
    return r["course_name"]


def named(r):
    return f"『{name(r)}』"


def alternatives(rs):
    return ", ".join(named(r) for r in rs)


def code_or_name(r):
    return [name(r),r["course_code"]]


def amount(value,unit):
    return dict(value=value,unit=unit)


def choice(correct,others=()):
    return dict(choose=[code_or_name(correct)],others=[code_or_name(r) for r in others])


def simple(text):
    return dict(concepts=[text if isinstance(text,list) else [text]])


class Bank:
    def __init__(self, seed, prefix, exclude=()):
        self.r=random.Random(seed)
        self.prefix=prefix
        self.items=[]
        self.keys=set()
        self.used_pairs=set()
        self.nodes=[n["properties"] for n in json.loads(gzip.decompress((ROOT/"data/curriculum.json.gz").read_bytes()))["nodes"]]
        self.by=defaultdict(list)
        for row in self.nodes:self.by[row.get("kind")].append(row)
        offerings=self.by["CourseOffering"]
        codes=Counter(c["course_code"] for c in offerings)
        names=Counter(norm(name(c)) for c in offerings)
        self.courses=[c for c in offerings if codes[c["course_code"]]==1 and names[norm(name(c))]==1 and len(norm(name(c)))>=2]
        self.ordinary=[c for c in self.courses if c["practical_hours"] is not None and c["credits"]>0]
        self.balance=[c for c in self.ordinary if c["category"]=="균형교양"]
        self.tracks=self.by["CurriculumTrack"]
        self.roads=[r for r in self.by["RoadmapPlacement"] if r.get("placement_kind")=="course"]
        self.by_name={norm(name(r)):r for r in self.courses}
        self.old=[]
        for p in [ROOT/"evaluation/questions.json",ROOT/"evaluation/benchmark630/cases.json",ROOT/"evaluation/structured27/independent.json",
                  ROOT/"evaluation/policy_compare/holdout.json",ROOT/"data/distilled-evidence.json",
                  *(ROOT/"evaluation/distillation"/f for f in ("holdout.json","blind.json","final6.json","regulation-prompts.json")),
                  *(ROOT/"evaluation/common_retest"/f for f in ("fresh.json","sealed.json","independent.json","confirmation.json","unseen.json")),
                  ROOT/"reports/distillation/requests.json",HERE/"teacher-questions.json",*exclude]:
            for q in read(p):
                self.old.append(q["question"])
                refs=q.get("source_ids",[])
                ids=tuple(sorted(r for r in refs if r.endswith(":offering")))
                if len(ids)>=2:self.used_pairs.add(ids)
                if "signature" in q:self.keys.add(q["signature"])
        self.old=list(dict.fromkeys(self.old))
        self.avoid={norm(q) for q in self.old}
        self.oldsets=[terms(q) for q in self.old]

    def pick(self, pool, predicate, size=2):
        for _ in range(7000):
            rs=self.r.sample(pool,size)
            refs=tuple(sorted(r["id"] for r in rs))
            if refs not in self.used_pairs and predicate(*rs):
                self.used_pairs.add(refs)
                return rs
        raise ValueError("Could not find distinct source combination")

    def add(self, group, op, text, gold, rows, answer=None, *, facts=None, fixture=None, source=None, context=()):
        def natural(match):
            token,post=match.groups()
            plain=token[1:-1].rstrip(")ⅠⅡⅢ ")
            last=plain[-1] if plain else token[-2]
            closed=(ord(last)-ord("가"))%28!=0 if "가"<=last<="힣" else last in "013678"
            opts={"은":"은는","는":"은는","이":"이가","가":"이가","을":"을를","를":"을를","과":"과와","와":"과와"}
            if post in ("로","으로"):
                tail="으로" if closed and (ord(last)-ord("가"))%28!=8 else "로"
            else:tail=opts[post][0 if closed else 1]
            return token+tail
        text=re.sub(r"(『[^』]+』)(으로|로|[은는이가을를과와])",natural,text)
        refs=list(dict.fromkeys(r["id"] for r in rows))
        sig=op+"/"+"/".join(sorted(refs)+list(map(str,context)))
        if sig in self.keys or norm(text) in self.avoid:raise ValueError((sig,text))
        self.keys.add(sig);self.avoid.add(norm(text))
        q=dict(group=group,operation=op,question=text,gold=gold,source_ids=refs,pages=sorted({r["excerpt_page"] for r in rows}),
               signature=sig,answer=answer or {})
        if fixture:q["fixture"]=fixture
        if source:q["source"]=source
        if facts:q["check_fields"]=facts
        self.items.append(q)

    def finish(self,path,expected):
        assert len(self.items)==expected,(len(self.items),expected)
        self.r.shuffle(self.items)
        for i,q in enumerate(self.items,1):q["id"]=f"{self.prefix}-{i:03d}"
        save(path,self.items)
        matches=[]
        for q in self.items:
            v=terms(q["question"])
            score,i=max((len(v & u)/(len(v|u) or 1),i) for i,u in enumerate(self.oldsets))
            matches.append(dict(id=q["id"],similarity=round(score,3),nearest=self.old[i]))
        save(OUT/(self.prefix+"-novelty.json"),dict(compared_questions=len(self.old),operations=dict(Counter(q["operation"] for q in self.items)),
            groups=dict(Counter(q["group"] for q in self.items)),max_similarity=max(m["similarity"] for m in matches),
            items=matches,bank_sha256=hashlib.sha256(path.read_bytes()).hexdigest()))
        print(self.prefix,len(self.items),len(set(q["operation"] for q in self.items)),flush=True)
