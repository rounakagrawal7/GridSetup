import builtins
import contextlib
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import grid_pilot
from grid_core.pilot import (
    LocalDesktopDriver,
    PilotEngine,
    PilotError,
    pilot_main,
    redact_pilot,
)
from grid_mcp import MCPClient
from grid_skilldocs import SkillDocManager


ROOT = Path(__file__).resolve().parent.parent
PILOT_MCP = ROOT / "grid_pilot_mcp.py"


class FakeDriver:
    name = "fake"

    def __init__(self):
        self.actions = []
        self.undo_calls = []
        self.fail = False

    def is_available(self):
        return True

    def execute(self, action, context):
        self.actions.append((action["id"], action["kind"], dict(action.get("params") or {})))
        if self.fail:
            raise PilotError("fake driver failure")
        result = {"done": action["kind"]}
        if action["kind"] == "type_text":
            result["typed"] = len(str((action.get("params") or {}).get("text") or ""))
        if action["kind"] == "screenshot":
            target = Path(context["artifacts_dir"]) / "shot.png"
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(b"fake-png")
            result = {"path": str(target), "width": 10, "height": 10}
        return {
            "ok": True,
            "result": result,
            "undo_available": action["kind"] in ("type_text", "screenshot", "focus_window"),
        }

    def undo(self, action, result):
        self.undo_calls.append(action["id"])
        return {"ok": True, "result": {"undone": action["id"]}}


class PilotEngineTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name) / "run" / "pilot"
        self.now = 1_800_000_000.0
        self.driver = FakeDriver()
        self.engine = PilotEngine(
            root=self.root,
            driver=self.driver,
            clock=lambda: self.now,
            config={"pilot": {"retention_days": 7, "cancel_seconds": 3}},
        )

    def tearDown(self):
        self.tmp.cleanup()

    def test_redaction_and_credential_refusal(self):
        masked = redact_pilot(
            "Contact alice@example.com or 555-123-4567; card 4111 1111 1111 1111; "
            "password=hunter2; Authorization: Bearer abc.def.ghi"
        )
        self.assertIn("[REDACTED:email]", masked)
        self.assertIn("[REDACTED:phone]", masked)
        self.assertIn("[REDACTED:card]", masked)
        self.assertNotIn("alice@example.com", masked)
        self.assertNotIn("555-123-4567", masked)
        self.assertNotIn("hunter2", masked)
        self.assertNotIn("abc.def.ghi", masked)
        bad_actions = [
            [{"kind": "type_text", "params": {"text": "sk-abcdef1234567890abcdef"}}],
            [{"kind": "type_text", "params": {"text": "123-45-6789"}}],
            [{"kind": "type_text", "params": {"text": "4111111111111111"}}],
            [{"kind": "type_text", "params": {"text": "hello", "field": "password"}}],
            [{"kind": "type_text", "params": {"text": "hello", "field": "CVV"}}],
            [{"kind": "focus_window", "params": {"title": "KeePassXC - Vault"}}],
            [{"kind": "press_keys", "params": {"keys": "win+r"}}],
            [{"kind": "click", "params": {"x": "bad", "y": 1}}],
            [{"kind": "wait", "params": {"seconds": 60}}],
            [{"kind": "observe", "kind_extra": 1}, {"kind": "bogus"}],
            [],
            [{"kind": "wait"} for _ in range(26)],
        ]
        for actions in bad_actions:
            with self.subTest(actions=actions):
                with self.assertRaises(PilotError):
                    self.engine.create_session(actions)

    def test_dry_run_preview_and_simulation_never_calls_driver(self):
        session = self.engine.create_session(
            [
                {"kind": "observe"},
                {"kind": "focus_window", "params": {"title": "Notepad"}},
                {"kind": "type_text", "params": {"text": "Hello alice@example.com 555-123-4567"}},
                {"kind": "wait", "params": {"seconds": 0.5}},
            ],
            title="Dry-run demo",
            goal="Observe and type notes",
        )
        sid = session["id"]
        self.assertTrue(session["dry_run"])
        self.assertEqual(session["driver"], "none")
        # Public views/audit redact PII; the local session keeps params for later approved execution.
        public = json.dumps(self.engine.public_status(session))
        self.assertNotIn("alice@example.com", public)
        self.assertNotIn("555-123-4567", public)
        self.assertIn("[REDACTED:email]", public)
        preview = self.engine.preview(sid)
        self.assertTrue(preview["no_desktop_access"])
        self.assertEqual(len(preview["actions"]), 4)
        self.assertNotIn("alice@example.com", json.dumps(preview))
        self.assertTrue(any("Dry-run" in warning for warning in preview["warnings"]))
        result = self.engine.run_pending(sid)
        self.assertTrue(result["dry_run"])
        self.assertEqual(len(result["executed"]), 4)
        self.assertEqual(self.driver.actions, [])
        self.assertEqual(result["session"]["status"], "dry_run_complete")
        status = self.engine.require(sid)
        self.assertTrue(all(action["execution"]["status"] == "dry_run" for action in status["actions"]))
        # Second dry-run has nothing left to simulate.
        again = self.engine.run_pending(sid)
        self.assertEqual(again["executed"], [])
        self.assertIn("No dry-run actions", again["message"])
        # Audit records dry-run events without raw PII.
        audit_text = (self.root / sid / "audit.jsonl").read_text(encoding="utf-8")
        self.assertIn("execution_dry_run", audit_text)
        self.assertNotIn("alice@example.com", audit_text)
        self.assertNotIn("555-123-4567", audit_text)

    def test_per_action_approval_countdown_cancel_and_run(self):
        session = self.engine.create_session(
            [
                {"kind": "type_text", "params": {"text": "Hello local pilot"}},
                {"kind": "type_text", "params": {"text": "Send email to bob@example.com"}},
            ],
            title="Live demo",
            dry_run=False,
            driver_name="custom",
        )
        sid = session["id"]
        self.assertFalse(session["dry_run"])
        self.assertEqual([a["requires_countdown"] for a in session["actions"]], [False, True])
        # Before approval nothing runs.
        before = self.engine.run_pending(sid)
        self.assertEqual(before["executed"], [])
        self.assertEqual(self.driver.actions, [])

        # Non-sensitive action: request -> human approval -> execute.
        request = self.engine.request_approval(sid, "a1", actor="agent")
        self.assertEqual(request["status"], "requested")
        with self.assertRaises(PilotError):
            self.engine.approve(sid, request["id"], approver="agent")
        with self.assertRaises(PilotError):
            self.engine.approve(sid, request["id"], approver="model")
        approved = self.engine.approve(sid, request["id"], approver="user", notes="looks good")
        self.assertEqual(approved["status"], "approved")
        self.assertEqual(approved["remaining_seconds"], 0.0)
        result = self.engine.run_pending(sid)
        self.assertEqual([item["action_id"] for item in result["executed"]], ["a1"])
        self.assertEqual(result["session"]["status"], "approved_ready")
        self.assertEqual(len(self.driver.actions), 1)
        self.assertEqual(self.driver.actions[0][0], "a1")
        # Undo a1.
        undone = self.engine.undo_last(sid)
        self.assertEqual(undone["action_id"], "a1")
        self.assertEqual(self.driver.undo_calls, ["a1"])

        # Sensitive action: 3 second cancel countdown enforced before execution.
        request2 = self.engine.request_approval(sid, "a2", actor="agent")
        self.assertTrue(request2["countdown_required"])
        approved2 = self.engine.approve(sid, request2["id"], approver="user")
        self.assertEqual(approved2["status"], "countdown")
        self.assertEqual(approved2["cancel_seconds"], 3)
        self.assertAlmostEqual(approved2["remaining_seconds"], 3.0, places=2)
        too_early = self.engine.run_pending(sid, now=self.now + 1.0)
        self.assertEqual(too_early["executed"], [])
        self.assertEqual(too_early["waiting"][0]["reason"], "cancel_countdown")
        self.assertAlmostEqual(too_early["waiting"][0]["remaining_seconds"], 2.0, places=2)
        self.assertEqual(len(self.driver.actions), 1)
        # Cancel the countdown before it expires.
        cancelled = self.engine.cancel_approval(sid, request2["id"], actor="user")
        self.assertEqual(cancelled["status"], "cancelled")
        after_cancel = self.engine.run_pending(sid, now=self.now + 10.0)
        self.assertEqual(after_cancel["executed"], [])
        self.assertTrue(any(item["action_id"] == "a2" for item in after_cancel["skipped"]))
        self.assertEqual(len(self.driver.actions), 1)

        # Request again, approve, wait the full 3 seconds, then execute.
        request3 = self.engine.request_approval(sid, "a2", actor="agent")
        self.engine.approve(sid, request3["id"], approver="user")
        self.now += 3.0
        result3 = self.engine.run_pending(sid, now=self.now)
        self.assertEqual([item["action_id"] for item in result3["executed"]], ["a2"])
        self.assertEqual(len(self.driver.actions), 2)
        self.assertIn("bob@example.com", self.driver.actions[1][2]["text"])
        # Stored status/audit redact the email.
        public2 = json.dumps(self.engine.public_status(self.engine.require(sid)))
        self.assertNotIn("bob@example.com", public2)
        audit_text = (self.root / sid / "audit.jsonl").read_text(encoding="utf-8")
        self.assertNotIn("bob@example.com", audit_text)
        self.assertIn("execution_finished", audit_text)
        self.assertIn("countdown_started", audit_text)

    def test_sequence_approval_pause_resume_stop_and_deny(self):
        session = self.engine.create_session(
            [
                {"kind": "type_text", "params": {"text": "Fill field"}},
                {"kind": "type_text", "params": {"text": "Submit the form"}},
                {"kind": "wait", "params": {"seconds": 0.2}},
            ],
            title="Sequence",
            dry_run=False,
            driver_name="custom",
        )
        sid = session["id"]
        req = self.engine.request_approval(sid, "all", sequence=True, actor="agent")
        self.assertEqual(req["scope"], "sequence")
        self.assertEqual(req["action_ids"], ["a1", "a2", "a3"])
        self.assertTrue(req["countdown_required"])
        # Pause blocks approval and execution.
        self.engine.pause(sid, actor="user")
        with self.assertRaises(PilotError):
            self.engine.approve(sid, req["id"], approver="user")
        with self.assertRaises(PilotError):
            self.engine.run_pending(sid)
        self.engine.resume(sid, actor="user")
        approved = self.engine.approve(sid, req["id"], approver="user")
        self.assertEqual(approved["status"], "countdown")
        # All actions wait for the sequence cancel window.
        early = self.engine.run_pending(sid, now=self.now + 1.0)
        self.assertEqual(early["executed"], [])
        self.assertEqual(len(early["waiting"]), 3)
        self.engine.pause(sid, actor="user")
        with self.assertRaises(PilotError):
            self.engine.run_pending(sid, now=self.now + 5.0)
        self.engine.resume(sid, actor="user")
        # Cancel the whole sequence before deadline; then re-request and run after deadline.
        self.engine.cancel_approval(sid, req["id"], actor="user")
        self.engine.run_pending(sid, now=self.now + 5.0)
        self.assertEqual(self.driver.actions, [])
        req2 = self.engine.request_approval(sid, None, sequence=True, actor="agent")
        self.engine.approve(sid, req2["id"], approver="user")
        self.now += 3.0
        ran = self.engine.run_pending(sid, now=self.now)
        self.assertEqual([x["action_id"] for x in ran["executed"]], ["a1", "a2", "a3"])
        self.assertEqual([x[0] for x in self.driver.actions], ["a1", "a2", "a3"])
        self.assertEqual(ran["session"]["status"], "completed")
        # Undo unsupported for wait; stop terminal.
        with self.assertRaises(PilotError):
            self.engine.undo_last(sid)
        stopped = self.engine.stop(sid, actor="user", reason="test stop")
        self.assertTrue(stopped["stopped"])
        self.assertEqual(stopped["status"], "stopped")
        with self.assertRaises(PilotError):
            self.engine.resume(sid, actor="user")
        with self.assertRaises(PilotError):
            self.engine.run_pending(sid)

        # Deny flow on a fresh session.
        fresh = self.engine.create_session(
            [{"kind": "observe"}], title="Deny me", dry_run=False, driver_name="custom"
        )
        request = self.engine.request_approval(fresh["id"], "a1", actor="agent")
        denied = self.engine.deny(fresh["id"], request["id"], approver="user", notes="no")
        self.assertEqual(denied["status"], "denied")
        result = self.engine.run_pending(fresh["id"])
        self.assertEqual(result["executed"], [])
        self.assertEqual(result["skipped"][0]["reason"], "approval denied")

    def test_stop_cancels_active_countdown_and_audit_redacts(self):
        session = self.engine.create_session(
            [{"kind": "type_text", "params": {"text": "Delete the draft"}}],
            title="Danger",
            dry_run=False,
            driver_name="custom",
        )
        sid = session["id"]
        request = self.engine.request_approval(sid, "a1", actor="agent")
        self.engine.approve(sid, request["id"], approver="user", notes="secret=abc123")
        self.assertEqual(self.engine.require(sid)["status"], "countdown")
        stopped = self.engine.stop(sid, actor="user", reason="emergency stop")
        self.assertEqual(stopped["status"], "stopped")
        self.assertEqual(stopped["actions"][0]["approval"]["status"], "cancelled")
        with self.assertRaises(PilotError):
            self.engine.approve(sid, request["id"], approver="user")
        with self.assertRaises(PilotError):
            self.engine.run_pending(sid, now=self.now + 10.0)
        audit_text = (self.root / sid / "audit.jsonl").read_text(encoding="utf-8")
        self.assertNotIn("secret=abc123", audit_text)
        self.assertIn("stopped", audit_text)

    def test_driver_failure_pauses_session_and_cancel_action(self):
        session = self.engine.create_session(
            [
                {"kind": "type_text", "params": {"text": "First"}},
                {"kind": "type_text", "params": {"text": "Second"}},
            ],
            title="Failure",
            dry_run=False,
            driver_name="custom",
        )
        sid = session["id"]
        req = self.engine.request_approval(sid, None, sequence=True, actor="agent")
        self.engine.approve(sid, req["id"], approver="user")
        self.driver.fail = True
        result = self.engine.run_pending(sid)
        self.assertEqual(result["executed"][0]["status"], "failed")
        stored = self.engine.require(sid)
        self.assertTrue(stored["paused"])
        self.assertIn("fake driver failure", stored["halted_reason"])
        self.assertEqual(stored["actions"][0]["execution"]["status"], "failed")
        self.assertEqual(stored["actions"][1]["execution"]["status"], "not_run")

        # Fresh session: cancel one action within a sequence approval.
        self.driver.fail = False
        other = self.engine.create_session(
            [
                {"kind": "type_text", "params": {"text": "One"}},
                {"kind": "type_text", "params": {"text": "Two"}},
            ],
            title="Cancel one",
            dry_run=False,
            driver_name="custom",
        )
        oid = other["id"]
        req = self.engine.request_approval(oid, None, sequence=True, actor="agent")
        self.engine.approve(oid, req["id"], approver="user")
        cancelled = self.engine.cancel_action(oid, "a1", actor="user")
        self.assertEqual(cancelled["status"], "cancelled")
        ran = self.engine.run_pending(oid)
        self.assertEqual([x["action_id"] for x in ran["executed"]], ["a2"])

    def test_list_ttl_cleanup_and_invalid_ids(self):
        with self.assertRaises(PilotError):
            self.engine.load("../escape")
        session = self.engine.create_session(
            [{"kind": "observe"}], title="TTL", ttl_days=1, dry_run=True
        )
        self.assertEqual(len(self.engine.list_sessions()), 1)
        self.now += 2 * 86400
        cleaned = self.engine.cleanup_expired()
        self.assertEqual(cleaned["removed"], [session["id"]])
        self.assertFalse((self.root / session["id"]).exists())
        self.assertEqual(self.engine.list_sessions(), [])

    def test_live_without_driver_refuses_execution(self):
        engine = PilotEngine(root=self.root, config={"pilot": {"driver": "none"}})
        session = engine.create_session(
            [{"kind": "observe"}], title="No driver", dry_run=False, driver_name="none"
        )
        req = engine.request_approval(session["id"], "a1", actor="agent")
        engine.approve(session["id"], req["id"], approver="user")
        result = engine.run_pending(session["id"])
        self.assertEqual(result["executed"][0]["status"], "failed")
        self.assertTrue(engine.require(session["id"])["paused"])


