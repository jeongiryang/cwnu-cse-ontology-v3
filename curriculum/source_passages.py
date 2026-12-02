"""Retrieve short passages from the stored handbook when a printed row spans a layout break."""
from collections import Counter, defaultdict
from math import log1p
import re
import unicodedata

from .query_trace import run
from .university_graph import DOC


READ_PASSAGES = """UNWIND $hits AS h
MATCH (doc:UniversityDoc {id:$edition})-[:HAS_CHAPTER]->(:UniversityChapter)-[:HAS_PAGE]->(p:UniversityPage {physical:h.page})
RETURN p.id AS id, p.physical AS page, h.start AS start, h.end AS end,
       substring(p.text,h.start,h.end-h.start) AS passage ORDER BY h.rank"""


def words(text):
    return re.findall(r"[가-힣]+|[a-z]+[0-9]*|[0-9]+", unicodedata.normalize("NFKC", text).lower())


def features(text):
    return {word[i:i+n] for word in words(text) for n in range(2,min(len(word),5)+1)
            for i in range(len(word)-n+1)}


class SourcePassages:
    def __init__(self, pages, scopes=()):
        self.lines = {}
        self.index = defaultdict(lambda: defaultdict(list))
        self.page_lines = {}
        self.counts = Counter()
        self.before_heading = {}
        headings=defaultdict(set)
        for scope in scopes:
            headings[(scope["chapter"],scope["start"])].add("".join(words(scope["title"])))
        for page,chapter,text in pages:
            lines = list(re.finditer(r"[^\n]+", text))
            self.page_lines[page] = [(m.start(),m.end()) for m in lines]
            headings_here=headings.get((chapter,page),set())
            starts=[n for n,m in enumerate(lines) if re.match(r"^\s*\d+[.)]\s*",m[0]) and
                    "".join(words(re.sub(r"^\s*\d+[.)]\s*","",m[0]))) in headings_here]
            if starts and min(starts)>2:
                self.before_heading[(chapter,page)]=min(starts)
            for n,line in enumerate(lines):
                body = line[0].strip()
                if len(body)<3 or "․․" in body or len(body)>750:
                    continue
                key = (page,n)
                self.lines[key] = body
                self.counts[chapter] += 1
                for term in features(body):
                    self.index[chapter][term].append(key)

    def search(self, chapter, question, ranges=(), limit=3, known=""):
        index = self.index.get(chapter,{})
        scores = Counter()
        terms = features(question)
        quoted = [m.group(1) for m in re.finditer(r"[‘'『「“]([^’'』」”]{2,30})[’'』」”]",question)]
        continued={b+1:self.before_heading[chapter,b+1] for a,b in ranges
                   if (chapter,b+1) in self.before_heading and not any(x<=b+1<=y for x,y in ranges)}
        covered = features(known)
        for term in sorted(terms):
            keys = index.get(term,())
            if keys:
                weight = (len(term)-1)**2 * log1p(self.counts[chapter]/len(keys))
                if term in covered:
                    weight *= .25
                for key in keys:
                    if not ranges or any(a<=key[0]<=b for a,b in ranges) or key[1]<continued.get(key[0],0):
                        scores[key] += weight
        for key in scores:
            if any(word in self.lines[key] for word in quoted):
                scores[key] *= 2
        hits = []
        for (page,line),score in sorted(scores.items(),key=lambda pair:(-pair[1],pair[0])):
            if not hits:
                best_score = score
            if score < best_score*.16 or score < 8:
                break
            if any(p==page and abs(n-line)<=3 for p,n in hits):
                continue
            hits.append((page,line))
            if len(hits)==limit:
                break
        # Notes qualify the associated source table and can sit several rows below it.
        # Match their local heading, then include the actual following provision.
        if hits:
            pages={p for p,_ in hits}
            notes=[(score,key) for key,score in scores.items()
                   if key[0] in pages and self.lines[key].startswith("※")
                   and not any(p==key[0] and abs(n-key[1])<=2 for p,n in hits)]
            for _,key in sorted(notes,key=lambda pair:(-pair[0],pair[1]))[:2]:
                hits.append(key)
        windows = []
        for rank,(page,line) in enumerate(hits):
            positions = self.page_lines[page]
            start = positions[max(0,line-1)][0]
            end = positions[min(continued.get(page,len(positions))-1,line+3)][1]
            windows.append({"page":page,"start":start,"end":end,"rank":rank})
        return windows


def read_source_passages(session, hits):
    rows = list(run(session,READ_PASSAGES,hits=hits,edition=DOC))
    return ([{"PDF면":r["page"],"원문":r["passage"]} for r in rows],
            [{"id":r["id"],"page":r["page"],"start":r["start"],"end":r["end"],"text":r["passage"]} for r in rows])
