import tempfile
import unittest
from pathlib import Path
from unittest import mock

from grid_core.subagents import (
    DEFAULT_POLICY,
    ROLES,
    handle_subagent_request,
    parse_subagent_request,
    roles_text,
    run_subagent,
    subagent_policy,
    subagents_command,
)
from grid_db import GridDB
from grid_permissions import classify_tool
from grid_subcommands import subcommands_for
from grid_tools import Tools


class ScriptedBackend:
    type = "fake"
    model = "fake-model"

    def __init__(self, replies=None):
        self.replies = list(replies or [])
        self.calls = []

    def chat(self, messages, temperature=0.2):
        self.calls.append([dict(message) for message in messages])
        if not self.replies:
            return "done"
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return reply


class EmptyMemory:
    def get_recent(self, limit=20):
        return []


class SubagentUnitTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.db = GridDB(str(self.root / "subagents.duckdb"))
        self.addCleanup(self.tmp.cleanup)
        self.addCleanup(self.db.close)

    def test_policy_defaults_and_clamps(self):
        policy = subagent_policy({})
        self.assertTrue(policy["enabled"])
        self.assertEqual(policy["max_depth"], DEFAULT_POLICY["max_depth"])
        self.assertEqual(policy["max_turns"], DEFAULT_POLICY["max_turns"])
        clamped = subagent_policy(
            {
                "subagents": {
                    "max_depth": 99,
                    "max_turns": 0,
                    "timeout_seconds": 0,
                    "max_concurrent": 100,
                    "enabled": False,
                }
            }
        )
        self.assertFalse(clamped["enabled"])
        self.assertEqual(clamped["max_depth"], 5)
        self.assertEqual(clamped["max_turns"], 1)
        self.assertEqual(clamped["timeout_seconds"], 5)
        self.assertEqual(clamped["max_concurrent"], 8)

    def test_parse_request_variants(self):
        role, task, error = parse_subagent_request("researcher | compare sources")
        self.assertEqual(role.name, "researcher")
        self.assertEqual(task, "compare sources")
        self.assertEqual(error, "")

        role, task, _ = parse_subagent_request("reviewer: audit security.py")
        self.assertEqual(role.name, "reviewer")
        self.assertEqual(task, "audit security.py")

        role, task, _ = parse_subagent_request("coder fix the failing test")
        self.assertEqual(role.name, "coder")
        self.assertEqual(task, "fix the failing test")

        role, task, _ = parse_subagent_request("summarize this note")
        self.assertEqual(role.name, "general")
        self.assertEqual(task, "summarize this note")

        role, _task, error = parse_subagent_request("unknown | task")
        self.assertIsNone(role)
        self.assertIn("unknown subagent role", error)

        role, _task, error = parse_subagent_request("researcher |   ")
        self.assertIsNone(role)
        self.assertIn("task is empty", error)

    def test_list_roles_does_not_need_backend(self):
        text = handle_subagent_request("list", backend=None, config={})
        self.assertIn("GRID subagents", text)
        for name in ROLES:
            self.assertIn(name, text)
        self.assertIn("subagent <role> | <task>", roles_text())

    def test_isolated_run_logs_to_database(self):
        backend = ScriptedBackend(["Research result: source A and B"])
        output = handle_subagent_request(
            "researcher | compare sources",
            backend=backend,
            config={},
            registry={},
            db=self.db,
        )
        self.assertTrue(output.startswith("[Subagent researcher | 0 tool call(s)"))
        self.assertIn("Research result: source A and B", output)
        self.assertEqual(len(backend.calls), 1)
        messages = backend.calls[0]
        self.assertEqual(len(messages), 2)
        self.assertIn("isolated context", messages[0]["content"])
        self.assertIn("Role: researcher", messages[0]["content"])
        self.assertIn("compare sources", messages[1]["content"])
        self.assertNotIn("SUMMARY", messages[0]["content"])

        runs = self.db.list_subagent_runs()
        self.assertEqual(len(runs), 1)
        self.assertEqual(runs[0]["role"], "researcher")
        self.assertEqual(runs[0]["status"], "completed")
        self.assertIn("Research result", runs[0]["result"])
        self.assertEqual(
            self.db.subagent_counts(),
            {"total": 1, "completed": 1, "failed": 0},
        )

    def test_allowed_tool_is_executed_and_result_returned_to_model(self):
        calls = []

        def execute(name, value):
            calls.append((name, value))
            return "notes.txt says hello"

        registry = {
            "read_file": {
                "fn": lambda value: "notes.txt says hello",
                "desc": "Read a file",
                "input_desc": "path",
            },
            "run_command": {
                "fn": lambda value: "should not run",
                "desc": "Run shell",
                "input_desc": "command",
            },
        }
        backend = ScriptedBackend(
            [
                "TOOL_CALL: read_file\nINPUT: notes.txt",
                "Summary: notes.txt says hello.",
            ]
        )
        output = handle_subagent_request(
            "reviewer | summarize notes.txt",
            backend=backend,
            config={},
            registry=registry,
            enabled={"read_file", "run_command"},
            execute_tool=execute,
            parse_tool_call=Tools.parse_tool_call,
            db=self.db,
        )
        self.assertTrue(output.startswith("[Subagent reviewer | 1 tool call(s)"))
        self.assertIn("Summary: notes.txt says hello.", output)
        self.assertEqual(calls, [("read_file", "notes.txt")])
        self.assertEqual(len(backend.calls), 2)
        second_messages = backend.calls[1]
        self.assertTrue(
            any(
                "Subagent tool result for read_file" in m["content"]
                and "notes.txt says hello" in m["content"]
                for m in second_messages
            )
        )
        row = self.db.list_subagent_runs()[0]
        self.assertEqual(row["tool_calls"][0]["tool"], "read_file")
        self.assertTrue(row["tool_calls"][0]["ok"])

    def test_tool_outside_role_scope_is_blocked(self):
        executed = []
        registry = {
            "run_command": {
                "fn": lambda value: "should not run",
                "desc": "Run shell",
                "input_desc": "command",
            }
        }
        backend = ScriptedBackend(
            [
                "TOOL_CALL: run_command\nINPUT: dir",
                "I could not run a command; here is my review.",
            ]
        )
        output = handle_subagent_request(
            "reviewer | review workspace",
            backend=backend,
            config={},
            registry=registry,
            enabled={"run_command"},
            execute_tool=lambda name, value: executed.append((name, value)) or "ran",
            parse_tool_call=Tools.parse_tool_call,
            db=self.db,
        )
        self.assertIn("here is my review", output)
        self.assertEqual(executed, [])
        blocked_message = next(
            m["content"]
            for m in backend.calls[1]
            if "may not call tool 'run_command'" in m.get("content", "")
        )
        self.assertIn("[Blocked]", blocked_message)
        row = self.db.list_subagent_runs()[0]
        self.assertFalse(row["tool_calls"][0]["ok"])

    def test_disabled_tool_reports_unavailable(self):
        backend = ScriptedBackend(
            [
                "TOOL_CALL: read_file\nINPUT: notes.txt",
                "Final without the file.",
            ]
        )
        registry = {
            "read_file": {
                "fn": lambda value: "contents",
                "desc": "Read a file",
                "input_desc": "path",
            }
        }
        output = run_subagent(
            "reviewer | read notes.txt",
            backend,
            registry=registry,
            enabled=set(),
            parse_tool_call=Tools.parse_tool_call,
        )
        self.assertEqual(output.status, "completed")
        self.assertIn("unavailable or disabled", output.tool_calls[0]["preview"])
        self.assertFalse(output.tool_calls[0]["ok"])

    def test_max_turns_stops_tool_loop(self):
        executed = []
        registry = {
            "read_file": {
                "fn": lambda value: "contents",
                "desc": "Read a file",
                "input_desc": "path",
            }
        }
        backend = ScriptedBackend(
            [
                "TOOL_CALL: read_file\nINPUT: a.txt",
                "TOOL_CALL: read_file\nINPUT: b.txt",
                "TOOL_CALL: read_file\nINPUT: c.txt",
            ]
        )
        output = handle_subagent_request(
            "reviewer | read everything",
            backend=backend,
            config={"subagents": {"max_turns": 2}},
            registry=registry,
            enabled={"read_file"},
            execute_tool=lambda name, value: executed.append((name, value)) or "contents",
            parse_tool_call=Tools.parse_tool_call,
            db=self.db,
        )
        self.assertTrue(output.startswith("Error: subagent reviewer"))
        self.assertIn("tool-call limit (2)", output)
        self.assertEqual(executed, [("read_file", "a.txt"), ("read_file", "b.txt")])
        row = self.db.list_subagent_runs()[0]
        self.assertEqual(row["status"], "max_turns")
        self.assertEqual(self.db.subagent_counts()["failed"], 1)

    def test_nested_subagent_depth_is_blocked(self):
        backend = ScriptedBackend(["should not run"])
        result = run_subagent(
            "planner | nested task",
            backend,
            config={},
            depth=1,
        )
        self.assertEqual(result.status, "error")
        self.assertIn("max_depth=1", result.error)
        self.assertEqual(backend.calls, [])

    def test_disabled_subagents_fail_closed(self):
        backend = ScriptedBackend(["unused"])
        output = handle_subagent_request(
            "planner | make a plan",
            backend=backend,
            config={"subagents": {"enabled": False}},
            db=self.db,
        )
        self.assertTrue(output.startswith("Error: subagent planner"))
        self.assertIn("disabled", output)
        self.assertEqual(backend.calls, [])
        self.assertEqual(self.db.subagent_counts()["failed"], 1)

    def test_backend_exception_logs_failed_run(self):
        backend = ScriptedBackend([RuntimeError("boom")])
        output = handle_subagent_request(
            "planner | make a plan",
            backend=backend,
            config={},
            db=self.db,
        )
        self.assertTrue(output.startswith("Error: subagent planner"))
        self.assertIn("LLM call failed: boom", output)
        row = self.db.list_subagent_runs()[0]
        self.assertEqual(row["status"], "error")

    def test_subagents_command_and_registry_metadata(self):
        fake_tools = mock.Mock()
        fake_tools.db = self.db
        fake_tools.safe_execute.return_value = "[Subagent planner | 0 tool call(s)]\nPlan"
        backend = object()
        roles = subagents_command("roles", tools=fake_tools, config={})
        self.assertIn("researcher", roles)
        self.assertIn("subagent <role> | <task>", roles)
        run = subagents_command(
            "run planner | outline the migration",
            tools=fake_tools,
            config={},
            backend=backend,
        )
        self.assertIn("Plan", run)
        fake_tools.safe_execute.assert_called_once_with(
            "subagent", "planner | outline the migration"
        )
        self.assertIs(fake_tools.backend, backend)

        self.db.log_subagent_run(
            "sub_test", "researcher", "find sources", "completed",
            [{"tool": "web_search", "ok": True}], "Found two sources", 120, 0,
        )
        history = subagents_command("history", tools=fake_tools, config={})
        self.assertIn("sub_test", history)
        self.assertIn("Found two sources", history)

        self.assertIn("subagent", Tools.registry)
        self.assertEqual(classify_tool("subagent"), "read")
        self.assertIn("subagent:", Tools.SCHEMA)
        names = [row["name"] for row in subcommands_for("subagent")]
        for expected in ("researcher", "coder", "reviewer", "planner", "general", "list"):
            self.assertIn(expected, names)
        from grid_core.subagents import subagent_input_risk

        self.assertEqual(subagent_input_risk("researcher | find sources"), "read")
        self.assertEqual(subagent_input_risk("planner | make a plan"), "read")
        self.assertEqual(subagent_input_risk("coder | fix tests"), "dangerous")
        self.assertEqual(subagent_input_risk("general | do the task"), "dangerous")

        old_policy = Tools.policy
        Tools.policy = None
        try:
            listed = Tools.safe_execute("subagent", "list")
        finally:
            Tools.policy = old_policy
        self.assertIn("GRID subagents", listed)

    def test_orchestrator_wires_backend_for_subagent_tool(self):
        from grid_agent import GridOrchestrator

        class MainBackend:
            type = "fake"
            model = "fake-model"

            def __init__(self):
                self.calls = []

            def chat(self, messages, temperature=0.2):
                self.calls.append(messages)
                system = str(messages[0].get("content") or "")
                if "You are a GRID subagent" in system:
                    return "Step one: inspect\nStep two: verify"
                if any(
                    "[Tool result for subagent]" in str(m.get("content") or "")
                    for m in messages
                ):
                    return "Final answer using the subagent plan."
                return "TOOL_CALL: subagent\nINPUT: planner | outline a migration"

        backend = MainBackend()
        saved = {
            "backend": Tools.backend,
            "db": Tools.db,
            "policy": Tools.policy,
            "recaller": Tools.recaller,
            "life": Tools.life,
            "cancel_token": Tools.cancel_token,
        }
        Tools.db = self.db
        Tools.policy = None
        Tools.recaller = None
        Tools.life = None
        Tools.cancel_token = None
        try:
            orch = GridOrchestrator(backend, EmptyMemory())
            result = orch.process(
                "delegate a migration plan", stream=False, auto_detect=False
            )
        finally:
            Tools.backend = saved["backend"]
            Tools.db = saved["db"]
            Tools.policy = saved["policy"]
            Tools.recaller = saved["recaller"]
            Tools.life = saved["life"]
            Tools.cancel_token = saved["cancel_token"]
        self.assertIn("Final answer using the subagent plan.", result)
        runs = self.db.list_subagent_runs()
        self.assertEqual(len(runs), 1)
        self.assertEqual(runs[0]["role"], "planner")
        self.assertEqual(runs[0]["status"], "completed")


if __name__ == "__main__":
    unittest.main()
