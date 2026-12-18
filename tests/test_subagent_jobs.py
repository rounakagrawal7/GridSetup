import json
import re
import tempfile
import threading
import unittest
from pathlib import Path
from types import SimpleNamespace

from grid_core.subagent_jobs import (
    cancel_job,
    default_job_dir,
    get_job,
    list_jobs,
    resume_job,
    resume_pending_jobs,
    start_background_subagent,
    steer_job,
    wait_for_job,
)
from grid_core.subagents import (
    parse_subagent_request,
    resolve_role_backend,
    role_limits,
    roles_for,
    run_subagent,
    subagent_input_risk,
    subagent_policy,
    subagents_command,
)


def simple_parser(text):
    stripped = text.strip()
    if stripped.startswith("CALL "):
        return "web_search", stripped[5:].strip()
    return None


class ScriptedBackend:
    def __init__(self, replies, recorder=None):
        self.type = "ollama"
        self.model = "fake-model"
        self.base_url = "http://fake"
        self.replies = list(replies)
        self.recorder = recorder if recorder is not None else []
        self.seen = []

    def chat(self, messages, temperature=0.2):
        self.seen.append([dict(m) for m in messages])
        if not self.replies:
            return "done"
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return reply


class FakeBackendClass:
    created = []

    def __init__(self, provider, model, base_url):
        self.type = provider
        self.model = model
        self.base_url = base_url
        FakeBackendClass.created.append((provider, model, base_url))

    def chat(self, messages, temperature=0.2):
        return f"handled by {self.type}/{self.model}"


class FakeDb:
    def __init__(self):
        self.rows = []

    def log_subagent_run(self, *args, **kwargs):
        self.rows.append((args, kwargs))


class FakeTools:
    def __init__(self, workspace, backend, registry=None):
        self.workspace = Path(workspace)
        self.backend = backend
        self.registry = registry or {"web_search": {"fn": lambda value: f"result:{value}"}}
        self.enabled = set(self.registry)
        self.db = FakeDb()
        self.parse_tool_call = staticmethod(simple_parser)
        self.calls = []

    def safe_execute(self, name, value):
        self.calls.append((name, value))
        info = self.registry.get(name)
        if info and callable(info.get("fn")):
            return info["fn"](value)
        return "unknown"