class PilotToolTests(unittest.TestCase):
    def test_tool_surface_is_dry_run_and_human_only_commands_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "run" / "pilot"
            engine = PilotEngine(root=root, driver=FakeDriver())
            plan = json.dumps({"actions": [{"kind": "observe"}, {"kind": "wait", "params": {"seconds": 0.2}}]})
            created = pilot_main(f"plan Demo | {plan}", engine=engine)
            self.assertIn("Created dry-run Pilot session pilot-", created)
            sid = created.split("Created dry-run Pilot session ", 1)[1].split(" ", 1)[0]
            session = engine.require(sid)
            self.assertTrue(session["dry_run"])
            self.assertEqual(session["driver"], "none")
            self.assertIn("Pilot preview", pilot_main(f"preview {sid}", engine=engine))
            self.assertIn("dry-run", pilot_main(f"status {sid}", engine=engine))
            self.assertIn("Approval request ap1", pilot_main(f"request {sid} all --sequence", engine=engine))
            for cmd in (
                f"approve {sid} ap1",
                f"deny {sid} ap1",
                f"resume {sid}",
                f"undo {sid}",
                "cleanup",
            ):
                output = pilot_main(cmd, engine=engine)
                self.assertIn("human-only", output, cmd)
            pending = engine.require(sid)
            self.assertEqual(pending["approvals"][0]["status"], "requested")
            # Dry-run simulation works through the tool.
            dry = pilot_main(f"run {sid}", engine=engine)
            self.assertIn("Dry-run simulated 2 action(s)", dry)
            self.assertEqual(engine.driver.actions, [])
            stopped = pilot_main(f"stop {sid}", engine=engine)
            self.assertIn("stopped", stopped.lower())
            self.assertIn("Pilot error", pilot_main("plan bad | {not json", engine=engine))
            self.assertIn("Pilot error", pilot_main("preview missing", engine=engine))
            self.assertIn("Unknown pilot command", pilot_main("bogus", engine=engine))
            self.assertIn("Pilot Mode", pilot_main("help", engine=engine))

    def test_tool_registry_permission_and_skill_docs(self):
        from grid_agent import Tools
        from grid_permissions import classify_tool

        self.assertIn("pilot", Tools.registry)
        self.assertEqual(classify_tool("pilot"), "dangerous")
        self.assertIsInstance(LocalDesktopDriver().is_available(), bool)
        manager = SkillDocManager()
        self.assertIn("pilot-mode", manager.skills)
        doc = manager.skills["pilot-mode"]
        self.assertEqual(doc.error, "")
        self.assertEqual(doc.license, "MIT")
        self.assertIn("GRID", doc.metadata.get("author", ""))
        loaded = manager.load_text("pilot-mode")
        self.assertIn("grid_pilot.py", loaded)
        self.assertIn("3-second", loaded)
        self.assertIn("human approval", loaded.lower())
        docs = (ROOT / "docs" / "PILOT_MODE.md").read_text(encoding="utf-8")
        for phrase in (
            "Threat model and mitigations",
            "Prompt-injected model",
            "3-second cancel",
            "blocked apps",
            "grid_pilot_mcp.py",
            "Residual risk",
        ):
            self.assertIn(phrase, docs, phrase)


