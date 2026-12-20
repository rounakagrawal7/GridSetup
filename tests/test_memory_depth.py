import json
import sys
import tempfile
import time
import types
import unittest
from pathlib import Path
from unittest import mock

import grid_agent
from grid_agent import LLMBackend, Recaller
from grid_core import memory_quality, tokenizer
from grid_core.background_summary import (
    BackgroundSummarizer,
    deterministic_summary,
)
from grid_core.memory_search import hybrid_search_memory
from grid_core.prompt import apply_prompt_cache_markers, prompt_cache_plan
from grid_core.transcript_index import TranscriptIndex
from grid_db import GridDB


class FakeBackend:
    type = "ollama"
    model = "fake-model"
    base_url = "http://fake-ollama"

    def __init__(self, reply="NONE", fail=False):
        self.reply = reply
        self.fail = fail
        self.calls = []

    def chat(self, messages, temperature=0.2):
        self.calls.append(messages)
        if self.fail:
            raise RuntimeError("backend offline")
        return self.reply


class FakeMemory:
    def __init__(self, history=None):
        self.history = list(history or [])
        self.saved = 0

    def add_turn(self, user, assistant):
        self.history.append({"role": "user", "content": user})
        self.history.append({"role": "assistant", "content": assistant})

    def save(self):
        self.saved += 1


class MemoryQualityUnitTests(unittest.TestCase):
    def test_conflict_similarity_and_scope_helpers(self):
        self.assertTrue(
            memory_quality.conflict_match(
                "Prefers dark mode in the editor",
                "Actually I prefer light mode now instead",
            )
        )
        self.assertFalse(
            memory_quality.conflict_match(
                "Prefers dark mode",
                "Building a satellite tracker",
            )
        )
        self.assertEqual(
            memory_quality.extract_project_tag("[project:alpha] Uses port 8080"),
            ("alpha", "Uses port 8080"),
        )
        self.assertTrue(memory_quality.project_visible("", "alpha"))
        self.assertTrue(memory_quality.project_visible("alpha", "alpha"))
        self.assertFalse(memory_quality.project_visible("beta", "alpha"))
        recent = memory_quality.decay_multiplier(
            {"created_ts": 1000.0, "importance": 0.8},
            now=1300.0,
            settings=memory_quality.quality_settings(None),
        )
        old = memory_quality.decay_multiplier(
            {"created_ts": 1000.0, "importance": 0.4},
            now=1000.0 + 120 * 86400,
            settings=memory_quality.quality_settings(None),
        )
        self.assertGreater(recent, old)


class GridDBMemoryDepthTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = GridDB(str(Path(self.tmp.name) / "memory.duckdb"))
        self.cfg = {"memory": {"semantic": {"enabled": False}}}

    def tearDown(self):
        self.db.close()
        self.tmp.cleanup()

    def test_project_scoping_conflicts_and_decay(self):
        now = time.time()
        alpha_old = self.db.add_memory_atom(
            "Deploy target for project alpha is staging",
            "deploy target alpha staging",
            1,
            project="alpha",
            created_ts=now - 86400,
        )
        self.db.add_memory_atom(
            "Deploy target for project beta is preview",
            "deploy target beta preview",
            1,
            project="beta",
            created_ts=now - 3600,
        )
        alpha_new = self.db.add_memory_atom(
            "Actually deploy target for project alpha is production now",
            "deploy target alpha production",
            2,
            project="alpha",
            created_ts=now,
        )
        self.assertTrue(alpha_old)
        self.assertTrue(alpha_new)
        self.assertTrue(self.db.get_memory_meta("atom", alpha_old)["superseded_by"])
        self.assertFalse(self.db.get_memory_meta("atom", alpha_new)["superseded_by"])
        alpha_rows = hybrid_search_memory(
            self.db, "deploy target", self.cfg, limit=5, project="alpha"
        )
        alpha_text = " ".join(row["text"] for row in alpha_rows)
        self.assertIn("production", alpha_text)
        self.assertNotIn("staging", alpha_text)
        self.assertNotIn("preview", alpha_text)
        beta_rows = hybrid_search_memory(
            self.db, "deploy target", self.cfg, limit=5, project="beta"
        )
        self.assertIn("preview", " ".join(row["text"] for row in beta_rows))
        self.assertNotIn("production", " ".join(row["text"] for row in beta_rows))
        # Config-level project scoping also works when no explicit project is passed.
        scoped_cfg = {"memory": {"project": "alpha", "semantic": {"enabled": False}}}
        config_rows = hybrid_search_memory(self.db, "deploy target", scoped_cfg)
        self.assertIn("production", " ".join(row["text"] for row in config_rows))
        self.assertNotIn("preview", " ".join(row["text"] for row in config_rows))
        # Superseded atoms are hidden from listing/embedding inputs.
        listed = self.db.list_memory_items()
        self.assertNotIn(alpha_old, [item["item_id"] for item in listed])
        embed_ids = [item["item_id"] for item in self.db.memory_items_for_embedding()]
        self.assertNotIn(alpha_old, embed_ids)

        self.db.add_memory_atom(
            "Release channel is beta builds",
            "release channel beta",
            3,
            project="decay",
            created_ts=now - 3600,
            importance=0.8,
        )
        self.db.add_memory_atom(
            "Release channel is stable builds",
            "release channel stable",
            4,
            project="decay",
            created_ts=now - 120 * 86400,
            importance=0.5,
        )
        decay_rows = hybrid_search_memory(
            self.db,
            "release channel",
            self.cfg,
            limit=2,
            project="decay",
            now=now,
        )
        self.assertIn("beta builds", decay_rows[0]["text"])


