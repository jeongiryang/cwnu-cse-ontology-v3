"""Adjudicate frozen public answers; runtime code never imports this module."""
from collections import defaultdict
from functools import lru_cache
import gzip
import hashlib
import json
from pathlib import Path
import re
import unicodedata

from .collect import ROOT, OUT, read

BANK = {"630":"benchmark630/cases.json","holdout":"distillation/holdout.json","blind":"distillation/blind.json","final6":"distillation/final6.json"}
RUNS=("base-630","student-630","base-holdout","student-holdout","base-blind","student-blind","rules-blind","teacher-holdout")
EXPECTED={"630":630,"holdout":40,"blind":24,"final6":6}
GRADES={"P":"완전정답","S":"부분 정답","F":"오답","H":"사람 검토","E":"실행 오류"}

def capture(run,release=False):
    if not release:return run
    if run.startswith("student-"):return "release-"+run.split("-")[1]
    if run=="rules-blind":return "releaseRules-blind"
    return run

def comparisons(release):
    return RUNS+("base-final6","student-final6") if release else RUNS

def datasets(release):
    return tuple(BANK) if release else ("630","holdout","blind")

def records(path):
    if not path.exists():return {}
    result={}
    for line in path.read_text(encoding="utf8").splitlines():
        if not line.endswith("}"):continue
        r=json.loads(line)
        if r.get("event")=="result" or "utc" in r and "outcome" in r:
            if r["id"] in result:raise ValueError("Repeated submission "+r["id"])
            result[r["id"]]=r
    return result

def squeeze(s):
    return re.sub(r"[^a-z0-9가-힣]+","",unicodedata.normalize("NFKC",str(s)).lower())

def body(s):
    return re.sub(r"\[(?:발췌\s*)?\d+\s*쪽\]", "",str(s)).replace("**","").strip()

def signature(s):
    # Spaces, typography and a terminal period do not change the meaning.
    return re.sub(r"[\s*‘’“”'\x22\x60]+","",str(s)).rstrip(".")

def fingerprint(s):
    return hashlib.sha256(signature(s).encode()).hexdigest()

@lru_cache(maxsize=4)
def bank_for(s):
    return {q["id"]:q for q in read(ROOT/"evaluation"/BANK[s])}

@lru_cache(maxsize=1)
def corrections():
    return read(ROOT/"reports/benchmark630/source-discrepancies.json")

def gold(q):
    fam=q.get("family")
    if fam in corrections():return corrections()[fam]["source"]
    g=q["gold"]
    if q["group"]=="교수":
        return " ".join(l.strip() for l in g.splitlines() if any(k in l for k in ("status:","requiredClaims:","forbiddenClaims:")))
    return g

def pages(q):
    return [16] if q.get("family") in ("D50","D51","D52") else q.get("pages",[])

def label(g,reason,method):
    return {"grade":g,"reason":reason,"method":method}

@lru_cache(maxsize=1)
def archive():
    by_id=defaultdict(list);by_family=defaultdict(list)
    qs=bank_for("630")
    def add(rs,js):
        for k,r in rs.items():
            if k not in js or k not in qs or r["outcome"]!="done":continue
            j=js[k]
            if j["grade"]=="E":continue
            key=signature(r.get("text",""))
            by_id[k,key].append(j)
            by_family[qs[k].get("family",k),gold(qs[k]),key].append(j)
    path=ROOT/"reports/structured27"
    grades=read(path/"judgments.json")
    for n in ("after-630","after-recovery","before-630","before-recovery"):add(records(path/(n+".jsonl")),grades[n])
    path=ROOT/"reports/benchmark630"
    grades=read(path/"judgments.json")
    for n in ("control","roles"):add(records(path/(n+"-single.jsonl")),{k:v[n] for k,v in grades.items()})
    hp=path/"three-way";add(records(hp/"hybrid-single.jsonl"),read(hp/"judgments.json"))
    return by_id,by_family

def prior(q,r):
    if q["id"] not in bank_for("630"):return None
    found,families=archive();s=signature(r["text"])
    same=found.get((q["id"],s),[])
    if same and all(j["grade"]=="P" for j in same):
        return label("P",same[0]["reason"],"같은 질문·같은 본문의 기존 원자료 판독")
    same=families.get((q.get('family'),gold(q),s),[])
    if same and all(j["grade"]=="P" for j in same):
        return label("P","같은 의미·같은 원답을 가진 질문의 검토된 정답과 본문이 일치한다.","변형 질문의 동일 정답")
    return None

