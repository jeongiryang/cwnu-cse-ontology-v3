"""Extract the signed source edition, retaining page text, table geometry and merged cells."""
from __future__ import annotations

import argparse
from concurrent.futures import ProcessPoolExecutor
import gzip
import hashlib
import json
from pathlib import Path

import pdfplumber

from .extract import ORIGINAL_SHA256
from .store import ROOT

SOURCE = ROOT / "sources" / "curriculum-2026-full.pdf"
RAW = ROOT / "data" / "university-2026.jsonl.gz"
CHAPTERS = {9:"교육과정 개요",29:"교양 교육과정",47:"자율전공학부",75:"전공 교육과정",
            473:"다전공 및 모듈형 교육과정",537:"선택 이수 과정",545:"교직 과정",563:"졸업"}
# Transcribed after rendering the cover, revision notice and eight image-only section dividers.
IMAGE_TEXT = {
    1:"교육과정 2026. 국립창원대학교 창원캠퍼스. 본 편람은 국립창원대학교 창원캠퍼스 학부 교육과정을 수록하고 있습니다. 캠퍼스별 교육과정이 상이하므로 해당 캠퍼스 교육과정을 참고하시기 바랍니다.",
    14:"교육과정 개편 계획 수립. 교양(교양교육원장) 개편안 제출: 학과(전공), 부서, 심의: 교양교육위원회, 발의: 교양교육원장. 전공(교육혁신처장) 개편안 제출: 학과(전공), 발의: 학과장회의 → 단과대학장, 심의: 전공교육위원회. 캠퍼스 교양·전공(캠퍼스부총장) 제출: 학과(전공), 부서, 심의: [전공] 학과장회의 → 교육과정심의위원회, 발의: 캠퍼스부총장. 교육과정위원회 (캠퍼스별) 교육과정 개편안 심의 → 교육과정 확정.",
    2:"P.584 오타 수정(26.7.20.) : 토목환경화공융합공학부(토목공학트랙) 2015~2019 전공필수 45 삭제",
    **{n:f"{i:02} {name}" for i,(n,name) in enumerate(CHAPTERS.items(),1)},
}


def page_data(page):
    number = page.page_number
    text = page.extract_text(x_tolerance=2, y_tolerance=3) or ""
    lines = [[round(l["top"],1), round(l["bottom"],1), l["text"]]
             for l in page.extract_text_lines(return_chars=False)]
    tables = []
    for table in page.find_tables():
        rows = table.extract(x_tolerance=2, y_tolerance=3)
        xs = sorted({c[0] for c in table.cells} | {c[2] for c in table.cells})
        ys = sorted({c[1] for c in table.cells} | {c[3] for c in table.cells})
        # Store every physical cell once and its exclusive span in the row/column grid.
        cells = []
        for row, values in zip(table.rows, rows, strict=True):
            for box, value in zip(row.cells, values, strict=True):
                if box:
                    left,top,right,bottom = box
                    cells.append([ys.index(top),xs.index(left),ys.index(bottom),xs.index(right),value or ""])
        tables.append({"x":[round(x,2) for x in xs],"y":[round(y,2) for y in ys],"cells":cells})
    images = [[round(im[k],1) for k in ("x0","top","x1","bottom")] for im in page.images]
    return {"page":number,"size":[float(page.width),float(page.height)],"text":text,
            "image_text":IMAGE_TEXT.get(number,""),"images":images,"lines":lines,"tables":tables}


def extract_range(item):
    src, first, stop = item
    result = []
    with pdfplumber.open(src, pages=list(range(first,stop))) as document:
        for page in document.pages:
            result.append(page_data(page))
            page.close()
    return result


def extract(src, target, workers):
    with src.open("rb") as stream:
        if hashlib.file_digest(stream,"sha256").hexdigest()!=ORIGINAL_SHA256:
            raise ValueError("The validated 2026 curriculum edition is required")
    with pdfplumber.open(src) as document:
        count=len(document.pages)
    if count!=615:
        raise ValueError("Incorrect page count")
    jobs=[(src,n,min(n+20,count+1)) for n in range(1,count+1,20)]
    tmp=target.with_suffix(".partial")
    with ProcessPoolExecutor(max_workers=workers) as pool, tmp.open("wb") as file:
        with gzip.GzipFile(filename="",mode="wb",fileobj=file,mtime=0) as out:
            next_page=1
            for pages in pool.map(extract_range,jobs):
                for page in pages:
                    if page["page"]!=next_page:
                        raise ValueError("Physical page missing")
                    out.write((json.dumps(page,ensure_ascii=False,separators=(",",":"))+"\n").encode())
                    next_page+=1
                print(f"{next_page-1}/{count}",flush=True)
            assert next_page==count+1
    tmp.replace(target)


def read_pages():
    with gzip.open(RAW,"rt",encoding="utf-8") as f:
        for line in f:
            yield json.loads(line)


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("--workers",type=int,default=4)
    args=parser.parse_args()
    extract(SOURCE,RAW,args.workers)
