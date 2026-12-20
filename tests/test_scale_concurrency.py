import concurrent.futures
import json
import os
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

import requests

import grid_api
import grid_agent
from grid_api import GridAPIServer, ThreadStore
from grid_core import provider_presets
from grid_core.api_commands import CommandHandlersMixin
from grid_core.api_data import DataEndpointsMixin
from grid_core.api_dna import DnaEndpointsMixin
from grid_core.api_ops import GatewayOpsMixin
from grid_core.api_stores import PairingManager, SSEStream, ThreadStore as StoreImpl
from grid_core.errors import error_log_path, note_swallowed
from grid_db import GridDB
from grid_dna import DnaStore


class FakeBackend:
    type = "ollama"
    model = "fake-model"
    base_url = "http://fake-ollama"


class FakeOrchestrator:
    def __init__(self):
        self.backend = FakeBackend()

    def process(self, prompt, stream=True, stream_cb=None):
        if stream and callable(stream_cb):
            stream_cb(f"echo: {prompt}")
        return f"echo: {prompt}"


class StoreConcurrencyTests(unittest.TestCase):
    def test_thread_store_concurrent_puts_and_reads(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "threads.json"
            store = ThreadStore(path)

            def writer(worker):
                for index in range(25):
                    thread_id = f"thr-{worker}-{index}"
                    store.put(
                        thread_id,
                        [
                            {"role": "user", "content": f"Question {worker}-{index}"},
                            {"role": "assistant", "content": "Answer"},
                        ],
                    )
                    self.assertIsNotNone(store.get(thread_id))

            def reader():
                for _ in range(80):
                    summaries = store.summaries()
                    self.assertIsInstance(summaries, list)

            with concurrent.futures.ThreadPoolExecutor(max_workers=10) as pool:
                futures = [pool.submit(writer, worker) for worker in range(8)]
                futures += [pool.submit(reader) for _ in range(2)]
                for future in futures:
                    future.result()

            summaries = store.summaries()
            self.assertEqual(len(summaries), 200)
            self.assertEqual({row["message_count"] for row in summaries}, {2})
            data = json.loads(path.read_text(encoding="utf-8"))
            self.assertEqual(len(data["threads"]), 200)

    def test_pairing_manager_races_stay_one_time_and_rate_limited(self):
        manager = PairingManager(ttl=60, max_attempts=5)

        def bad_attempt(_):
            return manager.validate("000000" if manager.status()["code"] != "000000" else "111111", "10.0.0.1")[2]

        with concurrent.futures.ThreadPoolExecutor(max_workers=16) as pool:
            statuses = list(pool.map(bad_attempt, range(24)))
        self.assertEqual(statuses.count(401), 5)
        self.assertEqual(statuses.count(429), 19)

        fresh = PairingManager(ttl=60, max_attempts=5)
        code = fresh.status()["code"]

        def race(_):
            return fresh.validate(code, f"10.0.0.{_}")[0]

        with concurrent.futures.ThreadPoolExecutor(max_workers=12) as pool:
            outcomes = list(pool.map(race, range(12)))
        self.assertEqual(outcomes.count(True), 1)

    def test_sse_stream_concurrent_sends_are_atomic(self):
        class Sink:
            def __init__(self):
                self.data = []
                self.lock = threading.Lock()

            def write(self, chunk):
                with self.lock:
                    self.data.append(chunk)
                return len(chunk)

            def flush(self):
                return None

        sink = Sink()
        stream = SSEStream(sink)
        try:
            def send_worker(worker):
                for index in range(20):
                    ok = stream.send({"type": "TEXT_MESSAGE_CONTENT", "worker": worker, "index": index})
                    self.assertTrue(ok)

            with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
                list(pool.map(send_worker, range(8)))
        finally:
            stream.close()
        text = b"".join(sink.data).decode("utf-8")
        blocks = [block for block in text.split("\n\n") if block.startswith("data: ")]
        self.assertEqual(len(blocks), 160)
        for block in blocks:
            payload = json.loads(block[len("data: "):])
            self.assertEqual(payload["type"], "TEXT_MESSAGE_CONTENT")


class DatabaseConcurrencyTests(unittest.TestCase):
    def test_concurrent_memory_writes_and_searches(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = GridDB(str(Path(tmp) / "concurrent.duckdb"))
            try:
                def writer(worker):
                    for index in range(20):
                        db.add_memory_atom(
                            f"Worker {worker} project fact number {index}",
                            f"worker {worker} fact {index}",
                            index + 1,
                            project=f"p{worker % 3}",
                        )

                def searcher(worker):
                    for _ in range(30):
                        rows = db.search_memory_rows(f"Worker {worker % 8} fact", 5, project=f"p{worker % 3}")
                        self.assertIsInstance(rows, list)

                with concurrent.futures.ThreadPoolExecutor(max_workers=10) as pool:
                    futures = [pool.submit(writer, worker) for worker in range(8)]
                    futures += [pool.submit(searcher, worker) for worker in range(2)]
                    for future in futures:
                        future.result()
                self.assertEqual(len(db.list_memory_items()), 160)
                self.assertGreaterEqual(len(db.search_memory_rows("Worker 3 fact", 10)), 1)
            finally:
                db.close()


class ApiConcurrencyTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.server = GridAPIServer(
            FakeOrchestrator(),
            config={
                "permissions": {"mode": "read_only"},
                "dna": {
                    "token_file": str(root / "dna_token"),
                    "max_turns_per_room": 5,
                    "token_budget_per_room": 100_000,
                },
            },
            token="test-token",
            host="127.0.0.1",
            port=0,
            thread_store=ThreadStore(root / "threads.json"),
            dna_store=DnaStore(root / "dna"),
            enable_dna_wake=False,
            refs_dir=root / "rea",
        )
        self.assertTrue(self.server.start())
        self.base = f"http://127.0.0.1:{self.server.port}/api/v1"
        self.headers = {"Authorization": "Bearer test-token"}

    def tearDown(self):
        self.server.stop()
        self.tmp.cleanup()

    def test_parallel_http_requests_and_streaming_runs(self):
        def getter(path):
            response = requests.get(self.base + path, headers=self.headers, timeout=10)
            self.assertEqual(response.status_code, 200)
            return response

        with concurrent.futures.ThreadPoolExecutor(max_workers=12) as pool:
            futures = []
            for index in range(20):
                futures.append(pool.submit(getter, "/health"))
                futures.append(pool.submit(getter, "/commands"))
                futures.append(pool.submit(getter, "/threads"))
            for future in futures:
                future.result()

        def run_stream(index):
            events = []
            with requests.post(
                f"{self.base}/agent",
                json={"threadId": f"scale-thread-{index}", "runId": f"scale-run-{index}", "messages": [{"id": f"m{index}", "role": "user", "content": f"hello {index}"}]},
                headers=self.headers,
                stream=True,
                timeout=20,
            ) as response:
                self.assertEqual(response.status_code, 200)
                for line in response.iter_lines(decode_unicode=True):
                    if not line or not line.startswith("data: "):
                        continue
                    event = json.loads(line[len("data: "):])
                    events.append(event)
                    if event.get("type") in ("RUN_FINISHED", "RUN_ERROR"):
                        break
            text = "".join(
                str(event.get("delta") or event.get("content") or "")
                for event in events
                if event.get("type") == "TEXT_MESSAGE_CONTENT"
            )
            self.assertIn(f"echo: hello {index}", text)
            self.assertEqual(events[-1].get("type"), "RUN_FINISHED")
            return events

        with concurrent.futures.ThreadPoolExecutor(max_workers=6) as pool:
            results = list(pool.map(run_stream, range(6)))
        self.assertEqual(len(results), 6)


class RefactorHealthTests(unittest.TestCase):
    def test_provider_presets_and_api_stores_live_in_shared_modules(self):
        self.assertIs(grid_api.PROVIDERS, provider_presets.PROVIDERS)
        self.assertIs(grid_api.API_KEY_FIELDS, provider_presets.API_KEY_FIELDS)
        self.assertIs(grid_agent.OPENAI_PROVIDER_KEY_FIELDS, provider_presets.OPENAI_PROVIDER_KEY_FIELDS)
        self.assertIs(ThreadStore, StoreImpl)
        self.assertEqual(StoreImpl.__module__, "grid_core.api_stores")
        self.assertTrue(issubclass(grid_api.GridAPIServer, CommandHandlersMixin))
        self.assertTrue(issubclass(grid_api.GridAPIServer, DataEndpointsMixin))
        self.assertTrue(issubclass(grid_api.GridAPIServer, GatewayOpsMixin))
        self.assertTrue(issubclass(grid_api.GridAPIServer, DnaEndpointsMixin))
        self.assertEqual(CommandHandlersMixin.__module__, "grid_core.api_commands")
        self.assertEqual(DataEndpointsMixin.__module__, "grid_core.api_data")
        import grid_core.slash_metadata as slash_metadata

        self.assertIs(grid_agent.SLASH_COMMANDS, slash_metadata.SLASH_COMMANDS)
        self.assertIs(grid_agent._slash_completion_pairs, slash_metadata._slash_completion_pairs)

    def test_swallowed_exceptions_are_recorded_with_location(self):
        with tempfile.TemporaryDirectory() as tmp:
            log_path = Path(tmp) / "errors.log"
            with mock.patch.dict(os.environ, {"GRID_ERROR_LOG": str(log_path)}):
                try:
                    raise ValueError("background failure detail")
                except ValueError as exc:
                    note_swallowed(exc, "test-context")
            text = log_path.read_text(encoding="utf-8")
        self.assertIn("ValueError: background failure detail", text)
        self.assertIn("[test-context]", text)
        self.assertIn("test_swallowed_exceptions_are_recorded_with_location", text)


if __name__ == "__main__":
    unittest.main()
