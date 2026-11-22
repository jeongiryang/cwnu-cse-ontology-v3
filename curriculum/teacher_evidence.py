"""Retrieve source-backed demonstrations from the student's training split."""
from functools import lru_cache
import math

from .retrieval import terms
from .teacher_style import library

@lru_cache(maxsize=1)
def examples():
    return [(r,terms(r["question"])) for r in library()]

def supporting_example(question,plan):
    if not plan or plan.get("kind")=="unknown":return None
    query=terms(question)
    ranked=[]
    for row,words in examples():
        score=sum(min(query[t],n) for t,n in words.items())/math.sqrt(max(1,sum(query.values())*sum(words.values())))
        if row["kind"]==plan["kind"]:score*=1.23
        ranked.append((score,row))
    if not ranked:return None
    score,row=max(ranked,key=lambda v:v[0])
    if score<.24:return None
    return row
