"""Reconstruct the 2026 CWNU excerpt from its printed text and table geometry."""
from __future__ import annotations

import collections
import hashlib
import json
from pathlib import Path
import re
from typing import Any


NAMESPACE = "cwnu-cse-pdf19-v3"
PDF_SHA256 = "8ee5ee9d45fde0b00f8c42dc5aa513a46ec6a28bed4db50af25a049ae2dac004"
ORIGINAL_SHA256 = "0d800318dc367a89518f9be6be8f559092474bf00b3573e14bd37b6c44b54471"
SOURCE_ID = "pdf19:curriculum:2026"
_PAGE_MAP = {**{p: p + 32 for p in range(1, 14)}, **{p: p + 245 for p in range(14, 20)}}
_COMMON_GENERAL_MINIMUM = f"{SOURCE_ID}:page:01:table:01:general-minimum"
_CODE = re.compile(r"(?:GEA|CDA)\d{4}(?!\d)")
_LABEL = re.compile(r"[A-Za-z][A-Za-z0-9_]*\Z")
_MAJOR_ABILITIES = ["전공기초능력", "주체적 창의력", "팀워크 능력", "문제해결 능력", "연구 능력"]
_CORE_COMPETENCIES = ["지역형 리더", "창의적 사고", "실용적 융복합", "의사소통", "글로벌"]
_CREDIT_LABELS = {"foundation_credits": "기초교양", "balanced_credits": "균형교양", "expanded_credits": "확대교양",
    "general_remaining_credits": "교양 잔여학점", "general_total_credits": "교양 합계", "major_foundation_credits": "전공기초",
    "major_required_credits": "전공필수", "major_elective_credits": "최소전공 전공선택", "major_advanced_credits": "심화전공",
    "major_total_credits": "전공 합계", "graduation_remaining_credits": "졸업 잔여학점", "graduation_total_credits": "졸업 총학점",
    "minimum_major_implemented": "최소전공학점 시행 여부"}


class LiteralGraphError(ValueError):
    """A bounded error message, never an input path or credential."""


def _canonical(value: Any) -> bytes:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")


def _digest(value: Any) -> str:
    return hashlib.sha256(_canonical(value)).hexdigest()


def _clean(value: Any) -> str:
    return re.sub(r"\s+", "", str(value or ""))


def _display(value: Any) -> str:
    return re.sub(r"\s+", " ", str(value or "")).strip()


def _box(value):
    return [round(float(v), 4) for v in value] if value is not None else None


def _inside(char, box):
    x = (char["x0"] + char["x1"]) / 2
    y = (char["top"] + char["bottom"]) / 2
    return box[0] - .15 <= x <= box[2] + .15 and box[1] - .15 <= y <= box[3] + .15


def _lines(chars):
    """Keep every visible glyph; group by baseline, not extraction reading order."""
    groups: list[list[dict]] = []
    for ch in sorted(chars, key=lambda c: (round(c["top"], 1), c["x0"])):
        if not ch.get("text"):
            continue
        group = next((g for g in groups[-4:] if abs(g[0]["top"] - ch["top"]) < 2.2), None)
        if group is None:
            groups.append([ch])
        else:
            group.append(ch)
    result = []
    for group in groups:
        group.sort(key=lambda c: c["x0"])
        chunks, last = [], None
        for c in group:
            if last is not None and c["x0"] - last["x1"] > max(2, c.get("size", 8) * .22):
                chunks.append(" ")
            chunks.append(c["text"])
            last = c
        result.append({"text": "".join(chunks).strip(), "bbox": _box((min(c["x0"] for c in group), min(c["top"] for c in group), max(c["x1"] for c in group), max(c["bottom"] for c in group))), "glyph_count": len(group)})
    return result


class _Builder:
    def __init__(self):
        self.nodes: dict[str, dict] = {}
        self.edges: dict[str, dict] = {}
        self.issues: list[dict] = []
        self.pages: dict[int, dict] = {}
        self.tables: dict[tuple[int, int], dict] = {}
        self.course_ids: list[str] = []
        self.semantic_units: set[str] = set()
        self.pdf = None

    def node(self, ident, label, props, *, layer="semantic", eligible=True):
        source_ids = list(dict.fromkeys(props.get("source_unit_ids", [])))
        data = {"id": ident, "namespace": NAMESPACE, "layer": layer, "active": True,
                "answer_eligible": eligible if layer == "semantic" else False,
                "source_unit_ids": source_ids, **props}
        if layer == "semantic":
            data.setdefault("name", props.get("text", label)[:100])
            data.setdefault("kind", label)
            data.setdefault("text", props.get("name", ""))
            data.setdefault("source_kind", "curriculum_pdf")
            data.setdefault("review_state", "source_verified")
            data.setdefault("scope", "2026학년도 컴퓨터공학과" if data.get("excerpt_page", 0) >= 14 else "2026학년도 교양 교육과정")
        node = {"id": ident, "labels": ["CurriculumLiteral", label], "properties": data}
        if ident in self.nodes and self.nodes[ident] != node:
            raise LiteralGraphError("duplicate node identity with different content")
        self.nodes[ident] = node
        if layer == "semantic":
            for unit in source_ids:
                self.edge(ident, "GROUNDED_IN", unit, {"source_unit_ids": [unit]})
                self.semantic_units.add(unit)
        return ident

    def edge(self, start, typ, end, props=None):
        props = dict(props or {})
        ident = "edge:" + _digest([start, typ, end, props])[:28]
        self.edges[ident] = {"id": ident, "start": start, "end": end, "type": typ, "properties": {"namespace": NAMESPACE, **props}}
        return ident

    def ref(self, page, units):
        return {"source_unit_ids": list(units), "excerpt_page": page, "printed_page": _PAGE_MAP[page] - 8,
                "original_pdf_page": _PAGE_MAP[page], "source_kind": "curriculum_pdf", "source_document_id": SOURCE_ID}

    def semantic(self, ident, label, props, page, units, *, eligible=True):
        return self.node(ident, label, {**self.ref(page, units), **props}, eligible=eligible)

    def concept(self, label, name, page, units):
        raw_name = _display(name)
        compact = _clean(raw_name)
        if label == "Competency":
            canonical = {_clean(n): n for n in _CORE_COMPETENCIES}
            name = canonical.get(compact.removesuffix("역량"), raw_name)
        elif label == "MajorAbility":
            canonical = {_clean(n): n for n in _MAJOR_ABILITIES}
            canonical.update({_clean(n).removesuffix("능력"): n for n in _MAJOR_ABILITIES})
            name = canonical.get(compact, raw_name)
        elif label == "GeneralArea":
            canonical = {"자연과학기술의이해": "자연·과학·기술의이해"}
            name = canonical.get(compact.replace("·", ""), raw_name)
        else:
            name = raw_name
        key = f"concept:{label}:" + _digest(name)[:18]
        if key not in self.nodes:
            self.semantic(key, label, {"name": name, "text": name, "source_labels": [raw_name]}, page, units)
        else:
            node = self.nodes[key]["properties"]
            if raw_name not in node["source_labels"]:
                node["source_labels"].append(raw_name)
            for unit in units:
                if unit not in node["source_unit_ids"]:
                    node["source_unit_ids"].append(unit)
                    self.edge(key, "GROUNDED_IN", unit, {"source_unit_ids": [unit]})
                    self.semantic_units.add(unit)
        return key


def _extract_sources(b: _Builder, pdf_path: Path, original_pdf_path: Path | None):
    try:
        import pdfplumber
        from pypdf import PdfReader
    except ImportError as exc:
        raise LiteralGraphError("PDF ingestion requires pdfplumber and pypdf") from exc
    raw = pdf_path.read_bytes()
    if hashlib.sha256(raw).hexdigest() != PDF_SHA256:
        raise LiteralGraphError("PDF identity differs from this audited source profile")
    reader = PdfReader(pdf_path)
    if len(reader.pages) != 19:
        raise LiteralGraphError("PDF excerpt must have all nineteen audited pages")
    original_verified = False
    if original_pdf_path is not None:
        if hashlib.sha256(original_pdf_path.read_bytes()).hexdigest() != ORIGINAL_SHA256:
            raise LiteralGraphError("approved original source identity mismatch")
        original = PdfReader(original_pdf_path)
        if any(_clean(reader.pages[i - 1].extract_text()) != _clean(original.pages[_PAGE_MAP[i] - 1].extract_text()) for i in range(1, 20)):
            raise LiteralGraphError("excerpt page differs from approved original")
        original_verified = True
    b.node(SOURCE_ID, "SourceDocument", {"title": "2026 교육과정(교양이수요건+컴공교육과정)", "sha256": PDF_SHA256,
        "original_sha256": ORIGINAL_SHA256, "page_count": 19, "original_identity_verified": original_verified,
        "source_kind": "curriculum_pdf", "authority": "curriculum", "source_unit_ids": []}, layer="source")
    pdf = pdfplumber.open(pdf_path)
    b.pdf = pdf
    for pno, page in enumerate(pdf.pages, 1):
        pageid = f"{SOURCE_ID}:page:{pno:02d}"
        original_page = _PAGE_MAP[pno]
        page_text = reader.pages[pno - 1].extract_text() or ""
        b.node(pageid, "SourcePage", {"source_document_id": SOURCE_ID, "source_sha256": PDF_SHA256,
            "excerpt_page": pno, "printed_page": original_page - 8, "original_pdf_page": original_page,
            "text": page_text, "width": page.width, "height": page.height,
            "glyph_count": len(page.chars), "source_unit_ids": []}, layer="source")
        b.edge(SOURCE_ID, "HAS_PAGE", pageid)
        record = {"id": pageid, "text": page_text, "lines": [], "tables": []}
        b.pages[pno] = record
        for index, line in enumerate(_lines(page.chars), 1):
            lid = f"{pageid}:line:{index:04d}"
            b.node(lid, "SourceUnit", {"unit_kind": "glyph_line", **line, "source_sha256": PDF_SHA256,
                "excerpt_page": pno, "printed_page": original_page - 8, "original_pdf_page": original_page,
                "source_document_id": SOURCE_ID, "source_unit_ids": []}, layer="source")
            b.edge(pageid, "HAS_UNIT", lid)
            record["lines"].append({"id": lid, **line})
        for tno, found in enumerate(page.find_tables(), 1):
            # The dotted roadmap's default table finder merges all ability
            # columns. Reconstruct it below from its actual column/term boxes.
            if pno == 15 and tno == 2:
                rows, boxes = _roadmap_grid(page, found)
            else:
                rows, boxes = found.extract(), [r.cells for r in found.rows]
            tableid = f"{pageid}:table:{tno:02d}"
            b.node(tableid, "Table", {"unit_kind": "table", "table_index": tno,
                "text": "\n".join(" | ".join(str(c or "") for c in row) for row in rows),
                "bbox": _box(found.bbox), "excerpt_page": pno, "printed_page": original_page - 8,
                "original_pdf_page": original_page, "source_sha256": PDF_SHA256,
                "source_document_id": SOURCE_ID, "source_unit_ids": []}, layer="source")
            b.edge(pageid, "HAS_TABLE", tableid)
            item = {"id": tableid, "rows": rows, "cell_ids": [], "row_ids": [], "boxes": boxes, "bbox": found.bbox}
            b.tables[pno, tno] = item
            record["tables"].append(item)
            for ri, row in enumerate(rows):
                rid = f"{tableid}:row:{ri:03d}"
                b.node(rid, "TableRow", {"unit_kind": "table_row", "row_index": ri,
                    "text": " | ".join(str(c or "") for c in row), "excerpt_page": pno,
                    "printed_page": original_page - 8, "original_pdf_page": original_page,
                    "source_sha256": PDF_SHA256, "source_document_id": SOURCE_ID, "source_unit_ids": []}, layer="source")
                b.edge(tableid, "HAS_ROW", rid)
                item["row_ids"].append(rid)
                cellids = []
                for ci, value in enumerate(row):
                    cid = f"{rid}:cell:{ci:02d}"
                    bbox = boxes[ri][ci] if ci < len(boxes[ri]) else None
                    state = "merged_continuation" if value is None else "blank" if value == "" else "text"
                    b.node(cid, "TableCell", {"unit_kind": "table_cell", "row_index": ri, "column_index": ci,
                        "text": value or "", "cell_state": state, "bbox": _box(bbox), "excerpt_page": pno,
                        "printed_page": original_page - 8, "original_pdf_page": original_page,
                        "source_sha256": PDF_SHA256, "source_document_id": SOURCE_ID, "source_unit_ids": []}, layer="source")
                    b.edge(rid, "HAS_CELL", cid)
                    cellids.append(cid)
                item["cell_ids"].append(cellids)
    return original_verified


