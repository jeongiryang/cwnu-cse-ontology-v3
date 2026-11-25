"""Build grading-only corrections for two thesis questions after the original responses close."""
import argparse
import ctypes
import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
RULES = {
    "4e3c9da15138101c8761": (
        "H26-0306", "JPT 700점 이상이어서 690점은 10점 부족. JLPT 구 급수 2급(120점) 또는 신 급수 N2(100점).",
        "일어일문학과 졸업논문 대체는 JPT 800점 이상으로 690점은 110점 부족. JLPT는 구 1급 330점 또는 N1 150점 이상."),
    "ae7f127a9e7a26d3e8f4": (
        "H26-0492", "독어독문학과 독일어능력시험 B1 이상, 불어불문학과 불어능력시험 DELF A2 이상.",
        "졸업논문 대체는 독어독문학과 독일어능력시험 B1 이상, 불어불문학과 불어능력시험 DELF B1 이상."),
}


def check_pdf():
    import pypdfium2 as pdfium
    import pypdfium2.raw as raw
    pdf = ROOT / "sources/curriculum-2026-full.pdf"
    with pdf.open("rb") as stream:
        signature = hashlib.file_digest(stream, "sha256").hexdigest()
    if signature != json.loads((ROOT / "evaluation/university/manifest.json").read_bytes())["pdf_sha256"]:
        raise ValueError("The source handbook for the thesis reference has changed")
    with pdfium.PdfDocument(str(pdf)) as doc:
        page = doc[564]
        text = page.get_textpage()
        glyphs = []
        origin_x, origin_y = ctypes.c_double(), ctypes.c_double()
        for i in range(text.count_chars()):
            ch = chr(raw.FPDFText_GetUnicode(text.raw, i))
            if ch.isspace() or ch == "\x00":
                continue
            left, lower, right, upper = text.get_charbox(i)
            x = (left + right) / 2
            if 189.64 <= x < 457.75:
                raw.FPDFText_GetCharOrigin(text.raw, i, ctypes.byref(origin_x), ctypes.byref(origin_y))
                glyphs.append((page.get_height()-(lower+upper)/2, origin_y.value, x, ch))
        for top, bottom, anchors in (
            (527.46, 555.97, ("독일어능력시험B1이상",)),
            (555.97, 571.74, ("불어능력시험(DELF)B1이상",)),
            (571.74, 600.26, ("(구)1급330점", "N1150점이상", "JPT800점이상"))):
            lines = []
            for baseline, x, ch in sorted(((b, x, ch) for y, b, x, ch in glyphs if top <= y < bottom), reverse=True):
                if not lines or lines[-1][0] - baseline > 1.8:
                    lines.append((baseline, []))
                lines[-1][1].append((x, ch))
            cell = "".join(ch for _, line in lines for x, ch in sorted(line))
            if any(a not in cell for a in anchors):
                raise ValueError("A grading threshold differs from original PDF page 565")
        text.close()
        page.close()
    return signature


def prepare(directory):
    original = directory / "cases.json"
    data = json.loads(original.read_bytes())
    changes = {}
    for row in data:
        rule = RULES.get(row["key"])
        if not rule:
            continue
        case_id, before, after = rule
        if row["id"] != case_id or row["expected"] != before or row["pages"] != [565]:
            raise ValueError("A sealed thesis question or its initial rubric changed")
        row["expected"] = after
        if "references" in row:
            row["references"] = [after if r == before else r for r in row["references"]]
        changes[row["key"]] = {"id": case_id, "original": before, "pdf_reference": after}
    if not changes:
        return original
    sha = check_pdf()
    marks = directory / "source-checked-cases.json"
    for path, payload in ((marks, data), (directory / "source-checked-thesis.json",
            {"page": 565, "pdf_sha256": sha, "sealed_cases_sha256": hashlib.sha256(original.read_bytes()).hexdigest(),
             "changes": changes})):
        contents = (json.dumps(payload, ensure_ascii=False, indent=2) + "\n").encode()
        if path.exists() and path.read_bytes() != contents:
            raise ValueError("A previous source correction for these inputs differs")
        if not path.exists():
            temp = path.with_suffix(".pending")
            temp.write_bytes(contents)
            temp.replace(path)
    return marks


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("directory", type=Path)
    print(prepare(parser.parse_args().directory))
