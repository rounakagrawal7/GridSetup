import json
import os
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from grid_core.compaction import (
    CHECKPOINT_PREFIX,
    build_checkpoint_with_info,
    compact_messages,
    get_compaction_settings,
)
from grid_core.prompt import (
    build_compact_prompt,
    coerce_native_arguments,
    format_prompt_stats,
    get_prompt_settings,
    native_args_to_tool_input,
    prompt_cache_plan,
    prompt_snapshot,
    prompt_snapshot_digest,
)
from grid_core.tokenizer import (
    calibrated_tokenizer,
    estimate_tokens as calibrated_estimate,
    tokenizer_profile,
)
from grid_core.text import estimate_tokens as text_estimate_tokens
from grid_core import text as text_module
from grid_orchestrator import GridOrchestrator
from grid_permissions import PermissionPolicy
from grid_tools import Tools
from grid_mcp import (
    MCPError,
    MCPManager,
    MCPTransportError,
    mcp_tool_id,
    parse_mcp_tool_id,
)
from grid_agent import LLMBackend

ROOT = Path(__file__).resolve().parent.parent
FIXTURE = ROOT / "tests" / "fixtures" / "mcp_echo_server.py"


class EmptyMemory:
    def __init__(self):
        self.history = []

    def get_recent(self, max_pairs=5):
        return []


class ScriptedNativeBackend:
    type = "fake-native"
    model = "phase3-model"
    context_limit = 8000

    def __init__(self, results):
        self.results = list(results)
        self.native_calls = []
        self.text_calls = []

    def chat_with_tools(self, messages, tools=None, temperature=0.1, stream_cb=None):
        self.native_calls.append(
            {
                "messages": [dict(m) for m in messages],
                "tools": list(tools or []),
            }
        )
        if self.results:
            return self.results.pop(0)
        return {"content": "done", "tool_calls": [], "error": ""}

    def chat(self, messages, temperature=0.1):
        self.text_calls.append(messages)
        return "text reply"


class FakeOpenAINativeClient:
    def __init__(self, response=None, chunks=None):
        self.response = response
        self.chunks = chunks
        self.last_kwargs = None
        self.chat = SimpleNamespace(
            completions=SimpleNamespace(create=self._create)
        )

    def _create(self, **kwargs):
        self.last_kwargs = kwargs
        if kwargs.get("stream"):
            return iter(self.chunks or [])
        return self.response


