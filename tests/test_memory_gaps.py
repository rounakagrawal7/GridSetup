import json
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

import requests

import grid_agent
from grid_agent import Recaller
from grid_api import GridAPIServer, ThreadStore
from grid_context import (
    compress_messages_with_info,
    context_breakdown,
    format_context_breakdown,
    merge_compression_info,
)
from grid_core.transcript_index import TranscriptIndex
from grid_core.user_model import UserModel, classify_fact
from grid_db import GridDB
from grid_dna import DnaStore


class FakeBackend:
    type = "ollama"
    model = "fake-model"
    base_url = "http://fake-ollama"

    def __init__(self, reply="NONE"):
        self.reply = reply
        self.calls = []

    @staticmethod
    def fetch_models(backend_type, base_url):
        return ["fake-model"]

    def chat(self, messages, temperature=0.2):
        self.calls.append(messages)
        return self.reply


class FakeMemory:
    def __init__(self, history=None):
        self.history = list(history or [])
        self.saved = 0

    def add_turn(self, user_message, assistant_message):
        self.history.append({"role": "user", "content": user_message})
        self.history.append({"role": "assistant", "content": assistant_message})

    def save(self):
        self.saved += 1


class TranscriptIndexTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.index = TranscriptIndex(str(self.root))

    def tearDown(self):
        self.tmp.cleanup()

    def test_history_search_sessions_and_idempotent_sync(self):
        history = [
            {"role": "user", "content": "Tell me about the Raxaul airport opening date"},
            {"role": "assistant", "content": "The commissioning target is 2029."},
            {"role": "user", "content": "Thanks, what about weather?"},
            {"role": "assistant", "content": "Clear skies."},
        ]
        self.assertEqual(self.index.index_history(history, session_id="local"), 4)
        self.assertEqual(self.index.index_history(history, session_id="local"), 4)
        rows = self.index.search("Raxaul airport", limit=3)
        self.assertTrue(rows)
        self.assertEqual(rows[0]["session_id"], "local")
        self.assertIn("Raxaul", rows[0]["snippet"])
        self.assertEqual(rows[0]["turn_no"], 0)
        sessions = self.index.sessions()
        self.assertEqual(len(sessions), 1)
        self.assertEqual(sessions[0]["turns"], 4)
        self.assertEqual(self.index.last_pair("local")[0], "Thanks, what about weather?")

    def test_append_pair_and_summary_are_searchable(self):
        self.index.append_pair("thr_abc", "Gateway question about radio", "Use the radio tool.")
        self.index.append_pair("thr_abc", "Second question about satellites", "Track the ISS.")
        self.assertEqual(len(self.index.session_turns("thr_abc")), 4)
        rows = self.index.search("satellites", limit=3)
        self.assertTrue(rows)
        self.assertEqual(rows[0]["session_id"], "thr_abc")
        self.assertTrue(self.index.store_summary("thr_abc", "We checked radio and tracked the ISS."))
        self.assertTrue(self.index.store_summary("thr_abc", "Updated summary about radio."))
        summaries = [
            row for row in self.index.search("radio", limit=5)
            if row["role"] == "summary"
        ]
        self.assertTrue(summaries)
        self.assertIn("Updated summary", summaries[0]["snippet"])
        session = next(row for row in self.index.sessions() if row["session_id"] == "thr_abc")
        self.assertEqual(session["summary"], "Updated summary about radio.")
        self.assertIn("summary: Updated summary", TranscriptIndex.format_sessions([session]))


class UserModelTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "refs" / "user_model.json"
        self.model = UserModel(str(self.path))

    def tearDown(self):
        self.tmp.cleanup()

    def test_classify_observe_confidence_and_persist(self):
        self.assertEqual(classify_fact("Prefers concise table answers"), "communication_style")
        self.assertEqual(classify_fact("Building a local agent called GRID"), "projects")
        first = self.model.observe("Prefers concise table answers", source="user")
        second = self.model.observe("Prefers concise table answers", source="distill")
        self.assertEqual(second["evidence"], 2)
        self.assertGreater(second["confidence"], first["confidence"])
        self.assertGreaterEqual(second["confidence"], 0.65)
        reloaded = UserModel(str(self.path))
        entries = reloaded.entries()
        self.assertEqual(entries[0]["dimension"], "communication_style")
        self.assertEqual(entries[0]["evidence"], 2)
        described = reloaded.describe()
        self.assertIn("Communication style:", described)
        self.assertIn("Prefers concise table answers", described)
        self.assertEqual(reloaded.forget("concise table"), 1)
        self.assertEqual(reloaded.entries(), [])
        self.assertEqual(reloaded.observe("Email me at a@b.com", source="user"), None)


class MemoryGapTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.persona = self.root / "grid_persona.md"
        self.refs = self.root / "refs"
        self.patches = [
            mock.patch.object(grid_agent, "PERSONA_FILE", str(self.persona)),
            mock.patch.object(grid_agent, "REFS_DIR", str(self.refs)),
        ]
        for patch in self.patches:
            patch.start()

    def tearDown(self):
        for patch in reversed(self.patches):
            patch.stop()
        self.tmp.cleanup()

    def _recaller(self, memory=None, db=None, backend=None):
        return Recaller(backend or FakeBackend(), db, memory or FakeMemory())

    def test_after_turn_indexes_transcript_and_context_recalls_past_sessions(self):
        memory = FakeMemory()
        recaller = self._recaller(memory=memory)
        recaller.ensure_transcript()
        memory.add_turn("When is the Raxaul airport opening date?", "The target is 2029.")
        recaller.after_turn("When is the Raxaul airport opening date?", "The target is 2029.")
        self.assertEqual(recaller.turn, 1)
        rows = recaller.search_transcripts("Raxaul airport", limit=3)
        self.assertTrue(rows)
        self.assertIn("Raxaul", rows[0]["snippet"])
        # A fresh session (new Memory object, same refs dir) still finds the past turn.
        fresh = self._recaller(memory=FakeMemory())
        context = fresh.build_context("Raxaul airport opening")
        self.assertIn("PAST SESSION MATCHES", context)
        self.assertIn("Raxaul", context)
        self.assertIn("No pending memory nudges.", fresh.memory_nudges_text())

    def test_user_model_is_injected_and_updated_on_remember_forget(self):
        recaller = self._recaller()
        recaller.remember("Prefers concise bullet answers")
        recaller.remember("Building an open world game in Unreal")
        entries = recaller.user_model_entries()
        dimensions = {entry["dimension"] for entry in entries}
        self.assertIn("communication_style", dimensions)
        self.assertIn("projects", dimensions)
        context = recaller.build_context("how should you answer me?")
        self.assertIn("USER MODEL", context)
        self.assertIn("Prefers concise bullet answers", context)
        self.assertIn("User model", recaller.user_model_text())
        recaller.forget("concise bullet")
        self.assertNotIn(
            "Prefers concise bullet answers",
            [entry["text"] for entry in recaller.user_model_entries()],
        )
        recaller.clear_profile()
        self.assertEqual(recaller.user_model_entries(), [])

    def test_nudges_accept_dismiss_dedupe_and_sensitive_skips(self):
        recaller = self._recaller()
        added = recaller.observe_turn(
            "I prefer concise tables. I live in Kathmandu and work on OSINT tools."
        )
        self.assertEqual(len(added), 2)
        pending = recaller.pending_nudges()
        self.assertEqual(len(pending), 2)
        self.assertIn("MEMORY NUDGES", recaller.build_context("anything"))
        # Same sentence again is not duplicated.
        self.assertEqual(recaller.observe_turn("I prefer concise tables."), [])
        target = pending[0]["id"]
        saved = recaller.accept_nudge(target)
        self.assertIn("Saved", saved)
        self.assertIn(pending[0]["text"], recaller.profile_text())
        dismissed = recaller.dismiss_nudge(pending[1]["id"])
        self.assertIn("Dismissed", dismissed)
        self.assertEqual(recaller.pending_nudges(), [])
        self.assertEqual(recaller.observe_turn("I prefer concise tables."), [])
        # Secrets / PII / questions are never suggested.
        self.assertEqual(recaller.observe_turn("I use key sk-secret123456 for tests"), [])
        self.assertEqual(recaller.observe_turn("I use email test@example.com daily"), [])
        self.assertEqual(recaller.observe_turn("I prefer tables?"), [])
        self.assertIn("No pending", recaller.accept_nudge("nud_missing"))

    def test_summarize_session_stores_summary(self):
        backend = FakeBackend("We discussed Raxaul airport targets and weather.")
        recaller = self._recaller(backend=backend)
        recaller.ensure_transcript()
        recaller.after_turn(
            "Raxaul airport opening date?", "Target is 2029.", session_id="thr_demo"
        )
        message = recaller.summarize_session("thr_demo")
        self.assertIn("Session summary saved for thr_demo", message)
        self.assertIn("Raxaul airport targets", message)
        rows = recaller.search_transcripts("Raxaul airport targets", limit=5)
        self.assertTrue(rows)
        self.assertTrue(any(row["role"] == "summary" for row in rows))
        sessions_text = recaller.transcript_sessions_text()
        self.assertIn("thr_demo", sessions_text)
        self.assertIn("summary:", sessions_text)
        self.assertIn("No conversation transcript", self._recaller().summarize_session("nope"))

    def test_consolidate_memory_merges_duplicates(self):
        db = GridDB(str(self.root / "consolidate.duckdb"))
        db.add_memory_atom("Raxaul airport commissioning target is 2029", "raxaul 2029", 1)
        db.add_memory_atom("raxaul airport commissioning target is 2029.", "raxaul 2029", 1)
        db.add_memory_atom("The weather in Kathmandu is clear", "weather kathmandu", 1)
        db.add_memory_scenario("Airport task", "Checked the Raxaul airport target.", 1, 2)
        db.add_memory_scenario("Airport task", "Checked the Raxaul airport target.", 2, 3)
        counts = db.consolidate_memory()
        self.assertEqual(counts, {"atoms": 1, "scenarios": 1})
        self.assertEqual(db.memory_counts()["atoms"], 2)
        self.assertEqual(db.memory_counts()["scenarios"], 1)
        recaller = self._recaller(db=db)
        self.assertIn("no duplicate", recaller.consolidate())
        db.close()

    def test_recaller_consolidate_reports_merges(self):
        db = GridDB(str(self.root / "consolidate2.duckdb"))
        db.add_memory_atom("Raxaul airport commissioning target is 2029", "raxaul 2029", 1)
        db.add_memory_atom("Raxaul airport commissioning target is 2029", "raxaul 2029", 2)
        recaller = self._recaller(db=db)
        self.assertIn("merged 1 duplicate atom", recaller.consolidate())
        db.close()