class RecallerMemoryDepthTests(unittest.TestCase):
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

    def test_profile_updates_replace_old_fact_and_can_reverse(self):
        recaller = Recaller(FakeBackend(), None, FakeMemory())
        self.assertIn("Saved", recaller.remember("Prefers dark mode in the editor"))
        self.assertIn(
            "Updated", recaller.remember("Actually I prefer light mode now instead")
        )
        profile = recaller.profile_text()
        self.assertIn("light mode", profile)
        self.assertNotIn("dark mode", profile)
        self.assertEqual(
            recaller.user_model_entries()[0]["text"],
            "Actually I prefer light mode now instead",
        )
        # Reversing later is not blocked (unlike explicit /memory forget tombstones).
        self.assertIn(
            "Updated", recaller.remember("Actually I prefer dark mode now instead")
        )
        self.assertIn("dark mode", recaller.profile_text())
        self.assertNotIn("light mode", recaller.profile_text())

    def test_project_scoped_build_context_and_transcripts(self):
        db = GridDB(str(self.root / "scoped.duckdb"))
        try:
            config = {
                "memory": {
                    "project": "alpha",
                    "semantic": {"enabled": False},
                }
            }
            with mock.patch.object(grid_agent, "load_config", return_value=config):
                recaller = Recaller(FakeBackend(), db, FakeMemory())
                db.add_memory_atom(
                    "Alpha deploy uses port 8080",
                    "alpha deploy port 8080",
                    1,
                    project="alpha",
                )
                db.add_memory_atom(
                    "Beta deploy uses port 9090",
                    "beta deploy port 9090",
                    1,
                    project="beta",
                )
                context = recaller.build_context("deploy port")
                self.assertIn("8080", context)
                self.assertNotIn("9090", context)
                recaller.after_turn("alpha status", "alpha reply", session_id="sess-a")
                recaller.after_turn("beta status", "beta reply", session_id="sess-b")
                project_alpha = recaller.current_project()
                self.assertEqual(project_alpha, "alpha")
                # Sessions tagged with the active project are searchable.
                transcript = recaller._transcript()
                transcript.index_turns(
                    "sess-b", [("user", "beta secret plan")], project="beta"
                )
                transcript.index_turns(
                    "sess-a2", [("user", "alpha secret plan")], project="alpha"
                )
                rows = recaller.search_transcripts("secret plan")
                ids = {row["session_id"] for row in rows}
                self.assertIn("sess-a2", ids)
                self.assertNotIn("sess-b", ids)
        finally:
            db.close()

    def test_background_summary_runs_and_falls_back_deterministically(self):
        config = {
            "memory": {
                "summaries": {
                    "enabled": True,
                    "every_turns": 2,
                    "background": False,
                    "max_wait_seconds": 2,
                    "state_file": str(self.root / "summary_state.json"),
                }
            }
        }
        with mock.patch.object(grid_agent, "load_config", return_value=config):
            recaller = Recaller(FakeBackend(reply="NONE"), None, FakeMemory())
            recaller.after_turn(
                "Plan the migration to hybrid cache",
                "We decided to keep deterministic fallback",
                session_id="sess-bg",
            )
            recaller.after_turn(
                "TODO: benchmark the cache",
                "Edited grid_core/compaction.py",
                session_id="sess-bg",
            )
            sessions = recaller._transcript().sessions()
            session = next(row for row in sessions if row["session_id"] == "sess-bg")
            self.assertTrue(session["summary"])
            self.assertIn("TODO", session["summary"])
            self.assertTrue((self.root / "summary_state.json").is_file())

            async_recaller = Recaller(
                FakeBackend(fail=True), None, FakeMemory()
            )
            async_recaller.after_turn("First", "Reply", session_id="sess-async")
            async_recaller.after_turn("Second", "Reply two", session_id="sess-async")
            results = async_recaller.flush_background_summaries(timeout=5)
            self.assertTrue(results)

    def test_background_summarizer_direct_fallback_and_model_success(self):
        saved = {}

        def save(session_id, summary, source):
            saved[session_id] = (summary, source)
            return True

        turns = [
            {"role": "user", "content": "Plan migration"},
            {"role": "assistant", "content": "TODO: test rollback"},
        ]
        failing = BackgroundSummarizer(
            backend=FakeBackend(fail=True), save_summary=save
        )
        result = failing.summarize_now("s1", turns)
        self.assertTrue(result["fallback"])
        self.assertEqual(result["source"], "deterministic")
        self.assertIn("TODO", saved["s1"][0])
        good = BackgroundSummarizer(
            backend=FakeBackend(reply="We planned the migration."),
            save_summary=save,
        )
        result2 = good.summarize_now("s2", turns)
        self.assertFalse(result2["fallback"])
        self.assertEqual(saved["s2"], ("We planned the migration.", "model"))
        self.assertTrue(deterministic_summary([]))