class PromptCacheAndTokenizerTests(unittest.TestCase):
    def test_prompt_cache_plan_is_provider_aware_and_stable(self):
        settings = get_prompt_settings(
            {
                "prompt": {
                    "cache": {
                        "enabled": True,
                        "providers": ["openai", "openrouter"],
                        "ttl_seconds": 7200,
                    }
                }
            }
        )
        plan = prompt_cache_plan(settings, "openai", "gpt-test", "stable system")
        self.assertTrue(plan["apply"])
        self.assertEqual(plan["retention"], "24h")
        self.assertTrue(plan["key"].startswith("grid-"))
        again = prompt_cache_plan(settings, "openai", "gpt-test", "stable system")
        self.assertEqual(plan["key"], again["key"])
        other = prompt_cache_plan(settings, "openai", "gpt-test", "other system")
        self.assertNotEqual(plan["key"], other["key"])
        blocked = prompt_cache_plan(settings, "ollama", "gpt-test", "stable system")
        self.assertFalse(blocked["apply"])
        self.assertEqual(blocked["key"], "")

        short = prompt_cache_plan(
            {"cache": {"enabled": True, "ttl_seconds": 120}},
            "openai",
            "gpt-test",
            "stable",
        )
        self.assertEqual(short["retention"], "in_memory")
        disabled = prompt_cache_plan({}, "openai", "gpt-test", "stable")
        self.assertFalse(disabled["apply"])

    def test_openai_backend_sends_cache_hint_and_records_cached_usage(self):
        cfg = {
            "prompt": {
                "cache": {
                    "enabled": True,
                    "providers": ["openai"],
                    "ttl_seconds": 300,
                    "long_ttl_seconds": 3600,
                }
            }
        }
        with mock.patch("grid_agent.load_config", return_value=cfg), mock.patch.object(
            LLMBackend, "_init_client", return_value=None
        ):
            backend = LLMBackend("openai", "gpt-test", "http://localhost/v1")
        response = SimpleNamespace(
            choices=[
                SimpleNamespace(
                    message=SimpleNamespace(content="hello", tool_calls=[]),
                    finish_reason="stop",
                )
            ],
            usage=SimpleNamespace(
                prompt_tokens=20,
                completion_tokens=2,
                prompt_tokens_details=SimpleNamespace(cached_tokens=12),
            ),
        )
        backend._client = FakeOpenAINativeClient(response=response)
        messages = [
            {"role": "system", "content": "stable prefix"},
            {"role": "user", "content": "hi"},
        ]
        with mock.patch("grid_agent.load_config", return_value=cfg):
            result = backend.chat_with_tools(messages)
        self.assertEqual(result["content"], "hello")
        kwargs = backend._client.last_kwargs
        extra = kwargs["extra_body"]
        self.assertTrue(extra["prompt_cache_key"].startswith("grid-"))
        self.assertEqual(extra["prompt_cache_retention"], "in_memory")
        self.assertEqual(backend.last_usage, {"input": 20, "output": 2})
        self.assertEqual(backend.last_cache_usage["cached_input"], 12)
        self.assertEqual(backend.last_cache_usage["calls"], 1)
        self.assertTrue(backend.last_cache_plan["apply"])

    def test_tokenizer_calibration_precedence_and_prompt_stats(self):
        cfg = {
            "prompt": {
                "tokenizer": {
                    "chars_per_token": 4.0,
                    "provider_overrides": {"ollama": 3.5},
                    "model_overrides": {"gemma4:12b": 3.2},
                }
            }
        }
        model_profile = tokenizer_profile(cfg, "ollama", "gemma4:12b-it")
        self.assertEqual(model_profile["chars_per_token"], 3.2)
        self.assertEqual(model_profile["source"], "model:gemma4:12b")
        self.assertTrue(model_profile["calibrated"])
        provider_profile = tokenizer_profile(cfg, "ollama", "other-model")
        self.assertEqual(provider_profile["chars_per_token"], 3.5)
        self.assertEqual(provider_profile["source"], "provider:ollama")
        default_profile = tokenizer_profile(cfg, "openai", "other")
        self.assertEqual(default_profile["chars_per_token"], 4.0)
        self.assertEqual(default_profile["source"], "default")

        sample = "x" * 320
        self.assertEqual(text_module.estimate_tokens(sample), 80)
        with calibrated_tokenizer(cfg, "ollama", "gemma4:12b-it"):
            self.assertEqual(text_module.estimate_tokens(sample), 100)
            self.assertEqual(calibrated_estimate(sample), 100)
            from grid_core.prompt import build_compact_prompt

            prompt = build_compact_prompt(
                registry=Tools.all_registry(),
                enabled=Tools.enabled,
                backend_type="ollama",
                model="gemma4:12b-it",
            )
            stats = prompt["stats"]
            self.assertEqual(stats["tokenizer"]["chars_per_token"], 3.2)
            self.assertEqual(stats["tokenizer"]["source"], "model:gemma4:12b")
            rendered = format_prompt_stats(stats)
            self.assertIn("chars/token", rendered)
            self.assertIn("model:gemma4:12b", rendered)
        self.assertEqual(text_module.estimate_tokens(sample), 80)


