#!/usr/bin/env python3
"""Deterministic memory/context quality evaluation harness.

Runs offline with no model or network calls. It exercises the real recaller,
memory store, transcript index, compaction, tokenizer calibration and cache
planning code against fixed scenarios, then prints metrics as JSON/text.

Usage:
    python evals/memory_eval.py [--json] [--cases evals/memory_cases.json]
"""

from __future__ import annotations

import argparse
import inspect
import json
import sys
import tempfile
import time
import types
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


class FakeBackend:
    def __init__(self, reply="NONE"):
        self.reply = reply
        self.calls = []

    def chat(self, messages, temperature=0.2):
        self.calls.append(messages)
        return self.reply


class FakeMemory:
    def __init__(self):
        self.history = []
        self.saved = 0

    def add_turn(self, user_message, assistant_message):
        self.history.append({"role": "user", "content": user_message})
        self.history.append({"role": "assistant", "content": assistant_message})

    def save(self):
        self.saved += 1


def _supports(func, name: str) -> bool:
    return name in inspect.signature(func).parameters


def _add_atom(db, fact, keywords="", turn=1, **kwargs):
    if _supports(db.add_memory_atom, "project"):
        for key in ("project", "importance", "created_ts"):
            if key in kwargs:
                break
        else:
            kwargs = {}
    else:
        kwargs = {}
    return db.add_memory_atom(fact, keywords, turn, **kwargs)