class ContextBreakdownTests(unittest.TestCase):
    def test_breakdown_categories_and_format(self):
        messages = [
            {"role": "system", "content": "=== AWAKENING ===\nYou are GRID." + " tool" * 50},
            {
                "role": "system",
                "content": (
                    "=== USER PROFILE (durable facts the user shared) ===\n- Prefers tables\n\n"
                    "=== USER MODEL (inferred preferences; use gently) ===\n"
                    "- Communication style: Prefers tables\n\n"
                    "=== RECALLED MEMORY (relevant context) ===\n- [atom] Raxaul 2029\n\n"
                    "=== PAST SESSION MATCHES (transcript search) ===\n- [session local] Raxaul\n\n"
                    "=== MEMORY NUDGES (candidate durable facts from recent turns) ===\n- [nud_1] Uses Ollama"
                ),
            },
            {"role": "user", "content": "Earlier question"},
            {"role": "assistant", "content": "Earlier answer"},
            {"role": "tool", "content": "tool output " * 20},
            {"role": "user", "content": "Current question"},
        ]
        breakdown = context_breakdown(messages, context_limit=16384)
        for key in (
            "system", "profile", "user_model", "recalled_memory", "past_sessions",
            "memory_nudges", "recent_history", "user_input", "tool_results",
        ):
            self.assertGreater(breakdown[key], 0, key)
        expected_total = sum(
            breakdown[key]
            for key in (
                "system", "profile", "user_model", "recalled_memory", "past_sessions",
                "memory_nudges", "recent_history", "user_input", "tool_results", "other",
            )
        )
        self.assertEqual(breakdown["total_tokens"], expected_total)
        self.assertEqual(breakdown["context_limit"], 16384)
        self.assertIsNotNone(breakdown["percent"])
        merged = merge_compression_info(
            breakdown,
            {"enabled": True, "installed": True, "compressed": True,
             "before_tokens": 1000, "after_tokens": 600},
        )
        text = format_context_breakdown(merged)
        self.assertIn("User profile", text)
        self.assertIn("Context compression: compressed 1,000 -> 600 tokens", text)
        self.assertIn("No context breakdown yet", format_context_breakdown({}))

    def test_compress_messages_with_info_reports_compression(self):
        messages = [
            {"role": "system", "content": "TOOL_SCHEMA"},
            {"role": "user", "content": "long history " * 40},
        ]
        same, info = compress_messages_with_info(messages, "m", False)
        self.assertIs(same, messages)
        self.assertFalse(info["enabled"])
        self.assertFalse(info["compressed"])
        fake = types.ModuleType("headroom")

        class Result:
            messages = [{"role": "user", "content": "short"}]

        fake.compress = lambda msgs, model: Result()
        old = sys.modules.get("headroom")
        sys.modules["headroom"] = fake
        try:
            out, info = compress_messages_with_info(messages, "m", True)
            self.assertTrue(info["installed"])
            self.assertTrue(info["compressed"])
            self.assertLess(info["after_tokens"], info["before_tokens"])
            self.assertEqual(out[0]["content"], "TOOL_SCHEMA")
            self.assertEqual(out[1]["content"], "short")
        finally:
            if old is None:
                sys.modules.pop("headroom", None)
            else:
                sys.modules["headroom"] = old


class HostMemoryWiringTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.persona = self.root / "grid_persona.md"
        self.refs = self.root / "refs"
        self.patches = [
            mock.patch.object(grid_agent, "PERSONA_FILE", str(self.persona)),
            mock.patch.object(grid_agent, "REFS_DIR", str(self.refs)),
        ]
        for patch in self.patches:
            patch.start()
        self.memory = FakeMemory()
        self.recaller = Recaller(FakeBackend("NONE"), None, self.memory)

        outer = self

        class WiringOrchestrator:
            def __init__(self):
                self.backend = FakeBackend("NONE")
                self.memory = outer.memory
                self.recaller = outer.recaller
                self.last_context_breakdown = context_breakdown(
                    [
                        {"role": "system", "content": "=== AWAKENING ===\nYou are GRID."},
                        {"role": "user", "content": "hello"},
                    ],
                    context_limit=16384,
                )

            def process(self, prompt, stream=True, stream_cb=None):
                return f"echo: {prompt}"

        self.orch = WiringOrchestrator()
        self.server = GridAPIServer(
            self.orch,
            config={
                "permissions": {"mode": "read_only"},
                "api": {"canvas_file": str(self.root / "canvas.json")},
                "dna": {"token_file": str(self.root / "dna_token")},
            },
            token="test-token",
            host="127.0.0.1",
            port=0,
            thread_store=ThreadStore(self.root / "threads.json"),
            dna_store=DnaStore(self.root / "dna"),
            enable_dna_wake=False,
            refs_dir=self.refs / "rea",
        )
        self.assertTrue(self.server.start())
        self.base = f"http://127.0.0.1:{self.server.port}/api/v1"
        self.headers = {"Authorization": "Bearer test-token"}

    def tearDown(self):
        self.server.stop()
        for patch in reversed(self.patches):
            patch.stop()
        self.tmp.cleanup()

    def _run_events(self, payload):
        events = []
        with requests.post(
            f"{self.base}/agent",
            json=payload,
            headers=self.headers,
            stream=True,
            timeout=10,
        ) as response:
            self.assertEqual(response.status_code, 200)
            for line in response.iter_lines(decode_unicode=True):
                if not line or not line.startswith("data: "):
                    continue
                event = json.loads(line[len("data: "):])
                events.append(event)
                if event.get("type") in ("RUN_FINISHED", "RUN_ERROR"):
                    break
        return events

    def test_host_run_records_turn_ticks_recaller_and_emits_context(self):
        events = self._run_events(
            {
                "threadId": "thr_host1",
                "runId": "run_host1",
                "messages": [{"role": "user", "content": "hello host memory"}],
            }
        )
        types = [event.get("type") for event in events]
        self.assertEqual(types[-1], "RUN_FINISHED")
        self.assertEqual(
            self.memory.history[-2:],
            [
                {"role": "user", "content": "hello host memory"},
                {"role": "assistant", "content": "echo: hello host memory"},
            ],
        )
        self.assertGreaterEqual(self.memory.saved, 1)
        self.assertEqual(self.recaller.turn, 1)
        rows = self.recaller.search_transcripts("host memory", limit=3)
        self.assertTrue(rows)
        self.assertEqual(rows[0]["session_id"], "thr_host1")
        stats = next(event for event in events if event.get("name") == "grid.stats")
        context = stats["value"]["context"]
        self.assertIn("total_tokens", context)
        self.assertIn("compression", context)
        self.assertEqual(context["context_limit"], 16384)

    def test_gateway_reply_records_turn_and_memory_command_history(self):
        reply = self.server._gateway_reply("gateway question about Raxaul", "webhook", "local")
        self.assertEqual(reply, "echo: gateway question about Raxaul")
        self.assertEqual(self.recaller.turn, 1)
        rows = self.recaller.search_transcripts("Raxaul", limit=3)
        self.assertTrue(rows)
        self.assertEqual(rows[0]["session_id"], "gateway:webhook")
        self.memory.save  # keep attribute used
        with mock.patch.object(grid_agent.Tools, "recaller", self.recaller):
            output = self.server._cmd_memory("history Raxaul")
            self.assertIn("gateway:webhook", output)
            sessions = self.server._cmd_memory("sessions")
            self.assertIn("gateway:webhook", sessions)
            self.assertIn("No pending memory nudges", self.server._cmd_memory("nudges"))
            summary = self.server._cmd_memory("summarize-session gateway:webhook")
            self.assertIn("Session summary saved", summary)
            context = self.server._cmd_memory("context")
            self.assertIn("Context breakdown", context)
            model = self.server._cmd_memory("usermodel")
            self.assertIn("user model", model.lower())


if __name__ == "__main__":
    unittest.main()