class PromptSnapshotTests(unittest.TestCase):
    def test_committed_prompt_snapshot_matches_and_is_deterministic(self):
        fixture_path = ROOT / "tests" / "fixtures" / "prompt_snapshot.json"
        expected = json.loads(fixture_path.read_text(encoding="utf-8"))
        current = prompt_snapshot(Tools.all_registry(), Tools.enabled)
        self.assertEqual(current, expected)
        self.assertEqual(prompt_snapshot_digest(current), prompt_snapshot_digest(expected))
        self.assertEqual(len(prompt_snapshot_digest(current)), 64)
        self.assertNotIn("CAPABILITY CATEGORIES", current["text_prompt"])
        self.assertGreater(current["text_stats"]["total_model_tokens"], 500)

    def test_mcp_prompt_hint_points_to_deferred_catalog(self):
        prompt = build_compact_prompt(
            registry=Tools.all_registry(),
            enabled=Tools.enabled,
            mcp_available=True,
        )
        self.assertIn("mcp__<server>__<tool>", prompt["text"])
        self.assertIn("tool_search", prompt["text"])


class NativeArgumentValidationTests(unittest.TestCase):
    def test_coercion_and_aliases(self):
        self.assertEqual(native_args_to_tool_input("read_file", {"path": 123}), "123")
        self.assertEqual(
            native_args_to_tool_input("read_file", {"file_path": "notes.txt"}),
            "notes.txt",
        )
        self.assertEqual(
            native_args_to_tool_input("write_file", {"file": "a.txt", "text": "hi"}),
            "a.txt\n---\nhi",
        )
        self.assertEqual(
            native_args_to_tool_input("run_command", {"cmd": "echo hi"}),
            "echo hi",
        )
        self.assertEqual(
            native_args_to_tool_input("run_code", {"source": "x = 1"}),
            "x = 1",
        )
        self.assertEqual(
            native_args_to_tool_input("web_fetch", {"link": "https://example.com"}),
            "https://example.com",
        )
        self.assertEqual(
            native_args_to_tool_input("tool_search", {"q": 42}),
            "42",
        )
        self.assertEqual(
            native_args_to_tool_input("tool_describe", {"tool": "browser"}),
            "browser",
        )
        self.assertEqual(
            native_args_to_tool_input("list_directory", {}),
            ".",
        )
        self.assertEqual(
            native_args_to_tool_input(
                "tool_call", {"tool": "get_cwd", "arguments": {"path": "x"}}
            ),
            '{"tool": "get_cwd", "input": "{\\"path\\": \\"x\\"}"}',
        )

    def test_validation_rejects_bad_values_and_unknown_fields(self):
        with self.assertRaises(ValueError) as missing:
            native_args_to_tool_input("read_file", {})
        self.assertIn("missing required argument: path", str(missing.exception))
        with self.assertRaises(ValueError) as unknown:
            native_args_to_tool_input("read_file", {"path": "a", "bogus": 1})
        self.assertIn("unexpected argument", str(unknown.exception))
        with self.assertRaises(ValueError) as wrong_type:
            native_args_to_tool_input("read_file", {"path": ["a", "b"]})
        self.assertIn("must be a string", str(wrong_type.exception))
        with self.assertRaises(ValueError) as not_object:
            coerce_native_arguments("read_file", "a.txt")
        self.assertIn("JSON object", str(not_object.exception))
        with self.assertRaises(ValueError):
            native_args_to_tool_input("run_command", {"command": "   "})
        normalized = coerce_native_arguments("tool_call", {"name": "get_cwd"})
        self.assertEqual(normalized["tool"], "get_cwd")
        self.assertEqual(normalized["input"], "")


