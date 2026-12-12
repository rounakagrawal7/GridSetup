import json
import tempfile
import unittest
from pathlib import Path

from grid_core.audit import AuditLog


class AuditLogTests(unittest.TestCase):
    def test_records_redacted_jsonl(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "audit.jsonl"
            log = AuditLog(str(path))
            log.record(
                "web_search",
                "api_key=super-secret-token",
                "result for user",
                risk="read",
                duration_ms=12,
                ok=True,
            )
            rows = [
                json.loads(line)
                for line in path.read_text(encoding="utf-8").splitlines()
            ]
        self.assertEqual(len(rows), 1)
        entry = rows[0]
        self.assertEqual(entry["tool"], "web_search")
        self.assertEqual(entry["risk"], "read")
        self.assertEqual(entry["duration_ms"], 12)
        self.assertTrue(entry["ok"])
        self.assertNotIn("super-secret-token", entry["input"])
        self.assertIn("redacted", entry["input"])

    def test_disabled_log_does_not_create_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "audit.jsonl"
            log = AuditLog(str(path))
            log.enabled = False
            log.record("ping", "8.8.8.8", "ok")
            self.assertFalse(path.exists())


if __name__ == "__main__":
    unittest.main()