class SubagentRoleConfigTests(unittest.TestCase):
    def test_roles_for_overrides_and_custom_roles(self):
        config = {
            "subagents": {
                "max_turns": 8,
                "timeout_seconds": 60,
                "roles": {
                    "researcher": {
                        "max_turns": 2,
                        "timeout_seconds": 30,
                        "model": "researcher-model",
                    },
                    "coder": {
                        "tools": ["read_file", "write_file", "email_send", "subagent"],
                    },
                    "analyst": {
                        "description": "Analyze sources",
                        "instructions": "Use web_search and report findings.",
                        "tools": ["web_search", "run_command", "email_send"],
                    },
                },
            }
        }
        resolved = roles_for(config)
        self.assertEqual(resolved["researcher"].max_turns, 2)
        self.assertEqual(resolved["researcher"].timeout_seconds, 30)
        self.assertEqual(resolved["researcher"].model, "researcher-model")
        self.assertEqual(resolved["coder"].tools, ("read_file", "write_file"))
        self.assertIn("analyst", resolved)
        self.assertEqual(resolved["analyst"].tools, ("web_search", "run_command"))
        self.assertEqual(resolved["analyst"].description, "Analyze sources")
        self.assertNotIn("email_send", resolved["analyst"].tools)
        self.assertNotIn("subagent", resolved["analyst"].tools)

        role, task, error = parse_subagent_request(
            "analyst | check the docs", roles=resolved
        )
        self.assertEqual(role.name, "analyst")
        self.assertEqual(task, "check the docs")
        self.assertEqual(error, "")
        policy = subagent_policy(config)
        limits = role_limits(resolved["researcher"], policy)
        self.assertEqual(limits["max_turns"], 2)
        self.assertEqual(limits["timeout_seconds"], 30)
        self.assertEqual(role_limits(resolved["analyst"], policy)["max_turns"], 8)
        self.assertEqual(
            subagent_input_risk("analyst | x", config=config), "dangerous"
        )
        self.assertEqual(
            subagent_input_risk("researcher | x", config=config), "read"
        )

    def test_role_backend_override(self):
        base = ScriptedBackend([])
        resolved = roles_for(
            {
                "subagents": {
                    "roles": {
                        "researcher": {
                            "provider": "openai",
                            "model": "gpt-test",
                            "base_url": "https://api.example/v1",
                        }
                    }
                }
            }
        )
        FakeBackendClass.created.clear()
        backend, error = resolve_role_backend(
            resolved["researcher"],
            base,
            {},
            backend_factory=FakeBackendClass,
        )
        self.assertEqual(error, "")
        self.assertEqual(backend.type, "openai")
        self.assertEqual(backend.model, "gpt-test")
        self.assertEqual(backend.base_url, "https://api.example/v1")
        same, error = resolve_role_backend(resolved["coder"], base, {})
        self.assertIs(same, base)
        self.assertEqual(error, "")

    def test_magnitude_role_override_uses_magnitude_default_url(self):
        base = ScriptedBackend([])
        resolved = roles_for(
            {
                "subagents": {
                    "roles": {
                        "researcher": {
                            "provider": "magnitude",
                            "model": "local:model-a",
                        }
                    }
                }
            }
        )
        FakeBackendClass.created.clear()
        backend, error = resolve_role_backend(
            resolved["researcher"],
            base,
            {
                "backend_type": "ollama",
                "base_url": "http://localhost:11434",
                "model": "base-model",
            },
            backend_factory=FakeBackendClass,
        )
        self.assertEqual(error, "")
        self.assertEqual(backend.type, "magnitude")
        self.assertEqual(backend.model, "local:model-a")
        self.assertEqual(
            backend.base_url, "http://127.0.0.1:10100/inference/v1"
        )

    def test_run_subagent_uses_role_model_override_and_limits(self):
        config = {
            "subagents": {
                "roles": {
                    "researcher": {
                        "max_turns": 1,
                        "provider": "openai",
                        "model": "gpt-test",
                    }
                }
            }
        }
        FakeBackendClass.created.clear()
        result = run_subagent(
            "researcher | find facts",
            ScriptedBackend(["final"]),
            config=config,
            registry={"web_search": {"fn": lambda value: "r"}},
            enabled={"web_search"},
            parse_tool_call=simple_parser,
            backend_factory=FakeBackendClass,
        )
        self.assertEqual(result.status, "completed")
        self.assertEqual(result.result, "handled by openai/gpt-test")
        self.assertEqual(FakeBackendClass.created[0][1], "gpt-test")

        limited_config = {
            "subagents": {"roles": {"researcher": {"max_turns": 1}}}
        }
        limited = run_subagent(
            "researcher | loop forever",
            ScriptedBackend(["CALL one", "CALL two", "final"]),
            config=limited_config,
            registry={"web_search": {"fn": lambda value: "r"}},
            enabled={"web_search"},
            parse_tool_call=simple_parser,
        )
        self.assertEqual(limited.status, "max_turns")
        self.assertEqual(len(limited.tool_calls), 1)