class StructuredCheckpointTests(unittest.TestCase):
    def test_deterministic_checkpoint_extracts_goal_tasks_decisions_files(self):
        older = [
            {
                "role": "user",
                "content": "Build the exporter and fix the parser in grid_core/prompt.py",
            },
            {
                "role": "assistant",
                "content": (
                    "We decided to use JSON snapshots. TODO: add tests for schema budgets. "
                    "Next step: document the API."
                ),
                "tool_calls": [
                    {
                        "function": {
                            "name": "write_file",
                            "arguments": '{"path": "grid_core/prompt.py"}',
                        }
                    }
                ],
            },
            {
                "role": "tool",
                "name": "write_file",
                "content": "Pending: verify grid_core/compaction.py tests",
            },
            {"role": "user", "content": "Please finish the open tasks and run tests."},
        ]
        text, structure = build_checkpoint_with_info(older, max_chars=4000)
        self.assertTrue(text.startswith(CHECKPOINT_PREFIX))
        self.assertIn("Current goal:", text)
        self.assertIn("Open items:", text)
        self.assertIn("Decisions:", text)
        self.assertIn("Files touched:", text)
        self.assertIn("grid_core/prompt.py", text)
        self.assertIn("grid_core/compaction.py", text)
        self.assertIn("User requests:", text)
        self.assertIn("Tools used: write_file x2", text)
        self.assertIn("grid_core/prompt.py", structure["files"])
        self.assertTrue(structure["open_items"])
        self.assertTrue(structure["decisions"])
        self.assertEqual(
            structure["goal"], "Please finish the open tasks and run tests."
        )

    def test_optional_llm_summary_and_deterministic_fallback(self):
        messages = [
            {"role": "system", "content": "system"},
            {"role": "user", "content": "first request " + "detail " * 80},
            {"role": "assistant", "content": "answer " + "detail " * 80},
            {"role": "user", "content": "final question"},
        ]
        seen = {}

        def summarizer(older, deterministic):
            seen["count"] = len(older)
            seen["deterministic"] = deterministic
            return "Model summary line with open tasks."

        out, info = compact_messages(
            messages,
            threshold_tokens=100,
            keep_tokens=40,
            force=True,
            summarizer=summarizer,
        )
        self.assertTrue(info["compacted"])
        self.assertTrue(info["llm_summary"])
        self.assertIn("Model summary:\nModel summary line", info["checkpoint"])
        self.assertIn("structure", info)
        self.assertIn("first request", seen["deterministic"])
        self.assertGreater(seen["count"], 0)

        out2, info2 = compact_messages(
            messages,
            threshold_tokens=100,
            keep_tokens=40,
            force=True,
            summarizer=lambda older, deterministic: (_ for _ in ()).throw(
                RuntimeError("model down")
            ),
        )
        self.assertTrue(info2["compacted"])
        self.assertFalse(info2["llm_summary"])
        self.assertNotIn("Model summary:", info2["checkpoint"])
        self.assertIn("first request", info2["checkpoint"])
        self.assertNotEqual(out, out2)

        settings = get_compaction_settings(
            {"prompt": {"llm_checkpoint": True, "checkpoint_max_chars": 2500}}
        )
        self.assertTrue(settings["llm_checkpoint"])
        self.assertEqual(settings["checkpoint_max_chars"], 2500)
        self.assertFalse(get_compaction_settings({})["llm_checkpoint"])


