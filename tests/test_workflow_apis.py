import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import requests

from grid_api import GridAPIServer, ThreadStore
from grid_dna import DnaStore


class FakeBackend:
    type = "ollama"
    model = "fake-model"
    base_url = "http://fake-ollama"

    @staticmethod
    def fetch_models(backend_type, base_url):
        return ["fake-model"]

    def chat(self, messages, temperature=0.3):
        return "ok"


class FakeOrchestrator:
    def __init__(self):
        self.backend = FakeBackend()

    def process(self, prompt, stream=True, stream_cb=None):
        return "ok"


def git(args, cwd):
    return subprocess.run(
        ["git", *args],
        cwd=str(cwd),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=True,
    )


class WorkflowAPITests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.repo = self.root / "repo"
        self.repo.mkdir()
        (self.repo / "README.md").write_text("hello\n", encoding="utf-8", newline="\n")
        (self.repo / "test_sample.py").write_text(
            "import unittest\n"
            "from pathlib import Path\n\n"
            "class TestFeature(unittest.TestCase):\n"
            "    def test_feature(self):\n"
            "        self.assertTrue(Path('feature.txt').is_file())\n",
            encoding="utf-8",
            newline="\n",
        )
        git(["init", "-q"], self.repo)
        git(["config", "user.email", "test@example.com"], self.repo)
        git(["config", "user.name", "Test"], self.repo)
        git(["config", "core.autocrlf", "false"], self.repo)
        git(["add", "."], self.repo)
        git(["commit", "-q", "-m", "init"], self.repo)
        self.fleet_root = self.root / "fleet"
        self.design_root = self.root / "design_reviews"
        self.server = GridAPIServer(
            FakeOrchestrator(),
            config={
                "permissions": {"mode": "read_only"},
                "api": {"canvas_file": str(self.root / "canvas.json")},
                "design_review": {"dir": str(self.design_root)},
                "fleet": {"repo": str(self.repo), "dir": str(self.fleet_root)},
            },
            token="test-token",
            host="127.0.0.1",
            port=0,
            thread_store=ThreadStore(self.root / "threads.json"),
            dna_store=DnaStore(self.root / "dna"),
            enable_dna_wake=False,
            refs_dir=self.root / "rea",
        )
        self.assertTrue(self.server.start())
        self.base = f"http://127.0.0.1:{self.server.port}/api/v1"
        self.headers = {"Authorization": "Bearer test-token"}

    def tearDown(self):
        self.server.stop()
        self.tmp.cleanup()

    def test_design_review_endpoints_roundtrip_and_lock(self):
        variants = [
            {
                "name": "Compact hero",
                "description": "Tighter copy",
                "html": "<!doctype html><html><body><h1>Compact</h1></body></html>",
            },
            {
                "name": "Bold hero",
                "description": "Bigger headline",
                "html": "<div><h1>Bold</h1><p>Hero</p></div>",
            },
        ]
        empty = requests.get(
            f"{self.base}/design-reviews", headers=self.headers, timeout=5
        ).json()
        self.assertTrue(empty["ok"])
        self.assertTrue(empty["local_only"])
        self.assertEqual(empty["sessions"], [])

        created = requests.post(
            f"{self.base}/design-reviews",
            json={
                "title": "Landing hero",
                "brief": "Two directions",
                "context": "Web shell",
                "variants": variants,
            },
            headers=self.headers,
            timeout=5,
        )
        self.assertEqual(created.status_code, 200, created.text)
        session = created.json()["session"]
        sid = session["id"]
        self.assertEqual(session["title"], "Landing hero")
        self.assertEqual(len(session["variants"]), 2)

        listed = requests.get(
            f"{self.base}/design-reviews", headers=self.headers, timeout=5
        ).json()
        self.assertIn(sid, [row["id"] for row in listed["sessions"]])

        detail = requests.get(
            f"{self.base}/design-reviews/{sid}", headers=self.headers, timeout=5
        ).json()
        self.assertTrue(detail["ok"])
        self.assertIsNone(detail["decision"])
        self.assertIn("Bold hero", detail["session"]["variants"][1]["name"])

        def action(body):
            return requests.post(
                f"{self.base}/design-reviews/{sid}/action",
                json=body,
                headers=self.headers,
                timeout=5,
            )

        commented = action(
            {"action": "comment", "variant_id": "v1", "text": "Tighter header please."}
        )
        self.assertEqual(commented.status_code, 200, commented.text)
        self.assertEqual(commented.json()["comment"]["variant_id"], "v1")

        edited = action(
            {
                "action": "edit",
                "variant_id": "v1",
                "name": "Compact hero v2",
                "notes": "Updated",
            }
        )
        self.assertEqual(edited.status_code, 200, edited.text)
        self.assertEqual(edited.json()["variant"]["revision"], 2)
        self.assertEqual(edited.json()["variant"]["name"], "Compact hero v2")

        approved = action(
            {"action": "approve", "variant_id": "v2", "notes": "Ship this one."}
        )
        self.assertEqual(approved.status_code, 200, approved.text)
        decision = approved.json()["decision"]
        self.assertEqual(decision["selected_variant"], "v2")
        self.assertEqual(decision["approved_by"], "user")
        self.assertTrue((self.design_root / sid / "decision.json").is_file())

        detail_after = requests.get(
            f"{self.base}/design-reviews/{sid}", headers=self.headers, timeout=5
        ).json()
        self.assertEqual(detail_after["session"]["status"], "approved")
        self.assertEqual(detail_after["decision"]["selected_variant"], "v2")

        locked = action(
            {"action": "comment", "variant_id": "v2", "text": "One more change"}
        )
        self.assertEqual(locked.status_code, 400)

        bad_create = requests.post(
            f"{self.base}/design-reviews",
            json={"title": "Too few", "variants": variants[:1]},
            headers=self.headers,
            timeout=5,
        )
        self.assertEqual(bad_create.status_code, 400)
        unknown = action({"action": "bogus"})
        self.assertEqual(unknown.status_code, 400)
        missing = requests.get(
            f"{self.base}/design-reviews/dr-missing",
            headers=self.headers,
            timeout=5,
        )
        self.assertEqual(missing.status_code, 404)
        unauthorized = requests.get(f"{self.base}/design-reviews", timeout=5)
        self.assertEqual(unauthorized.status_code, 401)

    def test_fleet_review_endpoints_card_screenshot_approve_apply(self):
        empty = requests.get(
            f"{self.base}/fleet/sessions", headers=self.headers, timeout=5
        ).json()
        self.assertTrue(empty["ok"])
        self.assertTrue(empty["local_only"])
        self.assertEqual(empty["sessions"], [])
        self.assertTrue(empty["doctor"]["ok"])

        created = requests.post(
            f"{self.base}/fleet/sessions",
            json={"title": "Add feature", "agent": "opencode", "prompt": "Add feature.txt"},
            headers=self.headers,
            timeout=10,
        )
        self.assertEqual(created.status_code, 200, created.text)
        session = created.json()["session"]
        sid = session["id"]
        worktree = Path(session["worktree"])
        (worktree / "feature.txt").write_text("feature content\n", encoding="utf-8", newline="\n")
        (worktree / "README.md").write_text("hello\nworld\n", encoding="utf-8", newline="\n")

        shot = self.root / "shot.png"
        shot.write_bytes(b"\x89PNG\r\n\x1a\nfake-image")

        def action(body):
            return requests.post(
                f"{self.base}/fleet/sessions/{sid}/action",
                json=body,
                headers=self.headers,
                timeout=30,
            )

        card_response = action(
            {
                "action": "card",
                "test_command": [sys.executable, "test_sample.py"],
                "screenshot_paths": [str(shot)],
            }
        )
        self.assertEqual(card_response.status_code, 200, card_response.text)
        card = card_response.json()["card"]
        self.assertTrue(card["test_passed"], card)
        self.assertIn("feature.txt", card["changed_files"])
        self.assertEqual(len(card["screenshots"]), 1)
        shot_name = card["screenshots"][0]["name"]

        detail = requests.get(
            f"{self.base}/fleet/sessions/{sid}", headers=self.headers, timeout=5
        ).json()
        self.assertTrue(detail["ok"])
        self.assertIn("## Tests", detail["card_md"])
        self.assertIn("feature.txt", detail["card_md"])

        image = requests.get(
            f"{self.base}/fleet/sessions/{sid}/screenshots/{shot_name}",
            headers=self.headers,
            timeout=5,
        )
        self.assertEqual(image.status_code, 200)
        self.assertEqual(image.headers["Content-Type"], "image/png")
        self.assertTrue(image.content.startswith(b"\x89PNG"))

        listed = requests.get(
            f"{self.base}/fleet/sessions", headers=self.headers, timeout=5
        ).json()
        row = next(item for item in listed["sessions"] if item["id"] == sid)
        self.assertEqual(row["changed_files"], 2)
        self.assertTrue(row["tests_passed"])

        approved = action({"action": "approve", "notes": "looks good"})
        self.assertEqual(approved.status_code, 200, approved.text)
        self.assertEqual(approved.json()["session"]["status"], "approved")

        no_confirm = action({"action": "apply"})
        self.assertEqual(no_confirm.status_code, 400)
        applied = action({"action": "apply", "confirm": True})
        self.assertEqual(applied.status_code, 200, applied.text)
        self.assertTrue(applied.json()["result"]["ok"])
        self.assertEqual(applied.json()["session"]["status"], "applied")
        self.assertTrue((self.repo / "feature.txt").is_file())

        # New sessions can be denied, stopped and cleaned up with explicit confirm.
        second = requests.post(
            f"{self.base}/fleet/sessions",
            json={"title": "Abandon me"},
            headers=self.headers,
            timeout=10,
        ).json()["session"]
        sid2 = second["id"]
        denied = requests.post(
            f"{self.base}/fleet/sessions/{sid2}/action",
            json={"action": "deny", "notes": "no"},
            headers=self.headers,
            timeout=5,
        )
        self.assertEqual(denied.status_code, 200, denied.text)
        self.assertEqual(denied.json()["session"]["approval"]["status"], "denied")
        stopped = requests.post(
            f"{self.base}/fleet/sessions/{sid2}/action",
            json={"action": "stop", "reason": "drop"},
            headers=self.headers,
            timeout=5,
        )
        self.assertEqual(stopped.status_code, 200, stopped.text)
        self.assertEqual(stopped.json()["session"]["status"], "stopped")
        no_cleanup = requests.post(
            f"{self.base}/fleet/sessions/{sid2}/action",
            json={"action": "cleanup"},
            headers=self.headers,
            timeout=5,
        )
        self.assertEqual(no_cleanup.status_code, 400)
        cleaned = requests.post(
            f"{self.base}/fleet/sessions/{sid2}/action",
            json={"action": "cleanup", "confirm": True},
            headers=self.headers,
            timeout=10,
        )
        self.assertEqual(cleaned.status_code, 200, cleaned.text)
        self.assertFalse((self.fleet_root / sid2).exists())

        bad_create = requests.post(
            f"{self.base}/fleet/sessions",
            json={"title": " "},
            headers=self.headers,
            timeout=5,
        )
        self.assertEqual(bad_create.status_code, 400)
        unknown = action({"action": "bogus"})
        self.assertEqual(unknown.status_code, 400)
        missing = requests.get(
            f"{self.base}/fleet/sessions/fleet-missing",
            headers=self.headers,
            timeout=5,
        )
        self.assertEqual(missing.status_code, 404)
        unauthorized = requests.get(f"{self.base}/fleet/sessions", timeout=5)
        self.assertEqual(unauthorized.status_code, 401)


if __name__ == "__main__":
    unittest.main()
