"""Rebuild regular course rows where background rectangles or dotted rules split the printed grid."""
import hashlib

import pdfplumber

from curriculum.store import save_bundle
from curriculum.university_extract import RAW, SOURCE, physical_table
from curriculum.university_graph import CODE, COURSE_LAYOUTS, ORIGINAL_SHA256, contents, norm, table_units
from evaluation.additional_holdout.reference import Source


def original_rows_in_grid(page, table):
    top, bottom = table["y"][0], table["y"][-1]
    left, right = table["x"][0], table["x"][-1]
    result = []
    for row in page["units"]:
        if row["kind"] != "교과목":
            continue
        original_number = int(row["table"].rsplit(":t", 1)[1])
        original = page["tables"][original_number - 1]
        coordinates = original["y"]
        center = (coordinates[row["row"]] + coordinates[row["row"] + 1]) / 2
        x_center = (original["x"][0] + original["x"][-1]) / 2
        if top <= center < bottom and left <= x_center < right:
            result.append(row)
    return result


def build():
    with SOURCE.open("rb") as pdf:
        if hashlib.file_digest(pdf, "sha256").hexdigest() != ORIGINAL_SHA256:
            raise ValueError("Source PDF edition mismatch")
    pages, _, _ = contents(use_catalog_layouts=False)
    candidates = {}
    for page in pages:
        if not page["department"] or page["chapter"] != "전공 교육과정":
            continue
        printed = set(CODE.findall(page["text"]))
        indexed = {row["code"] for row in page["units"] if row["kind"] == "교과목"}
        if indexed != printed:
            candidates[page["page"]] = printed

    check = Source()
    cells = set()
    corrections = {}
    options = {"vertical_strategy": "lines_strict", "horizontal_strategy": "lines_strict",
               "edge_min_length_prefilter": 0.15}
    with pdfplumber.open(SOURCE, pages=list(candidates)) as document:
        for original in document.pages:
            number = original.page_number
            if number not in candidates:
                continue
            page = pages[number - 1]
            for table in original.find_tables(options):
                rows = table.extract(x_tolerance=2, y_tolerance=3)
                if len(rows) < 2:
                    continue
                headings = {norm(value or "") for value in rows[0]}
                if not {"학수번호", "과목명", "영문명"} <= headings:
                    continue
                grid = physical_table(table)
                index = len(check.pages[number]["tables"])
                courses = [r for r in table_units(page, index + 1, grid) if r["kind"] == "교과목"]
                codes = {r["code"] for r in courses}
                original_rows = original_rows_in_grid(page, grid)
                if not codes.difference(r["code"] for r in original_rows):
                    continue
                if len(codes) != len(courses) or not codes <= candidates[number]:
                    raise ValueError(f"Course identity ambiguous on PDF page {number}")
                check.pages[number]["tables"].append(grid)
                check.tables[number, index] = {(r,c): (end_r,end_c,value)
                                                for r,c,end_r,end_c,value in grid["cells"]}
                cells.update((number,index,r,c) for r,c in check.tables[number, index])
                corrections.setdefault(str(number), []).append({
                    "grid": grid, "retired_rows": [r["id"] for r in original_rows],
                })
            original.close()
    failures = check.verify(cells, {})
    if failures:
        raise ValueError(f"Independent physical-cell readback failed at {failures[0]}")
    with RAW.open("rb") as source:
        tables_hash = hashlib.file_digest(source, "sha256").hexdigest()
    save_bundle({"pdf_sha256": ORIGINAL_SHA256, "tables_sha256": tables_hash, "pages": corrections}, COURSE_LAYOUTS)
    print(f"Verified {len(cells)} cells on {len(corrections)} pages")


if __name__ == "__main__":
    build()
