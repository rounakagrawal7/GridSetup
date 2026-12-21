import contextlib
import io
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import grid_fleet
import grid_ops
from grid_core import landlock
from grid_core.coding_fleet import FleetError, FleetManager
from grid_core.execution import ExecutionJob
from grid_core.execution.local import HostExecutionBackend
from grid_core.landlock import LandlockError, landlock_status
from grid_core.ops import sandbox_doctor, sandbox_doctor_text, security_audit
from grid_core.security import sandbox_policy, security_status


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


class CodingFleetTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.base = Path(self.tmp.name)
        self.repo = self.base / "repo"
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
        self.fleet_root = self.base / "fleet"
        self.manager = FleetManager(repo_root=self.repo, root=self.fleet_root)

    def tearDown(self):
        self.tmp.cleanup()

    def _change_worktree(self, session, text="feature content\n"):
        worktree = Path(session["worktree"])
        (worktree / "feature.txt").write_text(text, encoding="utf-8", newline="\n")
        (worktree / "README.md").write_text("hello\nworld\n", encoding="utf-8", newline="\n")

    def test_create_capture_approve_apply_review_card(self):
        session = self.manager.create_session(
            "Add feature", agent="opencode", prompt="Add feature.txt and update README"
        )
        sid = session["id"]
        worktree = Path(session["worktree"])
        self.assertTrue(worktree.is_dir())
        self.assertEqual(session["status"], "active")
        self.assertEqual(len(self.manager.list_sessions()), 1)
        self._change_worktree(session)
        screenshot = self.base / "shot.png"
        screenshot.write_bytes(b"\x89PNG\r\n\x1a\nfake-image")
        # Card without tests cannot be approved.
        no_tests = self.manager.capture_card(sid)
        self.assertIsNone(no_tests["tests"])
        self.assertFalse(no_tests["test_passed"])
        with self.assertRaises(FleetError):
            self.manager.approve(sid, approver="user")
        # Capture with passing test + screenshot.
        card = self.manager.capture_card(
            sid,
            test_command=[sys.executable, "test_sample.py"],
            screenshot_paths=[screenshot],
        )
        self.assertTrue(card["test_passed"], card)
        self.assertEqual(card["tests"]["exit_code"], 0)
        self.assertIn("feature.txt", card["changed_files"])
        self.assertIn("README.md", card["changed_files"])
        self.assertIn("feature content", card["diff"])
        self.assertTrue(card["diff_sha256"])
        self.assertEqual(len(card["screenshots"]), 1)
        self.assertTrue((self.fleet_root / sid / "review" / "card.md").is_file())
        self.assertTrue((self.fleet_root / sid / "review" / "screenshots").is_dir())
        card_md = self.manager.card_text(sid)
        self.assertIn("## Tests", card_md)
        self.assertIn("feature.txt", card_md)
        self.assertIn("shot.png", card_md)
        self.assertIn("approval: **pending**", card_md)
        # Human-only approval.
        with self.assertRaises(FleetError):
            self.manager.approve(sid, approver="agent")
        with self.assertRaises(FleetError):
            self.manager.apply(sid, approver="user")
        approval = self.manager.approve(sid, approver="user", notes="looks good")
        self.assertEqual(approval["status"], "approved")
        self.assertEqual(self.manager.require(sid)["status"], "approved")
        # Dirty main repo fails closed.
        dirty = self.repo / "dirty.txt"
        dirty.write_text("uncommitted", encoding="utf-8")
        with self.assertRaises(FleetError) as ctx:
            self.manager.apply(sid, approver="user")
        self.assertIn("not clean", str(ctx.exception))
        dirty.unlink()
        result = self.manager.apply(sid, approver="user")
        self.assertTrue(result["ok"])
        self.assertIn("feature.txt", result["files"])
        self.assertTrue((self.repo / "feature.txt").is_file())
        self.assertEqual(
            (self.repo / "README.md").read_text(encoding="utf-8"), "hello\nworld\n"
        )
        self.assertEqual(self.manager.require(sid)["status"], "applied")
        with self.assertRaises(FleetError):
            self.manager.apply(sid, approver="user")
        with self.assertRaises(FleetError):
            self.manager.cleanup(sid)

    def test_worktree_change_after_approval_and_stop_gate(self):
        session = self.manager.create_session("Post-approval change")
        sid = session["id"]
        self._change_worktree(session)
        self.manager.capture_card(
            sid, test_command=[sys.executable, "test_sample.py"]
        )
        self.manager.approve(sid, approver="user")
        worktree = Path(session["worktree"])
        (worktree / "feature.txt").write_text("changed after approval\n", encoding="utf-8")
        with self.assertRaises(FleetError) as ctx:
            self.manager.apply(sid, approver="user")
        self.assertIn("changed after the review card", str(ctx.exception))
        self.assertFalse((self.repo / "feature.txt").exists())
        self.manager.stop(sid, reason="wrong direction")
        with self.assertRaises(FleetError):
            self.manager.apply(sid, approver="user")
        denied = self.manager.deny(sid, approver="user", notes="no")
        self.assertEqual(denied["status"], "denied")

    def test_attach_screenshot_invalidates_approval_and_validation(self):
        session = self.manager.create_session("Screenshot", agent="agent-x")
        sid = session["id"]
        self._change_worktree(session)
        self.manager.capture_card(sid, test_command=[sys.executable, "test_sample.py"])
        self.manager.approve(sid, approver="user")
        shot = self.base / "after.png"
        shot.write_bytes(b"pngdata")
        entry = self.manager.attach_screenshot(sid, shot, caption="after state")
        self.assertEqual(entry["file"], "review/screenshots/after.png")
        reloaded = self.manager.require(sid)
        self.assertEqual(reloaded["approval"]["status"], "pending")
        with self.assertRaises(FleetError):
            self.manager.apply(sid, approver="user")
        bad = self.base / "not-image.txt"
        bad.write_text("x", encoding="utf-8")
        with self.assertRaises(FleetError):
            self.manager.attach_screenshot(sid, bad)
        with self.assertRaises(FleetError):
            self.manager.create_session("Bad ref", base_ref="-oops")
        with self.assertRaises(FleetError):
            self.manager.load("../escape")

    def test_cli_create_list_doctor_cleanup(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = grid_fleet.main(
                [
                    "--repo", str(self.repo),
                    "--root", str(self.fleet_root),
                    "create", "--title", "CLI fleet", "--json",
                ]
            )
        self.assertEqual(code, 0)
        session = json.loads(out.getvalue())
        sid = session["id"]
        self.assertTrue(Path(session["worktree"]).is_dir())
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(
                grid_fleet.main(
                    ["--repo", str(self.repo), "--root", str(self.fleet_root), "list"]
                ),
                0,
            )
        self.assertIn(sid, out.getvalue())
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(
                grid_fleet.main(
                    ["--repo", str(self.repo), "--root", str(self.fleet_root), "doctor", "--json"]
                ),
                0,
            )
        doctor = json.loads(out.getvalue())
        self.assertTrue(doctor["ok"])
        self.assertTrue(doctor["local_only"])
        self.assertEqual(doctor["sessions"], 1)
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(
                grid_fleet.main(
                    ["--repo", str(self.repo), "--root", str(self.fleet_root), "cleanup", sid, "--yes"]
                ),
                0,
            )
        self.assertIn("Removed fleet session", out.getvalue())
        self.assertFalse((self.fleet_root / sid).exists())
        self.assertFalse(Path(session["worktree"]).exists())


class LandlockDoctorTests(unittest.TestCase):
    def test_landlock_status_and_security_status(self):
        status = landlock_status({"security": {"landlock": {"enforce": True}}})
        self.assertIn("platform", status)
        self.assertIn("available", status)
        self.assertIn("abi_version", status)
        self.assertTrue(status["enforce_requested"])
        self.assertFalse(status["enforced"])
        if not sys.platform.startswith("linux"):
            self.assertFalse(status["linux"])
            self.assertFalse(status["supported"])
            self.assertFalse(status["available"])
            self.assertIn("Linux", status["reason"])
            with self.assertRaises(LandlockError):
                landlock.build_landlock_preexec(".")
        else:
            self.assertEqual(landlock_status({})["linux"], True)
        sec = security_status({"security": {"landlock": {"enforce": True}}})
        self.assertIn("landlock", sec)
        self.assertTrue(sec["landlock"]["enforce_requested"])
        self.assertTrue(sandbox_policy({"security": {"landlock": {"enforce": True}}})["landlock_enforce"])

    def test_security_audit_findings_and_doctor_text(self):
        config = {"security": {"landlock": {"enforce": True}}}
        with mock.patch.object(
            landlock,
            "landlock_status",
            return_value={
                "platform": "linux",
                "linux": True,
                "available": False,
                "reason": "blocked by seccomp",
                "enforce_requested": True,
                "enforced": False,
                "notes": [],
            },
        ):
            findings = security_audit(config)
            codes = {row["code"] for row in findings}
            self.assertIn("landlock_enforce_unavailable", codes)
            report = sandbox_doctor(config)
            self.assertFalse(report["ok"])
            self.assertIn("blocked by seccomp", sandbox_doctor_text(report))
            self.assertIn("Landlock:          unavailable", sandbox_doctor_text(report))
        clean = {
            "permissions": {"mode": "ask"},
            "security": {
                "network": {"mode": "allowlist", "allow": ["example.com"], "deny": []},
                "sandbox": {"mode": "auto"},
            },
        }
        with mock.patch("grid_core.sandbox.docker_available", return_value=True):
            self.assertNotIn(
                "landlock_enforce_unavailable",
                {row["code"] for row in security_audit(clean)},
            )

    def test_ops_doctor_output_and_host_backend_fails_closed(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            (base / "config.json").write_text(
                json.dumps({"security": {"landlock": {"enforce": True}}}), encoding="utf-8"
            )
            with mock.patch.object(grid_ops, "_base_dir", return_value=base), mock.patch.object(
                landlock,
                "landlock_status",
                return_value={
                    "platform": "linux",
                    "linux": True,
                    "available": False,
                    "reason": "kernel unsupported",
                    "enforce_requested": True,
                    "enforced": False,
                    "notes": [],
                },
            ):
                text = grid_ops.ops_main("doctor")
                self.assertIn("GRID sandbox doctor", text)
                self.assertIn("Landlock", text)
                self.assertIn("kernel unsupported", text)
                payload = json.loads(grid_ops.ops_main("doctor --json"))
                self.assertFalse(payload["ok"])
                self.assertFalse(payload["landlock"]["available"])
                self.assertIn("execution_backends", payload)
        backend = HostExecutionBackend(policy={"mode": "host", "landlock_enforce": True})
        with mock.patch.object(
            landlock,
            "landlock_status",
            return_value={
                "platform": "linux",
                "linux": True,
                "available": False,
                "reason": "kernel unsupported",
                "enforce_requested": True,
                "enforced": False,
                "notes": [],
            },
        ):
            result = backend.run(
                ExecutionJob(command="echo hello", workspace=".", timeout=5, kind="shell")
            )
        self.assertFalse(result.ok)
        self.assertIn("Landlock enforcement requested but unavailable", result.error)


if __name__ == "__main__":
    unittest.main()
