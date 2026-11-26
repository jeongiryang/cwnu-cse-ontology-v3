import json
from pathlib import Path
import re
from tempfile import TemporaryDirectory
import unittest

from ops.demo.student_site import OFFICIAL_PDF, StudentPage, render


class StaticStudentPage(unittest.TestCase):
    def test_only_public_assets_and_source_links_leave_the_product(self):
        build = "a" * 40
        api = "https://example.ngrok-free.dev"
        with TemporaryDirectory() as temp:
            out = Path(temp)
            render(Path(__file__).resolve().parents[2], out, build, api)
            html = (out / "index.html").read_text(encoding="utf8")
            self.assertTrue(StudentPage(html).matches(build, api))
            self.assertFalse(StudentPage(html).matches("b" * 40, api))
            config = json.loads(re.search(r'<script type="application/json" id="student-site">(.*?)</script>', html)[1])
            self.assertEqual(config["document"], OFFICIAL_PDF)
            self.assertEqual(len(config["excerpt"]), 19)
            self.assertIn("studentApi('/api/chat'", html)
            self.assertIn("studentApi('/api/audit'", html)
            files = [p.name for p in out.iterdir()]
            self.assertEqual(len(files), 5)
            self.assertTrue(all(p in {".nojekyll", "index.html", "source.html"} or
                                re.fullmatch(r"(student-client|answer-view)-[0-9a-f]{16}\.js", p) for p in files))