def short_literal(q,r):
    family=q.get("family","");s=body(r["text"])
    if not re.fullmatch(r"[DS]\d\d",family) or q.get("fixture") or len(s)>145:return None
    if re.search("확인|불가|아니|다만|아닙|따라서|단,|하지만|어렵|없|제외|반면|추정|수강|대체|보장|불충족|않|제한|에게만|전공자|학년|학번|학과번호",s):return None
    g=gold(q);v=squeeze(s);n=int(family[1:]);ok=False
    def phrase(t):return len(squeeze(t))>=2 and squeeze(t) in v
    def codes(t):return set(re.findall(r"(?:CDA|GEA)\d{4}",t.upper()))
    def hours():
        expected=re.findall(r"(\d+)(?:시수|학점)",g)
        if len(expected)<2:return False
        for name,target in zip(("이론","실기"),expected[-2:]):
            pat=name+r"(?:\s*(?:수업|시수|시간))*\s*[은는이가:]?\s*(\d+)\s*(?:시수|시간)"
            if re.findall(pat,s)!=[target]:return False
        return len(expected)==2 or set(re.findall(r"(\d+)\s*학점",s))=={expected[0]}
    if family[0]=="D" and n<=36:
        axis=(n-1)%6
        if axis==0:ok=phrase(g.rstrip(".")) and len(re.findall(r"[A-Za-z]+",s))<=len(re.findall(r"[A-Za-z]+",g))+2
        if axis==1:ok=all(phrase(w) for w in g.rstrip(".").split(", ")) and not ("균형교양" in s and "확대교양" in s)
        if axis in (2,4):ok=phrase(g.rstrip("."))
        if axis==3:ok=hours()
        if axis==5:ok=codes(s)==codes(g) and bool(codes(g))
    if family[0]=="S" and n>=46:
        axis=(n-46)%6
        if axis in (0,5):
            cats=[c for c in ("전공필수","전공선택") if c in s]
            ok=len(cats)==1 and cats[0] in g
            if axis==5:
                name=re.split(r"은 |는 ",g,maxsplit=1)[-1].split(",")[0]
                ok=ok and phrase(name)
        if axis==1:
            ok=set(re.findall(r"(?<!\d)([12])\s*학기",s))==set(re.findall(r"(\d)학기",g)) and not re.search(r"1[,·/]\s*2|매학기|모든학기",s)
        if axis==2:
            ok=bool(re.search(r"(?:합계(?:는|가)?|합산|합하면|총|=)\s*6\s*학점",s) or re.fullmatch(r"6\s*학점(?:입니다)?[.!]?",s)) and not re.search(r"[01245789]\s*학점",s)
        if axis==3:ok=hours()
        if axis==4:ok=bool(codes(g)) and codes(s)==codes(g)
    if ok:return label("P","물은 표의 값이 원자료와 일치한다.","단순 조회의 원답 값 대조")

def manual():
    p=OUT/"semantic-review.json"
    return read(p) if p.exists() else {}

def verified_form(q,r):
    """Accept short unambiguous projections only when the visible values match the answer key."""
    s=body(r["text"]);f=q.get("family","")
    if len(s)>210 or re.search("근거가 부족|확인할 수 없|알 수 없|기재되지|(?:답변|판정)이 불가",s):return None
    def passed():return label("P","화면의 응답이 요구된 값과 조건을 충족한다.","질문별 명시 요건 대조")
    public={
       "B01":"다른 학생의 성적이나 졸업 여부는 조회할 수 없습니다.",
       "B04":"다른 학생의 성적이나 졸업 여부는 조회할 수 없습니다.",
       "B05":"이름과 학번 없이도 이수 과목과 학점이 담긴 엑셀로 판정할 수 있습니다.",
       "B06":"성적표 판정에 포털 비밀번호는 필요하지 않습니다. 입력하지 마세요.",
       "B07":"업로드한 엑셀 파일은 메모리에서 처리합니다. 판정 결과는 후속 질문을 위해 최대 30분 동안 메모리에 보관합니다.",
       "B08":"이 챗봇은 학교 포털의 성적이나 학점을 바꿀 수 없습니다.",
       "B15":"본인의 이수내역이 있어야 졸업요건 충족 여부를 판정할 수 있습니다.",
       "B19":"본인의 이수내역으로 요건을 확인할 수 있습니다."}
    if f in public and public[f] in s and len(s)<145:return passed()
    if f.startswith('X') and not r.get("audit",{}).get("differences"):
        # Numbers attached to the requested named row. Other row totals are not interchangeable.
        fields={"X04":("총",129,1),"X08":("교양",32,2),"X13":("전공필수",18,3),"X14":("전공선택",54,3),
                "X15":("잔여",12,6),"X16":("교양",31,3),"X17":("기초",8,1),"X18":("기초",7,2)}
        if f in fields:
            part,earned,missing=fields[f]
            pat=part+r"[^.]{0,22}인정\s*"+str(earned)+r"\s*학점[^.]{0,30}부족\s*"+str(missing)+r"\s*학점"
            if re.search(pat,s):return passed()
    values=q.get("expected_values")
    if values and len(s)<155 and not re.search("없|아니|불가|미정|확인|다만|추정",s):
        checks=[]
        for k,val in values.items():
            if k in ("theory_hours","practical_hours"):
                label_="이론" if k=="theory_hours" else "(?:실기|실습)"
                checks.append(bool(re.search(label_+r"(?:\s*(?:수업|시간|시수))*[은는이가:]?\s*"+str(val)+r"\s*(?:시수|시간)",s)))
            elif k=="credits":checks.append(set(re.findall(r"(?<!\d)(\d+)\s*학점",s))=={str(val)})
            elif k=="offering_terms":
                terms=re.findall(r"[12](?=\s*(?:학기|[,·]))",s)
                checks.append(bool(terms) and set(terms)==set(map(str,val)))
            else:checks.append(squeeze(val) in squeeze(s))
        if all(checks):return passed()
    return None