class ParallelReadOnlyToolTests(unittest.TestCase):
    def _backend(self):
        return ScriptedNativeBackend(
            results=[
                {
                    "content": "",
                    "tool_calls": [
                        {
                            "id": "call_a",
                            "name": "read_file",
                            "arguments": {"path": "a.txt"},
                        },
                        {
                            "id": "call_b",
                            "name": "list_directory",
                            "arguments": {"path": "."},
                        },
                    ],
                    "error": "",
                },
                {"content": "parallel done", "tool_calls": [], "error": ""},
            ]
        )

    def test_safe_read_only_calls_run_in_parallel(self):
        backend = self._backend()
        orch = GridOrchestrator(backend, EmptyMemory())
        saved_policy = Tools.policy
        saved_execute = Tools.__dict__.get("safe_execute")
        lock = threading.Lock()
        state = {"active": 0, "max": 0, "calls": []}

        def slow_execute(name, tool_input):
            with lock:
                state["active"] += 1
                state["max"] = max(state["max"], state["active"])
                state["calls"].append((name, tool_input))
            time.sleep(0.15)
            with lock:
                state["active"] -= 1
            return f"result:{name}:{tool_input}"

        Tools.policy = PermissionPolicy({"mode": "read_only"})
        Tools.safe_execute = staticmethod(slow_execute)
        try:
            with mock.patch("grid_orchestrator.load_config", return_value={}):
                answer = orch.process("read file and list", auto_detect=False, stream=False)
        finally:
            Tools.safe_execute = saved_execute
            Tools.policy = saved_policy
        self.assertEqual(answer, "parallel done")
        self.assertEqual(state["max"], 2)
        self.assertEqual(
            [name for name, _ in state["calls"]], ["read_file", "list_directory"]
        )
        tool_messages = [
            message
            for message in backend.native_calls[1]["messages"]
            if message.get("role") == "tool"
        ]
        self.assertEqual([m["tool_call_id"] for m in tool_messages], ["call_a", "call_b"])
        self.assertIn("result:read_file:a.txt", tool_messages[0]["content"])
        self.assertIn("result:list_directory:.", tool_messages[1]["content"])
        self.assertEqual(orch.last_prompt_stats.get("parallel_batches"), 1)
        self.assertEqual(orch.last_prompt_stats.get("parallel_calls"), 2)

    def test_write_tool_keeps_turn_sequential_and_parallel_can_be_disabled(self):
        for config in ({}, {"prompt": {"parallel_read_tools": False}}):
            backend = ScriptedNativeBackend(
                results=[
                    {
                        "content": "",
                        "tool_calls": [
                            {
                                "id": "call_a",
                                "name": "read_file",
                                "arguments": {"path": "a.txt"},
                            },
                            {
                                "id": "call_b",
                                "name": "write_file",
                                "arguments": {"path": "b.txt", "content": "hi"},
                            },
                        ],
                        "error": "",
                    },
                    {"content": "sequential done", "tool_calls": [], "error": ""},
                ]
            )
            orch = GridOrchestrator(backend, EmptyMemory())
            saved_policy = Tools.policy
            saved_execute = Tools.__dict__.get("safe_execute")
            lock = threading.Lock()
            state = {"active": 0, "max": 0, "calls": []}

            def slow_execute(name, tool_input):
                with lock:
                    state["active"] += 1
                    state["max"] = max(state["max"], state["active"])
                    state["calls"].append(name)
                time.sleep(0.05)
                with lock:
                    state["active"] -= 1
                return f"ok:{name}"

            Tools.policy = PermissionPolicy({"mode": "read_only"})
            Tools.safe_execute = staticmethod(slow_execute)
            try:
                with mock.patch("grid_orchestrator.load_config", return_value=config):
                    answer = orch.process(
                        "read and write", auto_detect=False, stream=False
                    )
            finally:
                Tools.safe_execute = saved_execute
                Tools.policy = saved_policy
            self.assertEqual(answer, "sequential done")
            self.assertEqual(state["max"], 1)
            self.assertEqual(state["calls"], ["read_file", "write_file"])
            self.assertIsNone(orch.last_prompt_stats.get("parallel_batches"))


