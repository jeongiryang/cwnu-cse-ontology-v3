"""Read department statistics at their printed row and column intersections."""
from bisect import bisect_left
from collections import defaultdict
import json
import re
import unicodedata

from .university_graph import norm


COUNT_CREDIT = re.compile(r"(\d+)\s*\(\s*(\d+(?:\.\d+)?)\s*\)")
LEGEND = re.compile(r"(◉|◎|〇|○|◯|공란|빈칸)\s*[:：]\s*연계성\s*(높음|적음|없음)")
QUOTED = re.compile(r"""['"‘“『「]([^'"’”』」]+)['"’”』」]""")
TOTAL = {"계", "합계", "총계"}
OFFERING_COUNT = re.compile(
    r"(?:개설|편성)(?:한|하는|된|되는)?(?:총|전체)?(?:교과목|과목|강좌|수업)"
    r"(?:(?:이|은|는|가)?(?:총)?몇(?:개|과목|종|강좌)|(?:개)?수(?=$|가|는|를|와|만|도|의|각각|얼마|몇|알려|보여|비교|인가|야|예요))"
)
MARKS = {"", "◉", "◎", "〇", "○", "◯"}


def label(text):
    return re.sub(r"[^가-힣a-z0-9]", "", unicodedata.normalize("NFKC", text).casefold())


def table_kind(row, page_legend):
    if row["kind"] != "표행" or not row["department"] or row["chapter"] != "전공 교육과정":
        return None
    text, caption = norm(row["text"]), norm(row["caption"] or "")
    if "개설과목수" in text and "1학기=" in text and "2학기=" in text:
        return "개설현황"
    if ("전공능력별" in caption or "전공능력기반=전공과목" in text) and len(COUNT_CREDIT.findall(row["text"])) >= 2:
        return "전공능력별 편성 규모"
    if len(LEGEND.findall(row["caption"] or "")) >= 2 or (page_legend and "핵심역량=" in text):
        return "핵심역량 연계성"
    return None


def catalogue_size(row):
    """Read the printed number of courses and their credit sum from the total column."""
    pairs=json.loads(row.get("table_cells") or row.get("values") or "[]")
    for heading,value in pairs[1:]:
        if label(heading) in TOTAL and (pair:=COUNT_CREDIT.fullmatch(value.strip())):
            return int(pair[1]),float(pair[2])
    return None


def term_columns(question, headings):
    # The combined-semester column is distinct from each single semester.
    text = re.sub(r"\s+", "", question)
    text = re.sub(r"1[,，·ㆍ/]2학기|양학기|두학기모두", "1,2학기", text)
    text = re.sub(r"1,2학기(?:개설)?(?:칸|과목)?[은는을를]?(?:따로두|제외|빼고)", "", text)
    aliases = {re.sub(r"\s+", "", h): h for h in headings if norm(h) not in TOTAL | {"비고"}}
    if "1,2학기" in aliases:
        text = text.replace("1,2학기", "통합학기")
        aliases["통합학기"] = aliases.pop("1,2학기")
    return [h for _, h in sorted((text.index(term), h) for term, h in aliases.items() if term and term in text)]


def semester_request(question, headings):
    q = label(question)
    total = next((h for h in headings if label(h) in TOTAL), None)
    seasonal = next((h for h in headings if "계절" in h), None)
    combined = next((h for h in headings if re.sub(r"\s+", "", h) in {"1,2학기","1·2학기","1ㆍ2학기"}), None)
    single = [h for h in headings if label(h) in ("1학기","2학기")]
    exclude = r"(?:빼|뺀|제외|제하|제한나머지)"
    if seasonal and total and re.search("계절(?:수업|학기|과목)?.{0,6}"+exclude, q):
        return [total, seasonal], "계절 제외"
    if len(single)==2 and all(label(h) in q for h in single) and re.search("전용|각학기만|공통.{0,6}"+exclude, q):
        return single, "합계"
    if combined and total and re.search("12학기|양학기|두학기모두", q) and re.search("두번|중복|한번|한차례", q):
        return [combined,total], "합산 단위"
    return None


def position(key):
    return tuple(map(int, re.search(r":p(\d+):t(\d+):r(\d+)$", key).groups()))


