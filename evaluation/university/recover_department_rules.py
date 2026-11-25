"""Recover campus-wide department rules using the dotted row borders of the handbook."""
from bisect import bisect_right
import gzip
import hashlib
import json

import pdfplumber

from curriculum.department_rules import BUNDLE, FIELDS
from curriculum.extract import ORIGINAL_SHA256
from curriculum.university_extract import RAW, SOURCE, physical_table
from curriculum.university_graph import DOC, layout, norm


def columns(grid):
    labels = [norm(v) for v in grid[0]]
    for kind, label in FIELDS.items():
        if norm(label) in labels and "학과" in labels:
            return kind, labels, labels.index("학과"), labels.index(norm(label))


def cell(grid, row, col):
    for first, left, end, right, value in grid["cells"]:
        if first <= row < end and left <= col < right:
            return value, [grid["x"][left], grid["y"][first], grid["x"][right], grid["y"][end]]
    raise ValueError(f"Missing rule cell at row {row}, column {col}")


def build():
    with SOURCE.open("rb") as source:
        if hashlib.file_digest(source, "sha256").hexdigest() != ORIGINAL_SHA256:
            raise ValueError("The source edition changed")
    tables = {}
    with gzip.open(RAW, "rt", encoding="utf8") as source:
        for page in map(json.loads, source):
            for ti, table in enumerate(page["tables"], 1):
                if spec := columns(layout(table)):
                    tables[page["page"], ti] = table, spec[0]
    seen = set()
    records = []
    colleges = {}
    options = {"vertical_strategy": "lines_strict", "horizontal_strategy": "lines_strict",
               "edge_min_length_prefilter": 0.15}
    with pdfplumber.open(SOURCE, pages=sorted({page for page, _ in tables})) as pdf:
        for page in pdf.pages:
            number = page.page_number
            for detected in page.find_tables(options):
                grid = physical_table(detected)
                rows = layout(grid)
                if not (spec := columns(rows)):
                    continue
                kind, labels, department_col, value_col = spec
                matches = [key for key, (table, k) in tables.items() if key[0] == number and k == kind
                           and abs(table["y"][0] - grid["y"][0]) < 2]
                if len(matches) != 1 or matches[0] in seen:
                    raise ValueError("The recovered rules do not identify one original table")
                key = matches[0]
                seen.add(key)
                original = tables[key][0]
                for row, values in enumerate(rows[1:], 1):
                    center = (grid["y"][row] + grid["y"][row + 1]) / 2
                    parent = bisect_right(original["y"], center) - 1
                    if not 1 <= parent < len(original["y"]) - 1:
                        raise ValueError("Missing original evidence row")
                    department, name_box = cell(grid, row, department_col)
                    value, value_box = cell(grid, row, value_col)
                    college = values[labels.index("단과대학")]
                    if college:
                        colleges[kind] = college
                    extra = {}
                    for col, label in enumerate(labels):
                        if col in (department_col, value_col) or label == "단과대학" or not values[col]:
                            continue
                        if label == "학과" and norm(values[col]) == norm(department):
                            continue
                        extra["세부전공" if label == "학과" else label] = values[col]
                    table_id = f"{DOC}:p{number}:t{key[1]}"
                    records.append(dict(id=f"{table_id}:rule:{row}", source=f"{table_id}:r{parent}",
                                        page=number, kind=kind, department=department, college=colleges[kind],
                                        value=value, extra=json.dumps(extra, ensure_ascii=False),
                                        name_box=name_box, value_box=value_box))
            page.close()
    if not records or seen != set(tables):
        raise ValueError("The printed rule tables are incomplete")
    with RAW.open("rb") as file:
        tables_hash = hashlib.file_digest(file, "sha256").hexdigest()
    payload = dict(pdf_sha256=ORIGINAL_SHA256, tables_sha256=tables_hash, rules=records)
    BUNDLE.write_bytes(gzip.compress(json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode(), mtime=0))
    return len(records)


if __name__ == "__main__":
    print(build())