class MemoryEvaluator:
    def __init__(self, cases: dict):
        self.cases = cases
        self.results = []

    def record(self, name: str, passed: bool, detail: str = "") -> None:
        self.results.append(
            {"case": name, "passed": bool(passed), "detail": detail[:500]}
        )

    def _environment(self):
        tmp = tempfile.TemporaryDirectory()
        root = Path(tmp.name)
        return tmp, root

    def run(self) -> dict:
        self.case_profile_recall()
        self.case_profile_conflict_update()
        self.case_atom_project_scope()
        self.case_atom_conflict_supersession()
        self.case_decay_recency()
        self.case_transcript_long_history_scope()
        self.case_structured_compaction()
        self.case_background_summary_fallback()
        self.case_tokenizer_calibration()
        self.case_cache_ttl_markers()
        passed = sum(1 for item in self.results if item["passed"])
        total = len(self.results)
        return {
            "version": 1,
            "generated_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
            "score": round(passed / total, 3) if total else 0.0,
            "passed": passed,
            "total": total,
            "results": self.results,
        }

    # -- cases -----------------------------------------------------------
    def case_profile_recall(self):
        name = "profile_recall_and_secret_guard"
        tmp, root = self._environment()
        try:
            import grid_agent
            from grid_agent import Recaller

            data = self.cases["profile"]
            with mock.patch.object(grid_agent, "PERSONA_FILE", str(root / "grid_persona.md")), \
                    mock.patch.object(grid_agent, "REFS_DIR", str(root / "refs")):
                recaller = Recaller(FakeBackend("NONE"), None, FakeMemory())
                for fact in data["facts"]:
                    recaller.remember(fact)
                secret_msg = recaller.remember(data["secret"])
                context = recaller.build_context("How should you answer me?")
                missing = [f for f in data["facts"] if f not in context]
                passed = (
                    not missing
                    and "USER PROFILE" in context
                    and "USER MODEL" in context
                    and "won't store credentials" in secret_msg
                    and data["secret"] not in recaller.profile_text()
                )
                self.record(name, passed, f"missing={missing}; secret={secret_msg}")
        except Exception as exc:
            self.record(name, False, f"{exc.__class__.__name__}: {exc}")
        finally:
            tmp.cleanup()

    def case_profile_conflict_update(self):
        name = "profile_conflict_update"
        tmp, root = self._environment()
        try:
            import grid_agent
            from grid_agent import Recaller

            data = self.cases["profile"]
            with mock.patch.object(grid_agent, "PERSONA_FILE", str(root / "grid_persona.md")), \
                    mock.patch.object(grid_agent, "REFS_DIR", str(root / "refs")):
                recaller = Recaller(FakeBackend("NONE"), None, FakeMemory())
                recaller.remember(data["update_old"])
                recaller.remember(data["update_new"])
                context = recaller.build_context(data["update_query"])
                profile = recaller.profile_text()
                passed = (
                    data["update_new"] in profile
                    and data["update_old"] not in profile
                    and data["update_new"] in context
                    and data["update_old"] not in context
                )
                self.record(
                    name,
                    passed,
                    f"profile={profile!r}",
                )
        except Exception as exc:
            self.record(name, False, f"{exc.__class__.__name__}: {exc}")
        finally:
            tmp.cleanup()

    def case_atom_project_scope(self):
        name = "atom_project_scoping"
        tmp, root = self._environment()
        try:
            from grid_core.memory_search import hybrid_search_memory
            from grid_db import GridDB

            data = self.cases["atoms"]
            db = GridDB(str(root / "scope.duckdb"))
            try:
                _add_atom(
                    db,
                    data["project_alpha"]["fact"],
                    data["project_alpha"]["keywords"],
                    project="alpha",
                )
                _add_atom(
                    db,
                    data["project_beta"]["fact"],
                    data["project_beta"]["keywords"],
                    project="beta",
                )
                config = {"memory": {"semantic": {"enabled": False}}}
                alpha = hybrid_search_memory(
                    db, "deploy target port", config, limit=5, project="alpha"
                )
                beta = hybrid_search_memory(
                    db, "deploy target port", config, limit=5, project="beta"
                )
                alpha_text = " ".join(row["text"] for row in alpha)
                beta_text = " ".join(row["text"] for row in beta)
                passed = (
                    "8080" in alpha_text
                    and "9090" not in alpha_text
                    and "9090" in beta_text
                    and "8080" not in beta_text
                )
                self.record(name, passed, f"alpha={alpha_text!r}; beta={beta_text!r}")
            finally:
                db.close()
        except Exception as exc:
            self.record(name, False, f"{exc.__class__.__name__}: {exc}")
        finally:
            tmp.cleanup()

    def case_atom_conflict_supersession(self):
        name = "atom_conflict_supersession"
        tmp, root = self._environment()
        try:
            from grid_core.memory_search import hybrid_search_memory
            from grid_db import GridDB

            data = self.cases["atoms"]
            db = GridDB(str(root / "conflict.duckdb"))
            try:
                now = time.time()
                _add_atom(
                    db,
                    data["conflict_old"],
                    "deploy target project alpha staging",
                    project="alpha",
                    created_ts=now - 86400,
                )
                _add_atom(
                    db,
                    data["conflict_new"],
                    "deploy target project alpha production",
                    project="alpha",
                    created_ts=now,
                )
                results = hybrid_search_memory(
                    db,
                    data["conflict_query"],
                    {"memory": {"semantic": {"enabled": False}}},
                    limit=5,
                    project="alpha",
                )
                text = " ".join(row["text"] for row in results)
                passed = "production" in text and "staging" not in text
                self.record(name, passed, f"results={text!r}")
            finally:
                db.close()
        except Exception as exc:
            self.record(name, False, f"{exc.__class__.__name__}: {exc}")
        finally:
            tmp.cleanup()

    def case_decay_recency(self):
        name = "atom_recency_decay_ranking"
        tmp, root = self._environment()
        try:
            from grid_core.memory_search import hybrid_search_memory
            from grid_db import GridDB

            data = self.cases["decay"]
            db = GridDB(str(root / "decay.duckdb"))
            try:
                now = time.time()
                _add_atom(
                    db,
                    data["recent"],
                    "release channel beta builds",
                    project="decay",
                    created_ts=now - 3600,
                    importance=0.8,
                )
                _add_atom(
                    db,
                    data["old"],
                    "release channel stable builds",
                    project="decay",
                    created_ts=now - data["old_age_days"] * 86400,
                    importance=0.5,
                )
                results = hybrid_search_memory(
                    db,
                    data["query"],
                    {"memory": {"semantic": {"enabled": False}}},
                    limit=2,
                    project="decay",
                )
                top = results[0]["text"] if results else ""
                passed = "beta builds" in top and "stable builds" not in top
                self.record(name, passed, f"top={top!r}")
            finally:
                db.close()
        except Exception as exc:
            self.record(name, False, f"{exc.__class__.__name__}: {exc}")
        finally:
            tmp.cleanup()

    def case_transcript_long_history_scope(self):
        name = "transcript_long_history_and_project_scope"
        tmp, root = self._environment()
        try:
            from grid_core.transcript_index import TranscriptIndex

            data = self.cases["transcript"]
            index = TranscriptIndex(str(root / "refs"))
            kwargs = {}
            if _supports(index.index_turns, "project"):
                kwargs["project"] = data["project"]
            for turn in range(data["turns"]):
                index.index_turns(
                    f"sess-{data['project']}-{turn % 6}",
                    [
                        ("user", f"status note {turn} for {data['project']}"),
                        (
                            "assistant",
                            data["fact"] if turn == 2 else f"ack {turn}",
                        ),
                    ],
                    source="eval",
                    replace=False,
                    **kwargs,
                )
            other_kwargs = {}
            if _supports(index.index_turns, "project"):
                other_kwargs["project"] = data["other_project"]
            index.index_turns(
                "sess-beta-0",
                [
                    ("user", f"status note for {data['other_project']}"),
                    ("assistant", data["fact"]),
                ],
                source="eval",
                **other_kwargs,
            )
            search_kwargs = {}
            if _supports(index.search, "project"):
                search_kwargs["project"] = data["project"]
            rows = index.search(data["query"], limit=5, **search_kwargs)
            found = any(data["fact"].split()[0] in row["snippet"] for row in rows)
            if _supports(index.search, "project"):
                beta_rows = index.search(
                    data["query"], limit=5, project=data["other_project"]
                )
                isolated = all(
                    data["other_project"] in row["session_id"] for row in beta_rows
                )
            else:
                isolated = False
            passed = found and isolated
            self.record(
                name,
                passed,
                f"found={found}; isolated={isolated}; rows={len(rows)}",
            )
        except Exception as exc:
            self.record(name, False, f"{exc.__class__.__name__}: {exc}")
        finally:
            tmp.cleanup()

    def case_structured_compaction(self):
        name = "structured_compaction_checkpoint"
        tmp, _root = self._environment()
        try:
            from grid_core.compaction import build_checkpoint_with_info

            data = self.cases["compaction"]
            messages = []
            for i in range(data["noise_repeat"]):
                messages.append({"role": "user", "content": f"filler question {i} " + "word " * 60})
                messages.append({"role": "assistant", "content": f"filler answer {i} " + "data " * 60})
            messages.extend(
                [
                    {"role": "user", "content": f"Goal: {data['goal']}"},
                    {
                        "role": "assistant",
                        "content": (
                            f"{data['decision']}. {data['todo']}. "
                            f"Edited {data['file']}."
                        ),
                        "tool_calls": [
                            {
                                "function": {
                                    "name": "write_file",
                                    "arguments": json.dumps({"path": data["file"]}),
                                }
                            }
                        ],
                    },
                    {"role": "tool", "name": "write_file", "content": "saved"},
                ]
            )
            text, structure = build_checkpoint_with_info(messages, max_chars=4000)
            passed = all(
                needle in text
                for needle in (
                    "Current goal:",
                    "Open items:",
                    "Decisions:",
                    "Files touched:",
                    data["file"],
                    data["decision"],
                )
            )
            self.record(name, passed, f"structure_keys={sorted(structure)}")
        except Exception as exc:
            self.record(name, False, f"{exc.__class__.__name__}: {exc}")
        finally:
            tmp.cleanup()

    def case_background_summary_fallback(self):
        name = "background_summary_and_deterministic_fallback"
        tmp, root = self._environment()
        try:
            from grid_core.background_summary import BackgroundSummarizer

            turns = [
                {"role": "user", "content": "Plan the migration to hybrid cache"},
                {"role": "assistant", "content": "TODO: benchmark old vs new cache"},
                {"role": "user", "content": "Decided to keep local fallback"},
                {"role": "assistant", "content": "Edited grid_core/compaction.py"},
            ]

            class FlakyBackend:
                def chat(self, messages, temperature=0.2):
                    raise RuntimeError("model offline")

            store = {}

            def save(session_id, summary, source="summary"):
                store[session_id] = (summary, source)
                return True

            summarizer = BackgroundSummarizer(
                backend=FlakyBackend(),
                save_summary=save,
                max_wait_seconds=2.0,
            )
            result = summarizer.summarize_now("sess-bg", turns)
            summary, source = store.get("sess-bg", ("", ""))
            passed = (
                bool(summary)
                and source in ("deterministic", "fallback")
                and "migration" in summary.lower()
                and "TODO" in summary
                and result.get("fallback") is True
            )
            self.record(name, passed, f"source={source}; summary={summary!r}")
        except Exception as exc:
            self.record(name, False, f"{exc.__class__.__name__}: {exc}")
        finally:
            tmp.cleanup()

    def case_tokenizer_calibration(self):
        name = "tokenizer_true_and_observed_calibration"
        tmp, root = self._environment()
        try:
            import grid_core.tokenizer as tokenizer

            calibration_file = root / "tokenizer_calibration.json"
            fake = types.ModuleType("tiktoken")

            class FakeEncoding:
                def encode(self, text, disallowed_special=()):
                    return list(str(text or ""))

            fake.get_encoding = lambda name: FakeEncoding()
            cfg = {
                "prompt": {
                    "tokenizer": {
                        "mode": "tiktoken",
                        "encoding": "cl100k_base",
                        "chars_per_token": 4.0,
                        "calibrate_from_usage": True,
                        "calibration_file": str(calibration_file),
                    }
                }
            }
            with mock.patch.dict(sys.modules, {"tiktoken": fake}):
                profile = tokenizer.tokenizer_profile(cfg, "openai", "gpt-test")
                with tokenizer.calibrated_tokenizer(cfg, "openai", "gpt-test"):
                    counted = tokenizer.estimate_tokens("hello world")
                ok_tiktoken = profile.get("mode") == "tiktoken" and counted == len(
                    "hello world"
                )
            if hasattr(tokenizer, "record_token_usage"):
                for _ in range(3):
                    tokenizer.record_token_usage(
                        "openai", "gpt-test", estimated=100, actual=140, config={
                            "prompt": {
                                "tokenizer": {
                                    "chars_per_token": 4.0,
                                    "calibrate_from_usage": True,
                                    "calibration_file": str(calibration_file),
                                    "min_observations": 3,
                                }
                            }
                        }
                    )
                calibrated = tokenizer.tokenizer_profile(
                    {
                        "prompt": {
                            "tokenizer": {
                                "chars_per_token": 4.0,
                                "calibrate_from_usage": True,
                                "calibration_file": str(calibration_file),
                                "min_observations": 3,
                            }
                        }
                    },
                    "openai",
                    "other-model",
                )
                ok_observed = float(calibrated.get("calibration_multiplier") or 1.0) > 1.2
            else:
                ok_observed = False
            self.record(
                name,
                ok_tiktoken and ok_observed,
                f"profile_mode={profile.get('mode')}; counted={counted}; observed={ok_observed}",
            )
        except Exception as exc:
            self.record(name, False, f"{exc.__class__.__name__}: {exc}")
        finally:
            tmp.cleanup()

    def case_cache_ttl_markers(self):
        name = "cache_ttl_and_provider_markers"
        tmp, _root = self._environment()
        try:
            from grid_core.prompt import apply_prompt_cache_markers, prompt_cache_plan

            settings = {
                "cache": {
                    "enabled": True,
                    "providers": ["openrouter", "openai"],
                    "ttl_seconds": 7200,
                    "long_ttl_seconds": 3600,
                    "strategy": "cache_control",
                    "anthropic_breakpoints": True,
                    "providers_strategy": {"openai": "openai", "openrouter": "cache_control"},
                }
            }
            openai_plan = prompt_cache_plan(settings, "openai", "gpt", "system prefix")
            openrouter_plan = prompt_cache_plan(
                settings, "openrouter", "anthropic/claude", "system prefix"
            )
            messages = [
                {"role": "system", "content": "system prefix"},
                {"role": "user", "content": "question"},
            ]
            marked = apply_prompt_cache_markers(messages, openrouter_plan)
            has_marker = isinstance(marked[0].get("content"), list) and any(
                isinstance(block, dict) and block.get("cache_control")
                for block in marked[0]["content"]
            )
            passed = (
                openai_plan.get("strategy") == "openai"
                and openrouter_plan.get("strategy") == "cache_control"
                and openrouter_plan.get("retention") == "24h"
                and has_marker
            )
            self.record(
                name,
                passed,
                f"openai={openai_plan.get('strategy')}; or={openrouter_plan.get('strategy')}; marker={has_marker}",
            )
        except Exception as exc:
            self.record(name, False, f"{exc.__class__.__name__}: {exc}")
        finally:
            tmp.cleanup()


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--json", action="store_true", help="emit JSON only")
    parser.add_argument("--cases", default=str(ROOT / "evals" / "memory_cases.json"))
    args = parser.parse_args(argv)
    cases = json.loads(Path(args.cases).read_text(encoding="utf-8"))
    report = MemoryEvaluator(cases).run()
    min_rate = float(cases.get("thresholds", {}).get("min_pass_rate", 1.0))
    if args.json:
        print(json.dumps(report, indent=2, ensure_ascii=False))
    else:
        print(
            f"Memory/context eval: {report['passed']}/{report['total']} "
            f"passed (score {report['score']:.3f})"
        )
        for item in report["results"]:
            status = "PASS" if item["passed"] else "FAIL"
            print(f"  {status} {item['case']}: {item['detail']}")
    return 0 if report["score"] >= min_rate else 1


if __name__ == "__main__":
    raise SystemExit(main())
