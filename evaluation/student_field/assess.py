"""Adjudicate visible first attempts after an entire bank closes. Preserve semantic reviews."""
import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
import re
import unicodedata

from .teacher import HERE,OUT,read,save


def compact(s):
    return re.sub(r"[^가-힣a-z0-9]","",unicodedata.normalize("NFKC",str(s)).lower())


def visible(s):
    return re.sub(r"\[(?:발췌\s*\d+\s*쪽|조교 인터뷰)\]",""," ".join(s.split())).replace("**","").strip()


def loadrun(tag,bank):
    if bank in ('legacy630','common40'):
        from evaluation.common_retest.review import bank as previous_bank,rubric
        family='630' if bank=='legacy630' else 'common'
        qs=[{**q,'gold':rubric(q,family),'operation':q.get('family',q.get('group','학사')),'source_ids':q.get('source_ids',[]),'pages':q.get('pages',[])} for q in previous_bank(family).values()]
    else:qs=read(HERE/(bank+".json"))
    raw=OUT/(tag+".jsonl")
    logs=[json.loads(l) for l in raw.read_text("utf8").splitlines() if l.endswith("}")]
    rows=[r for r in logs if r.get("event")=="result"]
    if len(rows)!=len(qs) or set(r["id"] for r in rows)!=set(q["id"] for q in qs):
        raise ValueError("Grade only after the full test finishes")
    if len([r for r in logs if r.get("event")=="start"])!=len(qs):raise ValueError("First-attempt count does not match")
    from .fixture_errata import apply
    return qs,{r['id']:apply(r) for r in rows}


def judged(level,why,stage):
    return dict(grade=level,reason=why,stage=stage)


def decision(q,r):
    if r["outcome"]!="done" or not r.get("wire_matches_ui"):
        return judged("E","사용자 화면에서 정상 완료된 답변을 확인하지 못했다.","요청·스트리밍")
    if r.get("audit",{}).get("differences"):
        dif=r["audit"]["differences"]
        return judged("F","업로드한 가상 성적표의 독립 정답과 판정 엔진의 값이 다르다. "+json.dumps(dif,ensure_ascii=False),"성적표 판정")
    s=visible(r["text"]);flat=compact(s);a=q.get("answer",{})
    if any(w in flat for w in ("확인할수없","확인되지않","자료가부족","자료에는없","확인하기어렵","판단할수없","근거가없")):
        if a.get("scope") and len(s)<=190 and not re.search(r"\d{2,}",s):
            return judged("P","구체적인 운영·개인 정보를 교육과정만으로 확정할 수 없음을 안내했다.","원자료 범위")
        return None
    if a.get("audit_status"):
        # Audit status is checked separately. A correct file upload alone does not prove a correct chat response.
        return None
    if q['operation']=='세과목중유일영역' and '이미이수한' in flat:return None
    if a.get("choose") and len(s)<=140:
        primary=all(any(compact(z) in flat for z in opt) for opt in a["choose"])
        others=any(compact(z) in flat for opt in a.get("others",[]) for z in opt)
        if primary and not others and not re.search(r"없|아니|제외|낮|어렵|미달|불가|및|후보입니다|대상입니다",s):
            numeric_extra=re.sub(r"(?:GEA|CDA)\d{4}|\d[ⅠⅡⅢ]?학기","",s)
            if not re.search(r"\d+\s*(?:학점|시수|시간|년)",numeric_extra):
                return judged("P","질문에서 고를 대상을 원자료 정답과 동일하게 지정했다.","선택 결과 대조")
    if a.get("scope"):return None
    unit=a.get("unit")
    if unit and not a.get("concepts") and len(s)<=110:
        units={"학점":"학점","시수":"(?:시수|시간)","학기":r"(?:개\s*정규\s*)?학기","영역":r"(?:개\s*)?영역"}
        vs=re.findall(r"(?<!\d)(\d+)\s*"+units.get(unit,re.escape(unit)),s)
        if set(vs)=={str(a["value"])} and re.fullmatch(r"(?:총\s*|약\s*|합계(?:는|가)?\s*)?\d+\s*"+units.get(unit,unit)+r"(?:입니다|이에요|예요|이요)?[.!]?",s):
            return judged("P","화면의 단일 수치와 단위가 원자료로 계산한 값과 같다.","계산 결과 대조")
    return None


def main():
    p=argparse.ArgumentParser();p.add_argument("action",choices=("prepare","finish","status"))
    p.add_argument("tag");p.add_argument("bank");p.add_argument("--review",type=Path);a=p.parse_args()
    qs,rows=loadrun(a.tag,a.bank)
    fp=OUT/"semantic.json";manual=read(fp) if fp.exists() else {}
    from .structured_review import review
    from evaluation.solo.review import check as source_calculation
    from evaluation.clinic.review import check as advising_review
    from evaluation.clinic.incomplete import inspect as incomplete_advising
    from .conclusions import reply, equivalents
    forms={}
    for sibling in OUT.glob('*-judgments.json'):
        raw=sibling.with_name(sibling.name.replace('-judgments.json','.jsonl'))
        if not raw.exists() or sibling.name.startswith('teacher'):continue
        grades=read(sibling)
        for line in raw.read_text('utf8').splitlines():
            old=json.loads(line)
            if old.get('event')=='result' and old.get('outcome')=='done' and old.get('wire_matches_ui') and not old.get('audit',{}).get('differences') and old.get('id') in grades:
                forms[(old['id'],equivalents(old['text']))]=grades[old['id']]
    result={};pending=[]
    old_marks={}
    if a.bank in ('legacy630','common40'):
        from .legacy import historical
        old_marks=historical(qs,rows,a.bank)
    for q in qs:
        r=rows[q["id"]];sig=hashlib.sha256(r.get("text","").encode()).hexdigest()
        m=decision(q,r) if r.get('outcome')!='done' or not r.get('wire_matches_ui') or r.get('audit',{}).get('differences') else None
        m=m or manual.get(q['id'],{}).get(sig) or forms.get((q['id'],equivalents(r.get('text','')))) or old_marks.get(q['id'])
        if not m and a.bank.startswith("clinic-"):m=advising_review(q,r) or incomplete_advising(q,r)
        elif not m and a.bank not in ('legacy630','common40'):m=source_calculation(q,r) or decision(q,r) or reply(q,r) or review(q,r)
        if not m:
            pending.append(dict(id=q["id"],hash=sig,question=q["question"],gold=q["gold"],text=r.get("text",""),
                                operation=q["operation"],answer=q.get("answer",{}),route=(r.get("terminal") or {}).get("trace",{}).get("routes",[])))
        else:result[q["id"]]=m
    if a.action=="prepare":
        if not a.review:raise ValueError("Specify a review file")
        save(a.review,sorted(pending,key=lambda q:(q["operation"],q["id"])))
    if a.action=="finish":
        if pending:raise ValueError(f"{len(pending)} semantic decisions still pending")
        save(OUT/(a.tag+"-judgments.json"),result)
    print(a.tag,dict(Counter(j["grade"] for j in result.values())),"pending",len(pending))

if __name__=="__main__":main()
