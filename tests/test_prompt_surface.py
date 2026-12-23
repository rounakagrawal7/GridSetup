"""Tests for the compact prompt surface, deferred tools, native tool calling,
tool-result offload and checkpoint compaction."""

import json
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from grid_agent import GridOrchestrator, LLMBackend, Tools, prompt_surface_stats_text
from grid_context import context_breakdown, format_context_breakdown
from grid_core.compaction import (
    CHECKPOINT_PREFIX,
    compact_messages,
    format_compaction_info,
    get_compaction_settings,
    messages_tokens,
    offload_result,
    resolve_limits,
)
from grid_core.prompt import (
    CORE_NATIVE_SCHEMAS,
    CORE_TOOLS,
    PROMPT_BUDGETS,
    build_compact_prompt,
    format_prompt_stats,
    native_args_to_tool_input,
    native_tool_specs,
    over_budget,
    parse_dispatch_input,
    visible_tool_names,
)
from grid_permissions import PermissionPolicy


class EmptyMemory:
    def __init__(self):
        self.history = []

    def get_recent(self, max_pairs=5):
        return []


class TextBackend:
    type = "ollama"
    model = "text-fake"

    def __init__(self, replies=None):
        self.replies = list(replies or [])
        self.calls = []

    def chat(self, messages, temperature=0.1):
        self.calls.append(("chat", messages))
        return self.replies.pop(0) if self.replies else "plain answer"

    def chat_stream(self, messages, temperature=0.1):
        self.calls.append(("stream", messages))
        text = self.replies.pop(0) if self.replies else "plain answer"
        yield text


class ScriptedNativeBackend:
    type = "ollama"
    model = "native-fake"

    def __init__(self, results=None, text_replies=None):
        self.results = list(results or [])
        self.text_replies = list(text_replies or [])
        self.native_calls = []
        self.text_calls = []

    def supports_native_tools(self):
        return True

    def chat_with_tools(self, messages, tools=None, temperature=0.1, stream_cb=None):
        self.native_calls.append(
            {
                "messages": [dict(message) for message in messages],
                "tools": list(tools or []),
                "temperature": temperature,
            }
        )
        item = (
            self.results.pop(0)
            if self.results
            else {"content": "done", "tool_calls": [], "error": ""}
        )
        if stream_cb and item.get("content"):
            stream_cb(str(item["content"]))
        return item

    def chat(self, messages, temperature=0.1):
        self.text_calls.append(("chat", messages))
        return self.text_replies.pop(0) if self.text_replies else "text fallback"

    def chat_stream(self, messages, temperature=0.1):
        self.text_calls.append(("stream", messages))
        yield self.text_replies.pop(0) if self.text_replies else "text fallback"


class FakeSkillDocs:
    def __init__(self, count=25):
        self.docs = [
            SimpleNamespace(
                name=f"skill-{index:02d}",
                description=f"Workflow number {index} for testing progressive disclosure",
                source="builtin",
            )
            for index in range(count)
        ]

    def valid(self):
        return list(self.docs)

    def index_text(self, max_description=160):
        return "\n".join(
            f"- {doc.name}: {doc.description[:max_description]} [builtin]"
            for doc in self.docs
        )

    def summary(self, limit=60, max_description=0):
        return self.index_text(max_description=max_description or 160)


class FakeRecaller:
    def __init__(self, context=""):
        self.context = context
        self.offloaded = []

    def build_context(self, user_input):
        return self.context

    def offload(self, tool_name, result, target=""):
        self.offloaded.append((tool_name, len(result), target))
        return "ref1234567"


