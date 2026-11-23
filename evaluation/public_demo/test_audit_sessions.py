"""A deployment may overlap two workers sharing the same short-lived audit store."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from curriculum.audit_context import AuditResults


class AuditSessions(unittest.TestCase):
    def test_release_handoff_and_expiration(self):
        with tempfile.TemporaryDirectory() as temp:
            first = AuditResults(runtime_dir=temp, lifetime=3)
            with patch("curriculum.audit_context.monotonic", return_value=10):
                ticket = first.put({"status": "충족", "rules": [{"earned": 130}]})
            first.close()
            second = AuditResults(runtime_dir=temp, lifetime=3)
            try:
                with patch("curriculum.audit_context.monotonic", return_value=12):
                    self.assertEqual(second.get(ticket)["rules"][0]["earned"], 130)
                    self.assertIsNone(second.get("unissued"))
                with patch("curriculum.audit_context.monotonic", return_value=13):
                    self.assertIsNone(second.get(ticket))
                    second.prune()
                    self.assertEqual(second.db.execute("SELECT COUNT(*) FROM results").fetchone()[0], 0)
            finally:
                second.close()

    def test_capacity_is_shared_by_overlapping_workers(self):
        with tempfile.TemporaryDirectory() as temp:
            workers = [AuditResults(runtime_dir=Path(temp), capacity=1) for _ in range(2)]
            try:
                with ThreadPoolExecutor(2) as pool:
                    tokens = list(pool.map(lambda i: workers[i].put({"worker": i}), range(2)))
                self.assertEqual(sum(workers[0].get(key) is not None for key in tokens), 1)
            finally:
                for worker in workers:
                    worker.close()