class PilotCliTests(unittest.TestCase):
    def test_cli_plan_request_interactive_approve_stop_and_doctor(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            root = base / "run" / "pilot"
            actions = base / "actions.json"
            actions.write_text(
                json.dumps(
                    [
                        {"kind": "observe"},
                        {"kind": "type_text", "params": {"text": "Submit form"}},
                    ]
                ),
                encoding="utf-8",
            )
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                code = grid_pilot.main(
                    [
                        "--root", str(root),
                        "plan", "--title", "CLI pilot", "--actions", str(actions),
                        "--live", "--driver", "none", "--json",
                    ]
                )
            self.assertEqual(code, 0)
            session = json.loads(out.getvalue())
            sid = session["id"]
            self.assertFalse(session["dry_run"])
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                self.assertEqual(
                    grid_pilot.main(
                        ["--root", str(root), "request", sid, "all", "--sequence", "--json"]
                    ),
                    0,
                )
            request = json.loads(out.getvalue())
            aid = request["id"]
            self.assertTrue(request["countdown_required"])
            # Declining interactive approval leaves it pending.
            with mock.patch.object(builtins, "input", return_value="n"):
                out = io.StringIO()
                with contextlib.redirect_stdout(out):
                    self.assertEqual(
                        grid_pilot.main(["--root", str(root), "approve", sid, aid]), 1
                    )
            self.assertIn("Not approved", out.getvalue())
            engine = PilotEngine(root=root)
            self.assertEqual(engine.require(sid)["approvals"][0]["status"], "requested")
            # Accepting prints the cancel window and moves to countdown.
            with mock.patch.object(builtins, "input", return_value="y"):
                out = io.StringIO()
                with contextlib.redirect_stdout(out):
                    self.assertEqual(
                        grid_pilot.main(["--root", str(root), "approve", sid, aid]), 0
                    )
            self.assertIn("cancel window", out.getvalue().lower())
            self.assertEqual(engine.require(sid)["status"], "countdown")
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                self.assertEqual(
                    grid_pilot.main(["--root", str(root), "run", sid]), 0
                )
            self.assertIn("No approved actions", out.getvalue())
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                self.assertEqual(
                    grid_pilot.main(["--root", str(root), "stop", sid]), 0
                )
            self.assertIn("stopped", out.getvalue().lower())
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                self.assertEqual(
                    grid_pilot.main(["--root", str(root), "doctor", "--json"]), 0
                )
            doctor = json.loads(out.getvalue())
            self.assertTrue(doctor["local_only"])
            self.assertFalse(doctor["cloud_fallback"])
            self.assertIn("keepass", " ".join(doctor["default_blocked_apps"]))
            self.assertEqual(doctor["sessions"], 1)
            # Expired cleanup helper.
            expired = PilotEngine(root=root, clock=lambda: 1.0)
            expired.create_session([{"kind": "observe"}], title="Old", ttl_days=1)
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                self.assertEqual(
                    grid_pilot.main(["--root", str(root), "cleanup", "--yes"]), 0
                )
            self.assertIn("Removed 1", out.getvalue())


class PilotMcpEndpointTests(unittest.TestCase):
    def test_mcp_exposes_only_preview_request_status(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            root = base / "run" / "pilot"
            engine = PilotEngine(root=root, driver=FakeDriver())
            session = engine.create_session(
                [{"kind": "observe"}, {"kind": "type_text", "params": {"text": "Send email to a@example.com"}}],
                title="MCP pilot",
                dry_run=False,
                driver_name="none",
            )
            sid = session["id"]
            client = MCPClient(
                "pilot",
                sys.executable,
                [str(PILOT_MCP)],
                cwd=str(base),
                timeout=20,
            )
            try:
                client.start()
                tools = [tool.name for tool in client.list_tools()]
                self.assertEqual(
                    set(tools),
                    {"pilot_status", "pilot_preview", "pilot_request_approval"},
                )
                self.assertNotIn("pilot_approve", tools)
                status = client.call_tool("pilot_status", {"session_id": sid})
                self.assertIn("MCP pilot", status)
                listing = client.call_tool("pilot_status", {})
                self.assertIn(sid, listing)
                preview = client.call_tool("pilot_preview", {"session_id": sid})
                self.assertIn("no_desktop_access", preview)
                self.assertNotIn("a@example.com", preview)
                requested = client.call_tool(
                    "pilot_request_approval",
                    {"session_id": sid, "action_id": "a1"},
                )
                payload = json.loads(requested)
                self.assertEqual(payload["status"], "requested")
                self.assertIn("human", payload["message"].lower())
                refused = client.call_tool(
                    "pilot_approve", {"session_id": sid, "approval_id": payload["id"]}
                )
                self.assertIn("not exposed", refused)
                refused_run = client.call_tool("pilot_run", {"session_id": sid})
                self.assertIn("not exposed", refused_run)
                stored = engine.require(sid)
                self.assertEqual(stored["approvals"][0]["status"], "requested")
                self.assertEqual(stored["actions"][0]["execution"]["status"], "not_run")
                self.assertEqual(engine.driver.actions, [])
            finally:
                client.close()


if __name__ == "__main__":
    unittest.main()