class PromptSurfaceTests(unittest.TestCase):
    def test_tool_metadata_and_core_set_preserved(self):
        self.assertEqual(len(Tools.registry), 95)
        self.assertEqual(len(Tools.meta_registry), 4)
        for name, info in Tools.registry.items():
            for key in (
                "desc",
                "input_desc",
                "group",
                "group_label",
                "core",
                "summary",
                "signature",
                "permission",
                "risk",
            ):
                self.assertIn(key, info, f"{name} missing {key}")
            self.assertIsInstance(info["core"], bool)
            self.assertTrue(info["permission"])
            self.assertEqual(info["risk"], info["permission"])
        for name in ("tool_search", "tool_describe", "tool_call", "skills_list"):
            self.assertIn(name, Tools.meta_registry)
            self.assertIn(name, Tools.enabled)
            self.assertNotIn(name, Tools.registry)
        self.assertIn("read_file", CORE_TOOLS)
        self.assertNotIn("browser", CORE_TOOLS)
        registered_core = [name for name in CORE_TOOLS if name in Tools.registry]
        self.assertEqual(len(registered_core), 12)
        self.assertEqual(len(Tools.registry) - len(registered_core), 83)

    def test_visible_tools_respect_enabled_and_policy_deny(self):
        registry = Tools.all_registry()
        active = visible_tool_names(registry, Tools.enabled)
        self.assertIn("read_file", active)
        self.assertIn("browser", active)
        self.assertIn("tool_search", active)
        self.assertIn("skills_list", active)
        self.assertEqual(active, sorted(active))

        denied = visible_tool_names(
            registry, Tools.enabled, PermissionPolicy({"deny": ["browser"]})
        )
        self.assertNotIn("browser", denied)
        self.assertEqual(len(denied), len(active) - 1)

        dict_policy = visible_tool_names(registry, Tools.enabled, {"deny": ["gcal"]})
        self.assertNotIn("gcal", dict_policy)

        subset = visible_tool_names(registry, {"read_file"})
        self.assertEqual(subset, ["read_file"])

    def test_compact_prompt_is_small_and_within_budget(self):
        registry = Tools.all_registry()
        for native in (False, True):
            with self.subTest(native=native):
                prompt = build_compact_prompt(
                    registry=registry,
                    enabled=Tools.enabled,
                    identity="GRID",
                    backend_type="ollama",
                    model="test-model",
                    native_tools=native,
                )
                stats = prompt["stats"]
                self.assertEqual(over_budget(stats), [])
                limit = PROMPT_BUDGETS[
                    "compact_native_total" if native else "compact_text_total"
                ]
                self.assertLessEqual(stats["total_model_tokens"], limit)
                self.assertLess(stats["total_model_tokens"], 3300)
                text = prompt["text"]
                self.assertIn("=== AWAKENING ===", text)
                self.assertIn("DNA EVOLUTION ROOMS", text)
                self.assertIn("OpenCode", text)
                self.assertIn("Level 2", text)
                self.assertIn("tool_search", text)
                self.assertIn("browser:", text)
                self.assertNotIn("CAPABILITY CATEGORIES", text)
                self.assertNotIn("Control a headless browser", text)
                self.assertIn("budget: OK", format_prompt_stats(stats))
        full = Tools._build_full_schema()
        self.assertGreater(len(full), len(build_compact_prompt(
            registry=registry, enabled=Tools.enabled
        )["text"]) * 2)

    def test_skill_index_modes(self):
        docs = FakeSkillDocs(25)
        base_kwargs = dict(
            registry=Tools.all_registry(),
            enabled=Tools.enabled,
            skilldocs=docs,
        )
        none_prompt = build_compact_prompt(
            **base_kwargs, settings={"skill_index": "none"}
        )
        self.assertNotIn("Available skills", none_prompt["text"])
        self.assertLess(none_prompt["stats"]["skill_tokens"], 150)

        names_prompt = build_compact_prompt(
            **base_kwargs, settings={"skill_index": "names"}
        )
        self.assertIn("Available skills:", names_prompt["text"])
        self.assertIn("skill-00", names_prompt["text"])

        desc_prompt = build_compact_prompt(
            **base_kwargs, settings={"skill_index": "descriptions"}
        )
        self.assertIn("Workflow number 0", desc_prompt["text"])
        self.assertGreater(
            desc_prompt["stats"]["skill_tokens"],
            none_prompt["stats"]["skill_tokens"],
        )

    def test_prompt_stats_text_helper(self):
        text = prompt_surface_stats_text(
            {"backend_type": "ollama", "model": "m", "prompt": {"native_tools": "never"}},
            skilldocs=None,
        )
        self.assertIn("Prompt surface (compact / text)", text)
        self.assertIn("deferred catalog", text)
        self.assertIn("budget: OK", text)

    def test_orchestrator_compact_prompt_is_stable_and_dynamic_is_separate(self):
        backend = TextBackend()
        recaller = FakeRecaller(
            "=== USER PROFILE (durable facts the user shared) ===\n- Prefers tables"
        )
        orch = GridOrchestrator(backend, EmptyMemory(), recaller)
        with mock.patch("grid_orchestrator.load_config", return_value={}):
            first = orch._build_messages("first question")
            second = orch._build_messages("second question")
        self.assertEqual(first[0]["role"], "system")
        self.assertEqual(first[0]["content"], second[0]["content"])
        self.assertIn("DNA EVOLUTION ROOMS", first[0]["content"])
        self.assertNotIn("Prefers tables", first[0]["content"])
        self.assertNotIn("CAPABILITY CATEGORIES", first[0]["content"])
        self.assertEqual(first[1]["role"], "system")
        self.assertIn("RUNTIME CONTEXT", first[1]["content"])
        self.assertIn("Prefers tables", first[1]["content"])
        self.assertEqual(first[-1], {"role": "user", "content": "first question"})
        self.assertEqual(orch.last_prompt_stats["profile"], "compact")
        self.assertEqual(over_budget(orch.last_prompt_stats), [])
        compact_len = len(first[0]["content"])

        with mock.patch(
            "grid_orchestrator.load_config",
            return_value={"prompt": {"profile": "full"}},
        ):
            full = orch._build_messages("first question")
        self.assertIn("CAPABILITY CATEGORIES", full[0]["content"])
        self.assertIn("Available tools:", full[0]["content"])
        self.assertGreater(len(full[0]["content"]), compact_len * 2)
        self.assertEqual(orch.last_prompt_stats["profile"], "full")
        self.assertFalse(orch._native_active)

    def test_prompt_profile_and_native_settings(self):
        native_backend = ScriptedNativeBackend()
        orch = GridOrchestrator(native_backend, EmptyMemory())
        with mock.patch("grid_orchestrator.load_config", return_value={}):
            orch._build_messages("hello")
        self.assertTrue(orch._native_active)
        self.assertEqual(orch.last_prompt_stats["protocol"], "native")
        self.assertGreater(len(orch._native_specs), 0)

        with mock.patch(
            "grid_orchestrator.load_config",
            return_value={"prompt": {"native_tools": "never"}},
        ):
            orch._build_messages("hello")
        self.assertFalse(orch._native_active)
        self.assertEqual(orch.last_prompt_stats["protocol"], "text")

        text_orch = GridOrchestrator(TextBackend(), EmptyMemory())
        with mock.patch(
            "grid_orchestrator.load_config",
            return_value={"prompt": {"native_tools": "always"}},
        ):
            text_orch._build_messages("hello")
        self.assertFalse(text_orch._native_active)


