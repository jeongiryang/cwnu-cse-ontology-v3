"""Freeze sixteen source-derived questions after the final application commit."""
from collections import Counter
import gzip
import hashlib
import json
from pathlib import Path
import random
import re
import unicodedata

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
PRODUCT = "4205c43"
rng = random.Random(int(hashlib.sha256((PRODUCT + "/confirm").encode()).hexdigest(), 16))


def read(path):
    return json.loads(path.read_text("utf8"))


def normal(text):
    return re.sub("[^가-힣a-z0-9]", "", unicodedata.normalize("NFKC", text).lower())


def main():
    earlier = [q for filename in ("independent", "sealed", "fresh") for q in read(HERE / (filename + ".json"))]
    old_texts = {normal(q["question"]) for q in earlier}
    for path in ("data/distilled-evidence.json", "evaluation/questions.json", "evaluation/benchmark630/cases.json",
                 "evaluation/policy_compare/holdout.json", "evaluation/distillation/holdout.json",
                 "evaluation/distillation/blind.json", "evaluation/distillation/final6.json",
                 "evaluation/distillation/regulation-prompts.json"):
        old_texts.update(normal(q["question"]) for q in read(ROOT / path))
    old_keys = {q["signature"] for q in earlier}
    reserved = {ref for q in read(ROOT / "data/distilled-evidence.json") for ref in q["source_ids"]}
    nodes = [n["properties"] for n in json.loads(gzip.decompress((ROOT / "data/curriculum.json.gz").read_bytes()))["nodes"]]
    courses = [r for r in nodes if r.get("kind") == "CourseOffering"]
    codes = Counter(r["course_code"] for r in courses)
    unique = [r for r in courses if codes[r["course_code"]] == 1 and r["id"] not in reserved]
    results = []

    def add(group, question, gold, rows, key, **meta):
        assert normal(question) not in old_texts and key not in old_keys, (key, question)
        old_texts.add(normal(question))
        old_keys.add(key)
        results.append(dict(id=f"C4-{len(results)+1:03d}", group=group, question=question, gold=gold,
                            pages=sorted({r["excerpt_page"] for r in rows}), source_ids=[r["id"] for r in rows],
                            signature=key, **meta))

    for r in rng.sample([c for c in unique if c["category"] == "균형교양"], 3):
        code, area = r["course_code"], r["area"]
        add("영역 중복과 실제 과목", f"{code}를 들으면 균형교양 두 영역으로 중복 인정받나요? 제 과목이 어느 영역인지도 알려주세요.",
            f"두 영역에 중복 인정할 수 없다. {r['course_name']}({code})은 {area} 영역이다.", [r],
            "중복과분류/" + code, source="TA-03-02", check_fields=["area"])
    for length in (2, 3, 4):
        group = rng.sample(unique, length)
        codes = [r["course_code"] for r in group]
        vals = [r["credits"] for r in group]
        add("이수 계획 학점", f"{' + '.join(codes)} 이렇게 이수하면 전부 합쳐서 몇 학점이에요?",
            " + ".join(map(str, vals)) + f" = {sum(vals)}학점.", group, "합산/" + ",".join(sorted(codes)),
            numeric=dict(kind="sum", value=sum(vals), operands=vals))
    for field, label in (("competency", "핵심역량"), ("related_department", "관련학과"), ("credits", "학점")):
        rows = [r for r in unique if r.get(field)]
        a = rng.choice(rows)
        b = rng.choice([r for r in rows if r[field] != a[field]])
        group = [a, b]
        pairs = [dict(name=r["course_name"], code=r["course_code"], value=r[field]) for r in group]
        add("다른 두 교과 비교", f"수강 후보 {a['course_code']}랑 {b['course_code']}의 {label}을 각각 확인하고 싶어요.",
            " / ".join(f"{r['course_name']} {label} {r[field]}" for r in group), group,
            "대조/" + field + "/" + ",".join(sorted(r["course_code"] for r in group)), pair_field=field, pairs=pairs)
    align = [r for r in nodes if r.get("kind") == "Alignment" and "연계/"+r["id"] not in old_keys]
    for r in rng.sample(align, 2):
        subject, target = r["subject"].split(" (")[0], r["target"]
        strength = {"high":"높음","low":"적음","none":"없음"}[r["strength"]]
        add("새 연계표 셀", f"연계표에서 '{subject}' 행 × '{target}' 열의 연계성은 어떻게 읽어요?",
            f"{subject}과 {target}의 연계성 {strength}.", [r], "연계/" + r["id"], strength=r["strength"])
    tracks = [r for r in nodes if r.get("kind") == "CurriculumTrack"]
    for idx, (r, field, label) in enumerate(zip(rng.sample(tracks, 2),
            ("general_total_credits", "major_total_credits"), ("교양 합계","전공 합계"))):
        earned = r[field] - 14 - idx
        add("학생의 부족학점", f"{r['degree_track']} 학생입니다. {label}로 지금 {earned}학점을 취득했을 때 부족분은 몇 학점인가요?",
            f"{label} {r[field]}학점, 취득 {earned}학점, 부족 {r[field]-earned}학점.", [r],
            f"부족/{r['degree_track']}/{field}/{earned}", numeric=dict(kind="gap", limit=r[field], earned=earned, value=r[field]-earned))
    for r in rng.sample([c for c in unique if c.get("area") and c.get("english_name")], 2):
        add("교환학생 수강 메모", f"{r['course_code']}의 영문명과 교양영역을 같이 적어주세요. 교환학생에게 보낼 계획표예요.",
            f"영문명 {r['english_name']}, 교양영역 {r['area']}.", [r], f"필드/{r['course_code']}/english_name,area",
            expected_values={"english_name":r["english_name"],"area":r["area"]})
    cap = next(r for r in nodes if r.get("kind") == "CreditRecognitionCap")
    earned, limit = 57, cap["arts_credits"]
    add("예술대학 인정 상한", f"예술대학인데 교양 {earned}학점을 이수했어요. 졸업에 인정되는 학점이랑 초과 학점이 각각 얼마예요?",
        f"인정 {limit}학점, 초과 {earned-limit}학점.", [cap], f"상한/예술대학/{earned}", cap_values=[limit,earned-limit])
    assert len(results) == 16
    (HERE / "confirmation.json").write_text(json.dumps(results, ensure_ascii=False, indent=2)+"\n", encoding="utf8", newline="\n")


if __name__ == "__main__":
    main()