class SubagentJobTests(unittest.TestCase):
    def test_background_job_completes_and_persists(self):
        with tempfile.TemporaryDirectory() as tmp:
            job_dir = Path(tmp) / "jobs"
            db = FakeDb()
            backend = ScriptedBackend(["CALL docs", "background done"])
            result = start_background_subagent(
                "researcher | gather facts",
                backend=backend,
                config={"subagents": {"enabled": True}},
                registry={"web_search": {"fn": lambda v: f"search:{v}"}},
                enabled={"web_search"},
                execute_tool=lambda name, value: f"search:{value}",
                parse_tool_call=simple_parser,
                workspace=tmp,
                db=db,
                job_dir=job_dir,
            )
            self.assertTrue(result["ok"], result)
            run_id = result["job"]["run_id"]
            self.assertRegex(run_id, r"^sub_[a-z0-9]+$")
            job = wait_for_job(job_dir, run_id, timeout=5)
            self.assertEqual(job["status"], "completed", job)
            self.assertEqual(job["result"], "background done")
            self.assertEqual(len(job["tool_calls"]), 1)
            self.assertEqual(job["role"], "researcher")
            self.assertGreaterEqual(len(job["messages"]), 4)
            self.assertTrue((job_dir / f"{run_id}.json").is_file())
            self.assertEqual(len(db.rows), 1)
            self.assertEqual(db.rows[0][0][0], run_id)

    def test_steering_is_delivered_between_turns(self):
        with tempfile.TemporaryDirectory() as tmp:
            job_dir = Path(tmp) / "jobs"
            backend = ScriptedBackend(["CALL first", "steered done"])
            steer_results = []

            def execute_tool(name, value):
                jobs = list_jobs(job_dir)
                steer_results.append(
                    steer_job(
                        jobs[0]["run_id"],
                        "prefer recent sources",
                        job_dir=job_dir,
                    )
                )
                return "tool result"

            result = start_background_subagent(
                "researcher | research this",
                backend=backend,
                config={"subagents": {"enabled": True}},
                registry={"web_search": {"fn": lambda v: "r"}},
                enabled={"web_search"},
                execute_tool=execute_tool,
                parse_tool_call=simple_parser,
                workspace=tmp,
                job_dir=job_dir,
            )
            self.assertTrue(result["ok"], result)
            job = wait_for_job(job_dir, result["job"]["run_id"], timeout=5)
            self.assertTrue(steer_results[0]["ok"])
            self.assertEqual(job["status"], "completed", job)
            self.assertEqual(job["result"], "steered done")
            self.assertTrue(any(
                "[Steering update from operator]: prefer recent sources" in str(m.get("content"))
                for m in backend.seen[1]
            ))

    def test_cancel_during_tool_sets_cancelled(self):
        with tempfile.TemporaryDirectory() as tmp:
            job_dir = Path(tmp) / "jobs"
            backend = ScriptedBackend(["CALL first", "should not run"])

            def execute_tool(name, value):
                jobs = list_jobs(job_dir)
                cancel_job(jobs[0]["run_id"], job_dir=job_dir)
                return "tool result"

            result = start_background_subagent(
                "researcher | cancel me",
                backend=backend,
                config={"subagents": {"enabled": True}},
                registry={"web_search": {"fn": lambda v: "r"}},
                enabled={"web_search"},
                execute_tool=execute_tool,
                parse_tool_call=simple_parser,
                workspace=tmp,
                job_dir=job_dir,
            )
            job = wait_for_job(job_dir, result["job"]["run_id"], timeout=5)
            self.assertEqual(job["status"], "cancelled", job)
            self.assertIn("cancelled", job["error"].lower())

    def test_checkpointed_error_job_resumes_from_saved_messages(self):
        with tempfile.TemporaryDirectory() as tmp:
            job_dir = Path(tmp) / "jobs"
            first_backend = ScriptedBackend(
                ["CALL gathered", RuntimeError("host connection dropped")]
            )
            started = start_background_subagent(
                "researcher | finish report",
                backend=first_backend,
                config={"subagents": {"enabled": True}},
                registry={"web_search": {"fn": lambda v: "r"}},
                enabled={"web_search"},
                execute_tool=lambda name, value: "evidence from web",
                parse_tool_call=simple_parser,
                workspace=tmp,
                job_dir=job_dir,
            )
            run_id = started["job"]["run_id"]
            failed = wait_for_job(job_dir, run_id, timeout=5)
            self.assertEqual(failed["status"], "error")
            self.assertTrue(any(
                "evidence from web" in str(m.get("content"))
                for m in failed["messages"]
            ))
            resumed_backend = ScriptedBackend(["resumed final answer"])
            resumed = resume_job(
                run_id,
                backend=resumed_backend,
                config={"subagents": {"enabled": True}},
                registry={"web_search": {"fn": lambda v: "r"}},
                enabled={"web_search"},
                execute_tool=lambda name, value: "unused",
                parse_tool_call=simple_parser,
                workspace=tmp,
                job_dir=job_dir,
            )
            self.assertTrue(resumed["ok"], resumed)
            job = wait_for_job(job_dir, run_id, timeout=5)
            self.assertEqual(job["status"], "completed", job)
            self.assertEqual(job["result"], "resumed final answer")
            self.assertEqual(job["resume_count"], 1)
            self.assertTrue(any(
                "Subagent tool result for web_search" in str(m.get("content"))
                for m in resumed_backend.seen[0]
            ))
            # Completed jobs cannot be resumed again.
            again = resume_job(
                run_id,
                backend=resumed_backend,
                workspace=tmp,
                job_dir=job_dir,
            )
            self.assertFalse(again["ok"])
            self.assertIn("already completed", again["error"])

    def test_resume_pending_jobs_scans_queued_jobs(self):
        with tempfile.TemporaryDirectory() as tmp:
            job_dir = Path(tmp) / "jobs"
            job_dir.mkdir(parents=True)
            run_id = "sub_abcdef123456"
            (job_dir / f"{run_id}.json").write_text(
                json.dumps(
                    {
                        "run_id": run_id,
                        "spec": "researcher | pending task",
                        "role": "researcher",
                        "task": "pending task",
                        "status": "running",
                        "messages": [],
                        "tool_calls": [],
                        "steering": [],
                        "resume_count": 0,
                    }
                ),
                encoding="utf-8",
            )
            backend = ScriptedBackend(["recovered pending job"])
            result = resume_pending_jobs(
                backend=backend,
                config={"subagents": {"enabled": True}},
                registry={"web_search": {"fn": lambda v: "r"}},
                enabled={"web_search"},
                execute_tool=lambda n, v: "r",
                parse_tool_call=simple_parser,
                workspace=tmp,
                job_dir=job_dir,
            )
            self.assertEqual(result["started"], [run_id])
            job = wait_for_job(job_dir, run_id, timeout=5)
            self.assertEqual(job["status"], "completed", job)
            self.assertEqual(job["result"], "recovered pending job")
            self.assertEqual(job["resume_count"], 1)

    def test_subagents_command_background_flow(self):
        with tempfile.TemporaryDirectory() as tmp:
            backend = ScriptedBackend(["background via command"])
            tools = FakeTools(tmp, backend)
            config = {
                "subagents": {
                    "enabled": True,
                    "roles": {"analyst": {"description": "Custom", "tools": ["web_search"]}},
                }
            }
            roles = subagents_command("roles", tools=tools, config=config)
            self.assertIn("analyst", roles)
            started = subagents_command(
                "start analyst | inspect data",
                tools=tools,
                config=config,
                job_dir=str(Path(tmp) / "jobs"),
            )
            self.assertIn("Started background subagent sub_", started)
            run_id = re.search(r"sub_[a-z0-9]+", started).group(0)
            job = wait_for_job(Path(tmp) / "jobs", run_id, timeout=5)
            self.assertEqual(job["status"], "completed")
            status = subagents_command(
                f"status {run_id}", tools=tools, config=config, job_dir=str(Path(tmp) / "jobs")
            )
            self.assertIn("background via command", status)
            listing = subagents_command(
                "jobs", tools=tools, config=config, job_dir=str(Path(tmp) / "jobs")
            )
            self.assertIn(run_id, listing)
            steer = subagents_command(
                f"steer {run_id} | too late",
                tools=tools,
                config=config,
                job_dir=str(Path(tmp) / "jobs"),
            )
            self.assertIn("Steer failed", steer)
            self.assertEqual(
                default_job_dir(tmp).resolve(),
                (Path(tmp) / "run" / "subagent_jobs").resolve(),
            )


if __name__ == "__main__":
    unittest.main()
