"""Bind a published graduation overview to its handbook edition, department and study track."""
import re

from .query_trace import run
from .university_graph import DEPARTMENTS, norm

YEAR = re.compile(r"(?<!\d)((?:19|20)?\d{2})(?=학번|학년도|년입학)")
OVERVIEW = re.compile(r"졸업(?:이수)?(?:요건|조건|기준|최소요건)|졸업(?:을)?(?:하려면|하려면은|하기위해).{0,24}(?:뭐|무엇|요건|어떤조건|필요한조건|어떻게해야)")
SPECIFIC = re.compile(r"과목|수업|성적표|이수내역|이수목록|파일|엑셀|판정|충족여부|미충족|부족|남았|이수했|들은|"
                      r"인증|논문|졸업시험|면제|대체|편입|경과|소급|입학전|재수강|수강신청|외국어|선수|"
                      r"영역|몇학점|총학점만|전공학점만|교양학점만|초과|교직|자격증|취득|신청기간")
CORE = ("졸업총학점", "전공합계", "교양합계")
SCOPED_TRACKS = """UNWIND $scope_ids AS scope_id
    MATCH (scope:UniversityScope {id:scope_id})-[:COVERS]->(p:UniversityPage)
          -[:HAS_EVIDENCE]->(u:UniversityEvidence {kind:'학점구조'})
    WHERE u.department = scope.title
    RETURN DISTINCT properties(u) AS row ORDER BY row.page,row.id"""


def rule_sources(units):
    overview, substitutes = [], {}
    for key, row in units.items():
        if row["chapter"] != "졸업" or row["kind"] != "본문" or row.get("department"):
            continue
        text = norm(row["text"])
        if all(term in text for term in ("이수학점", "졸업논문", "졸업인증", "통과")):
            overview.append(key)
        if all(term in text for term in ("졸업논문", "제출", "대체")):
            substitutes.setdefault(row["page"], []).append(key)
    return overview, substitutes


def requested_tracks(question, track_names):
    """Resolve stated study tracks, including a negated plan, before selecting a credit row."""
    q = norm(question)
    shorthand = {"복수전공": "복전", "부전공": "부전", "단일전공": "단일"}
    selected, excluded = [], []
    for track in dict.fromkeys(track_names):
        terms = sorted({track, shorthand.get(track, track)}, key=len, reverse=True)
        mentions = list(re.finditer("|".join(map(re.escape, terms)), q))
        if not mentions:
            continue
        negatives = [re.match(r"(?:은|는|을|를|이|가)?(?:할)?(?:계획|예정|생각)?(?:은|는|이|가)?"
                              r"(?:없(?:는|고|어|습니다|음|이)|없이|아니(?:고|라)|아닌|말고|빼고|제외|안(?:해|하|할)|하지않)", q[m.end():])
                     for m in mentions]
        (excluded if all(negatives) else selected).append(track)
    if selected or not excluded:
        return selected
    if "단일전공" in track_names and "단일전공" not in excluded and not re.search("나머지|다른유형|유형별|모든유형", q):
        return ["단일전공"]
    return [track for track in track_names if track not in excluded]


def is_overview(question):
    q = norm(question)
    return bool(OVERVIEW.search(q) and not SPECIFIC.search(q))


def overview_plan(university, question, subjects, track_names, *, scope_id=None):
    if not subjects or not is_overview(question):
        return None
    q = norm(question)
    years = {int(y) + (2000 if len(y) == 2 else 0) for y in YEAR.findall(q)}
    if len(years) > 1:
        return None
    parents = {university.session_profiles.get(subject, (subject, None))[0] for subject in subjects}
    scopes = [s for s in university.scopes if s["kind"] in DEPARTMENTS and s["title"] in parents
              and (scope_id is None or s["id"]==scope_id)]
    if {s["title"] for s in scopes} != parents:
        return None
    tracks = requested_tracks(q, track_names)
    return {"op": "graduation_overview", "subjects": list(subjects),
            "scope_ids": [s["id"] for s in scopes], "cohort": next(iter(years), 2026),
            "tracks": tracks,
            "compare_tracks": bool(re.search("유형별|모든유형|전공별|유형마다|전부비교", q)),
            "fields": list(CORE)}


def read_overview(university, session, plan, values_from_row, fetch):
    if plan["cohort"] != 2026:
        return {"확인할 적용 교육과정": {"요청 학번": plan["cohort"], "학과": plan["subjects"],
                                   "현재 학과 학점구조표의 입학연도": 2026}}, []
    scoped = [r["row"] for r in run(session, SCOPED_TRACKS, scope_ids=plan["scope_ids"])]
    selected, missing, available = [], [], {}
    for subject in plan["subjects"]:
        local_ids = set(university.by_dept.get(subject, ()))
        parent = university.session_profiles.get(subject, (subject, None))[0]
        ranges = [(s["start"],s["end"]) for s in university.scopes if s["id"] in plan["scope_ids"] and s["title"]==parent]
        indexed = {k for k in local_ids if university.units[k]["kind"] == "학점구조" and
                   any(start<=university.units[k]["page"]<=end for start,end in ranges)}
        options = {university.units[k]["track"] for k in indexed}
        available[subject] = sorted({r["track"] for r in scoped if r["id"] in indexed})
        target = set(plan["tracks"])
        if not target:
            target = options if plan["compare_tracks"] or "단일전공" not in options else {"단일전공"}
        if not target:
            missing.append({"학과": subject, "확인할 항목": list(CORE)})
        ids = {k for k in indexed if university.units[k]["track"] in target}
        rows = {r["id"]: r for r in scoped if r["id"] in ids and r.get("track") in target}
        # Some source tables have a missing scope edge or a grouped subtotal. Recover
        # only a matching row from the same verified department and printed track.
        absent = ids - rows.keys()
        if absent:
            for record in run(session, fetch, ids=sorted(absent)):
                row = record["r"]
                parent = university.session_profiles.get(subject, (subject, None))[0]
                if row["id"] in absent and row.get("department") == parent and row.get("track") in target:
                    rows[row["id"]] = row
        for track in sorted(target - {r["track"] for r in rows.values()}):
            missing.append({"학과": subject, "이수유형": track, "확인할 항목": list(CORE)})
        for row in sorted(rows.values(), key=lambda r: (r["page"], r["id"])):
            # values_from_row reads both normalized properties and this row's original
            # labelled cells, including grouped major subtotals such as nursing.
            values = values_from_row(row)
            gaps = [label for label in CORE if not isinstance(values.get(label), (float, int))]
            display = university.session_labels.get(row["id"], subject)
            if gaps:
                missing.append({"학과": display, "이수유형": row["track"], "확인할 항목": gaps})
            selected.append((row, {"학과": display, "이수유형": row["track"],
                                   **{label: values[label] for label in (*CORE, "졸업잔여학점") if label in values},
                                   **({"원표의 전공별 소계": values["원표의전공별소계"]} if values.get("원표의전공별소계") else {})}))
    table = {"입학연도": plan["cohort"], "공개 학점 기준": [values for _, values in selected],
             "이 학과의 표에서 확인한 이수유형": available, "요청한 이수유형": plan["tracks"]}
    if missing:
        table["같은 학과와 유형의 표에서 확인되지 않은 항목"] = missing
    rules = [r["r"] for r in run(session, fetch, ids=university.graduation_rules)] if selected and university.graduation_rules else []
    if rules:
        table["학점표와 함께 적용하는 졸업 규정"] = [row["text"] for row in rules]
    return {"학과 이수유형별 졸업학점": table}, [*(row for row, _ in selected), *rules]
