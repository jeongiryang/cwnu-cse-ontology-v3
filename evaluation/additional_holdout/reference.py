"""Original-page references and duplicate controls for the second independent student cohort."""
from bisect import bisect_right
from collections import defaultdict
from contextlib import closing
import ctypes
import gzip
import hashlib
import json
from pathlib import Path
import random
import re
import sqlite3
import unicodedata

from evaluation.audit_split.source_bank import norm

ROOT = Path(__file__).resolve().parents[2]
OUT = Path(__file__).resolve().parent
SEED = 261124905
RNG = random.Random(SEED)


def compact(s):
    return "".join(unicodedata.normalize("NFKC", str(s)).split())


def write(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf8", newline="\n")


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def prior_inputs(database):
    prior = set()
    with gzip.open(ROOT / "reports/history-replay/manifest.json.gz", "rt", encoding="utf8") as f:
        groups = [json.load(f)]
    for folder in ("university", "audit_split"):
        groups.append(json.loads((ROOT / "evaluation" / folder / "cases.json").read_bytes()))
    for group in groups:
        prior.update(q for x in group for q in (x["question"], x.get("primer")) if q)
    with closing(sqlite3.connect(database.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        for q, primer in db.execute("SELECT DISTINCT question,primer FROM attempts"):
            prior.update(v for v in (q, primer) if v)
        archived_attempts = db.execute("SELECT COUNT(*) FROM attempts").fetchone()[0]
    return {norm(q) for q in prior if norm(q)}, archived_attempts


class Source:
    def __init__(self):
        with gzip.open(ROOT / "data/university-2026.jsonl.gz", "rt", encoding="utf8") as f:
            self.pages = {p["page"]: p for line in f if (p := json.loads(line))}
        departments = {}
        for n in (4, 5, 6):
            for line in self.pages[n]["text"].splitlines():
                if line.startswith("05/"):
                    break
                found = re.match(r"^(.*?)[·․]{2,}\s*(\d+)\s*$", line)
                if found and not line.startswith(("▬", "▣")):
                    start = int(found[2]) + 8
                    if 78 <= start < 472:
                        departments[start] = found[1].strip()
        self.starts = sorted(departments)
        self.names = departments
        self.tables = {}
        for n, page in self.pages.items():
            for j, table in enumerate(page["tables"]):
                self.tables[n,j] = {(r,c): (end_r,end_c,value) for r,c,end_r,end_c,value in table["cells"]}

    def department(self, n):
        return self.names[self.starts[bisect_right(self.starts, n)-1]]

    def value(self, ref):
        n,j,r,c = ref
        return self.tables[n,j][r,c][2]

    def verify(self, refs, text_anchors):
        """Read original PDF glyphs inside each used cell with a second PDF engine."""
        import pypdfium2 as pdf
        import pypdfium2.raw as raw
        groups = defaultdict(set)
        for n,j,r,c in refs:
            groups[n].add((j,r,c))
        x0, y0 = ctypes.c_double(), ctypes.c_double()
        errors = []
        def in_reading_order(chars):
            lines = []
            for baseline,x,ch in sorted(chars, reverse=True):
                if not lines or lines[-1][0] - baseline > 1.8:
                    lines.append((baseline, []))
                lines[-1][1].append((x,ch))
            return "".join(ch for _,line in lines for x,ch in sorted(line))
        with pdf.PdfDocument(str(ROOT / "sources/curriculum-2026-full.pdf")) as doc:
            for n in sorted(set(groups) | set(text_anchors)):
                page = doc[n-1]
                text_page = page.get_textpage()
                height = page.get_height()
                flat = norm(text_page.get_text_bounded()) if n in text_anchors else ""
                glyphs = []
                for i in range(text_page.count_chars()):
                    ch = chr(raw.FPDFText_GetUnicode(text_page.raw, i))
                    if ch.isspace() or ch == "\x00":
                        continue
                    l,b,r,t = text_page.get_charbox(i)
                    raw.FPDFText_GetCharOrigin(text_page.raw,i,ctypes.byref(x0),ctypes.byref(y0))
                    glyphs.append(((l+r)/2, height-(b+t)/2, y0.value, ch))
                text_page.close()
                page.close()
                if n in text_anchors:
                    visual = norm(in_reading_order((base,x,ch) for x,y,base,ch in glyphs))
                    for anchor in text_anchors[n]:
                        if norm(anchor) not in visual and norm(anchor) not in flat:
                            errors.append((n, "본문", anchor))
                for j,r,c in groups[n]:
                    table = self.pages[n]["tables"][j]
                    end_r,end_c,expected = self.tables[n,j][r,c]
                    left,right = table["x"][c],table["x"][end_c]
                    top,bottom = table["y"][r],table["y"][end_r]
                    actual = in_reading_order((baseline,x,ch) for x,y,baseline,ch in glyphs
                                              if left <= x < right and top <= y < bottom)
                    if compact(actual) != compact(expected):
                        errors.append((n,j,r,c,expected,actual))
        return errors


class Bank:
    def __init__(self, previous):
        self.previous = previous
        self.text = "\n".join(sorted(previous))
        self.seen = set()
        self.facts = set()
        self.cases = []
        self.anchors = defaultdict(set)

    def add(self, group, condition, q, expected, cells=(), pages=(), anchors=(), primer="", fixture=None):
        normalized = norm(q)
        case_fact = json.dumps(condition, ensure_ascii=False)
        if normalized in self.previous or normalized in self.seen or case_fact in self.facts:
            raise ValueError(("Repeated condition", q, condition))
        self.seen.add(normalized)
        self.facts.add(case_fact)
        for n, anchor in anchors:
            self.anchors[n].add(anchor)
        evidence_pages = sorted(set(pages) | {x[0] for x in cells} | {n for n,_ in anchors})
        key = hashlib.sha256("\0".join((q, fixture or "", primer)).encode()).hexdigest()[:20]
        self.cases.append(dict(key=key, question=q, expected=expected, fixture=fixture, primer=primer,
                               category=group, pages=evidence_pages, source_key=condition,
                               cells=sorted(set(tuple(ref) for ref in cells)),
                               page_anchors=list(anchors)))