class DepartmentTables:
    def __init__(self, units, session_labels, section_pages):
        self.rows = defaultdict(list)
        self.legends = {}
        self.special_tracks = {}
        self.catalogue_tracks = {}
        shift_rows = defaultdict(list)
        track_rows = defaultdict(list)
        for key, row in units.items():
            if row["kind"] == "교과목" and key in session_labels:
                shift_rows[row["department"]].append((position(key), session_labels[key]))
            if row["kind"]=="교과목" and (title:=re.search(r"[❚▌]\s*([가-힣A-Za-z0-9·ㆍ ]{1,30}?트랙)\s*(?:※|$)", row["caption"] or "")):
                track_rows[row["department"]].append((position(key),title[1].strip()))
            if row["kind"] != "본문":
                continue
            if "핵심역량" in row["text"] and len(LEGEND.findall(row["text"])) >= 2:
                self.legends[row["page"]] = key
            source = section_pages.get(row["page"], "")
            # The previous degree catalogue can end on the same page where the
            # commissioned track begins. Only the statistics after its title belong to it.
            if ("주문식교육과정" in norm(row["text"]) and source.count("개설과목수") == 1
                    and 0 <= source.find("주문식교육과정") < source.index("개설과목수")):
                names = re.findall(r"❚\s*([^\n❚]+)", row["text"])
                self.special_tracks[row["page"]] = ["주문식 교육과정", *names]
        for values in (*shift_rows.values(),*track_rows.values()):
            values.sort()

        for key, row in units.items():
            kind = table_kind(row, self.legends.get(row["page"]))
            if not kind:
                continue
            pairs = json.loads(row["table_cells"])
            if len(pairs) < 2:
                continue
            if kind == "핵심역량 연계성" and (not pairs[0][1] or any(v.strip() not in MARKS for _, v in pairs[1:])):
                continue
            shift = session_labels.get(key)
            preceding = shift_rows.get(row["department"])
            if kind == "개설현황" and not shift and preceding:
                previous = bisect_left(preceding, (position(key), ""))
                if previous:
                    shift = preceding[previous - 1][1]
            tracks=track_rows.get(row["department"])
            if kind=="개설현황" and tracks:
                previous=bisect_left(tracks,(position(key),""))
                if previous:self.catalogue_tracks[key]=tracks[previous-1][1]
            self.rows[row["department"]].append((key, kind, pairs[0][1], [h for h, _ in pairs[1:]], shift, row["page"]))

    def select(self, question, department, session_profiles, *, physical_page=None):
        q = label(question)
        quoted = {label(s) for s in QUOTED.findall(question)}
        named_rows={label(m[1]) for m in QUOTED.finditer(question)
                    if re.match(r"\s*(?:이라는\s*|라는\s*)?행(?:에서|의|에|을|은|\s|$)",question[m.end():])}
        unquoted = label(QUOTED.sub(" ", question))

        def mentioned(name):
            target = label(name)
            return bool(target) and (target in quoted or target in unquoted)

        dep = session_profiles.get(department, (department, None))[0]
        selected = []
        calculations = {}
        for key, kind, row_name, headings, shift, page in self.rows.get(dep, ()):
            if physical_page is not None and page != physical_page:
                continue
            if department in session_profiles and shift != department:
                continue
            if kind == "개설현황":
                request = semester_request(question, headings)
                count_question = OFFERING_COUNT.search(q)
                if not request and not count_question and not re.search("개설현황|편성현황|학기별.{0,10}(?:편성|개설|과목수|과목현황)", q):
                    continue
                tracks = self.special_tracks.get(page, [])
                if tracks and not ("주문식" in q or any(mentioned(v) for v in tracks[1:])):
                    continue
                if not tracks and "주문식" in q:
                    continue
                columns = request[0] if request else term_columns(question, headings)
                if request:
                    calculations[key] = request[1]
                elif not columns:
                    total_only=count_question and not re.search("학기별|계절별",q)
                    columns = [h for h in headings if label(h) in TOTAL] if total_only else [h for h in headings if label(h) != "비고"]
                elif re.search("전체|합계|총계|총몇", q):
                    columns.extend(h for h in headings if label(h) in TOTAL)
            else:
                columns = [h for h in headings if label(h) not in TOTAL | {"비고", ""} and mentioned(h)]
                columns.sort(key=lambda h: q.index(label(h)))
                if kind == "핵심역량 연계성":
                    if (named_rows and label(row_name) not in named_rows or not mentioned(row_name)
                            or not re.search("연계|연결|강하게|더강|수준|높음|적음|없음|표시|기호|연관|강도", q)):
                        continue
                elif not re.search("몇|과목수|학점|편성규모|괄호|총계|합계|숫자", q):
                    continue
                elif not columns and re.search("전공능력별|능력별편성", q) and re.search("전체|합계|총계", q):
                    columns = [h for h in headings if label(h) in TOTAL]
            if columns:
                selected.append((key, kind, list(dict.fromkeys(columns)), shift, page))

        explicit_page = re.search(r"(\d+)\s*(?:쪽|페이지|면)", question)
        if explicit_page:
            selected = [entry for entry in selected if entry[4] == int(explicit_page[1])]
        track_names={}
        if len(selected)>1 and all(r[1]=="개설현황" and r[0] in self.catalogue_tracks for r in selected):
            track_names={r[0]:self.catalogue_tracks[r[0]] for r in selected}
            explicit={k for k,name in track_names.items() if mentioned(name)}
            if explicit:selected=[r for r in selected if r[0] in explicit]
        distinct_sessions = (
            len(selected) > 1 and all(entry[1] == "개설현황" and entry[3] for entry in selected)
            and len({entry[3] for entry in selected}) == len(selected)
        )
        distinct_tracks=bool(track_names and len(set(track_names.values()))==len(track_names))
        if len(selected) != 1 and not distinct_sessions and not distinct_tracks:
            return None
        _, kind, columns, _, page = selected[0]
        arithmetic = ""
        if re.search("차이|얼마나더", q):
            arithmetic = "차이"
        elif re.search("합치|합쳐|더하|두.{0,8}합|합산", q):
            arithmetic = "합계"
        arithmetic = calculations.get(selected[0][0],arithmetic)
        ids = [r[0] for r in selected]
        if kind == "핵심역량 연계성" and page in self.legends:
            ids.append(self.legends[page])
        return {"op": "department_table", "subjects": [department], "ids": ids, "table_kind": kind,
                "columns": columns, "arithmetic": arithmetic, "sessions": {r[0]: r[3] for r in selected if r[3]},
                **({"catalogue_tracks":track_names} if distinct_tracks else {})}


