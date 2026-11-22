"""Produce reproducible question-only UI inputs and source-based answer keys, outside the application."""
from collections import Counter, defaultdict
import gzip
import hashlib
import itertools
import json
from pathlib import Path
import random
import re
import unicodedata

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
BASE = "77f3fdc"
rng = random.Random(int(hashlib.sha256((BASE + "/independent/4").encode()).hexdigest(), 16))
groups = defaultdict(list)
signatures = set()


def read(p):
    return json.loads(p.read_text(encoding="utf8"))


def dump(p, value):
    p.write_text(json.dumps(value, ensure_ascii=False, indent=2)+"\n", encoding="utf8", newline="\n")


def norm(s):
    return re.sub("[^가-힣a-z0-9]+", "", unicodedata.normalize("NFKC", s).lower())


def add(group, q, gold, refs, key, **extra):
    assert key not in signatures, key
    signatures.add(key)
    groups[group].append(dict(group=group, question=q, gold=gold, pages=sorted({r["excerpt_page"] for r in refs}),
                              source_ids=[r["id"] for r in refs], signature=key, **extra))


nodes = [n["properties"] for n in json.loads(gzip.decompress((ROOT/"data/curriculum.json.gz").read_bytes()))["nodes"]]
def rows(kind):
    return sorted((r for r in nodes if r.get("kind")==kind),key=lambda r:r["id"])


courses = rows("CourseOffering")
codes = Counter(r["course_code"] for r in courses)
names = Counter(norm(r["course_name"]) for r in courses)
unique = [r for r in courses if codes[r["course_code"]]==1 and names[norm(r["course_name"])]==1]
teacher = read(ROOT/"data/distilled-evidence.json")
trained_rows = {s for t in teacher for s in t["source_ids"]}
general = [r for r in unique if r.get("area") and r["id"] not in trained_rows]
rng.shuffle(general)
other = [r for r in unique if not r.get("area") and r["id"] not in trained_rows]
rng.shuffle(other)
general.extend(other)
rng.shuffle(general)
fields = {"course_name":"과목명","course_code":"학수번호","category":"이수구분","area":"교양영역","credits":"학점",
          "competency":"핵심역량","english_name":"영문명","related_department":"관련학과","theory_hours":"이론 시수","practical_hours":"실기 시수"}
forms = [
 ("{code}라는 코드만 받았어요. 신청할 과목의 이름과 이수구분을 확인해 주세요.",("course_name","category")),
 ("제 계획표에 『{name}』을 넣었는데 교양영역하고 학점 칸을 어떻게 채울까요?",("area","credits")),
 ("『{name}』을 검색할 학수번호랑 PDF에 실린 영문명을 같이 적어줘.",("course_code","english_name")),
 ("{code} 수업은 어떤 핵심역량으로 분류되나요?",("competency",)),
 ("이론 / 실기 순으로요. {code}의 두 시수는 각각 얼마죠?",("theory_hours","practical_hours")),
 ("관련학과가 어디예요? 『{name}』 문의하려고요.",("related_department",)),
 ("『{name}』 이수구분이 뭐고 몇 학쩜인지도 궁금해요.",("category","credits")),
 ("교과목표에 {code}라고 된 행의 정식명칭과 교양 영역이 궁금해요.",("course_name","area")),
 ("학수번호를 잊었어요. 『{name}』 번호랑 핵심역량을 알려 주세요.",("course_code","competency")),
 ("{code} 수업의 영문 표기만 확인해 줄래?",("english_name",)),
 ("『{name}』의 학수번호와 이론 시수가 필요해요.",("course_code","theory_hours")),
 ("{code} 관련학과랑 이수구분, 둘 다 알 수 있을까요?",("related_department","category")),
 ("『{name}』 학점이랑 수업 실기 시수 알려주실래요?",("credits","practical_hours")),
 ("{code} 이거 어느 교양 영역 과목이고 핵심역량은 뭘로 잡혀요?",("area","competency")),
 ("『{name}』 영문명과 학점 좀. 영문 수강 목록 만드는 중이에요.",("english_name","credits")),
 ("{code} 강의 이수구분하고 관련학과를 수강 메모에 써줘.",("category","related_department")),
]
for i in range(223):
    form, keys = forms[i%len(forms)]
    index = next(j for j,r in enumerate(general) if all(r.get(k) not in (None,"") for k in keys))
    r = general.pop(index)
    expected = {k:r[k] for k in keys}
    gold = ", ".join(fields[k]+" "+str(v) for k,v in expected.items())
    add("과목 조회",form.format(code=r["course_code"],name=r["course_name"]),gold,[r],
        "필드/"+r["course_code"]+"/"+",".join(keys),expected_values=expected)

pool = [r for r in unique if len(r["course_name"])>=3]
for i in range(58):
    picked = rng.sample(pool, 3 if i%4==0 else 2)
    if i%5==0: picked[0]=rng.choice([r for r in pool if r["credits"] in (0,1,6,12) and r not in picked])
    names_ = " · ".join(r["course_name"] if i%3 else r["course_code"] for r in picked)
    form = ["수강 후보가 {p}예요. 전부 이수한 학점 합계를 구해 주세요.","{p}, 이 과목들 학점 더하면 몇 점이야?",
            "『{p}』를 다 들었을 때 합산 학점은요?","신청서에 {p} 담았어. 전부 마치면 총 몇 학점?",
            "{p} 이 과목들을 이수하면 취득학점 합이 몇인가요?"][i%5]
    values = [r["credits"] for r in picked]; total=sum(values)
    add("과목 조합 계산",form.format(p=names_)," + ".join(map(str,values))+f" = {total}학점.",picked,
        "합산/"+",".join(sorted(r["course_code"] for r in picked)),numeric={"kind":"sum","value":total,"operands":values})

