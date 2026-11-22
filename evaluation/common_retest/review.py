"""Grade visible first answers only after collection closes. Unknown paraphrases go to semantic review."""
from collections import Counter, defaultdict
from functools import lru_cache
import argparse
import json
import re

from evaluation.distillation.assess import bank_for, body, fingerprint, initial, read, records, squeeze, verified_form
from evaluation.distillation.report import display_gold
from evaluation.policy_compare.review import FRESH as COMMON, OUT as PREV
from .measure import ROOT,OUT,BANKS

BASE_RUNS=[f"{r}-{suffix}" for r in ("baseline","candidate") for suffix in ("630","common","fresh","independent")]
FINAL_RUNS=[f"final-{suffix}" for suffix in ("630","common","fresh","independent","sealed")]+["baseline-sealed"]
RELEASE_RUNS=[f"release-{suffix}" for suffix in ("630","common","fresh","independent","sealed","confirmation")]+["baseline-confirmation"]
VERIFIED_RUNS=[f"verified-{suffix}" for suffix in BANKS]+["baseline-unseen"]
manual_path=OUT/"semantic-review.json"

def save(path,obj):
    path.write_text(json.dumps(obj,ensure_ascii=False,indent=2)+"\n",encoding="utf8",newline="\n")

@lru_cache(maxsize=None)
def bank(tag):
    if tag=="630":return bank_for(tag)
    if tag=="common":return COMMON
    return {q["id"]:q for q in read(ROOT/BANKS[tag][0])}

def rubric(q,tag):
    if tag=="630":return display_gold(q)
    if q.get("signature")=="안내/15":
        return "과학기술글쓰기가 해당 선택지다. PDF 1쪽은 인문학·사회과학·과학기술 중 택1로 적었고, 이공계열 모두에게 특정 하나만 의무화한다는 문구는 없다."
    return q["gold"]

def runs_ready(final,release=False,verified=False):
    result={}
    selected=BASE_RUNS+(FINAL_RUNS if final or release or verified else [])+(RELEASE_RUNS if release or verified else [])
    for run in selected+(VERIFIED_RUNS if verified else []):
        tag=run.split("-")[1]
        rs=records(OUT/(run+".jsonl"))
        if set(rs)!=set(bank(tag)):
            raise SystemExit(f"All original submissions must finish first: {run} {len(rs)}/{len(bank(tag))}")
        result[run]=rs
    return result

@lru_cache(maxsize=1)
def past():
    result={}
    previous=read(PREV/"judgments.json")
    for name in ("before-630","after-630","before-holdout","after-holdout","teacher-holdout"):
        for k,r in records(PREV/(name+".jsonl")).items():
            if r["outcome"]=="done":
                j=previous[name][k]
                result[k,fingerprint(r["text"])]=dict(grade=j["grade"],reason=j["reason"],method="동일 문항과 동일 실제 응답의 원자료 판독")
    return result

def note(grade,reason,method="근거와 화면 응답 대조"):
    return dict(grade=grade,reason=reason,method=method)

def passed():
    return note("P","요청한 사실·수치·조건이 원자료와 일치한다.")

