import hashlib
import json
import queue
import tempfile
import threading
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import requests

from grid_api import GridAPIServer, ThreadStore
from grid_core.main_runs import MainRunManager, new_run_record
from grid_dna import DnaStore
from grid_agent import Tools
from grid_permissions import PermissionPolicy


class FakeBackend:
    type = "fake"
    model = "fake-model"
    base_url = "http://fake"
    last_usage = {"input": 4, "output": 6}


class GatedOrchestrator:
    def __init__(self):
        self.backend = FakeBackend()
        self.started = threading.Event()
        self.release = threading.Event()
        self.prompts = []

    def process(self, prompt, stream=True, stream_cb=None):
        self.prompts.append(prompt)
        first = "first-chunk-" + ("x" * 70)
        if callable(stream_cb):
            stream_cb(first)
        self.started.set()
        self.release.wait(timeout=5)
        if callable(stream_cb):
            stream_cb("second")
        return first + "second"


class SteerOrchestrator:
    def __init__(self):
        self.backend = FakeBackend()
        self.started = threading.Event()
        self.release = threading.Event()
        self.steered = []
        self.checkpoints = []

    def process(
        self,
        prompt,
        stream=True,
        stream_cb=None,
        steer_provider=None,
        checkpoint=None,
        resume_state=None,
    ):
        self.started.set()
        self.release.wait(timeout=5)
        texts = list(steer_provider() or []) if callable(steer_provider) else []
        self.steered.extend(str(text) for text in texts)
        if callable(checkpoint):
            checkpoint(
                {
                    "messages": [{"role": "user", "content": prompt}],
                    "tool_chain": [["demo", "x", "ok"]],
                    "turn": 1,
                    "pending_calls": [],
                    "native": False,
                }
            )
        if callable(stream_cb):
            stream_cb("steered")
        return "ack:" + ",".join(self.steered)


class CancelOrchestrator:
    def __init__(self):
        self.backend = FakeBackend()
        self.started = threading.Event()

    def process(self, prompt, stream=True, stream_cb=None):
        self.started.set()
        token = getattr(Tools, "cancel_token", None)
        for _ in range(200):
            if token is not None and token.is_set():
                return "[Cancelled by user]"
            time.sleep(0.01)
        return "never cancelled"


class ResumeOrchestrator:
    def __init__(self):
        self.backend = FakeBackend()
        self.seen_resume = []
        self.lock = threading.Lock()

    def process(
        self,
        prompt,
        stream=True,
        stream_cb=None,
        steer_provider=None,
        checkpoint=None,
        resume_state=None,
    ):
        if isinstance(resume_state, dict):
            with self.lock:
                self.seen_resume.append(resume_state)
        if callable(stream_cb):
            stream_cb("resumed answer")
        return "resumed answer"


class ApprovalOrchestrator:
    def __init__(self, tool_name):
        self.backend = FakeBackend()
        self.tool_name = tool_name
        self.calls = 0

    def process(self, prompt, stream=True, stream_cb=None):
        self.calls += 1
        if callable(stream_cb):
            stream_cb("checking ")
        result = Tools.safe_execute(self.tool_name, "payload")
        if callable(stream_cb):
            stream_cb("done")
        return f"tool result: {result}"


def iter_sse_events(response):
    for raw in response.iter_lines(chunk_size=1, decode_unicode=True):
        if not raw:
            continue
        if isinstance(raw, bytes):
            raw = raw.decode("utf-8", "replace")
        line = raw.strip()
        if not line.startswith("data:"):
            continue
        data = line[5:].strip()
        if not data:
            continue
        try:
            event = json.loads(data)
        except json.JSONDecodeError:
            continue
        if isinstance(event, dict):
            yield event
            if event.get("type") in ("RUN_FINISHED", "RUN_ERROR"):
                break


def sse_events(response):
    return list(iter_sse_events(response))