def count_cells(pairs):
    values = {h: v.strip() for h, v in pairs if label(h) != "비고"}
    known = {h: int(v) for h, v in values.items() if v.isdecimal()}
    totals = [known[h] for h in known if label(h) in TOTAL]
    if len(totals) != 1:
        return known
    # A dash alone does not mean zero. It is zero when the other non-negative
    # components already account for the full printed total.
    counts = [n for h, n in known.items() if label(h) not in TOTAL]
    unknown = {h: v for h, v in values.items() if h not in known}
    if sum(counts) == totals[0] and all(v in {"", "-", "–", "—"} for v in unknown.values()):
        known.update(dict.fromkeys(unknown, 0))
    return known


def table_packet(plan, rows):
    source_rows = [r for r in rows if r["kind"] == "표행"]
    if not source_rows:
        return {"학과 통계표 조회": "해당 행을 확인할 수 없음"}
    if len(source_rows) > 1:
        groups=plan.get("catalogue_tracks") or plan["sessions"]
        by_session = [
            table_packet({**plan, "subjects": [groups[r["id"]]]}, [r])["조회한 학과 통계표"]
            for r in source_rows
        ]
        key="트랙별 개설현황" if plan.get("catalogue_tracks") else "주·야간별 개설현황"
        return {"조회한 학과 통계표": {"학과": plan["subjects"][0], key:by_session}}

    row = source_rows[0]
    pairs = json.loads(row["values"])
    source = dict(pairs[1:])
    kind = plan["table_kind"]
    counts = count_cells(pairs[1:]) if kind == "개설현황" else {}
    legend = dict(LEGEND.findall(" ".join([row["caption"] or "", *(r["text"] for r in rows if r["kind"] == "본문")])))
    found = {}
    for h in plan["columns"]:
        if h not in source:
            continue
        raw = source[h].strip()
        if h in counts:
            found[h] = {"개설 과목 수": counts[h]}
            if not raw.isdecimal():
                found[h]["원표 기재"] = raw or "공란"
        elif kind == "전공능력별 편성 규모" and (match := COUNT_CREDIT.fullmatch(raw)):
            credit = float(match[2])
            found[h] = {"편성 과목 수": int(match[1]), "편성 학점": int(credit) if credit.is_integer() else credit}
        elif kind == "핵심역량 연계성":
            symbol = raw or next((s for s in ("공란", "빈칸") if s in legend), "")
            if symbol in legend:
                found[h] = {"연계성": legend[symbol], "표 기호": symbol}
        if h not in found:
            found[h] = {"원표 기재": raw or "공란"}
    facts = {"학과": plan["subjects"][0], "표": kind, "행": pairs[0][1], "해당 열": found}
    selected = [v for k, v in found.items() if label(k) not in TOTAL]
    arithmetic = plan["arithmetic"]
    if kind=="개설현황" and arithmetic=="계절 제외":
        total=next((counts[k] for k in found if label(k) in TOTAL and k in counts),None)
        season=next((counts[k] for k in found if "계절" in k and k in counts),None)
        if total is not None and season is not None and total>=season:
            facts["계절 제외 개설 과목 수"]=total-season
    if kind=="개설현황" and arithmetic=="합산 단위":
        # The printed total is evidence of how the single columns and the combined column are counted.
        totals=[v for h,v in counts.items() if label(h) in TOTAL]
        parts=[h for h,_ in pairs[1:] if label(h) not in TOTAL | {"비고"}]
        if len(totals)==1 and all(h in counts for h in parts) and sum(counts[h] for h in parts)==totals[0]:
            facts["합계와 대조한 각 열의 반영 횟수"]=1
    if kind == "개설현황" and arithmetic == "차이":
        single = [v for k, v in found.items() if norm(k) in ("1학기", "2학기")]
        if len(single) == 2:
            selected = single
    if arithmetic and len(selected) == 2:
        result = {}
        for k, value in selected[0].items():
            other = selected[1].get(k)
            if isinstance(value, (int, float)) and isinstance(other, (int, float)):
                result[k] = abs(value - other) if arithmetic == "차이" else value + other
        if result:
            facts["선택한 두 열의 " + arithmetic] = result
    return {"조회한 학과 통계표": facts}
