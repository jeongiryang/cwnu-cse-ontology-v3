"""Publish only the serving release's student interface to a static HTTPS host."""
import argparse
from hashlib import sha256
from html import escape
from html.parser import HTMLParser
import json
from pathlib import Path
import re
from urllib.parse import urlsplit


OFFICIAL_PDF = "https://www.changwon.ac.kr/common/nttPdfView.do?fileKey=fd6e24ce242bc279a9e26b4daa77a1fc&rs="
OFFICIAL_SHA = "0d800318dc367a89518f9be6be8f559092474bf00b3573e14bd37b6c44b54471"


def quick_origin(value):
    url = urlsplit(value)
    if (url.scheme == "https" and re.fullmatch(r"[a-z0-9-]+\.trycloudflare\.com", url.netloc)
            and url.path in ("", "/") and not url.query and not url.fragment):
        return "https://" + url.netloc
    return None


def https_url(value, *, origin_only=False):
    url = urlsplit(value)
    if (url.scheme != "https" or not url.hostname or url.username or url.password or url.query or url.fragment
            or (origin_only and url.path not in ("", "/"))):
        raise ValueError("Expected a public HTTPS " + ("origin" if origin_only else "site URL"))
    return value.rstrip("/")


class StudentPage(HTMLParser):
    def __init__(self, html):
        super().__init__()
        self.meta = {}
        self.question = False
        self.feed(html)

    def handle_starttag(self, tag, attrs):
        fields = dict(attrs)
        if tag == "textarea" and fields.get("id") == "q":
            self.question = True
        if tag == "meta" and fields.get("name") in ("cwnu-api", "cwnu-build"):
            self.meta[fields["name"]] = fields.get("content")

    def matches(self, build, api):
        return self.question and self.meta == {"cwnu-api": https_url(api, origin_only=True), "cwnu-build": build}


def render(release, destination, build, api, *, websocket=False):
    if not re.fullmatch("[0-9a-f]{40}", build):
        raise ValueError("Invalid deployment ID")
    api = https_url(api, origin_only=True)
    coverage = json.loads((release / "reports/coverage.json").read_bytes())["manifest"]
    pdf_sha = sha256((release / "sources/curriculum-2026-full.pdf").read_bytes()).hexdigest()
    excerpt = release / "sources/curriculum-2026.pdf"
    if coverage["original_sha256"] != pdf_sha or coverage["source_sha256"] != sha256(excerpt.read_bytes()).hexdigest():
        raise ValueError("The source page map does not belong to the release PDF")
    mapped = {row["excerpt"]: row["original_pdf"] for row in coverage["source_page_map"]}
    if len(mapped) != len(coverage["source_page_map"]):
        raise ValueError("Duplicate excerpt page mapping")
    if not coverage["original_identity_verified"]:
        from pypdf import PdfReader
        original_pages = PdfReader(release / "sources/curriculum-2026-full.pdf").pages
        excerpt_pages = PdfReader(excerpt).pages
        for number, physical in list(mapped.items()):
            left = excerpt_pages[number - 1].get_contents().get_data()
            right = original_pages[physical - 1].get_contents().get_data()
            if left != right:
                # Preserve the exact excerpt where the PDF drawing instructions differ.
                del mapped[number]
    document = OFFICIAL_PDF if pdf_sha == OFFICIAL_SHA else ""
    data = {"api": api, "document": document, "excerpt": mapped}
    if websocket:
        data["transport"] = "websocket"
    destination.mkdir(parents=True, exist_ok=True)
    def asset(name, content):
        path = destination / (name + "-" + sha256(content).hexdigest()[:16] + ".js")
        path.write_bytes(content)
        return "./" + path.name
    support = Path(__file__).parent
    client = asset("student-client", (support / "student-client.js").read_bytes())
    answer = asset("answer-view", (release / "web/answer-view.js").read_bytes())
    meta = f'<meta name="cwnu-api" content="{escape(api, quote=True)}"><meta name="cwnu-build" content="{build}">'
    config = '<script type="application/json" id="student-site">' + json.dumps(data, separators=(",", ":")).replace("<", "\\u003c") + '</script>'
    setup = meta + config + f'<script src="{client}"></script>'
    if websocket:
        socket = asset("student-socket", (support / "student-socket.js").read_bytes())
        setup += f'<script src="{socket}"></script>'
    html = (release / "web/index.html").read_text(encoding="utf8")
    def replace_once(old, new):
        nonlocal html
        if html.count(old) != 1:
            raise ValueError("Student interface asset reference changed: " + old)
        html = html.replace(old, new)
    replace_once("</head>", setup + "</head>")
    replace_once('src="/answer-view.js"', f'src="{answer}"')
    replace_once('href="/university-source.pdf"', 'href="' + escape(document or "./source.html?document=full", quote=True) + '"')
    replace_once("(doc==='university-2026'?'/university-source.pdf':'/source.pdf')+'#page='+p", "studentSource(doc,p)")
    html, count = re.subn(r"""\bfetch\(\s*(?=['"]/api/)""", "studentApi(", html)
    if count < 2 or not StudentPage(html).matches(build, api):
        raise ValueError("The published interface must cover chat and workbook uploads")
    (destination / "index.html").write_text(html, encoding="utf8")
    # Local source is still available from the lab if a future edition has no matching university URL.
    viewer = (support / "student-source.html").read_text(encoding="utf8").replace("<!-- student configuration -->", setup)
    (destination / "source.html").write_text(viewer, encoding="utf8")
    (destination / ".nojekyll").touch()


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("release", type=Path); p.add_argument("destination", type=Path)
    p.add_argument("build"); p.add_argument("api")
    render(**vars(p.parse_args()))
