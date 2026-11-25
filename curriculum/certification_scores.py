"""Interpret the two printed score columns of the foreign-language certificate table."""
import json
import re

from .university_graph import norm


# Vocabulary identifies the test and its language. Each threshold comes from the
# selected edition's score cell, including parenthesized scores on a second scale.
TESTS = {
    "TOEIC Speaking": ("영문", r"toeicspeaking|토익스피킹|토스(?=점수|\d|시험)"),
    "TOEIC": ("영문", r"toeic(?!speaking)|토익(?!스피킹)"),
    "TOEFL": ("영문", r"toefl|토플"),
    "TEPS": ("영문", r"teps|텝스"),
    "G-TELP": ("영문", r"gtelp|지텔프"),
    "FLEX": ("영문", r"flex|플렉스"),
    "JPT": ("일문", r"jpt"),
}


def score_column_question(question):
    q = norm(question)
    return ("자학과" in q and "타학과" in q or "외국어공인점수" in q
            or ("졸업인증" in q or "졸업자격인증" in q or "글로벌의사소통인증" in q)
            and any(re.search(pattern, q) for _, pattern in TESTS.values()))


def requested_scale(question):
    q = norm(question)
    matches = [test for test, (_, pattern) in TESTS.items() if re.search(pattern, q)]
    if len(matches) != 1 or re.search("opic|오픽|jlpt|hsk|delf|면제|논문|외국인|topik|선택인증", q):
        return None
    test = matches[0]
    if test == "TEPS":
        if re.search("newteps|뉴텝스|신(?:teps|텝스)", q):
            return test, "New TEPS"
        if re.search("oldteps|구(?:teps|텝스)", q):
            return test, "구 TEPS"
        return None
    if test == "G-TELP":
        level = re.search(r"(?:level|레벨)\s*(\d+)|(\d+)\s*급", question, re.I)
        if not level:
            return None
        return test, f"G-TELP Level {level[1] or level[2]}"
    # FLEX is administered in multiple languages. Only compare the printed English row.
    if test == "FLEX" and "영어" not in q and "영문" not in q:
        return None
    if test == "TOEFL" and re.search("pbt|cbt|itp|essential", q):
        return None
    return test, test


def printed_minimum(test, scale, cell):
    label = scale if test == "G-TELP" else test
    for bullet in re.split(r"[⋅∙•]", cell):
        line = norm(bullet)
        match = re.fullmatch(re.escape(norm(label)) + r"[:：]?(\d+)(?:점)?(.*)", line)
        if not match:
            continue
        remainder = match[2]
        if test == "TEPS" and scale == "New TEPS":
            new = re.fullmatch(r"newteps[:：]?(\d+)(?:점)?", remainder)
            return int(new[1]) if new else None
        if test == "TOEFL" and remainder != "ibt":
            return None
        return int(match[1])
    return None


def score_comparison(question, rows, departments):
    if not score_column_question(question) or not (scale := requested_scale(question)):
        return {}
    test, name = scale
    scores = re.findall(r"(?<!\d)(\d+)\s*점", question)
    if len(scores) > 1:
        return {}
    points = int(scores[0]) if scores else None
    for row in rows:
        cells = dict(json.loads(row["values"])) if row.get("values") else {}
        labels = {key[0]:key for key in cells if key.startswith(("타", "자")) and "학과" in key and "인증" in key}
        if set(labels) != {"자", "타"}:
            continue
        majors = [major for major in cells.get("비고", "").split() if major.endswith("학과")]
        owners = [major for major in majors if major.startswith(TESTS[test][0])]
        if len(owners) != 1:
            continue
        owner = owners[0]
        minima = {role:printed_minimum(test, name, cells[label]) for role,label in labels.items()}
        if any(value is None for value in minima.values()):
            continue
        roles = [(major, "자" if norm(major).endswith(norm(owner)) else "타") for major in departments]
        if not any(role == "자" for _, role in roles) and (owner in question or owner.replace("학과","과") in question):
            roles.append((owner, "자"))
        if not roles:
            roles = [(owner, "자"), ("해당 외국어 전공 이외 학과", "타")]
        comparison = []
        for major, role in roles:
            minimum = minima[role]
            result = {"적용 대상":major, "원표의 열":labels[role], "최소 점수":minimum}
            if points is not None:
                result.update({"기준 충족":points >= minimum, "부족 점수":max(0, minimum - points)})
            comparison.append(result)
        return {"시험":name + (" iBT" if test == "TOEFL" else ""), "제시 점수":points,
                "해당 외국어 전공":owner, "점수 비교":comparison, "근거 행":row["id"]}
    return {}


def column_guidance(rows, source_ids):
    clauses=[r["text"] for r in rows if r["id"] in source_ids and r["kind"]=="본문"]
    for row in rows:
        if row["id"] not in source_ids or not row.get("values") or not clauses:
            continue
        cols={label[0]:label for label,_ in json.loads(row["values"])
              if label.startswith(("타","자")) and "학과" in label and "인증" in label}
        if set(cols)=={"자","타"}:
            return {"원문 단서":clauses,"해당 언어를 전공하는 학과의 열":cols["자"],
                    "해당 언어를 전공하지 않는 학과의 열":cols["타"],"원표":row["id"]}
    return {}


def column_guidance_fields(rule):
    if not rule:
        return []
    return [("해당 외국어가 자신의 전공 언어일 때와 전공 밖 언어일 때 각각 어떤 열의 점수 기준을 충족해야 하는지 "
             "한 문장으로 설명한다. 학생이 학과를 밝히지 않아도 조건별로 안내할 수 있다.",
             rule,[("자학과","자(自)학과"),("타학과","타(他)학과"),"전공",("점수","기준")])]


def comparison_fields(comparison):
    if not comparison:
        return []
    sections = []
    # Explain the satisfied threshold first, so the first sentence can establish
    # the common submitted score before a second sentence gives the shortfall.
    outcomes=sorted(comparison["점수 비교"],key=lambda row:row.get("부족 점수",0))
    for i, row in enumerate(outcomes):
        data = {"시험":comparison["시험"], "학생이 현재 재학 중인 소속":row["적용 대상"],
                "적용 범위":"글로벌의사소통인증 중 해당 외국어 공인시험 점수 기준",
                "이 재학생의 시험 점수 기준 열":row["원표의 열"]}
        data["최소 점수"] = f'{row["최소 점수"]}점'
        anchors = [row["적용 대상"], data["최소 점수"]]
        if not i:
            anchors.append(comparison["시험"])
        if "부족 점수" in row:
            data["시험 점수 요건 충족 여부"]="충족" if row["기준 충족"] else "미달"
            if not row["기준 충족"]:
                data["부족 점수"] = f'{row["부족 점수"]}점'
            if not i:
                data["제시 점수"] = f'{comparison["제시 점수"]}점'
                anchors.append(data["제시 점수"])
            anchors.append(("충족", "충분", "기준을 넘", "기준에 도달", "기준에 해당") if row["기준 충족"] else data["부족 점수"])
        sections.append(("해당 학과 재학생에게 적용되는 시험 점수 기준을 설명한다. 시험 최저점과 제시 점수를 대조하고 "
                         "점수 조건의 충족 여부와 부족분을 짧게 답한다. 전체 졸업인증 판정은 하지 않는다.", data, anchors))
    return sections
