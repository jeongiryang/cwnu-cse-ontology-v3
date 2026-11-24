"""Join score and teaching decisions without overwriting a captured reply."""
from functools import lru_cache
import re
from .qa_history import ROOT,lines,read


@lru_cache(maxsize=128)
def document(path):
    return read(path) if path.exists() else {}


@lru_cache(maxsize=1)
def early_repeat_decisions():
    path = ROOT / "reports/repeat-review.md"
    result = {}
    for section in re.split(r"^## ", path.read_text(encoding="utf8"), flags=re.M)[1:]:
        captures = re.findall(r"\]\(((?:control|roles)-c[14]-r[123]\.jsonl)\)", section)
        for line in section.splitlines():
            cells = [s.strip() for s in line.strip("|").split("|")]
            if len(cells) != 2 + len(captures) or not all(g in ("P","S","F","E","H") for g in cells[1:-1]):
                continue
            for file, grade in zip(captures, cells[1:-1], strict=True):
                result[file, cells[0]] = {"grade":grade, "reason":cells[-1], "method":"당시 반복 측정 표의 회차별 판정"}
    return result


@lru_cache(maxsize=1)
def demo_decisions():
    directory = ROOT/"reports/public-demo"
    by_answer = {}
    grades = {"정답":"P","부분정답":"S","오답":"F","사람 검토":"H"}
    for item in re.split(r"^### ", (directory/"items.md").read_text(encoding="utf8"), flags=re.M)[1:]:
        ident, separator, question = item.splitlines()[0].partition(" · ")
        if not separator:
            continue
        for status, answer in re.findall(r"^(?:첫 시도|최종 재검사) (.+?) ·[^\n]*\n\n((?:>[^\n]*(?:\n|$))+)", item, re.M):
            if status in grades:
                content = " ".join(line.removeprefix(">").strip() for line in answer.splitlines())
                key = (ident, question, " ".join(content.split()))
                old = by_answer.setdefault(key,grades[status])
                if old!=grades[status]:
                    raise ValueError("Conflicting documented public-demo decision for "+ident)
    return by_answer


@lru_cache(maxsize=8)
def source_lines(path):
    return dict(lines(path))


def demo_mark(entry, path):
    text=entry.get("answer")
    if not isinstance(text,str) or not entry.get("input"):
        return {}
    key=(entry["id"],entry["input"]," ".join(text.split()))
    if grade:=demo_decisions().get(key):
        return {"grade":grade,"reason":"당시 문항별 검토서의 질문·실제 답변과 일치한다.","method":"원답 대조"}
    if path.stem not in ("production-500","production-references","reference-checks"):
        return {}
    r=source_lines(path)[entry["line"]]
    if r.get("question")!=entry["input"] or r.get("answer")!=text or not r.get("done"):
        return {}
    if r.get("matched")=="source_oracle":
        return {"grade":"P","reason":"해당 실행이 원자료 판정식으로 응답을 확인했다.","method":"당시 원자료 검사"}
    if r.get("matched")=="matches_graded_answer":
        groups=("clinic-v2-dev","clinic-v2-blind")
    elif r.get("matches_graded_answer") is True:
        groups=("clinic-v2-630",)
    else:
        return {}
    prior=path.parent.parent/"student-field"
    matches=[m for group in groups if (m:=document(prior/(group+"-judgments.json")).get(entry["id"]))]
    if len(matches)!=1:
        raise ValueError("Cannot identify the previous graded student response "+entry["id"])
    return {**matches[0],"method":"검사 원기록에서 같은 답변을 확인한 종전 문항 판정"}


def decision(entry):
    p=ROOT/entry['source'];ident=entry['id'];tag=p.stem;area=p.parent
    if 'history-replay' in p.parts or 'grounded-writer' in p.parts:
        if ident.endswith('/file'):
            return document(area/'workbook-judgments.json').get(ident.removesuffix('/file'),{})
        return document(area/'judgments.json').get(entry.get('attempt_key'),{}) if not ident.endswith('/prior') else {}
    if ident.endswith('/prior') or ident.endswith('/file'):return {}
    if area==ROOT/"reports":
        if tag in ("roles-first","control-first","legacy-first"):
            mark=document(area/"meaning-review.json").get(tag.split("-")[0],{}).get(ident)
            if mark:
                return {"grade":mark if isinstance(mark,str) else mark[0],
                        "reason":"" if isinstance(mark,str) else mark[1],"method":"당시 최초 답변 의미 평가"}
        if re.fullmatch(r"(?:control|roles)-c[14]-r[123]",tag):
            return early_repeat_decisions().get((p.name,ident),{})
        if tag=="rc12-historical-professor":
            outcome=str(entry.get("outcome",""))
            if outcome.partition(".")[0]=="내용 통과 · 상태 통과":
                return {"grade":"P","reason":outcome,"method":"당시 내용·상태 판정"}
    if area.name=="public-demo":
        return demo_mark(entry,p)
    if "benchmark630" in p.parts:
        config=tag.split("-")[0]
        if tag.endswith("-panel"):
            return next((r for r in document(area/"repeat-judgments.json")
                         if r["configuration"]==config and r["id"]==ident and r["key"]==entry.get("attempt_key")),{})
        if tag.endswith("-single"):
            mark=document(area/"judgments.json").get(ident,{})
            return mark if area.name=="three-way" else mark.get(config,{})
    if area.name=='student-field' and tag.startswith('teacher'):
        key=(tag.rsplit('-',1)[-1].upper()+'-'+ident) if tag.startswith('teacher-personal') else ident
        rows=document(area/'teacher-review.json')
        r=next((r for r in rows if r['id']==key and r['answer_sha256']==entry.get('raw_answer_sha256')),None) if isinstance(rows,list) else None
        if r:
            training=document(ROOT/'lab/distilled/artifact/training.json')
            split=next((name for name in ('train','dev') if key in training.get(name,[])),None)
            return {'teacher_accepted':r['accept'],'reason':r['reason'],'fit_split':split,'references':r['source_ids']}
    if area.name=='distillation' and tag=='teacher':
        r=document(area/'teacher-review.json').get(ident,{})
        return {'teacher_accepted':r.get('accept'),'reason':r.get('reason')} if r and r.get('answer_sha256')==entry.get('raw_answer_sha256') else {}
    if area.name=="distillation":
        from .distillation.assess import capture,comparisons
        for release in (False,True):
            for name in comparisons(release):
                if capture(name,release)==tag:
                    marks=document(area/("release-judgments.json" if release else "judgments.json"))
                    return marks.get(name,{}).get(ident,{})
        return {}
    if area.name=='student-field':
        if mark:=document(area/(tag+'-judgments.json')).get(ident,{}):
            return mark
        digest=entry.get("raw_answer_sha256")
        stored=document(area/"semantic.json").get(ident,{}).get(digest)
        return {**stored,"answer_sha256":digest} if stored else {}
    if area.name=='performance':
        return document(area/(tag+'-judgments.json')).get(entry.get("attempt_key"),{})
    for name in ['verified-judgments.json','release-judgments.json','final-judgments.json','first-judgments.json','judgments.json']:
        g=document(area/name)
        if not isinstance(g,dict):continue
        row=g.get(tag,{}).get(ident,{})
        if row:return row
    return {}