for i in range(46):
    key=["area","competency","related_department","category","credits","theory_hours"][i%6]
    possible=[r for r in unique if r.get(key) not in (None,"") and len(r["course_name"])>=3]
    a=rng.choice(possible); b=rng.choice([r for r in possible if r[key]!=a[key]])
    question=[f"{a['course_name']}하고 {b['course_name']}의 {fields[key]}을 각각 써 주실래요?",
              f"{a['course_code']} / {b['course_code']}. 두 수업의 {fields[key]}을 순서대로 알고 싶어요.",
              f"수강 후보 두 개예요. {a['course_name']}와 {b['course_name']}, 각각의 {fields[key]}이 뭔가요?"][i%3]
    pairs=[{"name":r["course_name"],"code":r["course_code"],"value":r[key]} for r in (a,b)]
    add("두 과목 대조",question," / ".join(f"{p['name']} {fields[key]} {p['value']}" for p in pairs),[a,b],
        "대조/"+key+"/"+",".join(sorted([a["course_code"],b["course_code"]])),pair_field=key,pairs=pairs)

matrix=rows("Alignment");rng.shuffle(matrix)
for i,r in enumerate(matrix[:47]):
    subject=r["subject"].split(" (")[0];target=r["target"]
    q=[f"교육과정 연계표 질문입니다. '{subject}' 행과 '{target}' 열이 만나는 칸은 연계성이 어느 수준이에요?",
       f"'{subject}'하고 '{target}'의 연계 강도가 높음·적음·없음 중 어디인지 표에서 읽어줘.",
       f"학과 표에서 {subject} → {target} 칸의 기호가 뜻하는 연계성은?",f"매트릭스에서 '{subject}'와 '{target}' 사이에 표시된 관계 강도를 알고 싶어요."][i%4]
    value={"high":"높음","low":"적음","none":"없음"}[r["strength"]]
    add("연계표",q,f"{subject} → {target} 연계성 {value}.",[r],"연계/"+r["id"],strength=r["strength"])

road=[r for r in rows("RoadmapPlacement") if r.get("placement_kind")=="course"];rng.shuffle(road)
for i,r in enumerate(road[:33]):
    name=r["course_name"]
    qs=[f"로드맵상 『{name}』 배치는 몇 학년 몇 학기예요?",f"진로 설계 중인데 로드맵에서 {name}은 어느 전공능력 열에 있나요?",
        f"로드맵에서 『{name}』의 학년·학기와 전공능력 세 칸을 함께 확인해줘."]
    info=({"year":r["year"],"term":r["term"]},{"major_ability":r["major_ability"]},
          {"year":r["year"],"term":r["term"],"major_ability":r["major_ability"]})[i%3]
    gold=" ".join(f"{v}학년" if k=="year" else str(v) for k,v in info.items())
    add("로드맵",qs[i%3],gold,[r],"배치/"+r["id"],placement=info)

major=[r for r in unique if r["category"].startswith("전공")];rng.shuffle(major)
for i,r in enumerate(major[:28]):
    k="major_ability_main" if i%2==0 else "minor_required"
    q=(f"전공 교과목 편성표에서 『{r['course_name']}』의 주 전공능력은 뭘로 분류돼요?" if i%2==0 else
       f"{r['course_code']} 과목 옆에 부전공 필수 표시가 있는지 알고 싶어요.")
    gold=("주 전공능력 "+str(r[k]) if i%2==0 else "부전공 필수 표시 "+("있음" if r[k] else "없음"))
    add("전공 편성",q,gold,[r],"전공/"+r["course_code"]+"/"+k,expected_values={k:r[k]})

from .scenarios import add_scenarios
add_scenarios(add,rows,read,ROOT)

quotas={"과목 조회":(195,14),"과목 조합 계산":(50,4),"두 과목 대조":(40,3),"연계표":(41,3),"로드맵":(29,2),
        "전공 편성":(24,2),"규정 적용·계산":(59,5),"성적표":(20,2),"학사·서비스":(42,5)}
old_prompts=set()
for p in [ROOT/"data/distilled-evidence.json",ROOT/"evaluation/questions.json",ROOT/"evaluation/benchmark630/cases.json",
          ROOT/"evaluation/policy_compare/holdout.json",ROOT/"evaluation/distillation/regulation-prompts.json",
          *(ROOT/"evaluation/distillation"/f for f in ("holdout.json","blind.json","final6.json"))]:
    old_prompts.update(norm(x["question"]) for x in read(p))
assigned=set()
sets = {"independent":[], "fresh":[], "sealed":[]}
for group,(n,small) in quotas.items():
    cases=groups[group]
    assert len(cases)==n+2*small,(group,len(cases),n+2*small)
    rng.shuffle(cases)
    for tag,subset in zip(sets,(cases[:n],cases[n:n+small],cases[n+small:])):
        for q in subset:
            normalized=norm(q["question"])
            assert normalized not in assigned and normalized not in old_prompts,q
            assigned.add(normalized)
        sets[tag].extend(subset)
for tag,cases in sets.items():
    rng.shuffle(cases)
    for i,q in enumerate(cases,1):q["id"]={"independent":"I","fresh":"N","sealed":"V"}[tag]+f"4-{i:03d}"
    dump(HERE/(tag+".json"),cases)
    print(tag,len(cases))