class MCPUnificationTests(unittest.TestCase):
    def _config(self, **overrides):
        entry = {
            "command": sys.executable,
            "args": [str(FIXTURE)],
            "cwd": str(ROOT),
            "enabled": True,
        }
        entry.update(overrides)
        return {"echo": entry}

    def test_tool_id_helpers(self):
        self.assertEqual(mcp_tool_id("echo", "add"), "mcp__echo__add")
        self.assertEqual(parse_mcp_tool_id("mcp__echo__add"), ("echo", "add"))
        self.assertEqual(
            parse_mcp_tool_id("mcp__server__tool__with__underscores"),
            ("server", "tool__with__underscores"),
        )
        self.assertIsNone(parse_mcp_tool_id("read_file"))
        self.assertIsNone(parse_mcp_tool_id("mcp__only"))

    def test_mcp_tools_in_deferred_catalog_search_describe_and_schema_budget(self):
        manager = MCPManager(self._config(schema_max_chars=90))
        saved_mcp = Tools.mcp
        saved_policy = Tools.policy
        Tools.mcp = manager
        try:
            Tools.policy = PermissionPolicy({"mode": "read_only"})
            found = Tools.safe_execute("tool_search", "echo")
            self.assertIn("mcp__echo__echo", found)
            self.assertIn("mcp__echo__add", found)
            groups = Tools.safe_execute("tool_search", "")
            self.assertIn("MCP tools", groups)
            self.assertIn("mcp__echo__add", groups)
            described = Tools.safe_execute("tool_describe", "mcp__echo__add")
            self.assertIn("mcp__echo__add", described)
            self.assertIn("input schema:", described)
            self.assertIn("[schema truncated]", described)
            self.assertIn("tool_call", described)
            self.assertIn("MCP tools", described)

            entries = manager.catalog_entries()
            self.assertEqual(
                set(entries),
                {"mcp__echo__echo", "mcp__echo__add"},
            )
            for entry in entries.values():
                self.assertLessEqual(len(entry["input_schema_text"]), 120)
                self.assertEqual(entry["permission"], "confirm")
            self.assertEqual(Tools.registry.get("mcp__echo__echo"), None)
        finally:
            Tools.mcp = saved_mcp
            Tools.policy = saved_policy
            manager.close_all()

    def test_virtual_mcp_tool_call_requires_policy_approval_and_audits(self):
        manager = MCPManager(self._config())
        saved_mcp = Tools.mcp
        saved_policy = Tools.policy
        Tools.mcp = manager
        spec = json.dumps(
            {"tool": "mcp__echo__echo", "input": json.dumps({"text": "hello mcp"})}
        )
        try:
            Tools.policy = PermissionPolicy({"mode": "read_only"})
            blocked = Tools.safe_execute("tool_call", spec)
            self.assertIn("[Blocked]", blocked)
            self.assertIn("mcp__echo__echo", blocked)

            approvals = []

            def approve(tool, value, risk):
                approvals.append((tool, value, risk))
                return "y"

            Tools.policy = PermissionPolicy(
                {"mode": "ask"}, approval_callback=approve
            )
            result = Tools.safe_execute("tool_call", spec)
            self.assertEqual(result, "hello mcp")
            self.assertEqual(
                approvals, [("mcp__echo__echo", '{"text": "hello mcp"}', "confirm")]
            )

            Tools.policy = PermissionPolicy(
                {"mode": "auto", "auto_approve": ["mcp__echo__add"]}
            )
            sum_result = Tools.safe_execute(
                "tool_call", json.dumps({"tool": "mcp__echo__add", "input": '{"a": 2, "b": 3}'})
            )
            self.assertEqual(sum_result, "5.0")
            Tools.policy = PermissionPolicy(
                {"mode": "auto", "auto_approve": ["mcp__echo__echo"]}
            )
            bad_json = Tools.safe_execute("mcp__echo__echo", "not json")
            self.assertIn("must be JSON", bad_json)
        finally:
            Tools.mcp = saved_mcp
            Tools.policy = saved_policy
            manager.close_all()

    def test_allowlist_and_disabled_servers_hide_virtual_tools(self):
        manager = MCPManager(
            self._config(allow=["echo"]),
        )
        saved_mcp = Tools.mcp
        saved_policy = Tools.policy
        Tools.mcp = manager
        try:
            Tools.policy = PermissionPolicy({"mode": "read_only"})
            search = Tools.safe_execute("tool_search", "add")
            self.assertNotIn("mcp__echo__add", search)
            describe = Tools.safe_execute("tool_describe", "mcp__echo__add")
            self.assertIn("Unknown tool", describe)
            called = Tools.safe_execute(
                "tool_call",
                json.dumps({"tool": "mcp__echo__add", "input": '{"a":1,"b":2}'}),
            )
            self.assertIn("Unknown tool", called)
            ok = Tools.safe_execute(
                "tool_call",
                json.dumps({"tool": "mcp__echo__echo", "input": '{"text":"allowed"}'}),
            )
            self.assertIn("[Blocked]", ok)  # read_only still blocks MCP confirm
        finally:
            Tools.mcp = saved_mcp
            Tools.policy = saved_policy
            manager.close_all()

        disabled = MCPManager(self._config(enabled=False))
        saved_mcp = Tools.mcp
        Tools.mcp = disabled
        try:
            Tools.policy = PermissionPolicy({"mode": "read_only"})
            groups = Tools.safe_execute("tool_search", "")
            self.assertIn("Deferred tool groups", groups)
            self.assertNotIn("mcp__echo", groups)
            search = Tools.safe_execute("tool_search", "echo")
            self.assertNotIn("mcp__echo", search)
        finally:
            Tools.mcp = saved_mcp
            Tools.policy = saved_policy
            disabled.close_all()

    def test_catalog_cache_truncation_oauth_env_and_reconnect(self):
        with tempfile.TemporaryDirectory() as tmp:
            token_file = Path(tmp) / "token.txt"
            token_file.write_text("oauth-secret-token\n", encoding="utf-8")
            env = MCPManager._oauth_env(
                {
                    "oauth": {
                        "token_file": str(token_file),
                        "token_env": "CUSTOM_TOKEN",
                        "scheme": "Bearer",
                    }
                }
            )
            self.assertEqual(env["CUSTOM_TOKEN"], "oauth-secret-token")
            self.assertEqual(
                env["MCP_AUTHORIZATION"], "Bearer oauth-secret-token"
            )
            with self.assertRaises(MCPError):
                MCPManager._oauth_env(
                    {"oauth": {"token_file": str(Path(tmp) / "missing")}}
                )

        manager = MCPManager(
            self._config(
                schema_max_chars=60,
                max_tools=1,
                tool_cache_seconds=60,
                reconnect_attempts=1,
                reconnect_backoff_seconds=0,
            )
        )
        try:
            entries = manager.catalog_entries()
            self.assertEqual(len(entries), 1)
            entry = next(iter(entries.values()))
            self.assertIn("[schema truncated]", entry["input_schema_text"])
            self.assertIn("truncated", manager.last_errors.get("echo", ""))
            client = manager.clients["echo"]
            client.close()
            # Fresh cached tool list still serves catalog entries without a process.
            cached = manager.catalog_entries()
            self.assertEqual(set(cached), set(entries))
            refreshed = manager.catalog_entries(refresh=True)
            self.assertEqual(set(refreshed), set(entries))

            class FlakyClient:
                def __init__(self):
                    self.calls = 0

                def call_tool(self, tool_name, arguments=None):
                    self.calls += 1
                    raise MCPTransportError("server died")

            flaky = FlakyClient()

            class GoodClient:
                def call_tool(self, tool_name, arguments=None):
                    return f"reconnected:{arguments.get('text')}"

            attempt = {"n": 0}

            def fake_client(name, force_restart=False):
                attempt["n"] += 1
                if attempt["n"] == 1:
                    return flaky
                return GoodClient()

            with mock.patch.object(manager, "client", side_effect=fake_client):
                result = manager.call_tool("echo", "echo", {"text": "ok"})
            self.assertEqual(result, "reconnected:ok")
            self.assertEqual(flaky.calls, 1)
            self.assertEqual(attempt["n"], 2)
        finally:
            manager.close_all()

    def test_real_orphaned_process_reconnects(self):
        manager = MCPManager(self._config(reconnect_backoff_seconds=0))
        try:
            self.assertEqual(
                manager.call_text("echo", "echo", '{"text":"one"}'), "one"
            )
            client = manager.clients["echo"]
            client.proc.kill()
            client.proc.wait(timeout=3)
            self.assertEqual(
                manager.call_text("echo", "echo", '{"text":"two"}'), "two"
            )
        finally:
            manager.close_all()


if __name__ == "__main__":
    unittest.main()