class TokenizerCacheDepthTests(unittest.TestCase):
    def test_observed_usage_calibration_persists_and_clamps(self):
        with tempfile.TemporaryDirectory() as tmp:
            cal_file = Path(tmp) / "cal.json"
            cfg = {
                "prompt": {
                    "tokenizer": {
                        "chars_per_token": 4.0,
                        "calibrate_from_usage": True,
                        "calibration_file": str(cal_file),
                        "min_observations": 3,
                        "max_adjustment": 0.5,
                    }
                }
            }
            for _ in range(3):
                tokenizer.record_token_usage(
                    "ollama", "m1", estimated=100, actual=150, config=cfg
                )
            profile = tokenizer.tokenizer_profile(cfg, "ollama", "m2")
            self.assertEqual(profile["calibration_observations"], 3)
            self.assertAlmostEqual(profile["calibration_multiplier"], 1.5, places=3)
            self.assertLess(profile["chars_per_token"], 4.0)
            with tokenizer.calibrated_tokenizer(cfg, "ollama", "m2"):
                calibrated_hits = tokenizer.estimate_tokens("x" * 300)
                self.assertIn(calibrated_hits, (112, 113))
            # Disabled calibration never writes or changes the ratio.
            disabled = {
                "prompt": {
                    "tokenizer": {
                        "chars_per_token": 4.0,
                        "calibration_file": str(Path(tmp) / "disabled.json"),
                    }
                }
            }
            self.assertEqual(
                tokenizer.record_token_usage(
                    "ollama", "m", estimated=10, actual=99, config=disabled
                ),
                {},
            )
            self.assertFalse((Path(tmp) / "disabled.json").exists())

    def test_tiktoken_mode_uses_optional_encoder_and_falls_back(self):
        fake = types.ModuleType("tiktoken")

        class Encoder:
            def encode(self, text, disallowed_special=()):
                return list(str(text))

        fake.get_encoding = lambda name: Encoder()
        cfg = {
            "prompt": {
                "tokenizer": {"mode": "tiktoken", "encoding": "cl100k_base"}
            }
        }
        with mock.patch.dict(sys.modules, {"tiktoken": fake}):
            profile = tokenizer.tokenizer_profile(cfg, "openai", "m")
            self.assertEqual(profile["mode"], "tiktoken")
            with tokenizer.calibrated_tokenizer(cfg, "openai", "m"):
                self.assertEqual(tokenizer.estimate_tokens("hello"), 5)
        missing = tokenizer.tokenizer_profile(
            {"prompt": {"tokenizer": {"mode": "tiktoken"}}}, "openai", "m"
        )
        # Real tiktoken is not installed in this environment; must fall back safely.
        if missing["mode"] == "ratio":
            self.assertIn("fallback_reason", missing)
        # Default 4-char estimate behavior is unchanged without calibration.
        self.assertEqual(tokenizer.estimate_tokens("abcdefgh"), 2)

    def test_cache_strategy_markers_are_explicit_and_non_mutating(self):
        settings = {
            "cache": {
                "enabled": True,
                "providers": ["openai", "openrouter"],
                "ttl_seconds": 7200,
                "long_ttl_seconds": 3600,
                "strategy": "openai",
                "providers_strategy": {
                    "openai": "openai",
                    "openrouter": "cache_control",
                },
                "anthropic_breakpoints": True,
            }
        }
        openai_plan = prompt_cache_plan(settings, "openai", "gpt", "system")
        openrouter_plan = prompt_cache_plan(
            settings, "openrouter", "anthropic/claude", "system"
        )
        self.assertEqual(openai_plan["strategy"], "openai")
        self.assertEqual(openrouter_plan["strategy"], "cache_control")
        messages = [
            {"role": "system", "content": "stable system"},
            {"role": "user", "content": "question"},
        ]
        marked = apply_prompt_cache_markers(messages, openrouter_plan)
        self.assertIsInstance(marked[0]["content"], list)
        self.assertEqual(marked[0]["content"][0]["cache_control"]["ttl"], "1h")
        self.assertEqual(messages[0]["content"], "stable system")
        no_marker = apply_prompt_cache_markers(messages, openai_plan)
        self.assertEqual(no_marker[0]["content"], "stable system")
        self.assertTrue(
            prompt_cache_plan(
                {
                    "cache": {
                        "enabled": True,
                        "providers": ["openai"],
                        "strategy": "openai",
                        "min_prefix_tokens": 1000,
                    }
                },
                "openai",
                "m",
                "short",
            )["apply"]
            is False
        )

    def test_openai_backend_cache_control_and_usage_observation(self):
        with tempfile.TemporaryDirectory() as tmp:
            cal_file = Path(tmp) / "cal.json"
            cfg = {
                "prompt": {
                    "tokenizer": {
                        "chars_per_token": 4.0,
                        "calibrate_from_usage": True,
                        "calibration_file": str(cal_file),
                        "min_observations": 1,
                    },
                    "cache": {
                        "enabled": True,
                        "providers": ["openrouter"],
                        "strategy": "cache_control",
                        "anthropic_breakpoints": True,
                        "ttl_seconds": 7200,
                    },
                }
            }
            with mock.patch("grid_agent.load_config", return_value=cfg), mock.patch.object(
                LLMBackend, "_init_client", return_value=None
            ):
                backend = LLMBackend("openrouter", "model-x", "http://localhost/v1")
                backend._observe_prompt_tokens(
                    [{"role": "system", "content": "hello world"}], 50
                )
            self.assertTrue(cal_file.is_file())
            data = json.loads(cal_file.read_text(encoding="utf-8"))
            self.assertIn("openrouter:model-x", data["entries"])


class MemoryEvalHarnessTests(unittest.TestCase):
    def test_committed_memory_eval_harness_passes(self):
        from evals.memory_eval import MemoryEvaluator

        root = Path(__file__).resolve().parent.parent
        cases = json.loads(
            (root / "evals" / "memory_cases.json").read_text(encoding="utf-8")
        )
        report = MemoryEvaluator(cases).run()
        self.assertEqual(report["total"], 10)
        self.assertEqual(report["score"], 1.0, report)


if __name__ == "__main__":
    unittest.main()