def _roadmap_grid(page, table):
    """Read the dotted grid using header X bounds and actual semester Y bounds."""
    original = table.extract()
    columns = table.rows[0].cells
    ability_boxes = columns[2:8]
    if len(ability_boxes) != 6 or any(box is None for box in ability_boxes):
        raise LiteralGraphError("roadmap header geometry unavailable")
    rows = [original[0]]
    boxes = [list(columns)]
    for ri, row in enumerate(table.rows[1:9], 1):
        term_box = row.cells[1]
        if term_box is None:
            raise LiteralGraphError("roadmap semester geometry unavailable")
        y0, y1 = term_box[1], term_box[3]
        vals = [str((ri - 1) // 2 + 1), f"{(ri - 1) % 2 + 1}학기"]
        rowboxes = [row.cells[0], term_box]
        for col in ability_boxes:
            bbox = (col[0] + .4, y0 + .4, col[2] - .4, y1 - .4)
            value = page.crop(bbox).extract_text(x_tolerance=2, y_tolerance=3) or ""
            vals.append(value)
            rowboxes.append(bbox)
        rows.append(vals)
        boxes.append(rowboxes)
    rows.append(original[-1])
    boxes.append(list(table.rows[-1].cells))
    return rows, boxes


def _course_semantics(b):
    for (pno, tno), table in b.tables.items():
        rows = table["rows"]
        general = 2 <= pno <= 13 and len(rows[0]) == 11 and _clean(rows[0][2]) == "학수번호"
        major = pno in (17, 18) and len(rows[0]) == 12 and _clean(rows[0][3]) == "학수번호"
        if not general and not major:
            continue
        for ri, row in enumerate(rows[2:], 2):
            ci = 2 if general else 3
            if not _CODE.fullmatch(_clean(row[ci])):
                continue
            source = [table["row_ids"][ri], *table["cell_ids"][ri]]
            code = _clean(row[ci])
            offset = 0 if general else 1
            name = _clean(row[ci + 1]).replace("※", "")
            pract = _clean(row[7 + offset])
            competency = _clean(row[9])
            category = _clean(row[0] if general else row[2])
            props = {"name": name, "course_code": code, "course_name": name,
                "english_name": _display(row[ci + 2]), "category": category,
                "credits": int(_clean(row[5 + offset])), "theory_hours": int(_clean(row[6 + offset])),
                "practical_hours": None if "주" in pract else int(pract),
                "practical_weeks": int(pract.replace("주", "")) if "주" in pract else None,
                "competency": competency, "table_row": ri, "table_index": tno,
                "offering_years": [] if general else [1, 2, 3, 4] if _clean(row[0]) == "전" else [int(v) for v in re.findall(r"[1-4]", _clean(row[0]))],
                "offering_terms": [v for v in re.split(r"[,\s]+", _display(row[8] if general else row[1])) if v],
                "actual_opening_guaranteed": False, "minor_required": False if general else "※" in str(row[4])}
            if general:
                props.update(area=_clean(row[1]), related_department=_display(row[10]))
            else:
                props.update(major_ability_main=_clean(row[10]), major_ability_secondary=_clean(row[11]), area="")
            text = f"{name}({code}): {category}, {props['credits']}학점, "
            if props["offering_years"]:
                text += ",".join(map(str, props["offering_years"])) + "학년 "
            text += ",".join(props["offering_terms"]) + " 편성. "
            if general:
                text += f"교양영역 {props['area']}, 관련학과 {props['related_department']}. "
            text += f"핵심역량 {competency}. 영문명 {props['english_name']}. 이론 {props['theory_hours']}시수, "
            text += f"실습 {props['practical_weeks']}주." if props["practical_weeks"] is not None else f"실기 {props['practical_hours']}시수."
            if not general:
                text += f" 전공능력 주 {props['major_ability_main']}, 부 {props['major_ability_secondary']}. 부전공 필수 표시: {'있음' if props['minor_required'] else '없음'}."
            props["text"] = text
            ident = table["row_ids"][ri] + ":offering"
            b.semantic(ident, "CourseOffering", props, pno, source)
            b.course_ids.append(ident)
            comp = b.concept("Competency", competency, pno, [table["cell_ids"][ri][9]])
            b.edge(ident, "HAS_COMPETENCY", comp, {"source_unit_ids": source})
            if general:
                area = b.concept("GeneralArea", props["area"], pno, [table["cell_ids"][ri][1]])
                b.edge(ident, "IN_GENERAL_AREA", area, {"source_unit_ids": source})
            else:
                for field, typ in [("major_ability_main", "HAS_MAIN_ABILITY"), ("major_ability_secondary", "HAS_SECONDARY_ABILITY")]:
                    for namepart in filter(None, props[field].split("/")):
                        ability = b.concept("MajorAbility", namepart, pno, source)
                        b.edge(ident, typ, ability, {"source_unit_ids": source})
    bycode = collections.defaultdict(list)
    for ident in b.course_ids:
        bycode[b.nodes[ident]["properties"]["course_code"]].append(ident)
    for code, ids in bycode.items():
        if len(ids) > 1:
            b.issues.append({"id": "duplicate-code:" + code, "status": "conflict", "kind": "source_code_collision",
                "course_code": code, "node_ids": ids, "message": "원문에서 같은 코드가 서로 다른 과목 행에 사용됨. 행을 병합하거나 원문 코드를 수정하지 않음."})
            for ident in ids:
                b.nodes[ident]["properties"]["code_conflict"] = True
                b.nodes[ident]["properties"]["review_state"] = "conflict"


def _alignment_semantics(b):
    for pno, tno, left_kind, right_kind in [(14, 1, "UniversityEducationalGoal", "EducationalGoal"),
            (14, 2, "EducationalGoal", "MajorAbility"), (15, 1, "Competency", "MajorAbility")]:
        t = b.tables[pno, tno]
        for ri, row in enumerate(t["rows"][1:], 1):
            for ci, symbol in enumerate(row[1:], 1):
                if symbol not in ("◉", "〇", ""):
                    raise LiteralGraphError("alignment cell is not a known literal symbol")
                subject, target = _display(row[0]), _display(t["rows"][0][ci])
                strength = {"◉": "high", "〇": "low", "": "none"}[symbol]
                word = {"high": "연계성 높음", "low": "연계성 적음", "none": "연계성 없음"}[strength]
                unit = t["cell_ids"][ri][ci]
                sources = [unit, t["cell_ids"][ri][0], t["cell_ids"][0][ci]]
                ident = unit + ":alignment"
                b.semantic(ident, "Alignment", {"name": f"{subject} → {target}", "subject": subject,
                    "target": target, "strength": strength, "symbol": symbol, "text": f"{subject}와 {target}: {word}. 원문 기호 {symbol or '공란'}.",
                    "subject_kind": left_kind, "target_kind": right_kind}, pno, sources)
                s = b.concept(left_kind, subject, pno, sources)
                e = b.concept(right_kind, target, pno, sources)
                b.edge(s, "HAS_ALIGNMENT", ident, {"source_unit_ids": sources})
                b.edge(ident, "ALIGNS_TO", e, {"source_unit_ids": sources})


def _roadmap_semantics(b):
    t = b.tables[15, 2]
    lookup = {_clean(b.nodes[i]["properties"]["course_name"]): i for i in b.course_ids if b.nodes[i]["properties"]["course_code"].startswith("CDA")}
    for ri, row in enumerate(t["rows"][1:9], 1):
        for ci in range(2, 7):
            value = row[ci] or ""
            unit = t["cell_ids"][ri][ci]
            source = [unit, t["cell_ids"][0][ci], *t["cell_ids"][ri][:2]]
            ability = _display(t["rows"][0][ci])
            terms = [str(v).strip() for v in re.split(r"[⋅∙]", value) if str(v).strip()]
            # A visually blank ability/semester cell is explicitly preserved;
            # no course or prerequisite is inferred from blank space.
            if not terms:
                b.semantic(unit + ":roadmap-empty", "RoadmapCell", {"name": f"{row[0]}학년 {row[1]} {ability}",
                    "year": int(row[0]), "term": row[1], "major_ability": ability, "placement_names": [],
                    "cell_state": "blank", "meaning": "해당 칸에 과목 기재 없음",
                    "relation_semantics": "literal_blank_only",
                    "text": f"{row[0]}학년 {row[1]} {ability}: 원문 로드맵의 해당 칸에 과목 기재 없음. 공란은 미개설·금지·능력 부재·선수관계를 뜻하지 않음."}, 15, source)
            for index, term in enumerate(terms):
                name = _clean(term).replace("*", "")
                required_symbol = "*" in term
                ident = unit + f":placement:{index}"
                b.semantic(ident, "RoadmapPlacement", {"name": name, "course_name": name, "year": int(row[0]),
                    "term": row[1], "major_ability": ability, "required_mark": required_symbol,
                    "placement_kind": "course",
                    "text": f"교육과정 로드맵: {row[0]}학년 {row[1]}, {ability} 열에 {name}{'(*)' if required_symbol else ''} 배치. 선수과목 관계를 뜻하지 않음."}, 15, source)
                if name in lookup:
                    b.edge(ident, "PLACES_COURSE", lookup[name], {"source_unit_ids": source})
                elif ci < 7:
                    b.issues.append({"id": ident + ":unresolved", "status": "needs_review", "kind": "roadmap_name_unmatched",
                        "name": name, "message": "원문 로드맵 이름이 편성표의 이름과 직접 일치하지 않음; 임의로 과목을 연결하지 않음."})
                concept = b.concept("MajorAbility" if ci < 7 else "ExtracurricularProgram", ability if ci < 7 else name, 15, source)
                b.edge(ident, "IN_ABILITY_COLUMN" if ci < 7 else "HAS_PROGRAM", concept, {"source_unit_ids": source})
    program_units = [t["cell_ids"][ri][7] for ri in range(1, 9)]
    # A glyph can cross a logical row boundary. Cropping both half-rows would
    # duplicate it, so read the original spanning program column exactly once.
    first, last = t["boxes"][1][7], t["boxes"][8][7]
    program_box = (first[0], first[1], last[2], last[3])
    chars = [c for c in b.pdf.pages[14].chars if _inside(c, program_box)]
    program_lines = _lines(chars)
    program = _clean("".join(line["text"] for line in program_lines))
    if program:
        placements = []
        for ri in range(1, 9):
            box = t["boxes"][ri][7]
            if any(_inside(c, box) and c["text"].strip() for c in chars):
                placements.append({"year": (ri - 1) // 2 + 1, "term": str((ri - 1) % 2 + 1)})
        years = sorted({p["year"] for p in placements})
        b.semantic(t["id"] + ":extracurricular", "ExtracurricularProgram", {"name": program,
            "text": f"원문 교육과정 로드맵 비교과 프로그램명 열: {program}. 선수관계나 특정 학기 이수 의무를 추가하지 않는다.",
            "years": years, "year": years[0] if len(years) == 1 else None,
            "visual_placements": placements, "term_requirement_not_stated": True}, 15, program_units)
    notes = t["rows"][-1][2]
    for index, note in enumerate(filter(None, re.split(r"[∙⋅]", notes or ""))):
        label = "Requirement" if "필수교과목" in note else "OfferingPolicy"
        b.semantic(t["id"] + f":note:{index}", label, {"name": _display(note), "text": _display(note),
            "modality": "required" if label == "Requirement" else "available", "relation_semantics": "literal_note_not_prerequisite"}, 15, t["cell_ids"][-1])


def _resolve_merged(table, ri, ci):
    """Inherit only from a physical cell whose bbox covers this logical row."""
    value = table["rows"][ri][ci]
    if value is not None:
        return value, table["cell_ids"][ri][ci]
    row_boxes = [bb for bb in table["boxes"][ri] if bb is not None]
    if not row_boxes:
        return None, table["cell_ids"][ri][ci]
    # The shortest physical cell in the logical row is not vertically merged.
    # Taking the union of all bboxes would select the midpoint of a multirow
    # department/category cell and accidentally inherit from another row.
    smallest = min(row_boxes, key=lambda bb: bb[3] - bb[1])
    y = (smallest[1] + smallest[3]) / 2
    for previous in range(ri - 1, -1, -1):
        bb = table["boxes"][previous][ci]
        if bb is not None and bb[1] <= y <= bb[3]:
            return table["rows"][previous][ci], table["cell_ids"][previous][ci]
    return None, table["cell_ids"][ri][ci]


def _requirement_source_rows(table):
    """Resolve row membership from physical cells, never equal credit values."""
    return {ri: [_resolve_merged(table, ri, ci) for ci in range(6)]
            for ri in range(2, len(table["rows"]))}


def _requirement_credit_groups(table, rows):
    groups = {}
    for column, role in ((4, "required"), (5, "optional")):
        by_cell = collections.defaultdict(list)
        for ri, values in rows.items():
            by_cell[values[column][1]].append(ri)
        for unit, members in by_cell.items():
            literal = _clean(rows[members[0]][column][0])
            if len(members) < 2 or not literal.isdigit():
                continue
            categories = list(dict.fromkeys(_clean(rows[ri][0][0]) for ri in members))
            areas = list(dict.fromkeys(re.sub(r"^\d+\.", "", _clean(rows[ri][1][0]))
                                       for ri in members if _clean(rows[ri][1][0])))
            methods = list(dict.fromkeys(_display(rows[ri][2][0]) for ri in members))
            role_name = "필수학점란" if role == "required" else "선택학점란"
            props = {"name": "·".join(categories) + " " + role_name + " 공유 합계",
                "credits": int(literal), "credits_literal": literal, "credit_role": role,
                "categories": categories, "areas": areas,
                "method": methods[0] if len(methods) == 1 else "", "comparator": "at_least",
                "field_source_units": {"credits": unit},
                "text": f"공통 교양 이수표 {role_name}의 병합 셀에 기재된 공유 합계는 {literal}학점이다. "
                    + "범위: " + "·".join(categories) + "; " + "·".join(areas)
                    + ". 구성 행마다 이 학점을 반복 요구하거나 나누어 요구하는 뜻이 아니며, 열의 구분 자체로 새 이수 의무를 추가하지 않는다."}
            units = list(dict.fromkeys([unit, *[source for ri in members for _, source in rows[ri][:4]]]))
            groups[unit + ":credit-group:" + role] = {"properties": props, "units": units,
                "members": members, "column": column, "unit": unit}
    return groups


def _requirement_credit_scope(rows, ri, column):
    value, unit = rows[ri][column]
    shared = sum(values[column][1] == unit for values in rows.values()) > 1
    return ("shared_group_total" if _clean(value).isdigit() else "shared_non_numeric") if shared else "row_total"


def _common_general_minimum(table, source_lines):
    """Bind a marked common total to its explicit minimum clause and notes.

    A trailing symbol is not generally a number. This source profile accepts
    the table total only when the independently printed minimum agrees and
    every marker in its header/total has its actual explanatory source line.
    """
    totals = [(ri, values) for ri, values in _requirement_source_rows(table).items()
              if _clean(values[0][0]) in {"계", "합계", "총계"}]
    if len(totals) != 1:
        raise LiteralGraphError("common minimum has no unique source total")
    ri, values = totals[0]
    literal, cell = _clean(values[4][0]), values[4][1]
    marked = re.fullmatch(r"(\d+)(\*+)", literal)
    clauses = [(line, re.search(r"교양과목이수학점은(\d+)학점이상", _clean(line["text"])))
               for line in source_lines]
    clauses = [(line, match) for line, match in clauses if match]
    if not marked or len(clauses) != 1 or int(marked[1]) != int(clauses[0][1][1]):
        raise LiteralGraphError("common minimum total and explicit source clause disagree")
    clause, _ = clauses[0]
    markers = {marked[2]}
    for row in table["rows"][:2]:
        for value in row:
            if match := re.search(r"최소이수학점(\*+)", _clean(value)):
                markers.add(match[1])
    notes = []
    seen = collections.Counter()
    for line in source_lines:
        match = re.match(r"^(\*+)[^*]", line["text"].lstrip())
        if match and match[1] in markers:
            notes.append(line)
            seen[match[1]] += 1
    if set(seen) != markers or any(count != 1 for count in seen.values()):
        raise LiteralGraphError("common minimum source footnotes are missing or ambiguous")
    props = {"name": "공통 교양 최소 이수학점", "metric": "general_total_credits",
        "credits": int(marked[1]), "credits_literal": literal, "comparator": "at_least",
        "modality": "required", "conditions": [clause["text"]],
        "exceptions": [line["text"] for line in notes],
        "field_source_units": {"credits": cell, "credits_literal": cell,
            "conditions": [clause["id"]], "exceptions": [line["id"] for line in notes]},
        "text": clause["text"] + " 원문 총계: " + literal + ". "
            + " ".join(line["text"] for line in notes)}
    return {"id": table["id"] + ":general-minimum", "properties": props,
        "units": [table["row_ids"][ri], cell, clause["id"], *[line["id"] for line in notes]]}


def _requirements_semantics(b):
    # Common general education table: every row remains separate, while one
    # physical numeric cell owns its total only once across all member rows.
    t = b.tables[1, 1]
    source_rows = _requirement_source_rows(t)
    credit_groups = _requirement_credit_groups(t, source_rows)
    for ri, source_values in source_rows.items():
        (category, category_unit), (area, area_unit), (method, method_unit), \
            (selection, selection_unit), (compulsory, credits_unit), (optional, optional_unit) = source_values
        name = _display(area or category)
        credits_scope = _requirement_credit_scope(source_rows, ri, 4)
        optional_scope = _requirement_credit_scope(source_rows, ri, 5)
        vals = {"category": _clean(category), "area": re.sub(r"^\d+\.", "", _clean(area)),
                "method": _display(method), "selection": _display(selection),
                "credits_literal": _clean(compulsory), "optional_credits_literal": _clean(optional),
                "credits_scope": credits_scope, "optional_credits_scope": optional_scope}
        num = re.fullmatch(r"\d+", vals["credits_literal"])
        owns_number = num is not None and credits_scope == "row_total"
        vals.update(name=name, credits=int(num.group()) if owns_number else None, comparator="at_least" if owns_number else "not_numeric",
                    modality="required" if num else "not_stated", conditions=["원문 각주 대상별 예외 적용"],
                    exceptions=["야간·재직자·성인학습자 관련 학과·계약학과의 영역별 최소이수학점 예외", "편입생 교양이수 의무 없음"],
                    text=f"공통 교양 이수표: {name}, 구분 {_display(category)}, 이수방법 {_display(method)} {_display(selection)}, 필수학점란 {_display(compulsory) or '공란'}, 선택학점란 {_display(optional) or '공란'}. 각주 예외와 컴공 기본이수 구조표의 범위를 함께 구분한다.")
        if credits_scope == "shared_group_total":
            vals["text"] += " 필수학점란 숫자는 연결된 공유 합계의 값이며 이 행 단독의 최소학점이 아니다."
        if optional_scope == "shared_group_total":
            vals["text"] += " 선택학점란 숫자는 연결된 공유 합계의 값이며 이 행마다 따로 요구되는 학점이 아니다."
        units = list(dict.fromkeys([*t["cell_ids"][ri], category_unit, area_unit, method_unit, selection_unit, credits_unit, optional_unit]))
        ident = t["row_ids"][ri] + ":requirement"
        b.semantic(ident, "Requirement", vals, 1, units)
        if vals["area"]:
            concept = b.concept("GeneralArea", vals["area"], 1, units)
            b.edge(ident, "REQUIRES_AREA", concept, {"source_unit_ids": units})
    for ident, group in credit_groups.items():
        b.semantic(ident, "RequirementCreditGroup", group["properties"], 1, group["units"])
        for ri in group["members"]:
            b.edge(t["row_ids"][ri] + ":requirement", "SHARES_CREDIT_GROUP", ident,
                {"source_unit_ids": [group["unit"]]})
    minimum = _common_general_minimum(t, b.pages[1]["lines"])
    b.semantic(minimum["id"], "CreditThreshold", minimum["properties"], 1, minimum["units"])
    # English exemption is a typed test/score rule, with the exact printed
    # score kept alongside any numeric parsing (Level, IBT, New TEPS, etc.).
    t = b.tables[1, 2]
    exemption_ids = []
    for ri, row in enumerate(t["rows"][1:], 1):
        units = t["cell_ids"][ri]
        test, score = _display(row[1]), _display(row[2])
        ident = t["row_ids"][ri] + ":exemption"
        b.semantic(ident, "Exemption", {"name": f"대학영어 이수 면제 {test} {score}", "test": test,
            "score_literal": score, "requirement_target": "기초교양 글로벌의사소통 대학영어Ⅰ·Ⅱ",
            "credit_recognition": False, "replacement_general_credits_required": True,
            "conditions": [f"{test} 공인시험 성적이 {score} 기준 충족"],
            "text": f"{test}: {score}. 기준을 충족하면 글로벌의사소통 대학영어 교과목의 필수이수 면제. 학점 인정은 아니며 면제받은 학점만큼 다른 교양을 추가 이수하여 교양 최소학점을 충족해야 한다."}, 1, units)
        exemption_ids.append(ident)
    # Preserve the paragraph-level qualifications using their literal lines.
    source_lines = b.pages[1]["lines"]
    for title, tokens, label in [
        ("교양 영역별 최소학점 예외", ["야간", "편입생"], "RequirementException"),
        ("교양 최소 26학점 대상", ["26", "사범"], "RequirementException"),
        ("영어 면제는 학점 인정이 아님", ["면제", "학점"], "ExemptionCondition"),
        ("교양 졸업 인정 상한", ["42", "50"], "CreditRecognitionCap")]:
        selected = [l for l in source_lines if all(v in _clean(l["text"]) for v in tokens)]
        if not selected:
            continue
        units = [l["id"] for l in selected]
        props = {"name": title, "text": " ".join(l["text"] for l in selected), "conditions": [], "exceptions": []}
        if label == "CreditRecognitionCap":
            props.update(credits=42, arts_credits=50, comparator="at_most", excess_graduation_recognition=False)
        ident = f"{SOURCE_ID}:page:01:policy:" + _digest(title)[:12]
        b.semantic(ident, label, props, 1, units)
        if label == "ExemptionCondition":
            for ex in exemption_ids:
                b.edge(ex, "HAS_CONDITION", ident, {"source_unit_ids": units})
    # Physical table rows rather than degree-name guesses determine inheritance.
    t = b.tables[16, 2]
    fieldnames = ["foundation_credits", "balanced_credits", "expanded_credits", "general_remaining_credits", "general_total_credits",
                  "major_foundation_credits", "major_required_credits", "major_elective_credits", "major_advanced_credits", "major_total_credits",
                  "graduation_remaining_credits", "graduation_total_credits", "minimum_major_implemented"]
    for ri in range(3, len(t["rows"])):
        track = _display(t["rows"][ri][1])
        if not track:
            raise LiteralGraphError("degree track row has no printed label")
        props = {"name": f"컴퓨터공학과 {track} 기본이수 학점구조", "degree_track": track,
                 "conditions": [f"이수유형 {track}"], "department": "컴퓨터공학과"}
        props["field_source_units"] = {}
        units = list(t["cell_ids"][ri])
        for ci, field in enumerate(fieldnames, 2):
            value, unit = _resolve_merged(t, ri, ci)
            units.append(unit)
            props["field_source_units"][field] = unit
            literal = _clean(value)
            props[field] = int(literal) if literal.isdigit() else None
            props[field + "_literal"] = literal
        props["text"] = f"컴퓨터공학과 {track}: " + ", ".join(f"{_CREDIT_LABELS[name]}={props[name + '_literal'] or '공란'}" for name in fieldnames)
        ident = t["row_ids"][ri] + ":track"
        b.semantic(ident, "CurriculumTrack", props, 16, list(dict.fromkeys(units)))
        for field in fieldnames:
            if props[field] is not None:
                b.semantic(ident + ":" + field, "CreditThreshold", {"name": f"{track} {_CREDIT_LABELS[field]}", "degree_track": track,
                    "metric": field, "credits": props[field], "credits_literal": props[field + "_literal"],
                    "comparator": "at_least", "modality": "required", "conditions": [f"이수유형 {track}"],
                    "text": f"컴퓨터공학과 {track} 기본이수 학점구조표 {_CREDIT_LABELS[field]}: {props[field]}학점."}, 16, list(dict.fromkeys(units)))
    # The PDF says recommended, not mandatory. Source rows retain the proposed
    # study year/term separately from the general catalogue's offering terms.
    t = b.tables[16, 1]
    for ri, row in enumerate(t["rows"][1:], 1):
        code = _clean(row[1])
        source = t["cell_ids"][ri]
        ident = t["row_ids"][ri] + ":recommendation"
        b.semantic(ident, "Recommendation", {"name": _clean(row[2]), "course_code": code,
            "course_name": _clean(row[2]), "credits": int(_clean(row[3])), "modality": "recommended",
            "required": False, "suggested_year_term": _clean(row[5]), "area_literal": _display(row[0]),
            "text": f"학과 권장 교과목: {_clean(row[2])}({code}), {row[3]}학점, 권장 이수학기 {row[5]}. 원문 표제는 학과 권장 교과목이다."}, 16, source)
        for target in b.course_ids:
            if b.nodes[target]["properties"]["course_code"] == code:
                b.edge(ident, "RECOMMENDS", target, {"source_unit_ids": source})


def _aggregate_semantics(b):
    # Every source aggregate is an asserted table value, not a re-derived total.
    for (pno, tno), t in b.tables.items():
        rows = t["rows"]
        general = 2 <= pno <= 13 and len(rows[0]) == 11 and _clean(rows[0][2]) == "학수번호"
        major = pno in (17, 18) and len(rows[0]) == 12 and _clean(rows[0][3]) == "학수번호"
        if not (general or major):
            continue
        for ri, row in enumerate(rows[2:], 2):
            # Merged labels can place a printed sum marker in any column.
            if not any(_clean(value) in {"계", "합계", "총계"} for value in row):
                continue
            items = [{"column_index": ci,
                "column_header": _clean(rows[1][ci]) or _display(rows[0][ci]),
                "literal": value} for ci, value in enumerate(row) if value is not None]
            credit_col = 5 if general else 6
            fields = {"credits_literal": credit_col, "theory_hours": credit_col + 1, "practical_hours": credit_col + 2}
            props = {"name": "교과목 편성표 합계", "table_index": tno, "row_index": ri, "values": items,
                "credits_literal": row[credit_col], "theory_hours": int(_clean(row[credit_col + 1])),
                "practical_hours": int(_clean(row[credit_col + 2])),
                "field_source_units": {field: t["cell_ids"][ri][ci] for field, ci in fields.items()},
                "text": f"원문 {pno}쪽 교과목 편성표 합계: " + " | ".join(str(v or "") for v in row)
                    + f". 학점란 원문 표기 {row[credit_col]}, 이론 {row[credit_col + 1]}시수, 실기 {row[credit_col + 2]}시수. 괄호 값의 의미는 원문에서 확인되지 않음."}
            b.semantic(t["row_ids"][ri] + ":aggregate", "TableAggregate", props, pno,
                [t["row_ids"][ri], *t["cell_ids"][ri]])
    for pno, tno in [(16, 3), (16, 4), (18, 2), (19, 2), (19, 3)]:
        t = b.tables[pno, tno]
        for ri, row in enumerate(t["rows"][1:], 1):
            label = _display(next((v for v in row if v), "공란 행"))
            if (pno, tno) == (16, 4) and ri < 2:
                continue
            items = []
            for ci, value in enumerate(row):
                if value is None:
                    continue
                items.append({"column_index": ci, "column_header": _display(t["rows"][0][ci]), "literal": _display(value)})
            props = {"name": label, "table_index": tno, "row_index": ri, "values": items,
                     "text": f"원문 {pno}쪽 집계표: " + " | ".join(str(v or "") for v in row)}
            if pno == 19:
                years = [int(value) for value in re.findall(r"\d{4}", str(row[0]))]
                props.update(curriculum_year_from=years[0], curriculum_year_to=years[-1],
                    scope="과거 교육과정 적용 대상", current_2026_automatic_application=False,
                    conditions=["교육과정 적용연도 " + _display(row[0])])
            if (pno, tno) == (16, 4):
                names = ["1학년1학기", "1학년2학기", "2학년1학기", "2학년2학기", "3학년1학기", "3학년2학기", "4학년1학기", "4학년2학기"]
                inherited = [_resolve_merged(t, ri, ci) for ci in range(3)]
                props["category_path"] = [_display(value) for value, _ in inherited if value]
                props["name"] = _display(" ".join(props["category_path"])) or label
                props["allocations"] = [{"year": i // 2 + 1, "term": str(i % 2 + 1), "credits": int(row[i + 3]) if str(row[i + 3] or "").isdigit() else None,
                    "literal": row[i + 3] or "", "name": names[i]} for i in range(8)]
                props["total_literal"] = row[11] or ""
            b.semantic(t["row_ids"][ri] + ":aggregate", "TableAggregate", props, pno, t["cell_ids"][ri])
    t = b.tables[19, 1]
    for ri, row in enumerate(t["rows"][1:], 1):
        years = [int(v) for v in re.findall(r"\d{4}", str(row[0]))]
        text = _display(row[1])
        ident = t["row_ids"][ri] + ":transition"
        props = {"name": f"{_display(row[0])} 교육과정 경과조치", "text": text,
            "curriculum_year_from": years[0], "curriculum_year_to": years[-1], "conditions": ["교육과정 적용연도 " + _display(row[0])],
            "scope": "과거 교육과정 적용 대상", "current_2026_automatic_application": False}
        b.semantic(ident, "TransitionProvision", props, 19, t["cell_ids"][ri])
        for index, clause in enumerate(filter(None, re.split(r"▸", row[1]))):
            b.semantic(ident + f":clause:{index}", "TransitionClause", {**props, "name": _display(clause)[:100], "text": _display(clause),
                "modality": "required" if "필히" in clause else "exempt" if "해제" in clause or "면제" in clause else "policy"}, 19, t["cell_ids"][ri])
    # This explicit note belongs only to the nested 2021--2024 table. It
    # supplies no meaning for the unrelated parenthesized page-18 value.
    t = b.tables[19, 3]
    notes = [line for line in b.pages[19]["lines"] if _clean(line["text"]) == "*()학점:최소전공인정학점"]
    if len(notes) != 1 or _clean(t["rows"][1][3]) != "57(35)":
        raise LiteralGraphError("historical parenthesized-credit source needs review")
    note = notes[0]
    aggregate = t["row_ids"][1] + ":aggregate"
    scope = {"curriculum_year_from": 2021, "curriculum_year_to": 2024,
        "scope": "과거 교육과정 적용 대상", "current_2026_automatic_application": False,
        "conditions": ["교육과정 적용연도 2021~2024"]}
    footnote = b.semantic(note["id"] + ":footnote", "SourceStatement", {**scope,
        "name": "2021~2024 최소전공인정학점 각주", "text": note["text"], "statement_role": "footnote"}, 19, [note["id"]])
    units = [t["row_ids"][1], t["cell_ids"][1][3], note["id"]]
    threshold = b.semantic(aggregate + ":minimum-major-recognized", "CreditThreshold", {**scope,
        "name": "2021~2024 최소전공인정학점", "metric": "minimum_major_recognized_credits",
        "credits": 35, "credits_literal": "35", "comparator": "at_least", "modality": "required",
        "text": "2021~2024 교육과정 적용 대상의 전공선택 57(35) 표기에서 괄호 안 35학점은 원문 각주에 따른 최소전공인정학점이다."}, 19, units)
    for start, end in [(footnote, aggregate), (footnote, threshold), (threshold, aggregate)]:
        b.edge(start, "CLARIFIES", end, {"source_unit_ids": units})


def _restriction_semantics(b):
    t = b.tables[2, 1]
    # This is five vertically stacked entries in a single extracted data row.
    row = t["rows"][1]
    codes = _CODE.findall(row[2])
    values = [str(row[i] or "").splitlines() for i in (1, 3, 4)]
    if len(codes) != 5 or any(len(v) != 5 for v in values):
        raise LiteralGraphError("course restriction stacked rows need review")
    page = b.pdf.pages[1]
    dept_box = t["boxes"][1][0]
    departments = _lines([c for c in page.chars if _inside(c, dept_box)])
    for i, code in enumerate(codes):
        matches = [m for m in page.search(code, regex=False) if t["bbox"][1] <= m["top"] <= t["bbox"][3]]
        if len(matches) != 1:
            raise LiteralGraphError("restriction code coordinates ambiguous")
        code_y = (matches[0]["top"] + matches[0]["bottom"]) / 2
        department = min(departments, key=lambda d: abs((d["bbox"][1] + d["bbox"][3]) / 2 - code_y))["text"]
        category, name, credit = (v[i] for v in values)
        props = {"name": name, "course_code": code, "course_name": name, "restricted_department": department,
            "category": category, "credits_hours_literal": credit, "reason": _display(row[5]),
            "text": f"학과별 수강제한 교양: {department}, {category} {name}({code}), {credit}. {_display(row[5])}"}
        b.semantic(t["row_ids"][1] + f":restriction:{i}", "CourseRestriction", props, 2, t["cell_ids"][1])


def _body_semantics(b):
    for pno, page in b.pages.items():
        for index, line in enumerate(page["lines"]):
            box = line["bbox"]
            # A line may span several cells. Those values are represented by
            # typed table entities; preserve the independent text reading too.
            in_table = any(t["bbox"][1] - 1 <= (box[1] + box[3]) / 2 <= t["bbox"][3] + 1
                           and t["bbox"][0] <= (box[0] + box[2]) / 2 <= t["bbox"][2] for t in page["tables"])
            if in_table:
                continue
            text = line["text"]
            label = "SourceStatement"
            props = {"name": text[:100], "text": text, "statement_role": "literal_text", "conditions": [], "exceptions": []}
            if box[1] < 65 or text.startswith(("Ⅰ", "Ⅱ", "Ⅲ")) or re.match(r"\d+[.．]\s", text):
                label = "DocumentStructure"
                props["statement_role"] = "heading_or_page_furniture"
            if pno == 14:
                goal = re.search(r"(?:^|\s)([1-4])\)\s*(.+)", text)
                if goal:
                    label = "EducationalGoal"
                    props.update(goal_index=int(goal.group(1)), name="학과 교육목표 " + goal.group(1), definition=goal.group(2).strip())
                elif "▶" in text:
                    label = "TalentProfile"
                    props["definition"] = text.split("▶", 1)[1].strip()
                elif text.startswith("-") or " - " in text:
                    label = "CareerField"
                    props["definition"] = text.split("-", 1)[1].strip()
                elif re.match(r"[①②③④⑤]", text):
                    label = "MajorAbilityDefinition"
            if pno == 1 and ("면제" in text or "최소" in text or "초과" in text or "인정" in text or "야간" in text):
                label = "PolicyStatement"
                props["statement_role"] = "general_education_policy_or_qualification"
            ident = b.semantic(line["id"] + ":meaning", label, props, pno, [line["id"]], eligible=label != "DocumentStructure")
            if label == "EducationalGoal":
                concept = b.concept("EducationalGoal", props["name"], pno, [line["id"]])
                b.nodes[concept]["properties"].update(definition=props["definition"], text=props["name"] + ": " + props["definition"])
                b.edge(ident, "DEFINES", concept, {"source_unit_ids": [line["id"]]})
    # Curriculum and department are grounded in the actual heading, not an
    # external assumption that everything in the PDF applies to this student.
    units = [l["id"] for l in b.pages[14]["lines"] if "컴" in l["text"]][:3]
    if not units:
        raise LiteralGraphError("department identity heading missing")
    dep = b.semantic("literal:department:computer-engineering", "Department", {"name": "컴퓨터공학과", "text": "원문 전공 교육과정의 학과: 컴퓨터공학과"}, 14, units)
    cur = b.semantic("literal:curriculum:2026", "Curriculum", {"name": "2026학년도 교양·컴퓨터공학과 교육과정",
        "curriculum_year": 2026, "text": "2026학년도 교양 교육과정 및 컴퓨터공학과 전공 교육과정. 각 규칙의 적용 대상과 과거 경과조치를 구분한다."}, 14, units)
    b.edge(cur, "FOR_DEPARTMENT", dep, {"source_unit_ids": units})
    for ident in b.course_ids:
        b.edge(cur, "HAS_OFFERING", ident, {"source_unit_ids": b.nodes[ident]["properties"]["source_unit_ids"]})


def _table_context_semantics(b):
    """Preserve table schema/row context, including real blanks and merges.

    These structural meanings are not a substitute for typed business nodes.
    They are hidden from student retrieval and make every cell inspectable.
    """
    for (pno, tno), t in b.tables.items():
        b.semantic(t["id"] + ":schema", "DocumentStructure", {"name": f"{pno}쪽 표{tno} 구조", "text": "원문 표의 행·열·병합·빈칸 구조",
            "table_index": tno, "row_count": len(t["rows"]), "column_count": max(map(len, t["rows"]))}, pno, [t["id"]], eligible=False)
        for ri, row in enumerate(t["rows"]):
            rid = t["row_ids"][ri]
            b.semantic(rid + ":row-context", "DocumentStructure", {"name": f"표{tno} 행{ri}", "text": " | ".join(str(v or "") for v in row),
                "row_index": ri, "table_index": tno, "row_role": "header" if ri == 0 else "source_row"}, pno, [rid], eligible=False)
            for ci, value in enumerate(row):
                cid = t["cell_ids"][ri][ci]
                if cid in b.semantic_units:
                    continue
                state = "merged_continuation" if value is None else "blank" if value == "" else "text"
                label = "DocumentStructure"
                b.semantic(cid + ":cell-context", label, {"name": f"표{tno} 행{ri} 열{ci}",
                    "text": str(value or ""), "row_index": ri, "column_index": ci, "cell_state": state,
                    "column_header": _display(t["rows"][0][ci]),
                    "meaning": "병합 셀의 이어짐" if state == "merged_continuation" else "원문 공란" if state == "blank" else "원문 표의 머리말 또는 구조 값"}, pno, [cid], eligible=False)
        # Keep each rendered line connected to the table content it intersects.
        for line in b.pages[pno]["lines"]:
            if line["id"] in b.semantic_units:
                continue
            x0, y0, x1, y1 = line["bbox"]
            tb = t["bbox"]
            if not (tb[1] - 1 <= (y0 + y1) / 2 <= tb[3] + 1 and tb[0] <= (x0 + x1) / 2 <= tb[2]):
                continue
            # Source line is an alternate reading of the table, not an extra
            # unverified academic rule.
            b.semantic(line["id"] + ":table-reading", "DocumentStructure", {"name": "원문 표의 텍스트 줄", "text": line["text"],
                "table_index": tno, "meaning": "표 셀에 구조화한 값의 원문 읽기 순서 보존"}, pno, [line["id"]], eligible=False)


def _coverage(b):
    units = {i for i, n in b.nodes.items() if n["properties"]["layer"] == "source" and n["labels"][-1] in {"SourceUnit", "Table", "TableRow", "TableCell"}}
    unmapped = sorted(units - b.semantic_units)
    semantic = [n for n in b.nodes.values() if n["properties"]["layer"] == "semantic"]
    bylabel = collections.Counter(n["labels"][-1] for n in semantic)
    offerings = [b.nodes[i]["properties"] for i in b.course_ids]
    alignments = [n["properties"] for n in semantic if "Alignment" in n["labels"]]
    rows = []
    for pno in range(1, 20):
        sourceids = {i for i in units if b.nodes[i]["properties"].get("excerpt_page") == pno}
        rows.append({"excerpt_page": pno, "printed_page": _PAGE_MAP[pno] - 8, "original_pdf_page": _PAGE_MAP[pno],
            "source_units": len(sourceids), "semantically_mapped_units": len(sourceids & b.semantic_units),
            "unmapped_units": sorted(sourceids - b.semantic_units),
            "course_offerings": sum(p["excerpt_page"] == pno for p in offerings),
            "semantic_nodes": sum(n["properties"].get("excerpt_page") == pno for n in semantic)})
    return {"source_units": len(units), "semantically_mapped_units": len(units & b.semantic_units), "unmapped_unit_ids": unmapped,
        "source_pages": len(b.pages), "general_course_rows": sum(p["course_code"].startswith("GEA") for p in offerings),
        "major_course_rows": sum(p["course_code"].startswith("CDA") for p in offerings),
        "general_unique_printed_codes": len({p["course_code"] for p in offerings if p["course_code"].startswith("GEA")}),
        "alignment_cells": len(alignments), "alignment_strengths": dict(collections.Counter(p["strength"] for p in alignments)),
        "roadmap_placements": bylabel["RoadmapPlacement"], "english_exemption_rows": bylabel["Exemption"],
        "restriction_rows": bylabel["CourseRestriction"], "recommendation_rows": bylabel["Recommendation"],
        "degree_track_rows": bylabel["CurriculumTrack"],
        "semantic_node_types": dict(sorted(bylabel.items())), "pages": rows,
        "semantic_review_required": [i["id"] for i in b.issues if i["status"] == "needs_review"],
        "source_conflicts_preserved": [i["id"] for i in b.issues if i["status"] == "conflict"],
        "complete": not unmapped and not any(i["status"] == "needs_review" for i in b.issues)}


def build_literal_bundle(pdf_path: Path, *, original_pdf_path: Path | None = None) -> dict:
    """Build all source and semantic content for the explicitly audited PDF19.

    No model is called, no existing graph/Registry is read, and no approval is
    manufactured. Source ambiguity is retained as an issue with row identity.
    """
    b = _Builder()
    try:
        original_verified = _extract_sources(b, Path(pdf_path), Path(original_pdf_path) if original_pdf_path is not None else None)
        _course_semantics(b)
        _alignment_semantics(b)
        _roadmap_semantics(b)
        _requirements_semantics(b)
        _aggregate_semantics(b)
        _restriction_semantics(b)
        _body_semantics(b)
        _table_context_semantics(b)
        coverage = _coverage(b)
        bundle = {"schema_version": "1.0.0", "namespace": NAMESPACE,
            "manifest": {"profile": "literal_pdf19", "source_sha256": PDF_SHA256, "original_sha256": ORIGINAL_SHA256,
                "original_identity_verified": original_verified,
                "source_page_map": [{"excerpt": p, "printed": o - 8, "original_pdf": o} for p, o in _PAGE_MAP.items()],
                "source_layers": ["curriculum_pdf"]},
            "nodes": sorted(b.nodes.values(), key=lambda n: n["id"]),
            "relationships": sorted(b.edges.values(), key=lambda e: e["id"]), "issues": b.issues, "coverage": coverage}
        bundle["manifest"]["bundle_sha256"] = _digest(bundle)
        validate_literal_bundle(bundle)
        return bundle
    finally:
        if b.pdf is not None:
            b.pdf.close()


def _validate_literal_semantic_shapes(indexed, relationships):
    """Allow only the registered source-literal fields and relation shapes.

    A source cell grounding does not authorize extra academic interpretation.
    Extend these audited profiles explicitly when adding a new sourced field;
    never accept an arbitrary property merely because a total has provenance.
    """
    common = {"id", "namespace", "layer", "active", "answer_eligible", "source_unit_ids", "name", "kind", "text",
        "source_kind", "review_state", "scope", "excerpt_page", "printed_page", "original_pdf_page", "source_document_id"}
    historical = {"conditions", "curriculum_year_from", "curriculum_year_to", "current_2026_automatic_application"}
    history_aggregate = f"{SOURCE_ID}:page:19:table:03:row:001:aggregate"
    history_threshold = history_aggregate + ":minimum-major-recognized"
    footnote = f"{SOURCE_ID}:page:19:line:0022:footnote"
    explanation_links = {(footnote, history_aggregate), (footnote, history_threshold), (history_threshold, history_aggregate)}
    protected = set()

    def exact_fields(value, fields):
        if not isinstance(value, dict) or set(value) != fields:
            raise LiteralGraphError("source-literal composite contains unregistered fields")

    for node in indexed.values():
        p, labels = node["properties"], node["labels"]
        if p.get("layer") != "semantic":
            continue
        allowed = None
        if "TableAggregate" in labels:
            match = re.fullmatch(re.escape(SOURCE_ID) + r":page:(\d{2}):table:(\d{2}):row:(\d{3}):aggregate", node["id"])
            if not match:
                raise LiteralGraphError("source-literal aggregate has no exact source-row identity")
            pno, tno, _ = map(int, match.groups())
            allowed = common | {"table_index", "row_index", "values"}
            if (pno, tno) == (18, 1):
                allowed |= {"credits_literal", "theory_hours", "practical_hours", "field_source_units"}
                exact_fields(p.get("field_source_units"), {"credits_literal", "theory_hours", "practical_hours"})
            elif (pno, tno) == (16, 4):
                allowed |= {"allocations", "category_path", "total_literal"}
                for value in p.get("allocations", []):
                    exact_fields(value, {"year", "term", "credits", "literal", "name"})
            elif pno == 19 and tno in (2, 3):
                allowed |= historical
            elif (pno, tno) not in {(16, 3), (18, 2)}:
                raise LiteralGraphError("source-literal aggregate table profile is not registered")
            if not isinstance(p.get("values"), list):
                raise LiteralGraphError("source-literal aggregate values are absent")
            for value in p["values"]:
                exact_fields(value, {"column_index", "column_header", "literal"})
        elif "RoadmapCell" in labels:
            allowed = common | {"year", "term", "major_ability", "placement_names", "cell_state", "meaning", "relation_semantics"}
        elif "RequirementCreditGroup" in labels:
            allowed = common | {"credits", "credits_literal", "credit_role", "categories", "areas", "method", "comparator", "field_source_units"}
            exact_fields(p.get("field_source_units"), {"credits"})
        elif "CreditThreshold" in labels:
            allowed = common | {"metric", "credits", "credits_literal", "comparator", "modality", "conditions"}
            if node["id"] == history_threshold:
                allowed |= historical
            elif node["id"] == _COMMON_GENERAL_MINIMUM:
                allowed |= {"exceptions", "field_source_units"}
                exact_fields(p.get("field_source_units"), {"credits", "credits_literal", "conditions", "exceptions"})
            else:
                allowed |= {"degree_track"}
                trackid, _, metric = node["id"].rpartition(":")
                track = indexed.get(trackid, {})
                tp = track.get("properties", {})
                if "CurriculumTrack" not in track.get("labels", []) or metric not in _CREDIT_LABELS or any(
                        p.get(field) != value for field, value in {"metric": metric, "credits": tp.get(metric),
                            "credits_literal": tp.get(metric + "_literal"), "degree_track": tp.get("degree_track"),
                            "source_unit_ids": tp.get("source_unit_ids")}.items()):
                    raise LiteralGraphError("credit threshold is not a field of its explicit source track")
        elif "SourceStatement" in labels and (node["id"] == footnote or p.get("statement_role") == "footnote"):
            if node["id"] != footnote:
                raise LiteralGraphError("source-literal footnote profile is not registered")
            allowed = common | historical | {"statement_role"}
        if allowed is not None:
            if set(p) - allowed:
                raise LiteralGraphError("source-literal business node contains unregistered fields")
            protected.add(node["id"])

    for edge in relationships:
        if edge["start"] not in protected and edge["end"] not in protected:
            continue
        exact_fields(edge["properties"], {"namespace", "source_unit_ids"})
        if edge["type"] == "GROUNDED_IN" and edge["start"] in protected:
            if edge["properties"]["source_unit_ids"] != [edge["end"]]:
                raise LiteralGraphError("source-literal grounding relationship lost its exact source unit")
        elif edge["type"] == "SHARES_CREDIT_GROUP" and "RequirementCreditGroup" in indexed[edge["end"]]["labels"]:
            # Exact membership and the shared physical cell are checked below.
            if "Requirement" not in indexed[edge["start"]]["labels"]:
                raise LiteralGraphError("shared credit total has no source requirement member")
        elif edge["type"] != "CLARIFIES" or (edge["start"], edge["end"]) not in explanation_links:
            raise LiteralGraphError("source-literal business relationship is not explicitly sourced")


def _validate_shared_credit_groups(indexed, groundings, relationships):
    """Reconstruct shared owners from source cell geometry after resealing too."""
    table_id = f"{SOURCE_ID}:page:01:table:01"
    raw_rows = sorted((n for n in indexed.values() if "TableRow" in n["labels"]
        and n["id"].startswith(table_id + ":row:")), key=lambda n: n["properties"]["row_index"])
    if not raw_rows or [n["properties"]["row_index"] for n in raw_rows] != list(range(len(raw_rows))):
        raise LiteralGraphError("common requirement source table rows are incomplete")
    table = {"id": table_id, "rows": [], "boxes": [], "cell_ids": [], "row_ids": []}
    for row in raw_rows:
        cells = sorted((n for n in indexed.values() if "TableCell" in n["labels"]
            and n["id"].startswith(row["id"] + ":cell:")), key=lambda n: n["properties"]["column_index"])
        if [n["properties"]["column_index"] for n in cells] != list(range(6)):
            raise LiteralGraphError("common requirement source columns are incomplete")
        table["row_ids"].append(row["id"])
        table["cell_ids"].append([n["id"] for n in cells])
        table["boxes"].append([n["properties"].get("bbox") for n in cells])
        table["rows"].append([None if n["properties"].get("cell_state") == "merged_continuation"
                              else n["properties"].get("text", "") for n in cells])
    rows = _requirement_source_rows(table)
    groups = _requirement_credit_groups(table, rows)
    expected_links = {}
    for ri, values in rows.items():
        ident = table["row_ids"][ri] + ":requirement"
        node = indexed.get(ident, {})
        p = node.get("properties", {})
        if "Requirement" not in node.get("labels", []) or p.get("layer") != "semantic":
            raise LiteralGraphError("common requirement row representation is absent")
        scope = _requirement_credit_scope(rows, ri, 4)
        literal = _clean(values[4][0])
        owns_number = literal.isdigit() and scope == "row_total"
        expected = {"credits": int(literal) if owns_number else None, "credits_literal": literal,
            "optional_credits_literal": _clean(values[5][0]), "credits_scope": scope,
            "optional_credits_scope": _requirement_credit_scope(rows, ri, 5),
            "comparator": "at_least" if owns_number else "not_numeric"}
        if (any(p.get(key) != value for key, value in expected.items())
                or type(p.get("credits")) is not (int if owns_number else type(None))):
            raise LiteralGraphError("requirement numeric ownership differs from its physical source cell")
        if any(unit not in p.get("source_unit_ids", []) or (ident, unit) not in groundings
               for _, unit in values):
            raise LiteralGraphError("requirement lost its actual shared source cell")
    actual_groups = {n["id"] for n in indexed.values() if "RequirementCreditGroup" in n["labels"]}
    if actual_groups != set(groups):
        raise LiteralGraphError("shared numeric source cells have missing or invented credit owners")
    for ident, group in groups.items():
        p = indexed[ident]["properties"]
        if (any(p.get(key) != value for key, value in group["properties"].items())
                or type(p.get("credits")) is not int or p.get("source_unit_ids") != group["units"]):
            raise LiteralGraphError("shared credit total or source membership differs from original cells")
        if (p.get("layer") != "semantic" or p.get("active") is not True or p.get("answer_eligible") is not True
                or p.get("review_state") != "source_verified" or p.get("source_document_id") != SOURCE_ID
                or p.get("source_kind") != "curriculum_pdf" or p.get("scope") != "2026학년도 교양 교육과정"
                or p.get("excerpt_page") != 1):
            raise LiteralGraphError("shared credit total escaped its audited source scope")
        for ri in group["members"]:
            expected_links[table["row_ids"][ri] + ":requirement", ident] = [group["unit"]]
    actual_links = {}
    for edge in relationships:
        if edge["type"] != "SHARES_CREDIT_GROUP":
            continue
        pair = edge["start"], edge["end"]
        if pair not in expected_links or edge["properties"].get("source_unit_ids") != expected_links[pair] or pair in actual_links:
            raise LiteralGraphError("shared credit relationship has false or repeated source membership")
        actual_links[pair] = edge["properties"]["source_unit_ids"]
    if actual_links != expected_links:
        raise LiteralGraphError("shared credit source members are incomplete")
    return table


def _validate_common_general_minimum(indexed, groundings, table):
    lines = [{"id": node["id"], "text": node["properties"]["text"]}
             for node in sorted(indexed.values(), key=lambda value: value["id"])
             if "SourceUnit" in node["labels"]
             and node["properties"].get("source_document_id") == SOURCE_ID
             and node["properties"].get("excerpt_page") == 1]
    expected = _common_general_minimum(table, lines)
    node = indexed.get(expected["id"], {})
    p = node.get("properties", {})
    if (node.get("labels") != ["CurriculumLiteral", "CreditThreshold"]
            or any(p.get(key) != value for key, value in expected["properties"].items())
            or type(p.get("credits")) is not int or p.get("source_unit_ids") != expected["units"]):
        raise LiteralGraphError("common minimum differs from its explicit source total, clause or footnotes")
    scope = {"layer": "semantic", "active": True, "answer_eligible": True,
        "review_state": "source_verified", "source_document_id": SOURCE_ID,
        "source_kind": "curriculum_pdf", "scope": "2026학년도 교양 교육과정",
        "excerpt_page": 1, "printed_page": _PAGE_MAP[1] - 8, "original_pdf_page": _PAGE_MAP[1]}
    if any(p.get(key) != value for key, value in scope.items()):
        raise LiteralGraphError("common minimum escaped its actual source applicability")
    if any((expected["id"], unit) not in groundings for unit in expected["units"]):
        raise LiteralGraphError("common minimum lost an actual source clause or footnote")


def _validate_source_completion(indexed, groundings, relationships):
    """Check audited business boundaries independently of structural coverage.

    These source-profile checks deliberately survive a recomputed bundle digest.
    Raw lines or DocumentStructure nodes cannot replace the asserted meanings.
    """
    _validate_literal_semantic_shapes(indexed, relationships)
    table = _validate_shared_credit_groups(indexed, groundings, relationships)
    _validate_common_general_minimum(indexed, groundings, table)
    def require(ident, label, *, layer="semantic"):
        node = indexed.get(ident, {})
        props = node.get("properties", {})
        if label not in node.get("labels", []) or props.get("layer") != layer or props.get("active") is not True:
            raise LiteralGraphError("audited source business representation is absent")
        if layer == "semantic" and (props.get("answer_eligible") is not True or props.get("review_state") != "source_verified"):
            raise LiteralGraphError("audited source business representation is not answer eligible")
        return props

    def grounded(ident, units):
        props = indexed[ident]["properties"]
        if any(unit not in props["source_unit_ids"] or (ident, unit) not in groundings for unit in units):
            raise LiteralGraphError("audited business meaning lost its exact row or cell grounding")

    footer_row = f"{SOURCE_ID}:page:18:table:01:row:022"
    require(footer_row, "TableRow", layer="source")
    literal_cells = {0: "계", 4: "43과목", 6: "144\n(102)", 7: "95", 8: "12"}
    for ci, literal in literal_cells.items():
        cell = require(f"{footer_row}:cell:{ci:02d}", "TableCell", layer="source")
        if cell.get("text") != literal:
            raise LiteralGraphError("audited course footer source literal changed")
    # Discover totals from every course-table column, including a merged label
    # whose printed marker does not occupy the first logical column.
    footer_rows = []
    for table in indexed.values():
        if "Table" not in table["labels"]:
            continue
        tableid = table["id"]
        pno = table["properties"].get("excerpt_page")
        header = {ci: indexed.get(f"{tableid}:row:000:cell:{ci:02d}", {}).get("properties", {}).get("text") for ci in (2, 3)}
        general = 2 <= pno <= 13 and _clean(header[2]) == "학수번호"
        major = pno in (17, 18) and _clean(header[3]) == "학수번호"
        if not (general or major):
            continue
        for row in indexed.values():
            if "TableRow" not in row["labels"] or not row["id"].startswith(tableid + ":row:") or row["properties"]["row_index"] < 2:
                continue
            cells = sorted((n for n in indexed.values() if "TableCell" in n["labels"] and n["id"].startswith(row["id"] + ":cell:")),
                key=lambda n: n["properties"]["column_index"])
            if not any(_clean(cell["properties"]["text"]) in {"계", "합계", "총계"} for cell in cells):
                continue
            footer_rows.append(row["id"])
            ident = row["id"] + ":aggregate"
            p = require(ident, "TableAggregate")
            grounded(ident, [row["id"], *[cell["id"] for cell in cells]])
            items = []
            for cell in cells:
                cp = cell["properties"]
                if cp["cell_state"] == "merged_continuation":
                    continue
                ci = cp["column_index"]
                subheader = indexed[f"{tableid}:row:001:cell:{ci:02d}"]["properties"]["text"]
                mainheader = indexed[f"{tableid}:row:000:cell:{ci:02d}"]["properties"]["text"]
                items.append({"column_index": ci, "column_header": _clean(subheader) or _display(mainheader), "literal": cp["text"]})
            credit_col = 5 if general else 6
            bycol = {cell["properties"]["column_index"]: cell for cell in cells}
            expected = {"credits_literal": bycol[credit_col]["properties"]["text"],
                "theory_hours": int(_clean(bycol[credit_col + 1]["properties"]["text"])),
                "practical_hours": int(_clean(bycol[credit_col + 2]["properties"]["text"])), "values": items,
                "row_index": row["properties"]["row_index"], "table_index": table["properties"]["table_index"],
                "field_source_units": {field: bycol[ci]["id"] for field, ci in
                    {"credits_literal": credit_col, "theory_hours": credit_col + 1, "practical_hours": credit_col + 2}.items()}}
            values = [cell["properties"]["text"] for cell in cells]
            expected["text"] = f"원문 {pno}쪽 교과목 편성표 합계: " + " | ".join(values) \
                + f". 학점란 원문 표기 {values[credit_col]}, 이론 {values[credit_col + 1]}시수, 실기 {values[credit_col + 2]}시수. 괄호 값의 의미는 원문에서 확인되지 않음."
            if any(p.get(key) != value for key, value in expected.items()) or p.get("credits") is not None:
                raise LiteralGraphError("course footer business values differ from their exact source cells")
    if footer_rows != [footer_row]:
        raise LiteralGraphError("audited course footer completeness changed")

    roadmap_table = f"{SOURCE_ID}:page:15:table:02"
    blank_columns = {1: (2, 3, 4, 6), 2: (3, 4, 5), 3: (5, 6), 4: (3, 4, 6), 5: (6,), 6: (4, 6), 7: (6,), 8: (4, 5)}
    expected_blanks = set()
    for ri, columns in blank_columns.items():
        for ci in columns:
            unit = f"{roadmap_table}:row:{ri:03d}:cell:{ci:02d}"
            cell = require(unit, "TableCell", layer="source")
            if cell.get("text") != "" or cell.get("cell_state") != "blank":
                raise LiteralGraphError("audited roadmap blank source cell changed")
            ident = unit + ":roadmap-empty"
            expected_blanks.add(ident)
            p = require(ident, "RoadmapCell")
            ability = _MAJOR_ABILITIES[ci - 2]
            year, term = (ri - 1) // 2 + 1, f"{(ri - 1) % 2 + 1}학기"
            source_units = [unit, f"{roadmap_table}:row:000:cell:{ci:02d}",
                f"{roadmap_table}:row:{ri:03d}:cell:00", f"{roadmap_table}:row:{ri:03d}:cell:01"]
            expected = {"year": year, "term": term, "major_ability": ability, "placement_names": [],
                "cell_state": "blank", "meaning": "해당 칸에 과목 기재 없음", "relation_semantics": "literal_blank_only",
                "scope": "2026학년도 컴퓨터공학과", "excerpt_page": 15,
                "text": f"{year}학년 {term} {ability}: 원문 로드맵의 해당 칸에 과목 기재 없음. 공란은 미개설·금지·능력 부재·선수관계를 뜻하지 않음."}
            if any(p.get(key) != value for key, value in expected.items()):
                raise LiteralGraphError("roadmap blank meaning exceeds or loses the source blank fact")
            grounded(ident, source_units)
    if {n["id"] for n in indexed.values() if "RoadmapCell" in n["labels"]} != expected_blanks:
        raise LiteralGraphError("audited roadmap blank business facts are incomplete")

    history_row = f"{SOURCE_ID}:page:19:table:03:row:001"
    credit_unit, year_unit = history_row + ":cell:03", history_row + ":cell:00"
    footnote_unit = f"{SOURCE_ID}:page:19:line:0022"
    for unit, label, literal in [(credit_unit, "TableCell", "57(35)"), (year_unit, "TableCell", "2021~2024"),
            (footnote_unit, "SourceUnit", "* ( )학점: 최소전공인정학점")]:
        if require(unit, label, layer="source").get("text") != literal:
            raise LiteralGraphError("audited historical footnote source literal changed")
    aggregate = history_row + ":aggregate"
    threshold = aggregate + ":minimum-major-recognized"
    footnote = footnote_unit + ":footnote"
    for ident, label in [(aggregate, "TableAggregate"), (threshold, "CreditThreshold"), (footnote, "SourceStatement")]:
        p = require(ident, label)
        expected = {"curriculum_year_from": 2021, "curriculum_year_to": 2024, "scope": "과거 교육과정 적용 대상",
            "current_2026_automatic_application": False, "conditions": ["교육과정 적용연도 2021~2024"], "excerpt_page": 19}
        if any(p.get(key) != value for key, value in expected.items()):
            raise LiteralGraphError("historical parenthesized-credit meaning escaped its source scope")
    ap = indexed[aggregate]["properties"]
    if ap.get("values") != [{"column_index": ci, "column_header": header, "literal": literal} for ci, (header, literal) in
            enumerate(zip(["교육과정 적용년도", "교양", "전공필수", "전공선택"], ["2021~2024", "26", "21", "57(35)"]))]:
        raise LiteralGraphError("historical aggregate differs from its source credits")
    tp = indexed[threshold]["properties"]
    if any(tp.get(key) != value for key, value in {"credits": 35, "credits_literal": "35", "metric": "minimum_major_recognized_credits",
            "comparator": "at_least", "modality": "required",
            "text": "2021~2024 교육과정 적용 대상의 전공선택 57(35) 표기에서 괄호 안 35학점은 원문 각주에 따른 최소전공인정학점이다."}.items()):
        raise LiteralGraphError("historical parenthesized minimum-major credit value changed")
    fp = indexed[footnote]["properties"]
    if fp.get("text") != indexed[footnote_unit]["properties"]["text"] or fp.get("statement_role") != "footnote":
        raise LiteralGraphError("explicit historical footnote meaning is missing")
    units = [history_row, credit_unit, footnote_unit]
    grounded(aggregate, [f"{history_row}:cell:{ci:02d}" for ci in range(4)])
    grounded(threshold, units)
    grounded(footnote, [footnote_unit])
    expected_links = {(footnote, aggregate), (footnote, threshold), (threshold, aggregate)}
    actual_links = set()
    for edge in relationships:
        if edge["start"] not in {footnote, threshold} or edge["type"] == "GROUNDED_IN":
            continue
        pair = (edge["start"], edge["end"])
        if edge["type"] != "CLARIFIES" or pair not in expected_links or edge["properties"].get("source_unit_ids") != units:
            raise LiteralGraphError("historical footnote relationship escaped its exact source aggregate")
        actual_links.add(pair)
    if actual_links != expected_links:
        raise LiteralGraphError("explicit historical footnote-value relationships are incomplete")


def validate_literal_bundle(bundle: dict) -> dict:
    """Reject missing coverage, altered source identity, ungrounded facts/edges."""
    if bundle.get("schema_version") != "1.0.0" or bundle.get("namespace") != NAMESPACE:
        raise LiteralGraphError("unsupported literal graph contract")
    manifest = bundle.get("manifest", {})
    if manifest.get("source_sha256") != PDF_SHA256 or manifest.get("source_layers") != ["curriculum_pdf"]:
        raise LiteralGraphError("literal source identity mismatch")
    if not re.fullmatch(r"[0-9a-f]{64}", str(manifest.get("bundle_sha256", ""))):
        raise LiteralGraphError("literal bundle content digest is absent")
    hash_input = {**bundle, "manifest": {k: v for k, v in manifest.items() if k != "bundle_sha256"}}
    if manifest["bundle_sha256"] != _digest(hash_input):
        raise LiteralGraphError("literal bundle content digest mismatch")
    nodes = bundle.get("nodes", [])
    ids = {n["id"] for n in nodes}
    if len(ids) != len(nodes):
        raise LiteralGraphError("duplicate node identifiers")
    indexed = {n["id"]: n for n in nodes}
    raw_units = {n["id"] for n in nodes if n["properties"].get("layer") == "source" and n["labels"][-1] in {"SourceUnit", "Table", "TableRow", "TableCell"}}
    represented, groundings = set(), set()
    for edge in bundle.get("relationships", []):
        if edge["start"] not in ids or edge["end"] not in ids or not _LABEL.fullmatch(edge["type"]):
            raise LiteralGraphError("invalid relationship endpoint or type")
        if edge["type"] == "GROUNDED_IN":
            if indexed[edge["start"]]["properties"].get("layer") != "semantic" or edge["end"] not in raw_units:
                raise LiteralGraphError("grounding edge does not join semantic and original units")
            represented.add(edge["end"])
            groundings.add((edge["start"], edge["end"]))
        if edge["type"] in {"PREREQUISITE", "REQUIRES_PRIOR_COURSE", "CAPSTONE_REQUIRES"}:
            raise LiteralGraphError("this source profile has no prerequisite assertions")
    counts = collections.Counter()
    for node in nodes:
        props = node["properties"]
        if not node.get("labels") or node["labels"][0] != "CurriculumLiteral" or any(not _LABEL.fullmatch(label) for label in node["labels"]):
            raise LiteralGraphError("invalid literal graph labels")
        if props.get("id") != node["id"] or props.get("namespace") != NAMESPACE:
            raise LiteralGraphError("node namespace identity mismatch")
        if props.get("layer") not in {"source", "semantic"} or type(props.get("active")) is not bool or type(props.get("answer_eligible")) is not bool:
            raise LiteralGraphError("missing node policy fields")
        source_ids = props.get("source_unit_ids")
        if not isinstance(source_ids, list) or any(i not in ids for i in source_ids):
            raise LiteralGraphError("invalid source unit references")
        if props["layer"] == "semantic":
            if not source_ids or any((node["id"], u) not in groundings for u in source_ids):
                raise LiteralGraphError("semantic node lacks bidirectional grounding evidence")
            for field in ("name", "kind", "text", "source_kind", "review_state", "scope"):
                if not isinstance(props.get(field), str):
                    raise LiteralGraphError("semantic business metadata missing")
            counts[node["labels"][-1]] += 1
        elif props["answer_eligible"]:
            raise LiteralGraphError("raw source units must not be student retrieval owners")
    _validate_source_completion(indexed, groundings, bundle["relationships"])
    if raw_units - represented:
        raise LiteralGraphError("some original units lack semantic or structural correspondence")
    cov = bundle.get("coverage", {})
    expected = {"source_pages": 19, "general_course_rows": 282, "major_course_rows": 43,
                "general_unique_printed_codes": 281, "alignment_cells": 57, "english_exemption_rows": 8,
                "restriction_rows": 5, "recommendation_rows": 3, "degree_track_rows": 5, "roadmap_placements": 36}
    if any(cov.get(k) != v for k, v in expected.items()):
        raise LiteralGraphError("audited source profile coverage counts differ")
    offerings = [n["properties"] for n in nodes if "CourseOffering" in n["labels"]]
    recomputed = {"source_pages": sum("SourcePage" in n["labels"] for n in nodes),
        "general_course_rows": sum(p.get("course_code", "").startswith("GEA") for p in offerings),
        "major_course_rows": sum(p.get("course_code", "").startswith("CDA") for p in offerings),
        "general_unique_printed_codes": len({p["course_code"] for p in offerings if p["course_code"].startswith("GEA")}),
        "alignment_cells": counts["Alignment"], "english_exemption_rows": counts["Exemption"],
        "restriction_rows": counts["CourseRestriction"], "recommendation_rows": counts["Recommendation"],
        "degree_track_rows": counts["CurriculumTrack"], "roadmap_placements": counts["RoadmapPlacement"]}
    if recomputed != expected:
        raise LiteralGraphError("actual graph content disagrees with claimed coverage")
    actual_strengths = collections.Counter(n["properties"]["strength"] for n in nodes if "Alignment" in n["labels"])
    if actual_strengths != {"high": 12, "low": 22, "none": 23}:
        raise LiteralGraphError("actual alignment cells disagree with source symbols")
    if cov.get("alignment_strengths") != {"high": 12, "low": 22, "none": 23}:
        raise LiteralGraphError("alignment strengths differ from the original matrices")
    if cov.get("unmapped_unit_ids") or not cov.get("complete"):
        raise LiteralGraphError("literal semantic coverage is incomplete or requires review")
    duplicate = [p for p in offerings if p["course_code"] == "GEA8617"]
    if len(duplicate) != 2 or len({p["course_name"] for p in duplicate}) != 2:
        raise LiteralGraphError("source code collision was silently merged")
    for p in offerings:
        cells = [indexed[i]["properties"] for i in p["source_unit_ids"] if "TableCell" in indexed[i]["labels"]]
        cells.sort(key=lambda c: c["column_index"])
        if len(cells) not in (11, 12):
            raise LiteralGraphError("course offering lost original row columns")
        values = [_clean(c["text"]) for c in cells]
        general = len(cells) == 11
        code_col = 2 if general else 3
        offset = 0 if general else 1
        expected_values = {"course_code": values[code_col], "course_name": values[code_col + 1].replace("※", ""),
            "category": values[0] if general else values[2], "credits": int(values[5 + offset]),
            "theory_hours": int(values[6 + offset]), "competency": values[9]}
        practical = values[7 + offset]
        expected_values["practical_hours"] = None if "주" in practical else int(practical)
        expected_values["practical_weeks"] = int(practical.removesuffix("주")) if "주" in practical else None
        if any(p.get(field) != value for field, value in expected_values.items()):
            raise LiteralGraphError("course academic value differs from its source cell")
        if general and (p.get("area") != values[1] or _clean(p.get("related_department")) != values[10]):
            raise LiteralGraphError("general course area or department differs from its source cell")
        if not general and (p.get("major_ability_main") != values[10] or p.get("major_ability_secondary") != values[11]):
            raise LiteralGraphError("major course ability differs from its source cell")
    for node in nodes:
        p = node["properties"]
        if "Alignment" in node["labels"]:
            value = indexed[p["source_unit_ids"][0]]["properties"]["text"]
            if p.get("symbol") != value or p.get("strength") != {"◉": "high", "〇": "low", "": "none"}.get(value):
                raise LiteralGraphError("alignment meaning differs from its source symbol")
        if "CurriculumTrack" in node["labels"]:
            for field, unit in p.get("field_source_units", {}).items():
                literal = _clean(indexed[unit]["properties"]["text"])
                expected_value = int(literal) if literal.isdigit() else None
                if p.get(field) != expected_value or p.get(field + "_literal") != literal:
                    raise LiteralGraphError("degree track value differs from its source cell")
    if any(p.get("practical_weeks") is not None and p.get("practical_hours") is not None for p in offerings):
        raise LiteralGraphError("practice period was confused with hourly practice")
    if counts["TalentProfile"] != 3 or counts["CareerField"] != 3:
        raise LiteralGraphError("department profile bullets were lost in heading text")
    goal_indices = [n["properties"]["goal_index"] for n in nodes if "EducationalGoal" in n["labels"] and "goal_index" in n["properties"]]
    if sorted(goal_indices) != [1, 2, 3, 4]:
        raise LiteralGraphError("department educational goal definitions incomplete")
    for page in [n for n in nodes if "SourcePage" in n["labels"]]:
        pno = page["properties"]["excerpt_page"]
        glyphs = sum(n["properties"].get("glyph_count", 0) for n in nodes if "SourceUnit" in n["labels"] and n["properties"].get("excerpt_page") == pno)
        if glyphs != page["properties"]["glyph_count"]:
            raise LiteralGraphError("visible source glyphs were dropped during line extraction")
    if any(n["properties"].get("modality") == "required" for n in nodes if "Recommendation" in n["labels"]):
        raise LiteralGraphError("recommendation was promoted to an obligation")
    for node in nodes:
        props = node["properties"]
        if node["id"] == SOURCE_ID:
            if props.get("sha256") != PDF_SHA256 or "SourceDocument" not in node["labels"]:
                raise LiteralGraphError("invalid source document")
        elif props.get("source_document_id") != SOURCE_ID:
            raise LiteralGraphError("node is outside the curriculum PDF")
    return {"valid": True, "nodes": len(nodes), "relationships": len(bundle["relationships"]),
            "source_units": len(raw_units), "semantic_nodes": sum(counts.values()), "coverage": cov}