class MainRunAPITests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.server = None
        self.base = ""

    def tearDown(self):
        if self.server is not None:
            self.server.stop()
        self.tmp.cleanup()

    def start_server(self, orchestrator, permissions=None, runs_dir=None):
        config = {
            "permissions": permissions or {"mode": "read_only"},
            "scheduler": {"enabled": False},
            "api": {},
        }
        if runs_dir is not None:
            config["api"]["runs_dir"] = str(runs_dir)
        self.server = GridAPIServer(
            orchestrator,
            config=config,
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
        return self.server

    def wait_run(self, run_id, predicate, timeout=6.0):
        deadline = time.time() + timeout
        last = {}
        while time.time() < deadline:
            response = requests.get(
                f"{self.base}/agent/runs/{run_id}",
                headers=self.headers,
                timeout=5,
            )
            if response.status_code == 200:
                last = response.json().get("run") or {}
                if predicate(last):
                    return last
            time.sleep(0.03)
        self.fail(f"run condition not met: {last}")

    def test_disconnect_replays_and_resumes_without_duplicate_run(self):
        orch = GatedOrchestrator()
        self.start_server(orch)
        payload = {
            "threadId": "thr_resume",
            "runId": "run_resume",
            "displayPrompt": "stream task",
            "messages": [
                {"id": "m1", "role": "user", "content": "stream task"}
            ],
        }
        first_events = []
        with requests.post(
            f"{self.base}/agent",
            json=payload,
            headers=self.headers,
            stream=True,
            timeout=10,
        ) as response:
            self.assertEqual(response.status_code, 200)
            self.assertTrue(orch.started.wait(4))
            # Read the initial event(s) then simulate the client going away.
            for raw in response.iter_lines(chunk_size=1, decode_unicode=True):
                if not raw or not raw.startswith("data: "):
                    continue
                event = json.loads(raw[len("data: "):])
                first_events.append(event)
                if event.get("type") == "TEXT_MESSAGE_CONTENT":
                    break
        self.assertTrue(first_events)
        self.assertTrue(orch.started.is_set())
        changed = requests.post(
            f"{self.base}/agent/steer",
            json={"runId": "run_resume", "text": "keep working"},
            headers=self.headers,
            timeout=5,
        )
        self.assertEqual(changed.status_code, 200)
        orch.release.set()
        run = self.wait_run(
            "run_resume", lambda item: item.get("status") == "completed"
        )
        self.assertEqual(run.get("status"), "completed")
        self.assertEqual(orch.prompts, ["stream task"])
        last_seq = max(int(event.get("seq") or 0) for event in first_events)
        replay = requests.post(
            f"{self.base}/agent/resume",
            json={"runId": "run_resume", "after": last_seq},
            headers=self.headers,
            stream=True,
            timeout=10,
        )
        replay_events = sse_events(replay)
        replay.close()
        self.assertEqual(replay_events[-1]["type"], "RUN_FINISHED")
        content = "".join(
            str(event.get("delta") or "")
            for event in replay_events
            if event.get("type") == "TEXT_MESSAGE_CONTENT"
        )
        self.assertEqual(content, "second")
        self.assertTrue(all(int(event.get("seq") or 0) > last_seq for event in replay_events))
        # The same run ID is idempotent: no second orchestration.
        with requests.post(
            f"{self.base}/agent",
            json=payload,
            headers=self.headers,
            stream=True,
            timeout=10,
        ) as duplicate:
            duplicate_events = sse_events(duplicate)
        self.assertEqual(duplicate_events[-1]["type"], "RUN_FINISHED")
        self.assertEqual(orch.prompts, ["stream task"])
        detail = requests.get(
            f"{self.base}/threads/thr_resume",
            headers=self.headers,
            timeout=5,
        ).json()
        expected = "first-chunk-" + ("x" * 70) + "second"
        self.assertEqual(detail["thread"]["messages"][-1]["role"], "assistant")
        self.assertEqual(detail["thread"]["messages"][-1]["content"], expected)

    def test_resume_without_run_id_uses_latest_thread_run(self):
        orch = SteerOrchestrator()
        self.start_server(orch)
        with requests.post(
            f"{self.base}/agent",
            json={
                "threadId": "thr_latest",
                "runId": "run_latest",
                "messages": [{"id": "m1", "role": "user", "content": "hi"}],
            },
            headers=self.headers,
            stream=True,
            timeout=10,
        ) as response:
            self.assertTrue(orch.started.wait(4))
            orch.release.set()
            events = sse_events(response)
        self.assertEqual(events[-1]["type"], "RUN_FINISHED")
        replay = requests.post(
            f"{self.base}/agent/resume",
            json={"threadId": "thr_latest", "after": 0},
            headers=self.headers,
            stream=True,
            timeout=10,
        )
        replay_events = sse_events(replay)
        replay.close()
        self.assertIn("RUN_FINISHED", [e["type"] for e in replay_events])

    def test_resume_accepts_agui_body_and_query_after(self):
        orch = SteerOrchestrator()
        self.start_server(orch)
        with requests.post(
            f"{self.base}/agent",
            json={
                "threadId": "thr_agui",
                "runId": "run_agui",
                "messages": [{"id": "m1", "role": "user", "content": "hi"}],
            },
            headers=self.headers,
            stream=True,
            timeout=10,
        ) as response:
            self.assertTrue(orch.started.wait(4))
            orch.release.set()
            events = sse_events(response)
        self.assertEqual(events[-1]["type"], "RUN_FINISHED")
        resumed = requests.post(
            f"{self.base}/agent/resume?after=2",
            json={
                "threadId": "thr_agui",
                "runId": "run_agui",
                "messages": [],
            },
            headers=self.headers,
            stream=True,
            timeout=10,
        )
        resumed_events = sse_events(resumed)
        resumed.close()
        self.assertEqual(resumed_events[0]["type"], "RUN_STARTED")
        self.assertEqual(resumed_events[0]["runId"], "run_agui")
        self.assertEqual(resumed_events[-1]["type"], "RUN_FINISHED")

    def test_steer_mid_run_and_checkpoint_are_persisted(self):
        orch = SteerOrchestrator()
        self.start_server(orch)
        collected = []

        def read_stream():
            with requests.post(
                f"{self.base}/agent",
                json={
                    "threadId": "thr_steer",
                    "runId": "run_steer",
                    "messages": [
                        {"id": "m1", "role": "user", "content": "start"}
                    ],
                },
                headers=self.headers,
                stream=True,
                timeout=15,
            ) as response:
                collected.extend(sse_events(response))

        worker = threading.Thread(target=read_stream, daemon=True)
        worker.start()
        self.assertTrue(orch.started.wait(4))
        queued = requests.post(
            f"{self.base}/agent/steer",
            json={"runId": "run_steer", "text": "focus on tests"},
            headers=self.headers,
            timeout=5,
        )
        self.assertEqual(queued.status_code, 200)
        self.assertTrue(queued.json()["ok"])
        self.assertEqual(queued.json()["queued"], "focus on tests")
        orch.release.set()
        worker.join(timeout=8)
        self.assertFalse(worker.is_alive())
        types = [event.get("type") for event in collected]
        self.assertIn("RUN_FINISHED", types)
        customs = [
            event.get("name")
            for event in collected
            if event.get("type") == "CUSTOM"
        ]
        self.assertIn("grid.steer_queued", customs)
        self.assertIn("grid.steer_applied", customs)
        self.assertEqual(orch.steered, ["focus on tests"])
        stored = self.server.main_runs.store.get("run_steer")
        self.assertEqual(stored["status"], "completed")
        self.assertEqual(stored["result"], "ack:focus on tests")
        self.assertIsNotNone(stored["checkpoint"])
        self.assertEqual(stored["checkpoint"]["turn"], 1)
        self.assertEqual(stored["checkpoint"]["pending_calls"], [])
        after_terminal = requests.post(
            f"{self.base}/agent/steer",
            json={"runId": "run_steer", "text": "too late"},
            headers=self.headers,
            timeout=5,
        )
        self.assertEqual(after_terminal.status_code, 409)

    def test_live_approval_streams_to_multiple_clients(self):
        tool_name = "_main_run_approval_demo"
        Tools._reg(
            tool_name,
            lambda value: f"approved:{value}",
            "test approval tool",
            "value",
        )
        try:
            orch = ApprovalOrchestrator(tool_name)
            self.start_server(orch, permissions={"mode": "ask"})
            primary = []
            attached = []

            def primary_reader():
                with requests.post(
                    f"{self.base}/agent",
                    json={
                        "threadId": "thr_approval",
                        "runId": "run_approval",
                        "messages": [
                            {"id": "m1", "role": "user", "content": "run tool"}
                        ],
                    },
                    headers=self.headers,
                    stream=True,
                    timeout=15,
                ) as response:
                    primary.extend(sse_events(response))

            primary_thread = threading.Thread(target=primary_reader, daemon=True)
            primary_thread.start()
            run = self.wait_run(
                "run_approval",
                lambda item: item.get("status") == "waiting_approval"
                and bool(item.get("pending_approvals")),
            )
            approval_id = run["pending_approvals"][0]["approvalId"]

            def attached_reader():
                replay = requests.post(
                    f"{self.base}/agent/resume",
                    json={"runId": "run_approval", "after": 0},
                    headers=self.headers,
                    stream=True,
                    timeout=15,
                )
                attached.extend(iter_sse_events(replay))
                replay.close()

            attached_thread = threading.Thread(target=attached_reader, daemon=True)
            attached_thread.start()
            deadline = time.time() + 8
            while time.time() < deadline and not any(
                event.get("name") == "grid.approval_required"
                for event in attached
            ):
                time.sleep(0.03)
            self.assertTrue(
                any(
                    event.get("name") == "grid.approval_required"
                    for event in attached
                )
            )
            decided = requests.post(
                f"{self.base}/approvals/{approval_id}",
                json={"decision": "approve"},
                headers=self.headers,
                timeout=5,
            )
            self.assertEqual(decided.status_code, 200)
            self.assertEqual(decided.json()["runId"], "run_approval")
            primary_thread.join(timeout=8)
            attached_thread.join(timeout=8)
            self.assertFalse(primary_thread.is_alive())
            self.assertFalse(attached_thread.is_alive())
            for events in (primary, attached):
                names = [
                    event.get("name")
                    for event in events
                    if event.get("type") == "CUSTOM"
                ]
                self.assertIn("grid.approval_required", names)
                self.assertIn("grid.approval_resolved", names)
                self.assertEqual(events[-1].get("type"), "RUN_FINISHED")
            self.assertEqual(orch.calls, 1)
            run = self.wait_run(
                "run_approval", lambda item: item.get("status") == "completed"
            )
            self.assertIn("approved:payload", run["result"])
            duplicate = requests.post(
                f"{self.base}/approvals/{approval_id}",
                json={"decision": "deny"},
                headers=self.headers,
                timeout=5,
            )
            self.assertEqual(duplicate.status_code, 200)
            self.assertTrue(duplicate.json()["duplicate"])
        finally:
            Tools.registry.pop(tool_name, None)
            Tools.enabled.discard(tool_name)
            Tools.SCHEMA = Tools._build_schema()

    def test_cancel_endpoint_stops_run_and_stream(self):
        orch = CancelOrchestrator()
        self.start_server(orch)
        collected = []

        def reader():
            with requests.post(
                f"{self.base}/agent",
                json={
                    "threadId": "thr_cancel",
                    "runId": "run_cancel",
                    "messages": [
                        {"id": "m1", "role": "user", "content": "slow"}
                    ],
                },
                headers=self.headers,
                stream=True,
                timeout=15,
            ) as response:
                collected.extend(sse_events(response))

        worker = threading.Thread(target=reader, daemon=True)
        worker.start()
        self.assertTrue(orch.started.wait(4))
        cancelled = requests.post(
            f"{self.base}/agent/cancel",
            json={"runId": "run_cancel"},
            headers=self.headers,
            timeout=5,
        )
        self.assertEqual(cancelled.status_code, 202)
        self.assertTrue(cancelled.json()["cancelled"])
        worker.join(timeout=8)
        self.assertFalse(worker.is_alive())
        self.assertEqual(collected[-1]["type"], "RUN_FINISHED")
        self.assertEqual(collected[-1]["outcome"]["type"], "cancelled")
        run = self.wait_run(
            "run_cancel", lambda item: item.get("status") == "cancelled"
        )
        self.assertEqual(run["status"], "cancelled")

    def test_waiting_approval_run_resumes_after_restart(self):
        runs_dir = self.root / "durable_runs"
        orch = ResumeOrchestrator()
        self.start_server(orch, runs_dir=runs_dir)
        # Stop this first server before seeding the persisted run.
        self.server.stop()
        self.server = None
        record = new_run_record(
            run_id="run_restart",
            thread_id="thr_restart",
            prompt="continue after restart",
            incoming=[
                {
                    "id": "m1",
                    "role": "user",
                    "content": "continue after restart",
                }
            ],
        )
        record["status"] = "waiting_approval"
        record["active_approval"] = "apr_restart"
        record["checkpoint"] = {
            "messages": [
                {"role": "system", "content": "system"},
                {"role": "user", "content": "continue after restart"},
            ],
            "tool_chain": [],
            "turn": 0,
            "pending_calls": [],
            "native": False,
        }
        record["approvals"] = {
            "apr_restart": {
                "approval_id": "apr_restart",
                "tool": "delete_file",
                "input_hash": hashlib.sha256(b"x").hexdigest(),
                "input": "x",
                "risk": "dangerous",
                "status": "pending",
                "decision": "",
                "always": False,
                "created_at": time.time(),
                "resolved_at": 0.0,
                "consumed": False,
            }
        }
        self.server = GridAPIServer(
            orch,
            config={
                "permissions": {"mode": "ask"},
                "scheduler": {"enabled": False},
                "api": {"runs_dir": str(runs_dir)},
            },
            token="test-token",
            host="127.0.0.1",
            port=0,
            thread_store=ThreadStore(self.root / "threads.json"),
            dna_store=DnaStore(self.root / "dna"),
            enable_dna_wake=False,
            refs_dir=self.root / "rea",
        )
        self.server.main_runs.store.create(record)
        self.assertTrue(self.server.start())
        self.base = f"http://127.0.0.1:{self.server.port}/api/v1"
        # Starting the host must not duplicate a pending approval prompt.
        time.sleep(0.1)
        run = self.wait_run(
            "run_restart", lambda item: item.get("status") == "waiting_approval"
        )
        self.assertEqual(run["status"], "waiting_approval")
        decided = requests.post(
            f"{self.base}/approvals/apr_restart",
            json={"decision": "approve"},
            headers=self.headers,
            timeout=5,
        )
        self.assertEqual(decided.status_code, 200)
        self.assertEqual(decided.json()["runId"], "run_restart")
        run = self.wait_run(
            "run_restart", lambda item: item.get("status") == "completed"
        )
        self.assertEqual(run["result"], "resumed answer")
        self.assertTrue(orch.seen_resume)
        self.assertEqual(run["resume_count"], 1)
        stored = self.server.main_runs.store.get("run_restart")
        self.assertEqual(stored["status"], "completed")
        custom_names = [
            event.get("name")
            for event in stored["events"]
            if event.get("type") == "CUSTOM"
        ]
        self.assertIn("grid.approval_resolved", custom_names)
        self.assertIn("grid.run_resumed", custom_names)

    def test_runs_list_filters_active(self):
        orch = SteerOrchestrator()
        self.start_server(orch)
        collected = []

        def reader():
            with requests.post(
                f"{self.base}/agent",
                json={
                    "threadId": "thr_active",
                    "runId": "run_active",
                    "messages": [
                        {"id": "m1", "role": "user", "content": "active"}
                    ],
                },
                headers=self.headers,
                stream=True,
                timeout=15,
            ) as response:
                collected.extend(sse_events(response))

        worker = threading.Thread(target=reader, daemon=True)
        worker.start()
        self.assertTrue(orch.started.wait(4))
        active = requests.get(
            f"{self.base}/agent/runs?active=1",
            headers=self.headers,
            timeout=5,
        ).json()
        self.assertEqual([item["runId"] for item in active["runs"]], ["run_active"])
        by_thread = requests.get(
            f"{self.base}/agent/runs?threadId=thr_active",
            headers=self.headers,
            timeout=5,
        ).json()
        self.assertEqual(by_thread["runs"][0]["displayPrompt"], "active")
        orch.release.set()
        worker.join(timeout=8)


class MainRunManagerTests(unittest.TestCase):
    def test_store_and_steering_limit(self):
        with tempfile.TemporaryDirectory() as tmp:
            dir_path = Path(tmp) / "runs"
            started = []

            def runner(run_id, cancel_event, resume):
                started.append((run_id, resume))

            manager = MainRunManager(dir_path, runner)
            record = new_run_record(
                run_id="run_manager",
                thread_id="thr_manager",
                prompt="hello",
            )
            manager.create_run(record)
            code, payload = manager.steer("run_manager", "queue me")
            self.assertEqual(code, 200)
            self.assertEqual(payload["pending"], 1)
            consumed = manager.consume_steering("run_manager")
            self.assertEqual(consumed, ["queue me"])
            code, payload = manager.steer("run_manager", "")
            self.assertEqual(code, 400)
            code, payload = manager.steer("run_manager", "x" * 4001)
            self.assertEqual(code, 400)
            self.assertFalse(manager.steer("missing", "x")[1].get("ok"))


class OrchestratorDurabilityTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.tool_name = "_main_run_echo_tool"
        self._saved_policy = Tools.policy
        Tools.policy = PermissionPolicy(
            {"mode": "auto", "auto_approve": [self.tool_name]}
        )
        Tools._reg(
            self.tool_name,
            lambda value: f"echo:{value}",
            "test echo",
            "value",
        )
        from grid_core.memory import Memory

        self.memory = Memory(Path(self.tmp.name) / "memory.md")

    def tearDown(self):
        Tools.policy = self._saved_policy
        Tools.registry.pop(self.tool_name, None)
        Tools.enabled.discard(self.tool_name)
        Tools.SCHEMA = Tools._build_schema()
        self.tmp.cleanup()

    def _make_backend(self):
        tool_name = self.tool_name

        class Backend:
            type = "fake"
            model = "fake-model"
            num_ctx = 8192

            def __init__(self):
                self.calls = 0
                self.messages = []

            def chat(self, messages, temperature=0.1):
                self.calls += 1
                self.messages.append([dict(m) for m in messages])
                if self.calls == 1:
                    return f"TOOL_CALL: {tool_name}\nINPUT: first"
                return "final answer"

        return Backend()

    def test_steering_is_applied_between_turns_and_checkpoints_saved(self):
        from grid_orchestrator import GridOrchestrator

        backend = self._make_backend()
        orchestrator = GridOrchestrator(backend, self.memory)
        tool_ran = {"value": False}
        original = Tools.registry[self.tool_name]["fn"]

        def tool_fn(value):
            tool_ran["value"] = True
            return f"echo:{value}"

        Tools.registry[self.tool_name]["fn"] = tool_fn
        steered = {"done": False}

        def steer_provider():
            if tool_ran["value"] and not steered["done"]:
                steered["done"] = True
                return ["focus on the tests"]
            return []

        checkpoints = []
        with mock.patch(
            "grid_orchestrator.load_config", return_value={}
        ), mock.patch.object(
            GridOrchestrator, "NO_OFFLOAD", frozenset(), create=True
        ):
            result = orchestrator.process(
                "run the tool",
                stream=False,
                steer_provider=steer_provider,
                checkpoint=checkpoints.append,
            )
        Tools.registry[self.tool_name]["fn"] = original
        self.assertEqual(result, "final answer")
        self.assertTrue(tool_ran["value"])
        self.assertGreaterEqual(len(backend.messages), 2)
        second_messages = backend.messages[1]
        self.assertTrue(
            any(
                "[Steering update while you were working]" in str(m.get("content"))
                and "focus on the tests" in str(m.get("content"))
                for m in second_messages
            )
        )
        self.assertTrue(checkpoints)
        self.assertTrue(
            any(
                checkpoint.get("pending_calls")
                for checkpoint in checkpoints
            )
        )

    def test_resume_state_continues_pending_tool_call(self):
        from grid_orchestrator import GridOrchestrator

        first_backend = self._make_backend()
        first = GridOrchestrator(first_backend, self.memory)
        checkpoints = []
        with mock.patch(
            "grid_orchestrator.load_config", return_value={}
        ), mock.patch.object(
            GridOrchestrator, "NO_OFFLOAD", frozenset(), create=True
        ):
            first.process(
                "run the tool",
                stream=False,
                checkpoint=checkpoints.append,
            )
        pending_checkpoint = next(
            item for item in checkpoints if item.get("pending_calls")
        )
        self.assertEqual(pending_checkpoint["pending_calls"][0]["text_input"], "first")

        calls = []

        class ResumeBackend:
            type = "fake"
            model = "fake-model"
            num_ctx = 8192

            def __init__(self):
                self.calls = 0
                self.messages = []

            def chat(self, messages, temperature=0.1):
                self.calls += 1
                self.messages.append([dict(m) for m in messages])
                return "resumed final"

        resume_backend = ResumeBackend()
        second = GridOrchestrator(resume_backend, self.memory)
        original = Tools.registry[self.tool_name]["fn"]
        Tools.registry[self.tool_name]["fn"] = (
            lambda value: calls.append(value) or f"echo:{value}"
        )
        resumed_checkpoints = []
        try:
            with mock.patch(
                "grid_orchestrator.load_config", return_value={}
            ), mock.patch.object(
                GridOrchestrator, "NO_OFFLOAD", frozenset(), create=True
            ):
                result = second.process(
                    "run the tool",
                    stream=False,
                    checkpoint=resumed_checkpoints.append,
                    resume_state=pending_checkpoint,
                )
        finally:
            Tools.registry[self.tool_name]["fn"] = original
        self.assertEqual(result, "resumed final")
        self.assertEqual(calls, ["first"])
        self.assertEqual(resume_backend.calls, 1)
        # The tool result was already present before the next model turn.
        self.assertTrue(
            any(
                "echo:first" in str(message.get("content"))
                for message in resume_backend.messages[0]
            )
        )
        self.assertTrue(resumed_checkpoints)


if __name__ == "__main__":
    unittest.main()