class DeferredToolTests(unittest.TestCase):
    def test_tool_search_and_describe(self):
        calendar = Tools.safe_execute("tool_search", "calendar")
        self.assertIn("gcal", calendar)
        groups = Tools.safe_execute("tool_search", "")
        self.assertIn("Deferred tool groups", groups)
        self.assertIn("Web & browser", groups)
        self.assertNotIn("core tools", groups.lower())

        browser = Tools.safe_execute("tool_describe", "browser")
        self.assertIn("- browser [Web & browser]", browser)
        self.assertIn("tool_call", browser)
        self.assertIn("input:", browser)

        core = Tools.safe_execute("tool_describe", "read_file")
        self.assertIn("core tool", core)
        unknown = Tools.safe_execute("tool_describe", "no_such_tool")
        self.assertIn("Unknown tool", unknown)
        missing = Tools.safe_execute("tool_describe", "")
        self.assertIn("Usage: tool_describe", missing)

    def test_tool_call_dispatches_through_target_permission_policy(self):
        calls = []
        name = "_prompt_surface_echo"
        saved_policy = Tools.policy
        saved_schema = Tools.SCHEMA

        def echo(value):
            calls.append(value)
            return f"echo:{value}"

        Tools._reg(name, echo, "Test echo tool", "text")
        try:
            Tools.policy = PermissionPolicy({"mode": "read_only"})
            blocked = Tools.safe_execute(
                "tool_call", json.dumps({"tool": name, "input": "hi"})
            )
            self.assertIn("[Blocked]", blocked)
            self.assertIn(name, blocked)
            self.assertEqual(calls, [])

            # Deferred read-only tool works through the wrapper.
            cwd = Tools.safe_execute(
                "tool_call", json.dumps({"tool": "get_cwd", "input": ""})
            )
            self.assertEqual(cwd, str(Tools.workspace))
            search = Tools.safe_execute(
                "tool_call",
                '{"tool":"tool_search","input":"camera"}',
            )
            self.assertIn("camera_check", search)

            seen = []

            def approve(tool, value, risk):
                seen.append((tool, value, risk))
                return "y"

            Tools.policy = PermissionPolicy(
                {"mode": "ask"}, approval_callback=approve
            )
            approved = Tools.safe_execute(
                "tool_call", json.dumps({"tool": name, "input": "ok"})
            )
            self.assertEqual(approved, "echo:ok")
            self.assertEqual(seen, [(name, "ok", "confirm")])

            Tools.policy = PermissionPolicy({"mode": "auto", "deny": [name]})
            denied = Tools.safe_execute(
                "tool_call", json.dumps({"tool": name, "input": "no"})
            )
            self.assertIn("denied by permissions.deny", denied)
            self.assertEqual(calls, ["ok"])

            self.assertIn(
                "cannot call itself",
                Tools.safe_execute(
                    "tool_call", '{"tool":"tool_call","input":"{}"}'
                ),
            )
            self.assertIn(
                "Unknown tool",
                Tools.safe_execute(
                    "tool_call", '{"tool":"no_such_tool","input":"x"}'
                ),
            )
            self.assertIn(
                "Usage: tool_call",
                Tools.safe_execute("tool_call", ""),
            )
        finally:
            Tools.policy = saved_policy
            Tools.registry.pop(name, None)
            Tools.enabled.discard(name)
            Tools.SCHEMA = Tools._build_schema()
            self.assertEqual(Tools.SCHEMA, saved_schema)

    def test_tool_call_parse_dispatch_formats(self):
        self.assertEqual(
            parse_dispatch_input('{"tool":"gcal","input":"events"}'),
            ("gcal", "events"),
        )
        self.assertEqual(parse_dispatch_input("gcal events"), ("gcal", "events"))
        self.assertEqual(
            parse_dispatch_input({"tool": "read_file", "input": "a.txt"}),
            ("read_file", "a.txt"),
        )
        self.assertEqual(parse_dispatch_input(""), ("", ""))

    def test_parse_tool_call_accepts_meta_tools_and_skills_list(self):
        self.assertEqual(
            Tools.parse_tool_call("TOOL_CALL: tool_search\nINPUT: camera"),
            ("tool_search", "camera"),
        )
        self.assertEqual(
            Tools.parse_tool_call(
                "TOOL_CALL: tool_call\n"
                'INPUT: {"tool": "get_cwd", "input": ""}'
            ),
            ("tool_call", '{"tool": "get_cwd", "input": ""}'),
        )
        parsed = Tools.parse_tool_call("TOOL_CALL: skills_list\nINPUT: (ignored)")
        self.assertEqual(parsed[0], "skills_list")

    def test_skills_list_meta_tool(self):
        saved = Tools.skilldocs
        Tools.skilldocs = FakeSkillDocs(3)
        try:
            output = Tools.safe_execute("skills_list", "")
            self.assertIn("Available skills", output)
            self.assertIn("skill-00", output)
            self.assertIn("Workflow number 0", output)
            self.assertEqual(
                Tools._skills_list(""),
                "Available skills (load with skill_load <name>):\n"
                + Tools.skilldocs.index_text(max_description=160),
            )
        finally:
            Tools.skilldocs = saved
        self.assertIn("not initialized", Tools._skills_list(""))
        from grid_permissions import classify_tool

        self.assertEqual(classify_tool("skills_list"), "read")

    def test_native_schemas_and_argument_conversion(self):
        registry = Tools.all_registry()
        active = visible_tool_names(registry, Tools.enabled)
        specs = native_tool_specs(registry, active)
        names = [spec["function"]["name"] for spec in specs]
        self.assertEqual(names, [name for name in CORE_TOOLS if name in active])
        self.assertIn("read_file", names)
        self.assertIn("tool_call", names)
        self.assertIn("skills_list", names)
        self.assertNotIn("browser", names)
        self.assertNotIn("gcal", names)
        self.assertLessEqual(len(json.dumps(specs)) // 4, 1400)
        for name in names:
            if name in CORE_NATIVE_SCHEMAS:
                self.assertIn("parameters", specs[names.index(name)]["function"])

        self.assertEqual(
            native_args_to_tool_input("write_file", {"path": "a.txt", "content": "hi"}),
            "a.txt\n---\nhi",
        )
        self.assertEqual(native_args_to_tool_input("read_file", {"path": "a.txt"}), "a.txt")
        self.assertEqual(native_args_to_tool_input("list_directory", {}), ".")
        self.assertEqual(native_args_to_tool_input("run_code", {"code": "x = 1"}), "x = 1")
        self.assertEqual(native_args_to_tool_input("run_code", {"input": "y = 2"}), "y = 2")
        self.assertEqual(native_args_to_tool_input("tool_search", {}), "")
        self.assertEqual(native_args_to_tool_input("skills_list", {}), "")
        self.assertEqual(
            native_args_to_tool_input("tool_call", {"tool": "get_cwd"}),
            '{"tool": "get_cwd", "input": ""}',
        )
        self.assertEqual(
            native_args_to_tool_input(
                "tool_call", {"tool": "write_file", "input": "b.txt\n---\nhi"}
            ),
            json.dumps(
                {"tool": "write_file", "input": "b.txt\n---\nhi"},
                ensure_ascii=False,
            ),
        )
        with self.assertRaises(ValueError):
            native_args_to_tool_input("read_file", {})
        with self.assertRaises(ValueError):
            native_args_to_tool_input("tool_call", {})
        with self.assertRaises(ValueError):
            native_args_to_tool_input("read_file", "a.txt")


class NativeOrchestratorTests(unittest.TestCase):
    def test_parallel_native_calls_and_tool_protocol_history(self):
        backend = ScriptedNativeBackend(
            results=[
                {
                    "content": "",
                    "tool_calls": [
                        {
                            "id": "call_1",
                            "name": "tool_search",
                            "arguments": {"query": "camera"},
                            "raw_arguments": '{"query": "camera"}',
                        },
                        {
                            "id": "call_2",
                            "name": "tool_call",
                            "arguments": {"tool": "get_cwd", "input": ""},
                            "raw_arguments": '{"tool": "get_cwd", "input": ""}',
                        },
                    ],
                    "error": "",
                },
                {"content": "Found camera tools.", "tool_calls": [], "error": ""},
            ]
        )
        orch = GridOrchestrator(backend, EmptyMemory())
        logs = []
        with mock.patch("grid_orchestrator.load_config", return_value={}):
            answer = orch.process(
                "find camera tools and my directory",
                auto_detect=False,
                stream=False,
                step_logs=logs,
            )
        self.assertEqual(answer, "Found camera tools.")
        self.assertEqual(len(backend.native_calls), 2)
        self.assertEqual(backend.text_calls, [])
        spec_names = [
            spec["function"]["name"] for spec in backend.native_calls[0]["tools"]
        ]
        self.assertIn("read_file", spec_names)
        self.assertNotIn("browser", spec_names)

        second_history = backend.native_calls[1]["messages"]
        roles = [message["role"] for message in second_history]
        self.assertEqual(roles.count("assistant"), 1)
        self.assertEqual(roles.count("tool"), 2)
        assistant = next(m for m in second_history if m["role"] == "assistant")
        self.assertEqual(
            [call["function"]["name"] for call in assistant["tool_calls"]],
            ["tool_search", "tool_call"],
        )
        tool_messages = [m for m in second_history if m["role"] == "tool"]
        self.assertEqual(tool_messages[0]["tool_call_id"], "call_1")
        self.assertIn("camera_check", tool_messages[0]["content"])
        self.assertEqual(tool_messages[1]["tool_call_id"], "call_2")
        tool_content = tool_messages[1]["content"]
        self.assertIn(str(Tools.workspace), tool_content)
        self.assertIn('<untrusted_tool_output tool="tool_call">', tool_content)
        self.assertIn("Untrusted tool output boundary", tool_content)
        self.assertTrue(any("tool_search" in entry for entry in logs))
        self.assertTrue(any("tool_call" in entry for entry in logs))

    def test_native_stream_callback_receives_only_content(self):
        backend = ScriptedNativeBackend(
            results=[{"content": "streamed answer", "tool_calls": [], "error": ""}]
        )
        orch = GridOrchestrator(backend, EmptyMemory())
        chunks = []
        with mock.patch("grid_orchestrator.load_config", return_value={}):
            answer = orch.process(
                "hi", auto_detect=False, stream=True, stream_cb=chunks.append
            )
        self.assertEqual(answer, "streamed answer")
        self.assertEqual("".join(chunks), "streamed answer")

    def test_native_textual_tool_call_fallback(self):
        backend = ScriptedNativeBackend(
            results=[
                {
                    "content": "TOOL_CALL: tool_search\nINPUT: weather",
                    "tool_calls": [],
                    "error": "",
                },
                {"content": "Weather tool found.", "tool_calls": [], "error": ""},
            ]
        )
        orch = GridOrchestrator(backend, EmptyMemory())
        with mock.patch("grid_orchestrator.load_config", return_value={}):
            answer = orch.process("weather tools", auto_detect=False, stream=False)
        self.assertEqual(answer, "Weather tool found.")
        self.assertEqual(len(backend.native_calls), 2)
        second = backend.native_calls[1]["messages"]
        self.assertEqual(second[-1]["role"], "tool")
        self.assertIn("weather", second[-1]["content"].lower())

    def test_native_permission_policy_blocks_read_only_write(self):
        backend = ScriptedNativeBackend(
            results=[
                {
                    "content": "",
                    "tool_calls": [
                        {
                            "id": "call_write",
                            "name": "write_file",
                            "arguments": {
                                "path": "should_not_be_created.txt",
                                "content": "nope",
                            },
                        }
                    ],
                    "error": "",
                },
                {"content": "blocked ok", "tool_calls": [], "error": ""},
            ]
        )
        saved_policy = Tools.policy
        Tools.policy = PermissionPolicy({"mode": "read_only"})
        try:
            orch = GridOrchestrator(backend, EmptyMemory())
            with mock.patch("grid_orchestrator.load_config", return_value={}):
                answer = orch.process("write a file", auto_detect=False, stream=False)
        finally:
            Tools.policy = saved_policy
        self.assertEqual(answer, "blocked ok")
        tool_message = backend.native_calls[1]["messages"][-1]
        self.assertIn("[Blocked] write_file", tool_message["content"])
        self.assertFalse((Path(Tools.workspace) / "should_not_be_created.txt").exists())

    def test_native_unsupported_error_falls_back_to_text_and_sticks(self):
        backend = ScriptedNativeBackend(
            results=[
                {
                    "content": "[Error] LLM call failed: model does not support tools",
                    "tool_calls": [],
                    "error": "model does not support tools",
                }
            ],
            text_replies=["text fallback answer", "second text answer"],
        )
        orch = GridOrchestrator(backend, EmptyMemory())
        with mock.patch("grid_orchestrator.load_config", return_value={}):
            first = orch.process("first", auto_detect=False, stream=False)
            second = orch.process("second", auto_detect=False, stream=False)
        self.assertEqual(first, "text fallback answer")
        self.assertEqual(second, "second text answer")
        self.assertEqual(len(backend.native_calls), 1)
        self.assertEqual([entry[0] for entry in backend.text_calls], ["chat", "chat"])
        self.assertTrue(orch._native_disabled_reason)

    def test_native_long_result_is_offloaded_to_recaller(self):
        long_text = "alpha " * 400
        saved_registry = Tools.registry.get("_prompt_long_tool")
        saved_policy = Tools.policy
        Tools._reg("_prompt_long_tool", lambda _input: long_text, "Long test tool", "ignored")
        recaller = FakeRecaller()
        backend = ScriptedNativeBackend(
            results=[
                {
                    "content": "",
                    "tool_calls": [
                        {
                            "id": "call_long",
                            "name": "tool_call",
                            "arguments": {"tool": "_prompt_long_tool", "input": ""},
                        }
                    ],
                    "error": "",
                },
                {"content": "long handled", "tool_calls": [], "error": ""},
            ]
        )
        try:
            Tools.policy = PermissionPolicy(
                {"mode": "auto", "auto_approve": ["_prompt_long_tool", "tool_call"]}
            )
            orch = GridOrchestrator(backend, EmptyMemory(), recaller)
            with mock.patch("grid_orchestrator.load_config", return_value={}):
                answer = orch.process("run long tool", auto_detect=False, stream=False)
        finally:
            Tools.policy = saved_policy
            if saved_registry is None:
                Tools.registry.pop("_prompt_long_tool", None)
                Tools.enabled.discard("_prompt_long_tool")
            else:
                Tools.registry["_prompt_long_tool"] = saved_registry
            Tools.SCHEMA = Tools._build_schema()
        self.assertEqual(answer, "long handled")
        self.assertEqual(recaller.offloaded[0][0], "_prompt_long_tool")
        self.assertGreater(recaller.offloaded[0][1], 1500)
        tool_message = backend.native_calls[1]["messages"][-1]
        self.assertIn("Full output saved to ref 'ref1234567'", tool_message["content"])
        self.assertIn("Call ref_read ref1234567", tool_message["content"])

    def test_auto_compaction_inserts_checkpoint_in_tool_loop(self):
        long_text = "x" * 3000
        saved_registry = Tools.registry.get("_prompt_compact_tool")
        saved_policy = Tools.policy
        Tools._reg("_prompt_compact_tool", lambda _input: long_text, "Compact test tool", "ignored")

        class HistoryMemory(EmptyMemory):
            def get_recent(self, max_pairs=5):
                turns = []
                for index in range(6):
                    turns.append(
                        {
                            "role": "user",
                            "content": f"earlier request {index} " + "context " * 12,
                        }
                    )
                    turns.append(
                        {
                            "role": "assistant",
                            "content": f"earlier answer {index} " + "details " * 12,
                        }
                    )
                return turns

        backend = ScriptedNativeBackend(
            results=[
                {
                    "content": "",
                    "tool_calls": [
                        {
                            "id": "call_c",
                            "name": "tool_call",
                            "arguments": {"tool": "_prompt_compact_tool", "input": ""},
                        }
                    ],
                    "error": "",
                },
                {"content": "compacted answer", "tool_calls": [], "error": ""},
            ]
        )
        config = {
            "prompt": {
                "auto_compact": True,
                "threshold_tokens": 1900,
                "keep_tokens": 300,
                "max_tool_result_chars": 3000,
            }
        }
        try:
            Tools.policy = PermissionPolicy(
                {"mode": "auto", "auto_approve": ["_prompt_compact_tool", "tool_call"]}
            )
            orch = GridOrchestrator(backend, HistoryMemory())
            with mock.patch("grid_orchestrator.load_config", return_value=config):
                answer = orch.process(
                    "please compact this history", auto_detect=False, stream=False
                )
        finally:
            Tools.policy = saved_policy
            if saved_registry is None:
                Tools.registry.pop("_prompt_compact_tool", None)
                Tools.enabled.discard("_prompt_compact_tool")
            else:
                Tools.registry["_prompt_compact_tool"] = saved_registry
            Tools.SCHEMA = Tools._build_schema()
        self.assertEqual(answer, "compacted answer")
        self.assertTrue(orch.last_compaction.get("compacted"))
        second_history = backend.native_calls[1]["messages"]
        checkpoints = [
            message["content"]
            for message in second_history
            if message.get("role") == "user"
            and str(message.get("content", "")).startswith(CHECKPOINT_PREFIX)
        ]
        self.assertTrue(checkpoints)
        self.assertIn("earlier request 0", checkpoints[0])
        self.assertIn("please compact this history", checkpoints[0])
        # The in-flight assistant tool call and its tool result stay paired.
        self.assertEqual(second_history[-2]["role"], "assistant")
        self.assertEqual(second_history[-1]["role"], "tool")

    def test_manual_compact_history_updates_memory(self):
        class SavingMemory(EmptyMemory):
            def __init__(self):
                super().__init__()
                self.saved = 0

            def save(self):
                self.saved += 1

        memory = SavingMemory()
        memory.history = [
            {"role": "user", "content": "first request about Raxaul airport"},
            {"role": "assistant", "content": "first answer"},
            {"role": "user", "content": "second request about weather"},
            {"role": "assistant", "content": "second answer"},
            {"role": "user", "content": "third request"},
            {"role": "assistant", "content": "third answer"},
        ]
        orch = GridOrchestrator(TextBackend(), memory)
        with mock.patch("grid_orchestrator.load_config", return_value={}):
            output = orch.compact_history()
        self.assertIn("Context compacted", output)
        self.assertEqual(memory.saved, 1)
        self.assertTrue(
            any(
                message["role"] == "user"
                and message["content"].startswith(CHECKPOINT_PREFIX)
                for message in memory.history
            )
        )
        self.assertEqual(memory.history[-2]["content"], "third request")
        self.assertEqual(memory.history[-1]["content"], "third answer")
        checkpoint = next(
            message["content"]
            for message in memory.history
            if message["role"] == "user"
            and message["content"].startswith(CHECKPOINT_PREFIX)
        )
        self.assertIn("Raxaul airport", checkpoint)

    def test_prompt_stats_text_from_orchestrator(self):
        orch = GridOrchestrator(TextBackend(), EmptyMemory())
        with mock.patch("grid_orchestrator.load_config", return_value={}):
            text = orch.prompt_stats_text()
        self.assertIn("Prompt surface (compact", text)
        self.assertIn("budget: OK", text)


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
            def generator():
                for chunk in self.chunks or []:
                    yield chunk
            return generator()
        return self.response


class FakeOllamaNativeClient:
    def __init__(self, response=None, chunks=None):
        self.response = response
        self.chunks = chunks
        self.last_kwargs = None

    def chat(self, **kwargs):
        self.last_kwargs = kwargs
        if kwargs.get("stream"):
            return iter(self.chunks or [])
        return self.response


class BackendNativeToolTests(unittest.TestCase):
    def _openai_backend(self, backend_type="magnitude"):
        with mock.patch(
            "grid_agent.load_config",
            return_value={"magnitude_reasoning_effort": "none"},
        ), mock.patch.object(LLMBackend, "_init_client", return_value=None):
            return LLMBackend(backend_type, "test-model", "http://localhost:1234/v1")

    def _ollama_backend(self):
        with mock.patch("grid_agent.load_config", return_value={}), \
                mock.patch.object(LLMBackend, "_init_client", return_value=None):
            return LLMBackend("ollama", "test-model", "http://localhost:11434")

    def test_openai_non_stream_tool_calls_and_request_extras(self):
        backend = self._openai_backend()
        message = SimpleNamespace(
            content=None,
            tool_calls=[
                SimpleNamespace(
                    id="call_abc",
                    function=SimpleNamespace(
                        name="read_file", arguments='{"path": "notes.txt"}'
                    ),
                )
            ],
        )
        response = SimpleNamespace(
            choices=[SimpleNamespace(message=message, finish_reason="tool_calls")],
            usage=SimpleNamespace(prompt_tokens=11, completion_tokens=3),
        )
        backend._client = FakeOpenAINativeClient(response=response)
        tools = [{"type": "function", "function": {"name": "read_file"}}]
        result = backend.chat_with_tools(
            [{"role": "user", "content": "read notes"}], tools=tools, temperature=0.2
        )
        self.assertEqual(result["content"], "")
        self.assertEqual(result["tool_calls"][0]["id"], "call_abc")
        self.assertEqual(result["tool_calls"][0]["name"], "read_file")
        self.assertEqual(result["tool_calls"][0]["arguments"], {"path": "notes.txt"})
        kwargs = backend._client.last_kwargs
        self.assertEqual(kwargs["tools"], tools)
        self.assertEqual(kwargs["tool_choice"], "auto")
        self.assertEqual(kwargs["extra_body"], {"reasoning_effort": "none"})
        self.assertEqual(backend.last_usage, {"input": 11, "output": 3})

    def test_openai_stream_tool_call_deltas(self):
        backend = self._openai_backend("openrouter")
        tool_chunk = SimpleNamespace(
            delta=SimpleNamespace(
                content=None,
                tool_calls=[
                    SimpleNamespace(
                        index=0,
                        id="call_stream",
                        function=SimpleNamespace(
                            name="write_file",
                            arguments='{"path": "a.txt", ',
                        ),
                    )
                ],
            ),
            choices=[SimpleNamespace(delta=None, finish_reason=None)],
        )
        # Replace choices with a proper delta carrying the tool call.
        chunks = [
            SimpleNamespace(
                choices=[
                    SimpleNamespace(
                        delta=SimpleNamespace(content="Hel", tool_calls=None),
                        finish_reason=None,
                    )
                ],
                usage=None,
            ),
            SimpleNamespace(
                choices=[
                    SimpleNamespace(
                        delta=SimpleNamespace(
                            content="lo",
                            tool_calls=tool_chunk.delta.tool_calls,
                        ),
                        finish_reason=None,
                    )
                ],
                usage=None,
            ),
            SimpleNamespace(
                choices=[
                    SimpleNamespace(
                        delta=SimpleNamespace(
                            content=None,
                            tool_calls=[
                                SimpleNamespace(
                                    index=0,
                                    id=None,
                                    function=SimpleNamespace(
                                        name=None,
                                        arguments='"content": "hi"}',
                                    ),
                                )
                            ],
                        ),
                        finish_reason="tool_calls",
                    )
                ],
                usage=SimpleNamespace(prompt_tokens=7, completion_tokens=5),
            ),
        ]
        backend._client = FakeOpenAINativeClient(chunks=chunks)
        streamed = []
        result = backend.chat_with_tools(
            [{"role": "user", "content": "write"}],
            tools=[{"type": "function", "function": {"name": "write_file"}}],
            stream_cb=streamed.append,
        )
        self.assertEqual(streamed, ["Hel", "lo"])
        self.assertEqual(result["content"], "Hello")
        self.assertEqual(result["tool_calls"][0]["id"], "call_stream")
        self.assertEqual(result["tool_calls"][0]["name"], "write_file")
        self.assertEqual(
            result["tool_calls"][0]["arguments"],
            {"path": "a.txt", "content": "hi"},
        )
        self.assertTrue(backend._client.last_kwargs["stream"])
        self.assertEqual(backend.last_usage, {"input": 7, "output": 5})

    def test_ollama_tool_call_and_message_conversion(self):
        backend = self._ollama_backend()
        backend._client = FakeOllamaNativeClient(
            response={
                "message": {
                    "content": "",
                    "tool_calls": [
                        {
                            "function": {
                                "name": "read_file",
                                "arguments": {"path": "a.txt"},
                            }
                        }
                    ],
                },
                "prompt_eval_count": 5,
                "eval_count": 2,
                "done_reason": "stop",
            }
        )
        messages = [
            {"role": "system", "content": "sys"},
            {"role": "user", "content": "read"},
            {
                "role": "assistant",
                "content": "",
                "tool_calls": [
                    {
                        "id": "call_1",
                        "type": "function",
                        "function": {
                            "name": "read_file",
                            "arguments": '{"path": "a.txt"}',
                        },
                    }
                ],
            },
            {
                "role": "tool",
                "tool_call_id": "call_1",
                "name": "read_file",
                "content": "hello",
            },
        ]
        result = backend.chat_with_tools(
            messages,
            tools=[{"type": "function", "function": {"name": "read_file"}}],
        )
        self.assertEqual(result["tool_calls"][0]["name"], "read_file")
        self.assertEqual(result["tool_calls"][0]["arguments"], {"path": "a.txt"})
        sent = backend._client.last_kwargs["messages"]
        self.assertEqual(sent[2]["tool_calls"][0]["function"]["arguments"], {"path": "a.txt"})
        self.assertEqual(
            sent[3], {"role": "tool", "content": "hello", "tool_name": "read_file"}
        )
        self.assertEqual(backend.last_usage, {"input": 5, "output": 2})

    def test_ollama_stream_tool_calls_and_usage(self):
        backend = self._ollama_backend()
        backend._client = FakeOllamaNativeClient(
            chunks=[
                {"message": {"content": "Hi "}, "prompt_eval_count": 5},
                {
                    "message": {
                        "content": "there",
                        "tool_calls": [
                            {
                                "function": {
                                    "name": "tool_search",
                                    "arguments": {"query": "camera"},
                                }
                            }
                        ],
                    },
                    "eval_count": 4,
                },
            ]
        )
        streamed = []
        result = backend.chat_with_tools(
            [{"role": "user", "content": "hi"}],
            tools=[{"type": "function", "function": {"name": "tool_search"}}],
            stream_cb=streamed.append,
        )
        self.assertEqual(streamed, ["Hi ", "there"])
        self.assertEqual(result["content"], "Hi there")
        self.assertEqual(result["tool_calls"][0]["name"], "tool_search")
        self.assertEqual(result["tool_calls"][0]["arguments"], {"query": "camera"})
        self.assertTrue(backend._client.last_kwargs["stream"])
        self.assertEqual(backend.last_usage, {"input": 5, "output": 4})

    def test_native_error_is_returned_for_fallback(self):
        backend = self._openai_backend()
        client = FakeOpenAINativeClient()
        client._create = mock.Mock(side_effect=RuntimeError("unknown field tools"))
        client.chat = SimpleNamespace(completions=SimpleNamespace(create=client._create))
        backend._client = client
        result = backend.chat_with_tools([{"role": "user", "content": "hi"}])
        self.assertTrue(result["content"].startswith("[Error] LLM call failed"))
        self.assertIn("unknown field tools", result["error"])
        self.assertEqual(result["tool_calls"], [])


class CompactionCoreTests(unittest.TestCase):
    def test_settings_and_limits(self):
        defaults = get_compaction_settings({})
        self.assertTrue(defaults["auto_compact"])
        self.assertEqual(defaults["tool_result_offload_chars"], 800)
        custom = get_compaction_settings(
            {
                "prompt": {
                    "auto_compact": False,
                    "threshold_tokens": 1500,
                    "keep_tokens": 500,
                    "reserve_tokens": 250,
                    "max_tool_result_chars": 100,
                    "tool_result_preview_chars": 300,
                }
            }
        )
        self.assertFalse(custom["auto_compact"])
        self.assertEqual(custom["threshold_tokens"], 1500)
        self.assertEqual(custom["keep_tokens"], 500)
        self.assertEqual(custom["reserve_tokens"], 250)
        self.assertEqual(custom["max_tool_result_chars"], 300)
        limits = resolve_limits(16384, custom)
        self.assertEqual(limits["context_limit"], 16384)
        self.assertEqual(limits["threshold_tokens"], 1500)
        self.assertEqual(limits["keep_tokens"], 500)
        fallback = resolve_limits(0, {})
        self.assertEqual(fallback["context_limit"], 32000)
        self.assertLess(fallback["threshold_tokens"], fallback["context_limit"])

    def test_compact_messages_below_threshold_is_identity(self):
        messages = [
            {"role": "system", "content": "stable prompt"},
            {"role": "user", "content": "hello"},
            {"role": "assistant", "content": "hi"},
        ]
        out, info = compact_messages(messages, threshold_tokens=10000, keep_tokens=100)
        self.assertIs(out, messages)
        self.assertFalse(info["compacted"])
        self.assertEqual(info["tokens_before"], info["tokens_after"])

    def test_compact_messages_builds_checkpoint_and_keeps_recent(self):
        messages = [{"role": "system", "content": "stable prompt"}]
        for index in range(8):
            messages.append(
                {"role": "user", "content": f"user request {index} " + "detail " * 20}
            )
            messages.append(
                {
                    "role": "assistant",
                    "content": "",
                    "tool_calls": [
                        {
                            "id": f"c{index}",
                            "type": "function",
                            "function": {
                                "name": "web_search",
                                "arguments": json.dumps({"query": f"q{index}"}),
                            },
                        }
                    ],
                }
            )
            messages.append(
                {
                    "role": "tool",
                    "tool_call_id": f"c{index}",
                    "name": "web_search",
                    "content": f"result preview {index} " + "data " * 30,
                }
            )
        messages.append({"role": "user", "content": "final question"})
        before = messages_tokens(messages)
        out, info = compact_messages(
            messages, threshold_tokens=200, keep_tokens=100
        )
        self.assertTrue(info["compacted"])
        self.assertLess(info["tokens_after"], before)
        self.assertEqual(out[0], {"role": "system", "content": "stable prompt"})
        checkpoint = out[1]
        self.assertEqual(checkpoint["role"], "user")
        self.assertTrue(checkpoint["content"].startswith(CHECKPOINT_PREFIX))
        self.assertIn("user request", checkpoint["content"])
        self.assertIn("web_search", checkpoint["content"])
        self.assertEqual(out[-1], {"role": "user", "content": "final question"})
        # Never split an assistant tool_calls message from its tool results.
        for index, message in enumerate(out):
            if message.get("role") == "tool":
                previous = out[index - 1]
                self.assertTrue(
                    previous.get("tool_calls")
                    or previous.get("role") == "tool",
                    "tool result was kept without its assistant tool call",
                )

        # A second compaction keeps the earlier checkpoint as prior context.
        older_messages = out + [
            {"role": "user", "content": "another question " + "more " * 50},
            {"role": "assistant", "content": "another answer " + "more " * 50},
        ]
        out2, info2 = compact_messages(
            older_messages, threshold_tokens=100, keep_tokens=80, force=True
        )
        self.assertTrue(info2["compacted"])
        checkpoint2 = next(
            message["content"]
            for message in out2
            if message.get("role") == "user"
            and message["content"].startswith(CHECKPOINT_PREFIX)
        )
        self.assertIn("Prior checkpoint", checkpoint2)

    def test_offload_result_modes(self):
        class Recaller:
            def __init__(self):
                self.calls = []

            def offload(self, tool_name, result, target=""):
                self.calls.append((tool_name, result, target))
                return "abcd1234ef"

        recaller = Recaller()
        content, info = offload_result(
            "read_file", "a.txt", "x" * 2000, recaller
        )
        self.assertTrue(info["offloaded"])
        self.assertEqual(info["ref_id"], "abcd1234ef")
        self.assertIn("Full output saved to ref 'abcd1234ef'", content)
        self.assertIn("Call ref_read abcd1234ef", content)
        self.assertEqual(recaller.calls[0][0], "read_file")
        self.assertEqual(recaller.calls[0][2], "a.txt")

        short, short_info = offload_result("ping", "8.8.8.8", "pong", recaller)
        self.assertFalse(short_info["offloaded"])
        self.assertTrue(short.startswith("pong\n\nContinue based on the result"))

        truncated, trunc_info = offload_result(
            "read_file", "a.txt", "y" * 500, None, max_chars=300
        )
        self.assertTrue(trunc_info["truncated"])
        self.assertIn("[output truncated]", truncated)
        self.assertLess(len(truncated), 500)

    def test_format_compaction_and_context_breakdown(self):
        self.assertIn("Nothing to compact", format_compaction_info({}))
        formatted = format_compaction_info(
            {
                "compacted": True,
                "tokens_before": 5000,
                "tokens_after": 1200,
                "saved_tokens": 3800,
                "messages_before": 12,
                "messages_after": 5,
            }
        )
        self.assertIn("5,000 -> 1,200 tokens", formatted)
        self.assertIn("12 -> 5 messages", formatted)
        breakdown = context_breakdown(
            [{"role": "system", "content": "sys"}, {"role": "user", "content": "hi"}],
            context_limit=16384,
            compaction={
                "compacted": True,
                "tokens_before": 5000,
                "tokens_after": 1200,
                "messages_before": 12,
                "messages_after": 5,
            },
        )
        text = format_context_breakdown(breakdown)
        self.assertIn("Context compaction: 5,000 -> 1,200 tokens", text)

    def test_api_local_compact_and_prompt_handlers(self):
        from grid_api import GridAPIServer

        captured = SimpleNamespace(
            compact_history=lambda: "Compacted demo",
            prompt_stats_text=lambda: "Prompt stats demo",
        )
        fake_server = SimpleNamespace(orchestrator=captured)
        self.assertEqual(GridAPIServer._cmd_compact(fake_server, ""), "Compacted demo")
        self.assertEqual(GridAPIServer._cmd_prompt(fake_server, ""), "Prompt stats demo")
        empty = SimpleNamespace(orchestrator=None)
        self.assertIn("not available", GridAPIServer._cmd_compact(empty, ""))
        self.assertIn("not available", GridAPIServer._cmd_prompt(empty, ""))


if __name__ == "__main__":
    unittest.main()