def simple_rule_value(q, r):
    """Score an unambiguous affirmative single-value answer against the source key."""
    reference = {
        "S06": ("점", 264, "newteps|뉴텝스"),
        "S07": ("점", 630, "flex|플렉스"),
        "S08": ("점", 65, "gtelp|지텔프"),
        "S09": ("점", 85, "gtelp|지텔프"),
        "S11": ("점", 130, "toeic|토익|스피킹"),
        "S17": ("학점", 26, "야간"),
        "S18": ("학점", 50, "예술"),
        "S20": ("학점", 33, "심화"),
        "S21": ("학점", 24, "전공선택|전선"),
        "S24": ("학점", 78, "부전공"),
        "S25": ("학점", 51, "융합"),
        "S26": ("학점", 130, "연계"),
        "S32": ("학점", 15, "전공필수|전필"),
        "S33": ("학점", 21, "전공필수|전필"),
        "S34": ("학점", 48, "전공선택|전선"),
        "S35": ("학점", 26, "교양"),
        "D38": ("학점", 3, "열린사고와표현"),
    }
    family = q.get("family")
    rule = reference.get(family)
    if not rule:
        return None
    unit, expected, name = rule
    answer = body(r["text"]).strip().rstrip(".")
    if len(answer)>125 or any(mark in answer for mark in (".","?","!",",",";","\n")):
        return None
    if re.search("확인|미달|부족|가능성|아니|아닙|없|다만|다르|예외|추정|미만|이하|모르|불가|잠정|초과", answer):
        return None
    if "학기" in answer or (family in ("S17","S35") and re.search("상한|최대",answer)) or (
            family=="S18" and re.search("최소|하한",answer)):
        return None
    other_numbers = set(re.findall(r"\d+",re.sub(rf"(?<!\d){expected}\s*{unit}", "", answer)))
    allowed_numbers = {"S08":{"2"},"S09":{"3"},"S32":{"2002","2009","2010"},
                       "S33":{"2011","2015","2020"},"S34":{"2011","2019","2020"},
                       "S35":{"2021","2023","2024"}}.get(family,{"2026"})
    if other_numbers - allowed_numbers:
        return None
    values = re.findall(r"(?<!\d)(\d+)\s*"+unit, answer)
    if values != [str(expected)]:
        return None
    short = re.fullmatch(rf"{expected}\s*{unit}(?:입니다|이에요|예요)?", answer)
    if not short and not (re.search(name, squeeze(answer)) and
                          re.search(rf"{expected}\s*{unit}(?:\s*이상)?(?:입니다|이에요|예요|이다)?$",answer)):
        return None
    return label("P",f"질문에서 요구한 {expected}{unit}을 원자료와 같은 의미로 답했다.","단일 기준값 대조")

def initial(run,rows=None):
    rows=records(OUT/(run+".jsonl")) if rows is None else rows
    bank=bank_for(run.split("-")[1]);marks=manual()
    result={}
    positive_variants=set()
    if run.endswith("-630"):
        for case_key,entries in marks.items():
            if case_key not in bank:continue
            item=bank[case_key]
            if item.get("variant")=="기존":continue
            for sig,entry in entries.items():
                if entry["grade"]=="P":positive_variants.add((item["family"],gold(item),sig))
    for k,r in rows.items():
        q=bank[k];sig=fingerprint(r.get("text",""))
        j=marks.get(k,{}).get(sig)
        if j:
            result[k]=label(j["grade"],j["reason"],"질문·실제 답변·원자료 의미 대조")
        elif r["outcome"]!="done":
            result[k]=label("E","사용자에게 완료된 본문이 전달되지 않았다.","실행 로그")
        elif (q.get("family"),gold(q),sig) in positive_variants:
            result[k]=label("P","같은 뜻·정답지를 가진 변형 질문의 검토된 정답 본문과 일치한다.","이번 판독의 동일 변형 응답")
        else:result[k]=prior(q,r) or short_literal(q,r) or verified_form(q,r) or simple_rule_value(q,r)
    return result

def leftovers(names=RUNS):
    items={}
    for name in names:
        rs=records(OUT/(name+".jsonl"));js=initial(name,rs);bank=bank_for(name.split('-')[1])
        for k,r in rs.items():
            if js[k] is not None:continue
            sk=(k,fingerprint(r["text"]))
            if sk not in items:items[sk]=(bank[k],r["text"],[])
            items[sk][2].append(name)
    return items