def literal(q,r):
    """Only automatically accept brief, unambiguous responses. Style preferences do not affect grades."""
    s=body(r["text"]).replace("[조교 인터뷰]","").strip()
    flat=squeeze(s)
    if len(s)>450 or not s:return None
    if re.search("판단하기어렵|판단할수없|확인되지않|잘모르|근거가부족|자료.{0,10}없습니다",flat):
        return None
    values=q.get("expected_values",{})
    if set(values)=={"minor_required"}:
        if "부전공필수" not in flat:return None
        neg=bool(re.search("표시(?:가|는|되어있지)?없|표시되지않|필수.{0,4}아[니닙]|표시되어있지않", flat))
        pos=bool(re.search("표시(?:가|는)?있|표시되어있|필수(?:이수)?과목입니다",flat))
        if (neg,pos)==(not values["minor_required"],values["minor_required"]):return passed()
    elif values:
        if "course_code" in values and set(re.findall(r"(?:GEA|CDA)\d{4}", s.upper()))!={values["course_code"]}:
            return None
        if "category" in values:
            categories={v for v in ("기초교양","균형교양","확대교양","전공선택","전공필수") if v in flat}
            if categories!={values["category"]}:return None
        projected=verified_form(q,r)
        if projected:return projected
    if "placement" in q:
        v=q["placement"]
        matches=[(f"{value}학년" if k=="year" else squeeze(str(value))) in flat for k,value in v.items()]
        if all(matches) and len(s)<180 and not re.search("없|아니|미정",s):return passed()
    if "strength" in q and len(s)<150:
        found=set()
        for code,pat in [("high","연계성?(?:이|은|은)?높|높은연계|강한연계|연계강도.{0,3}높"),
                         ("low","연계성?(?:이|은|은)?(?:적|낮)|(?:낮은|약한)연계|연계강도.{0,3}낮"),
                         ("none","연계성?(?:이|은|은|가)?없|연계관계.{0,2}없|연계되어있지않")]:
            if re.search(pat,flat):found.add(code)
        if found=={q["strength"]}:return passed()
    if "pairs" in q and len(s)<240:
        pairs=q["pairs"]; positions=[]
        for p in pairs:
            indexes=[flat.find(squeeze(h)) for h in (p["name"],p["code"]) if squeeze(h) in flat]
            if not indexes:return None
            positions.append((min(indexes),p))
        positions.sort(key=lambda v:v[0])
        if positions[0][0]==positions[1][0]:return None
        for i,(start,p) in enumerate(positions):
            segment=flat[start:positions[i+1][0] if i==0 else None]
            value=p["value"]
            if isinstance(value,int):
                unit="학점" if q["pair_field"]=="credits" else "(?:시수|시간)"
                if not re.search(r"(?<!\d)"+str(value)+unit,segment):return None
            elif squeeze(value) not in segment:return None
        return passed()
    num=q.get("numeric",{})
    if num.get("kind")=="sum":
        totals={int(n) for n in re.findall(r"(?:=|합계(?:는|가)?|합산(?:하면)?|총)\s*(\d+)\s*학점",s)}
        if totals=={num["value"]} and not re.search("아니|없|미정",s):return passed()
    if num.get("kind")=="gap":
        if re.search(r"(?:부족분(?:은|이)?|부족)\s*"+str(num["value"])+r"\s*학점|(?<!\d)"+str(num["value"])+r"\s*학점\s*부족",s):
            if all(n in re.findall(r"\d+",s) for n in map(str,(num["limit"],num["earned"]))):return passed()
    if q.get("labeled_numbers") and all(re.search(squeeze(k)+r"(?:은|는|이|가)?"+str(v)+"학점",flat) for k,v in q["labeled_numbers"].items()):
        return passed()
    if "membership" in q:
        if "threshold" in q:
            if not re.search(r"(?<!\d)"+str(q["threshold"])+r"점",flat):return None
            negative=bool(re.search("기준에미달|충족하지(?:못|않)|미충족|대상이아닙|면제(?:받을수없|불가)",flat))
            positive=bool(re.search("기준.{0,8}충족합니다|면제대상입니다|면제받을수있",flat))
        else:
            cohort=re.search(r"\d{4}(?=학번|교육과정)",squeeze(q["question"]))
            if not cohort or cohort[0] not in flat:return None
            negative=bool(re.search("조항의적용대상이아닙|조항이적용되지않|해제대상이아닙",flat))
            positive=bool(re.search("조항의적용대상입니다|해제대상입니다",flat))
        if (positive,negative)==(q["membership"],not q["membership"]):return passed()
    if "balance_values" in q:
        diff,unmet=q["balance_values"]
        gap=re.search(r"부족분은(\d+)학점",flat)
        covered="영역별과목조건은충족" in flat if unmet==0 else f"영역요건은{unmet}개영역이남" in flat
        if gap and int(gap[1])==diff and covered:return passed()
    if "cap_values" in q:
        accepted,extra=q["cap_values"]
        if re.search(r"졸업에\s*"+str(accepted)+r"학점\s*인정",s) and re.search(r"초과분\s*"+str(extra)+r"학점",s):return passed()
    return None

def all_marks(runs):
    reviewed=read(manual_path) if manual_path.exists() else {}
    result={};pending={}
    for run,rs in runs.items():
        tag=run.split("-")[1];qs=bank(tag)
        legacy=initial("release-630",rs) if tag=="630" else {}
        result[run]={}
        for k,r in rs.items():
            sig=fingerprint(r.get("text",""))
            q=qs[k];j=None
            if r["outcome"]!="done" or not r.get("wire_matches_ui"):
                j=note("E","브라우저에 보인 본문과 서비스 완료 응답을 확인할 수 없다.")
            elif q.get("fixture") and r.get("audit",{}).get("differences"):
                j=note("F","성적표 판정 엔진의 출력이 독립 엑셀 정답표와 다르다.")
            else:
                j=reviewed.get(k,{}).get(sig) or past().get((k,sig)) or legacy.get(k) or literal(q,r)
            result[run][k]=j
            if not j:pending[k+"@"+sig]=dict(id=k,question=q["question"],gold=rubric(q,tag),text=r["text"])
    return result,dict(sorted(pending.items()))

def main():
    p=argparse.ArgumentParser()
    p.add_argument("command",choices=("prepare","counts","finish"));p.add_argument("--final",action="store_true")
    p.add_argument("--release",action="store_true")
    p.add_argument("--verified",action="store_true")
    p.add_argument("--review-file",type=str)
    args=p.parse_args()
    marks,pending=all_marks(runs_ready(args.final,args.release,args.verified))
    if args.command=="prepare":
        if not args.review_file:raise ValueError("Set --review-file outside the product tree")
        from pathlib import Path
        save(Path(args.review_file),pending)
    if args.command=="finish":
        if pending:raise SystemExit(f"{len(pending)} semantic decisions pending")
        archive = "release-judgments.json" if args.release else ("final-judgments.json" if args.final else "first-judgments.json")
        save(OUT/("verified-judgments.json" if args.verified else archive),marks)
    print("semantic decisions pending",len(pending))
    for run,js in marks.items():print(run,dict(Counter(j["grade"] if j else "?" for j in js.values())))

if __name__=="__main__":main()
