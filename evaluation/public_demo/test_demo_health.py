"""A lost demonstration tunnel should recover without interrupting active chats."""
import io
import json
from pathlib import Path
import runpy
import sqlite3
import sys
import tempfile
import unittest
from unittest.mock import patch
from urllib.error import URLError
from urllib.parse import urlsplit

from ops.demo import student_site


class DemoHealthTest(unittest.TestCase):
    def test_repeated_public_failure_repairs_only_idle_demonstration_tunnel(self):
        script = Path(student_site.__file__).with_name("monitor.py")
        with tempfile.TemporaryDirectory() as temp:
            directory = Path(temp)
            edge = directory / "site/private/university-2026/public-rollout/cloudflare"
            edge.mkdir(parents=True)
            (edge / "url").write_text("https://archived-demo.trycloudflare.com")
            (directory / "traffic").mkdir()
            dbfile = directory / "traffic/traffic.sqlite3"
            with sqlite3.connect(dbfile) as db:
                db.execute("CREATE TABLE requests(received_utc TEXT, finished_utc TEXT)")
            db.close()

            def reply(request, **kwargs):
                address = urlsplit(request.full_url)
                if address.hostname != "127.0.0.1":
                    raise URLError("upstream unavailable")
                payload = {"build": "current", "source_pages": 615, "excerpt_pages": 19,
                           "university_offering_rows": 4400}
                if address.path == "/ready":
                    payload = {"readyConnections": 1}
                return io.BytesIO(json.dumps(payload).encode())

            def check():
                with self.assertRaises(SystemExit) as decision:
                    runpy.run_path(str(script), run_name="__main__")
                self.assertEqual(decision.exception.code, 1)

            with (patch.object(sys, "argv", [str(script), "--demonstration", str(directory)]),
                  patch.dict(sys.modules, {"student_site": student_site}),
                  patch("urllib.request.urlopen", side_effect=reply),
                  patch("subprocess.run") as restart):
                check()
                restart.assert_not_called()
                with sqlite3.connect(dbfile) as db:
                    db.execute("INSERT INTO requests VALUES (strftime('%Y-%m-%dT%H:%M:%fZ','now'), NULL)")
                db.close()
                check()
                restart.assert_not_called()
                with sqlite3.connect(dbfile) as db:
                    db.execute("UPDATE requests SET finished_utc = received_utc")
                db.close()
                check()
                restart.assert_called_once_with(
                    ["systemctl", "--user", "restart", "cwnu-rehearsal-tunnel.service"], check=True)
                check()
                self.assertEqual(restart.call_count, 1)
