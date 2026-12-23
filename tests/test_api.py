import base64
import json
import socket
import tempfile
import threading
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import requests

import grid_agent
from grid_api import DiscoveryResponder, GridAPIServer, PairingManager, ThreadStore
from grid_dna import DnaStore
from grid_agent import Tools
from grid_db import GridDB


class FakeBackend:
    type = "ollama"
    model = "fake-model"
    base_url = "http://fake-ollama"

    @staticmethod
    def fetch_models(backend_type, base_url):
        return ["fake-model", "other-model"]

    def chat(self, messages, temperature=0.3):
        self.last_messages = messages
        return "room answer"


class FakeOrchestrator:
    def __init__(self):
        self.backend = FakeBackend()
        self.prompts = []

    def process(self, prompt, stream=True, stream_cb=None):
        self.prompts.append(prompt)
        return f"echo: {prompt}"


class APITestCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.refs = self.root / "rea"
        self.orch = FakeOrchestrator()
        self.server = GridAPIServer(
            self.orch,
            config={
                "permissions": {"mode": "read_only"},
                "api": {"canvas_file": str(self.root / "canvas.json")},
                "dna": {
                    "token_file": str(self.root / "dna_token"),
                    "max_turns_per_room": 5,
                    "token_budget_per_room": 100_000,
                },
            },
            token="test-token",
            host="127.0.0.1",
            port=0,
            thread_store=ThreadStore(self.root / "threads.json"),
            dna_store=DnaStore(self.root / "dna"),
            enable_dna_wake=False,
            refs_dir=self.refs,
        )
        self.assertTrue(self.server.start())
        self.base = f"http://127.0.0.1:{self.server.port}/api/v1"
        self.headers = {"Authorization": "Bearer test-token"}
        self.dna_token = (self.root / "dna_token").read_text(
            encoding="utf-8"
        ).strip()
        self.dna_headers = {"Authorization": f"Bearer {self.dna_token}"}

    def tearDown(self):
        self.server.stop()
        self.tmp.cleanup()

    def _events(self, payload):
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

    def test_requires_bearer_token(self):
        self.assertEqual(requests.get(f"{self.base}/health").status_code, 401)
        self.assertEqual(
            requests.get(
                f"{self.base}/health", headers={"Authorization": "Bearer wrong"}
            ).status_code,
            401,
        )
        self.assertEqual(
            requests.get(f"{self.base}/health", headers=self.headers).status_code, 200
        )
        self.assertEqual(
            requests.post(
                f"{self.base}/command", json={"command": "/plan"}, timeout=5
            ).status_code,
            401,
        )

    def test_health_reports_protocol(self):
        payload = requests.get(f"{self.base}/health", headers=self.headers).json()
        self.assertTrue(payload["ok"])
        self.assertEqual(payload["protocol"], "1.0")
        self.assertEqual(payload["model"], "fake-model")

    def test_dna_room_roundtrip(self):
        created = requests.post(
            f"{self.base}/dna/rooms",
            json={"title": "DNA test"},
            headers=self.headers,
            timeout=5,
        )
        self.assertEqual(created.status_code, 200)
        room_id = created.json()["room"]["id"]

        sent = requests.post(
            f"{self.base}/dna/rooms/{room_id}/messages",
            json={
                "sender": "opencode",
                "kind": "chat",
                "content": "hello from opencode",
            },
            headers=self.headers,
            timeout=5,
        )
        self.assertEqual(sent.status_code, 200)
        self.assertEqual(sent.json()["message"]["id"], 1)

        fetched = requests.get(
            f"{self.base}/dna/rooms/{room_id}",
            headers=self.headers,
            timeout=5,
        ).json()
        self.assertEqual(fetched["room"]["title"], "DNA test")
        self.assertEqual(len(fetched["messages"]), 1)
        self.assertEqual(fetched["messages"][0]["content"], "hello from opencode")

        after = requests.get(
            f"{self.base}/dna/rooms/{room_id}?after=1",
            headers=self.headers,
            timeout=5,
        ).json()
        self.assertEqual(after["messages"], [])

        status = requests.post(
            f"{self.base}/dna/rooms/{room_id}/status",
            json={"status": "testing", "generation": 2},
            headers=self.headers,
            timeout=5,
        )
        self.assertEqual(status.status_code, 200)
        self.assertEqual(status.json()["room"]["status"], "testing")
        self.assertEqual(status.json()["room"]["generation"], 2)

        bad = requests.post(
            f"{self.base}/dna/rooms/{room_id}/messages",
            json={"sender": "nobody", "kind": "chat", "content": "x"},
            headers=self.headers,
            timeout=5,
        )
        self.assertEqual(bad.status_code, 400)

    def test_dna_token_is_scoped(self):
        dna_rooms = requests.get(
            f"{self.base}/dna/rooms",
            headers=self.dna_headers,
            timeout=5,
        )
        self.assertEqual(dna_rooms.status_code, 200)
        self.assertEqual(
            requests.get(
                f"{self.base}/health",
                headers=self.dna_headers,
                timeout=5,
            ).status_code,
            401,
        )
        self.assertEqual(
            requests.get(
                f"{self.base}/health",
                headers=self.headers,
                timeout=5,
            ).status_code,
            200,
        )

    def test_dna_archive_delete_and_budget(self):
        created = requests.post(
            f"{self.base}/dna/rooms",
            json={"title": "Archive test"},
            headers=self.headers,
            timeout=5,
        ).json()
        room_id = created["room"]["id"]
        self.assertEqual(created["room"]["turn_budget"], 5)

        archived = requests.post(
            f"{self.base}/dna/rooms/{room_id}/archive",
            headers=self.headers,
            timeout=5,
        )
        self.assertEqual(archived.status_code, 200)
        self.assertTrue(archived.json()["room"]["archived"])
        rooms = requests.get(
            f"{self.base}/dna/rooms",
            headers=self.headers,
            timeout=5,
        ).json()["rooms"]
        self.assertNotIn(room_id, [room["id"] for room in rooms])
        rooms = requests.get(
            f"{self.base}/dna/rooms?include_archived=1",
            headers=self.headers,
            timeout=5,
        ).json()["rooms"]
        self.assertIn(room_id, [room["id"] for room in rooms])

        unarchived = requests.post(
            f"{self.base}/dna/rooms/{room_id}/unarchive",
            headers=self.headers,
            timeout=5,
        )
        self.assertEqual(unarchived.status_code, 200)

        self.server.dna.consume_budget(room_id, turns=5)
        blocked = requests.post(
            f"{self.base}/dna/rooms/{room_id}/ask",
            json={"prompt": "budget check"},
            headers=self.headers,
            timeout=5,
        )
        self.assertEqual(blocked.status_code, 429)

        deleted = requests.post(
            f"{self.base}/dna/rooms/{room_id}/delete",
            headers=self.headers,
            timeout=5,
        )
        self.assertEqual(deleted.status_code, 200)
        missing = requests.get(
            f"{self.base}/dna/rooms/{room_id}",
            headers=self.headers,
            timeout=5,
        )
        self.assertEqual(missing.status_code, 404)

    def test_dna_request_changes(self):
        created = requests.post(
            f"{self.base}/dna/rooms",
            json={"title": "Changes test"},
            headers=self.headers,
            timeout=5,
        ).json()
        room_id = created["room"]["id"]
        proposal = {
            "id": "prop-changes",
            "room_id": room_id,
            "status": "proposed",
            "report": {"ok": True, "name": "demo", "kind": "procedure"},
        }
        with mock.patch("grid_api.load_proposal", return_value=proposal), \
                mock.patch("grid_api.save_proposal") as save:
            response = requests.post(
                f"{self.base}/dna/proposals/prop-changes/request-changes",
                json={"notes": "Add an error-path test."},
                headers=self.headers,
                timeout=5,
            )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["status"], "changes_requested")
        self.assertTrue(save.called)
        payload = requests.get(
            f"{self.base}/dna/rooms/{room_id}",
            headers=self.headers,
            timeout=5,
        ).json()
        self.assertEqual(payload["room"]["status"], "changes_requested")
        self.assertEqual(payload["messages"][-1]["kind"], "changes")
        self.assertIn("error-path", payload["messages"][-1]["content"])

    def test_dna_stop_discards_late_reply(self):
        created = requests.post(
            f"{self.base}/dna/rooms",
            json={"title": "Stop test"},
            headers=self.headers,
            timeout=5,
        ).json()
        room_id = created["room"]["id"]

        class BlockingBackend(FakeBackend):
            def __init__(self):
                self.started = threading.Event()
                self.release = threading.Event()

            def chat(self, messages, temperature=0.3):
                self.started.set()
                self.release.wait(5)
                return "late answer"

        blocking = BlockingBackend()
        old_backend = self.orch.backend
        self.orch.backend = blocking
        result = {}
        try:
            thread = threading.Thread(
                target=lambda: result.setdefault(
                    "response",
                    requests.post(
                        f"{self.base}/dna/rooms/{room_id}/ask",
                        json={"prompt": "slow question"},
                        headers=self.headers,
                        timeout=10,
                    ),
                )
            )
            thread.start()
            self.assertTrue(blocking.started.wait(5))
            stopped = requests.post(
                f"{self.base}/dna/rooms/{room_id}/stop",
                headers=self.headers,
                timeout=5,
            )
            self.assertEqual(stopped.status_code, 202)
            self.assertEqual(stopped.json()["status"], "stopping")
            blocking.release.set()
            thread.join(10)
        finally:
            self.orch.backend = old_backend
        deadline = time.time() + 5
        payload = {}
        while time.time() < deadline:
            payload = requests.get(
                f"{self.base}/dna/rooms/{room_id}",
                headers=self.headers,
                timeout=5,
            ).json()
            if payload["room"]["status"] != "stopping":
                break
            time.sleep(0.1)
        self.assertEqual(payload["room"]["status"], "idle")
        contents = [message["content"] for message in payload["messages"]]
        self.assertNotIn("late answer", contents)
        self.assertTrue(
            any("discarded" in content for content in contents)
        )

    def test_dna_sse_initial_and_live_message(self):
        created = requests.post(
            f"{self.base}/dna/rooms",
            json={"title": "SSE test"},
            headers=self.headers,
            timeout=5,
        ).json()
        room_id = created["room"]["id"]

        def push():
            time.sleep(0.5)
            requests.post(
                f"{self.base}/dna/rooms/{room_id}/messages",
                json={"sender": "user", "kind": "chat", "content": "live push"},
                headers=self.headers,
                timeout=5,
            )

        threading.Thread(target=push, daemon=True).start()
        response = requests.get(
            f"{self.base}/dna/rooms/{room_id}/events",
            headers=self.headers,
            stream=True,
            timeout=8,
        )
        try:
            self.assertEqual(response.status_code, 200)
            events = []
            data = []
            deadline = time.time() + 6
            for line in response.iter_lines(decode_unicode=True):
                if time.time() > deadline:
                    break
                if line.startswith("event: "):
                    events.append(line[7:].strip())
                elif line.startswith("data: "):
                    data.append(line[6:])
                    if "live push" in data[-1]:
                        break
            self.assertIn("room", events)
            self.assertTrue(any("live push" in item for item in data))
        finally:
            response.close()

    def test_dna_diff_and_generations(self):
        staging = self.root / "staging" / "prop-diff"
        package = staging / "demo"
        package.mkdir(parents=True)
        (package / "SKILL.md").write_text("# Demo\n", encoding="utf-8")
        proposal = {
            "id": "prop-diff",
            "room_id": "dna-diff",
            "status": "proposed",
            "report": {
                "ok": True,
                "name": "demo",
                "kind": "procedure",
                "package_root": str(package),
                "files": {"demo/SKILL.md": "hash"},
            },
        }
        with mock.patch("grid_api.load_proposal", return_value=proposal), \
                mock.patch("grid_api.proposal_dir", return_value=staging):
            diff = requests.get(
                f"{self.base}/dna/proposals/prop-diff/diff",
                headers=self.headers,
                timeout=5,
            )
        self.assertEqual(diff.status_code, 200)
        self.assertEqual(diff.json()["files"][0]["path"], "demo/SKILL.md")
        self.assertIn("+# Demo", diff.json()["files"][0]["diff"])

        generations = requests.get(
            f"{self.base}/dna/generations",
            headers=self.headers,
            timeout=5,
        )
        self.assertEqual(generations.status_code, 200)
        self.assertIsInstance(generations.json()["generations"], list)


        created = requests.post(
            f"{self.base}/dna/rooms",
            json={"title": "DNA ask"},
            headers=self.headers,
            timeout=5,
        ).json()
        room_id = created["room"]["id"]
        asked = requests.post(
            f"{self.base}/dna/rooms/{room_id}/ask",
            json={"prompt": "What is DNA?"},
            headers=self.headers,
            timeout=5,
        )
        self.assertEqual(asked.status_code, 202)
        self.assertEqual(asked.json()["status"], "thinking")

        answer = None
        payload = {}
        for _ in range(100):
            payload = requests.get(
                f"{self.base}/dna/rooms/{room_id}",
                headers=self.headers,
                timeout=5,
            ).json()
            answer = next(
                (
                    message
                    for message in payload["messages"]
                    if message["sender"] == "grid"
                    and message["kind"] == "answer"
                ),
                None,
            )
            if answer and payload["room"]["status"] == "idle":
                break
            time.sleep(0.05)
        self.assertIsNotNone(answer)
        self.assertEqual(answer["content"], "room answer")
        self.assertEqual(payload["room"]["status"], "idle")

    def test_life_status_endpoint(self):
        class FakeLife:
            def is_paused(self):
                return False

            def status_text(self):
                return "GRID Life - status\n  State: awake"

            def goals_text(self):
                return "Goal: Test goal"

            def diary_text(self, limit=5):
                return "Diary entry"

            def list_goals(self, status="active"):
                return [{"title": "Test goal"}]

        from grid_agent import Tools

        old = Tools.life
        Tools.life = FakeLife()
        try:
            response = requests.get(
                f"{self.base}/life/status",
                headers=self.headers,
                timeout=5,
            )
            self.assertEqual(response.status_code, 200)
            payload = response.json()
            self.assertTrue(payload["ok"])
            self.assertEqual(payload["goal"], "Test goal")
            self.assertIn("events", payload)
        finally:
            Tools.life = old

    def test_dna_gap_posts_and_dedupes(self):
        created = requests.post(
            f"{self.base}/dna/rooms",
            json={"title": "DNA gap"},
            headers=self.headers,
            timeout=5,
        ).json()
        room_id = created["room"]["id"]
        self.server.dna_gap_per_hour = 1
        self.server.dna_gap_per_day = 10
        self.server.dna_gap_cooldown = 300
        body = {
            "task": "Slugify a title",
            "expected": "hello-world",
            "actual": "No matching skill found",
            "tool": "skill_search",
            "attempts": 2,
            "evidence": "room message #3",
            "suggested_help": "A skill for slugifying titles",
            "auto": False,
            "wake": False,
        }
        first = requests.post(
            f"{self.base}/dna/rooms/{room_id}/gap",
            json=body,
            headers=self.headers,
            timeout=5,
        )
        self.assertEqual(first.status_code, 200)
        self.assertTrue(first.json()["ok"])
        self.assertTrue(first.json()["correlation"])

        payload = requests.get(
            f"{self.base}/dna/rooms/{room_id}",
            headers=self.headers,
            timeout=5,
        ).json()
        gap = next(
            message for message in payload["messages"]
            if message["kind"] == "gap"
        )
        self.assertEqual(gap["sender"], "grid")
        self.assertEqual(gap["meta"]["task"], body["task"])
        self.assertTrue(gap["meta"]["complete"])

        duplicate = requests.post(
            f"{self.base}/dna/rooms/{room_id}/gap",
            json=body,
            headers=self.headers,
            timeout=5,
        ).json()
        self.assertIn("duplicate", duplicate.get("skipped", ""))

        different = requests.post(
            f"{self.base}/dna/rooms/{room_id}/gap",
            json={**body, "task": "Slugify another title"},
            headers=self.headers,
            timeout=5,
        ).json()
        self.assertIn("hourly", different.get("skipped", ""))

    def test_dna_gap_marks_incomplete_report(self):
        created = requests.post(
            f"{self.base}/dna/rooms",
            json={"title": "DNA incomplete gap"},
            headers=self.headers,
            timeout=5,
        ).json()
        room_id = created["room"]["id"]
        response = requests.post(
            f"{self.base}/dna/rooms/{room_id}/gap",
            json={
                "task": "Do something vague",
                "auto": False,
                "wake": False,
            },
            headers=self.headers,
            timeout=5,
        )
        self.assertEqual(response.status_code, 200)
        self.assertFalse(response.json()["complete"])
        payload = requests.get(
            f"{self.base}/dna/rooms/{room_id}",
            headers=self.headers,
            timeout=5,
        ).json()
        gap = next(
            message for message in payload["messages"]
            if message["kind"] == "gap"
        )
        self.assertFalse(gap["meta"]["complete"])
        self.assertEqual(gap["meta"]["expected"], "")

    def test_dna_auto_gap_can_be_disabled(self):
        created = requests.post(
            f"{self.base}/dna/rooms",
            json={"title": "DNA gap off"},
            headers=self.headers,
            timeout=5,
        ).json()
        room_id = created["room"]["id"]
        self.server.dna_auto_gaps = False
        skipped = requests.post(
            f"{self.base}/dna/rooms/{room_id}/gap",
            json={
                "task": "Auto gap",
                "expected": "auto",
                "actual": "auto",
                "suggested_help": "auto",
                "auto": True,
                "wake": False,
            },
            headers=self.headers,
            timeout=5,
        ).json()
        self.assertTrue(skipped["ok"])
        self.assertIn("disabled", skipped.get("skipped", ""))

    def test_extract_propose_from_inline_reply(self):
        self.assertEqual(
            GridAPIServer._extract_propose(
                "The gap is real. PROPOSE: disk-space formatter"
            ),
            "disk-space formatter",
        )
        self.assertEqual(
            GridAPIServer._extract_propose("PROPOSE: one-line skill\nmore"),
            "one-line skill",
        )
        self.assertEqual(GridAPIServer._extract_propose("no proposal here"), "")

    def test_gap_proposal_request_includes_context(self):
        gap = {
            "meta": {
                "task": "Check free disk space",
                "expected": "130 GB free",
                "actual": "RAM mixed with disk",
                "tool": "system_info",
                "attempts": 3,
                "evidence": "disk table",
                "suggested_help": "deterministic reporter",
                "complete": True,
            }
        }
        request = GridAPIServer._gap_proposal_request(gap, "disk reporter")
        for text in (
            "Check free disk space",
            "130 GB free",
            "RAM mixed with disk",
            "system_info",
            "3",
            "disk table",
            "deterministic reporter",
            "disk reporter",
        ):
            self.assertIn(text, request)

    def test_dna_wake_trigger_detection(self):
        self.assertTrue(
            GridAPIServer._should_wake_opencode(
                {"sender": "user", "kind": "chat", "content": "@opencode are you here?"}
            )
        )
        self.assertTrue(
            GridAPIServer._should_wake_opencode(
                {"sender": "user", "kind": "chat", "content": "OpenCode, what do you think?"}
            )
        )
        self.assertFalse(
            GridAPIServer._should_wake_opencode(
                {"sender": "opencode", "kind": "answer", "content": "OpenCode here"}
            )
        )
        self.assertFalse(
            GridAPIServer._should_wake_opencode(
                {"sender": "user", "kind": "chat", "content": "hello GRID"}
            )
        )

    def test_parse_opencode_json_reply(self):
        output = (
            '{"type":"step_start","part":{}}\n'
            '{"type":"text","part":{"text":"hello "}}\n'
            '{"type":"text","part":{"text":"world"}}\n'
            '{"type":"step_finish","part":{}}\n'
        )
        self.assertEqual(
            GridAPIServer._parse_opencode_reply(output),
            "hello world",
        )

    def test_parse_opencode_error(self):
        output = (
            '{"type":"error","error":{"type":"provider.free-limit",'
            '"message":"Free usage limit reached"}}\n'
        )
        self.assertEqual(
            GridAPIServer._opencode_error(output),
            "Free usage limit reached",
        )
        self.assertEqual(GridAPIServer._opencode_error("{}"), "")

    def test_tools_endpoint_lists_registry(self):
        payload = requests.get(f"{self.base}/tools", headers=self.headers).json()
        self.assertTrue(payload["ok"])
        self.assertEqual(payload["count"], len(Tools.registry))
        names = {row["name"] for row in payload["tools"]}
        self.assertIn("rea", names)
        self.assertIn("web_search", names)
        social = next(row for row in payload["tools"] if row["name"] == "social")
        subcommands = {item["name"] for item in social["subcommands"]}
        self.assertIn("auto", subcommands)
        self.assertIn("persona", subcommands)
        self.assertIn("history", subcommands)

    def test_local_command_endpoint(self):
        help_payload = requests.post(
            f"{self.base}/command",
            json={"command": "/help"},
            headers=self.headers,
            timeout=5,
        ).json()
        self.assertTrue(help_payload["ok"])
        self.assertIn("/memory", help_payload["output"])

        memory_payload = requests.post(
            f"{self.base}/command",
            json={"command": "/memory status"},
            headers=self.headers,
            timeout=5,
        ).json()
        self.assertTrue(memory_payload["ok"])
        self.assertTrue(memory_payload["output"])

        life_payload = requests.post(
            f"{self.base}/command",
            json={"command": "/life status"},
            headers=self.headers,
            timeout=5,
        ).json()
        self.assertTrue(life_payload["ok"])
        self.assertTrue(life_payload["output"])

        plan_payload = requests.post(
            f"{self.base}/command",
            json={"command": "/plan"},
            headers=self.headers,
            timeout=5,
        ).json()
        self.assertTrue(plan_payload["ok"])
        self.assertTrue(self.orch.plan_mode)
        requests.post(
            f"{self.base}/command",
            json={"command": "/plan"},
            headers=self.headers,
            timeout=5,
        )
        self.assertFalse(self.orch.plan_mode)

    def test_apikey_endpoint_saves_and_clears(self):
        saved = {}
        with mock.patch.object(
            self.server.runtime, "load_config", lambda: {"model": "test"}
        ), mock.patch.object(
            self.server.runtime,
            "save_config",
            lambda update: saved.update(update),
        ):
            response = requests.post(
                f"{self.base}/apikey",
                json={"key": "shodan_api_key", "value": "abcd1234efgh"},
                headers=self.headers,
                timeout=5,
            )
            self.assertEqual(response.status_code, 200)
            payload = response.json()
            self.assertTrue(payload["ok"])
            self.assertTrue(payload["set"])
            self.assertEqual(saved, {"shodan_api_key": "abcd1234efgh"})
            self.assertNotIn("abcd1234efgh", str(payload))

            cleared = requests.post(
                f"{self.base}/apikey",
                json={"key": "shodan_api_key", "value": ""},
                headers=self.headers,
                timeout=5,
            ).json()
            self.assertTrue(cleared["ok"])
            self.assertFalse(cleared["set"])
            self.assertEqual(saved["shodan_api_key"], "")

        unknown = requests.post(
            f"{self.base}/apikey",
            json={"key": "not_a_key", "value": "x"},
            headers=self.headers,
            timeout=5,
        )
        self.assertEqual(unknown.status_code, 400)

    def test_apikeys_endpoint_lists_status_without_secrets(self):
        with mock.patch.object(
            grid_agent,
            "load_config",
            return_value={
                "shodan_api_key": "super-secret-shodan",
                "openai_api_key": "",
            },
        ):
            response = requests.get(
                f"{self.base}/apikeys", headers=self.headers, timeout=5
            )
        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertTrue(payload["ok"])
        rows = {row["key"]: row for row in payload["keys"]}
        self.assertTrue(rows["shodan_api_key"]["set"])
        self.assertFalse(rows["openai_api_key"]["set"])
        self.assertIn("description", rows["openrouter_api_key"])
        self.assertNotIn("super-secret-shodan", response.text)

    def test_local_command_rejects_unknown_and_plain_text(self):
        unknown = requests.post(
            f"{self.base}/command",
            json={"command": "/nope"},
            headers=self.headers,
            timeout=5,
        )
        self.assertEqual(unknown.status_code, 400)
        plain = requests.post(
            f"{self.base}/command",
            json={"command": "hello"},
            headers=self.headers,
            timeout=5,
        )
        self.assertEqual(plain.status_code, 400)

    def test_pb_status_command_reports_manager(self):
        response = requests.post(
            f"{self.base}/command",
            json={"command": "/pb status"},
            headers=self.headers,
            timeout=10,
        )
        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertTrue(payload["ok"])
        self.assertIn("PocketBase", payload["output"])

    def test_shutdown_endpoint_saves_and_signals(self):
        runtime = self.server.runtime
        old = getattr(runtime, "EXPLICIT_SHUTDOWN", False)
        self.addCleanup(setattr, runtime, "EXPLICIT_SHUTDOWN", old)
        response = requests.post(
            f"{self.base}/shutdown", headers=self.headers, timeout=5
        )
        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertTrue(payload["ok"])
        self.assertIn("shutting down", payload["message"])
        self.assertTrue(self.server.shutdown_event.wait(2))
        self.assertTrue(getattr(runtime, "EXPLICIT_SHUTDOWN", False))

    def test_provider_info_and_switch(self):
        info = requests.get(f"{self.base}/provider", headers=self.headers).json()
        self.assertTrue(info["ok"])
        self.assertEqual(len(info["providers"]), 10)
        rows = {row["id"]: row for row in info["providers"]}
        ids = set(rows)
        self.assertEqual(
            ids,
            {
                "ollama", "lm_studio", "magnitude", "openrouter", "openai",
                "gemini", "groq", "deepseek", "xai", "mistral",
            },
        )
        self.assertEqual(
            rows["gemini"]["default_url"],
            "https://generativelanguage.googleapis.com/v1beta/openai",
        )
        self.assertTrue(rows["groq"]["needs_key"])
        self.assertFalse(rows["groq"]["key_set"])
        self.assertEqual(rows["magnitude"]["name"], "Magnitude")
        self.assertFalse(rows["magnitude"]["needs_key"])
        self.assertTrue(rows["magnitude"]["key_optional"])
        self.assertEqual(
            rows["magnitude"]["default_url"],
            "http://127.0.0.1:10100/inference/v1",
        )

        class FakeLLM:
            def __init__(self, backend_type, model, base_url):
                self.type = backend_type
                self.model = model
                self.base_url = base_url

        with mock.patch.object(grid_agent, "HAS_OLLAMA", True), \
                mock.patch.object(grid_agent, "LLMBackend", FakeLLM), \
                mock.patch.object(grid_agent, "save_config") as save:
            response = requests.post(
                f"{self.base}/provider",
                json={
                    "provider": "ollama",
                    "model": "new-model",
                    "base_url": "http://localhost:11434",
                },
                headers=self.headers,
                timeout=5,
            )
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.json()["ok"])
        self.assertEqual(self.orch.backend.type, "ollama")
        self.assertEqual(self.orch.backend.model, "new-model")
        save.assert_called()

    def test_provider_models_endpoint(self):
        class FakeLLM:
            @staticmethod
            def fetch_models(provider, base_url):
                return ["model-a", "model-b"]

        with mock.patch.object(grid_agent, "HAS_OLLAMA", True), \
                mock.patch.object(grid_agent, "LLMBackend", FakeLLM):
            response = requests.post(
                f"{self.base}/provider/models",
                json={"provider": "ollama"},
                headers=self.headers,
                timeout=5,
            )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["models"], ["model-a", "model-b"])

    def test_provider_info_reports_magnitude_key_without_secret(self):
        with mock.patch.object(
            grid_agent,
            "load_config",
            return_value={"magnitude_api_key": "secret-magnitude-token"},
        ):
            response = requests.get(
                f"{self.base}/provider", headers=self.headers, timeout=5
            )
        self.assertEqual(response.status_code, 200)
        rows = {row["id"]: row for row in response.json()["providers"]}
        self.assertTrue(rows["magnitude"]["key_set"])
        self.assertTrue(rows["magnitude"]["key_optional"])
        self.assertNotIn("secret-magnitude-token", response.text)

    def test_magnitude_provider_models_optional_key_and_remote_key(self):
        seen = {}

        class FakeOpenAI:
            def __init__(self, base_url, api_key):
                seen["base_url"] = base_url
                seen["api_key"] = api_key
                self.models = SimpleNamespace(list=self._list)

            def _list(self):
                return [SimpleNamespace(id="local:bonsai-27b-q1_0:abc")]

        saved = {}
        with mock.patch.object(grid_agent, "HAS_OPENAI", True), \
                mock.patch.object(grid_agent, "OpenAI", FakeOpenAI, create=True), \
                mock.patch.object(grid_agent, "load_config", return_value={}), \
                mock.patch.object(
                    grid_agent,
                    "save_config",
                    side_effect=lambda update: saved.update(update),
                ):
            response = requests.post(
                f"{self.base}/provider/models",
                json={"provider": "magnitude"},
                headers=self.headers,
                timeout=5,
            )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.json()["models"], ["local:bonsai-27b-q1_0:abc"]
        )
        self.assertEqual(
            seen,
            {
                "base_url": "http://127.0.0.1:10100/inference/v1",
                "api_key": "magnitude-local",
            },
        )
        self.assertEqual(saved, {})

        saved.clear()
        seen.clear()
        with mock.patch.object(grid_agent, "HAS_OPENAI", True), \
                mock.patch.object(grid_agent, "OpenAI", FakeOpenAI, create=True), \
                mock.patch.object(grid_agent, "load_config", return_value={}), \
                mock.patch.object(
                    grid_agent,
                    "save_config",
                    side_effect=lambda update: saved.update(update),
                ):
            response = requests.post(
                f"{self.base}/provider/models",
                json={
                    "provider": "magnitude",
                    "base_url": "http://10.0.0.5:10100/inference/v1",
                    "api_key": "remote-key",
                },
                headers=self.headers,
                timeout=5,
            )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(seen["base_url"], "http://10.0.0.5:10100/inference/v1")
        self.assertEqual(seen["api_key"], "remote-key")
        self.assertEqual(saved, {"magnitude_api_key": "remote-key"})

    def test_magnitude_provider_models_offline_hint(self):
        class FailingOpenAI:
            def __init__(self, base_url, api_key):
                self.models = SimpleNamespace(list=self._list)

            def _list(self):
                raise RuntimeError("Connection error.")

        with mock.patch.object(grid_agent, "HAS_OPENAI", True), \
                mock.patch.object(grid_agent, "OpenAI", FailingOpenAI, create=True), \
                mock.patch.object(grid_agent, "load_config", return_value={}):
            response = requests.post(
                f"{self.base}/provider/models",
                json={"provider": "magnitude"},
                headers=self.headers,
                timeout=5,
            )
        self.assertEqual(response.status_code, 502)
        error = response.json()["error"]
        self.assertIn("magnitude serve", error)
        self.assertIn("never auto-starts", error)

    def test_provider_switch_magnitude_saves_optional_key(self):
        class FakeLLM:
            def __init__(self, backend_type, model, base_url):
                self.type = backend_type
                self.model = model
                self.base_url = base_url

        with mock.patch.object(grid_agent, "HAS_OPENAI", True), \
                mock.patch.object(grid_agent, "LLMBackend", FakeLLM), \
                mock.patch.object(grid_agent, "load_config", return_value={}), \
                mock.patch.object(grid_agent, "save_config") as save:
            response = requests.post(
                f"{self.base}/provider",
                json={
                    "provider": "magnitude",
                    "model": "local:model-a",
                    "base_url": "http://127.0.0.1:10100/inference/v1",
                    "api_key": "remote-key",
                },
                headers=self.headers,
                timeout=5,
            )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(self.orch.backend.type, "magnitude")
        self.assertEqual(self.orch.backend.model, "local:model-a")
        saved_updates = {}
        for call in save.call_args_list:
            if call.args and isinstance(call.args[0], dict):
                saved_updates.update(call.args[0])
        self.assertEqual(saved_updates.get("magnitude_api_key"), "remote-key")
        self.assertEqual(saved_updates.get("backend_type"), "magnitude")
        self.assertEqual(
            saved_updates.get("base_url"),
            "http://127.0.0.1:10100/inference/v1",
        )

    def test_model_info_and_switch(self):
        info = requests.get(f"{self.base}/model", headers=self.headers).json()
        self.assertEqual(info["model"], "fake-model")
        self.assertIn("other-model", info["models"])
        with mock.patch.object(grid_agent, "save_config") as save:
            response = requests.post(
                f"{self.base}/model",
                json={"model": "other-model"},
                headers=self.headers,
                timeout=5,
            )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(self.orch.backend.model, "other-model")
        save.assert_called_once_with({"model": "other-model"})

    def test_memory_endpoints(self):
        db = GridDB(str(self.root / "memory_api.duckdb"))
        atom_id = db.add_memory_atom(
            "Raxaul airport commissioning target 2029",
            "raxaul airport 2029",
            2,
            source_kind="user",
        )
        recaller = mock.Mock()
        recaller.profile_entries.return_value = []
        recaller.remember.return_value = "Saved to your profile: Raxaul airport 2029"
        config = {"memory": {"semantic": {"provider": "hash", "enabled": True}}}
        try:
            with mock.patch.object(Tools, "db", db), \
                    mock.patch.object(Tools, "recaller", recaller), \
                    mock.patch.object(grid_agent, "load_config", return_value=config):
                info = requests.get(
                    f"{self.base}/memory", headers=self.headers, timeout=5
                ).json()
                self.assertTrue(info["ok"])
                self.assertTrue(any(
                    item["layer"] == "atom" and item["item_id"] == atom_id
                    for item in info["items"]
                ))
                search = requests.get(
                    f"{self.base}/memory/search?q=Raxaul",
                    headers=self.headers,
                    timeout=5,
                ).json()
                self.assertTrue(search["ok"])
                self.assertTrue(search["results"])
                updated = requests.post(
                    f"{self.base}/memory/update",
                    json={"layer": "atom", "item_id": atom_id, "text": "Raxaul airport target 2029"},
                    headers=self.headers,
                    timeout=5,
                )
                self.assertEqual(updated.status_code, 200)
                forgotten = requests.post(
                    f"{self.base}/memory/forget",
                    json={"layer": "atom", "item_id": atom_id},
                    headers=self.headers,
                    timeout=5,
                )
                self.assertEqual(forgotten.status_code, 200)
                self.assertEqual(db.memory_counts()["atoms"], 0)
                self.assertEqual(db.memory_counts()["tombstones"], 1)

                added = requests.post(
                    f"{self.base}/memory/add",
                    json={"text": "Prefers concise answers"},
                    headers=self.headers,
                    timeout=5,
                )
                self.assertEqual(added.status_code, 200)
                self.assertTrue(added.json()["ok"])
                self.assertEqual(added.json()["layer"], "profile")
                recaller.remember.assert_called_with("Prefers concise answers")
                missing = requests.post(
                    f"{self.base}/memory/add",
                    json={"text": "   "},
                    headers=self.headers,
                    timeout=5,
                )
                self.assertEqual(missing.status_code, 400)
        finally:
            db.close()

    def test_canvas_roundtrip_and_sanitization(self):
        empty = requests.get(
            f"{self.base}/canvas", headers=self.headers, timeout=5
        ).json()
        self.assertTrue(empty["ok"])
        self.assertEqual(empty["canvas"]["nodes"], [])

        saved = requests.post(
            f"{self.base}/canvas",
            json={
                "nodes": [
                    {
                        "id": "n1",
                        "type": "note",
                        "x": 12.5,
                        "y": "bad",
                        "title": "Plan",
                        "text": "Canvas note body",
                        "color": "amber",
                        "extra": "dropped",
                    },
                    {
                        "id": "n2",
                        "type": "thread",
                        "x": 320,
                        "y": 80,
                        "title": "Thread card",
                        "ref": "thr-1",
                        "meta": {"messages": 3},
                    },
                    {"id": "bad", "type": "unknown"},
                ],
                "viewport": {"x": 55, "y": 25, "zoom": 9},
            },
            headers=self.headers,
            timeout=5,
        )
        self.assertEqual(saved.status_code, 200)
        canvas = saved.json()["canvas"]
        self.assertEqual(len(canvas["nodes"]), 2)
        note = canvas["nodes"][0]
        self.assertEqual(note["id"], "n1")
        self.assertEqual(note["y"], 0.0)
        self.assertEqual(note["color"], "amber")
        self.assertNotIn("extra", note)
        self.assertEqual(canvas["nodes"][1]["meta"]["messages"], 3)
        self.assertEqual(canvas["viewport"]["zoom"], 2.5)
        self.assertTrue((self.root / "canvas.json").is_file())

        loaded = requests.get(
            f"{self.base}/canvas", headers=self.headers, timeout=5
        ).json()
        self.assertEqual(len(loaded["canvas"]["nodes"]), 2)
        self.assertEqual(loaded["canvas"]["nodes"][1]["ref"], "thr-1")
        self.assertTrue(loaded["canvas"]["updated_at"])

        too_many = requests.post(
            f"{self.base}/canvas",
            json={"nodes": [{"type": "note"} for _ in range(301)]},
            headers=self.headers,
            timeout=5,
        )
        self.assertEqual(too_many.status_code, 400)

    def test_uploads_sanitize_and_classify_files(self):
        payload = b"\x89PNG\r\n\x1a\nfake-image-bytes"
        response = requests.post(
            f"{self.base}/uploads",
            json={
                "name": "../../my photo.png",
                "mime": "image/png",
                "data": base64.b64encode(payload).decode(),
            },
            headers=self.headers,
            timeout=5,
        )
        self.assertEqual(response.status_code, 200)
        info = response.json()["file"]
        self.assertEqual(info["kind"], "image")
        self.assertEqual(info["name"], "my photo.png")
        self.assertIn("my_photo.png", info["stored_name"])
        saved = Path(info["path"])
        self.assertTrue(saved.is_file())
        self.assertEqual(saved.read_bytes(), payload)
        self.assertEqual(saved.parent.resolve(), (self.root / "uploads").resolve())

        invalid = requests.post(
            f"{self.base}/uploads",
            json={"name": "x.txt", "data": "not-base64!!!"},
            headers=self.headers,
            timeout=5,
        )
        self.assertEqual(invalid.status_code, 400)
        missing = requests.post(
            f"{self.base}/uploads",
            json={"name": "x.txt"},
            headers=self.headers,
            timeout=5,
        )
        self.assertEqual(missing.status_code, 400)

    def test_stt_status_and_transcribe(self):
        import grid_core.stt as stt

        status = requests.get(
            f"{self.base}/stt/status", headers=self.headers, timeout=5
        ).json()
        self.assertTrue(status["ok"])
        self.assertIn("available", status)
        self.assertIn("install_hint", status)

        seen = {}

        def fake_transcribe(path, config=None, language=None):
            target = Path(path)
            seen["path"] = target
            seen["exists"] = target.exists()
            seen["bytes"] = target.read_bytes()
            seen["language"] = language
            return {
                "text": "hello from audio",
                "backend": "faster_whisper",
                "model": "base",
                "language": "en",
            }

        with mock.patch.object(stt, "transcribe_audio", side_effect=fake_transcribe):
            response = requests.post(
                f"{self.base}/stt/transcribe",
                json={
                    "audio_base64": base64.b64encode(b"RIFF-fake-audio").decode(),
                    "filename": "dictation.webm",
                    "mime": "audio/webm",
                    "language": "en",
                },
                headers=self.headers,
                timeout=5,
            )
        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertTrue(payload["ok"])
        self.assertEqual(payload["text"], "hello from audio")
        self.assertEqual(payload["backend"], "faster_whisper")
        self.assertTrue(seen["exists"])
        self.assertEqual(seen["bytes"], b"RIFF-fake-audio")
        self.assertEqual(seen["language"], "en")
        self.assertFalse(Path(seen["path"]).exists())

        with mock.patch.object(
            stt,
            "transcribe_audio",
            side_effect=stt.SttError("No local speech-to-text engine is installed."),
        ):
            unavailable = requests.post(
                f"{self.base}/stt/transcribe",
                json={"audio_base64": base64.b64encode(b"audio").decode()},
                headers=self.headers,
                timeout=5,
            )
        self.assertEqual(unavailable.status_code, 503)
        bad = requests.post(
            f"{self.base}/stt/transcribe",
            json={"audio_base64": "not-base64!!!"},
            headers=self.headers,
            timeout=5,
        )
        self.assertEqual(bad.status_code, 400)
        empty = requests.post(
            f"{self.base}/stt/transcribe",
            json={},
            headers=self.headers,
            timeout=5,
        )
        self.assertEqual(empty.status_code, 400)

    def test_meetings_endpoints_local_roundtrip(self):
        transcript = (
            "[00:00] Alice: We decided to ship the beta on Friday.\n"
            "[00:10] Bob: Action: Bob will update the pricing page by 2026-12-24."
        )
        created = requests.post(
            f"{self.base}/meetings",
            json={
                "title": "API launch sync",
                "transcript": transcript,
                "attendees": ["Alice", "Bob"],
                "tags": ["api"],
                "started_at": "2026-12-22T10:00:00",
            },
            headers=self.headers,
            timeout=5,
        )
        self.assertEqual(created.status_code, 200, created.text)
        payload = created.json()
        self.assertTrue(payload["ok"])
        meeting_id = payload["meeting"]["id"]
        self.assertTrue(meeting_id.startswith("mtg-"))
        self.assertEqual(payload["meeting"]["decisions"][0]["timestamp"], "00:00")

        listed = requests.get(
            f"{self.base}/meetings", headers=self.headers, timeout=5
        ).json()
        self.assertTrue(listed["local_only"])
        self.assertIn(meeting_id, [row["id"] for row in listed["meetings"]])
        searched = requests.get(
            f"{self.base}/meetings?q=pricing", headers=self.headers, timeout=5
        ).json()
        self.assertIn(meeting_id, [row["id"] for row in searched["meetings"]])
        detail = requests.get(
            f"{self.base}/meetings/{meeting_id}", headers=self.headers, timeout=5
        ).json()
        self.assertTrue(detail["ok"])
        self.assertIn("## Action items", detail["markdown"])
        self.assertEqual(detail["meeting"]["title"], "API launch sync")

        calendar = requests.post(
            f"{self.base}/meetings/{meeting_id}/calendar",
            json={},
            headers=self.headers,
            timeout=5,
        )
        self.assertEqual(calendar.status_code, 200, calendar.text)
        cal = calendar.json()
        self.assertIn("BEGIN:VCALENDAR", cal["ics"])
        self.assertGreaterEqual(cal["events"], 2)
        self.assertTrue(Path(cal["path"]).is_file())

        missing = requests.get(
            f"{self.base}/meetings/mtg-missing", headers=self.headers, timeout=5
        )
        self.assertEqual(missing.status_code, 404)
        bad = requests.post(
            f"{self.base}/meetings", json={"title": "Empty"}, headers=self.headers, timeout=5
        )
        self.assertEqual(bad.status_code, 400)
        unauthorized = requests.get(f"{self.base}/meetings", timeout=5)
        self.assertEqual(unauthorized.status_code, 401)
        # Slash command route uses the same local store.
        command = requests.post(
            f"{self.base}/command",
            json={"command": "/meeting list"},
            headers=self.headers,
            timeout=5,
        ).json()
        self.assertTrue(command["ok"])
        self.assertIn(meeting_id, command["output"])
        help_response = requests.post(
            f"{self.base}/command",
            json={"command": "/meeting help"},
            headers=self.headers,
            timeout=5,
        ).json()
        self.assertTrue(help_response["ok"])
        self.assertIn("Meeting Notes", help_response["output"])

    def test_pilot_endpoints_and_human_controls(self):
        actions = [
            {"kind": "observe"},
            {"kind": "type_text", "params": {"text": "Submit form"}},
        ]
        created = requests.post(
            f"{self.base}/pilot/sessions",
            json={
                "title": "API pilot",
                "goal": "Observe window and inspect form",
                "actions": actions,
                "dry_run": True,
                "driver": "none",
            },
            headers=self.headers,
            timeout=5,
        )
        self.assertEqual(created.status_code, 200, created.text)
        session = created.json()["session"]
        sid = session["id"]
        self.assertTrue(sid.startswith("pilot-"))
        self.assertTrue(session["dry_run"])
        self.assertTrue(session["actions"][1]["requires_countdown"])
        listed = requests.get(
            f"{self.base}/pilot/sessions", headers=self.headers, timeout=5
        ).json()
        self.assertTrue(listed["local_only"])
        self.assertIn(sid, [row["id"] for row in listed["sessions"]])
        detail = requests.get(
            f"{self.base}/pilot/sessions/{sid}", headers=self.headers, timeout=5
        ).json()
        self.assertTrue(detail["ok"])
        self.assertEqual(detail["id"], sid)

        def action(body):
            return requests.post(
                f"{self.base}/pilot/sessions/{sid}/action",
                json=body,
                headers=self.headers,
                timeout=5,
            )

        preview = action({"action": "preview"})
        self.assertEqual(preview.status_code, 200, preview.text)
        self.assertTrue(preview.json()["no_desktop_access"])
        request = action({"action": "request", "action_id": "a1"})
        self.assertEqual(request.status_code, 200, request.text)
        approval_id = request.json()["id"]
        refused_agent = action(
            {"action": "approve", "approval_id": approval_id, "approver": "agent"}
        )
        self.assertEqual(refused_agent.status_code, 400)
        approved = action(
            {"action": "approve", "approval_id": approval_id, "approver": "user"}
        )
        self.assertEqual(approved.status_code, 200, approved.text)
        self.assertEqual(approved.json()["status"], "approved")
        ran = action({"action": "run"})
        self.assertEqual(ran.status_code, 200, ran.text)
        self.assertTrue(ran.json()["dry_run"])
        self.assertEqual(len(ran.json()["executed"]), 2)
        paused = action({"action": "pause"})
        self.assertEqual(paused.status_code, 200)
        self.assertEqual(paused.json()["session"]["status"], "paused")
        resumed = action({"action": "resume"})
        self.assertEqual(resumed.status_code, 200)
        self.assertFalse(resumed.json()["session"]["paused"])
        audit = requests.get(
            f"{self.base}/pilot/sessions/{sid}/audit", headers=self.headers, timeout=5
        ).json()
        self.assertTrue(audit["ok"])
        self.assertTrue(any(e["event"] == "approval_approved" for e in audit["events"]))
        stopped = action({"action": "stop", "reason": "test"})
        self.assertEqual(stopped.status_code, 200)
        self.assertTrue(stopped.json()["session"]["stopped"])

        # Live session with no driver fails closed and pauses itself.
        live = requests.post(
            f"{self.base}/pilot/sessions",
            json={
                "title": "Live no driver",
                "actions": [{"kind": "observe"}],
                "dry_run": False,
                "driver": "none",
            },
            headers=self.headers,
            timeout=5,
        ).json()["session"]
        lid = live["id"]
        req = requests.post(
            f"{self.base}/pilot/sessions/{lid}/action",
            json={"action": "request", "action_id": "a1"},
            headers=self.headers,
            timeout=5,
        ).json()
        requests.post(
            f"{self.base}/pilot/sessions/{lid}/action",
            json={"action": "approve", "approval_id": req["id"], "approver": "user"},
            headers=self.headers,
            timeout=5,
        )
        live_run = requests.post(
            f"{self.base}/pilot/sessions/{lid}/action",
            json={"action": "run"},
            headers=self.headers,
            timeout=5,
        ).json()
        self.assertEqual(live_run["executed"][0]["status"], "failed")
        self.assertTrue(live_run["session"]["paused"])

        bad_create = requests.post(
            f"{self.base}/pilot/sessions",
            json={"title": "Bad", "actions": []},
            headers=self.headers,
            timeout=5,
        )
        self.assertEqual(bad_create.status_code, 400)
        missing_approval = action({"action": "approve"})
        self.assertEqual(missing_approval.status_code, 400)
        unknown = action({"action": "bogus"})
        self.assertEqual(unknown.status_code, 400)
        unauthorized = requests.get(f"{self.base}/pilot/sessions", timeout=5)
        self.assertEqual(unauthorized.status_code, 401)

    def test_security_status_is_exposed(self):
        response = requests.get(
            f"{self.base}/security", headers=self.headers, timeout=5
        )
        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertTrue(payload["ok"])
        self.assertEqual(payload["network"]["mode"], "allowlist")
        self.assertEqual(payload["sandbox"]["mode"], "auto")
        self.assertIn("effective_sandbox", payload)
        self.assertIn("trusted_local", payload)

    def test_security_preset_roundtrip(self):
        with mock.patch.object(
            grid_agent, "load_config", return_value={"security": {}}
        ), mock.patch.object(grid_agent, "save_config") as save:
            response = requests.post(
                f"{self.base}/security/preset",
                json={"preset": "trusted_local"},
                headers=self.headers,
                timeout=5,
            )
        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertTrue(payload["trusted_local"])
        self.assertEqual(payload["network"]["mode"], "open")
        self.assertEqual(payload["sandbox"]["mode"], "host")
        save.assert_called_once()
        self.assertEqual(save.call_args.args[0]["security"]["network"]["mode"], "open")

    def test_security_network_allow_deny_remove(self):
        state = {"security": {}}

        def save(update):
            state.update(update)

        with mock.patch.object(
            grid_agent, "load_config", side_effect=lambda: dict(state)
        ), mock.patch.object(grid_agent, "save_config", side_effect=save):
            allowed = requests.post(
                f"{self.base}/security/network",
                json={"action": "allow", "value": "example.com"},
                headers=self.headers,
                timeout=5,
            )
            self.assertEqual(allowed.status_code, 200)
            self.assertIn("example.com", allowed.json()["network"]["allow"])

            denied = requests.post(
                f"{self.base}/security/network",
                json={"action": "deny", "value": "*.ads.example"},
                headers=self.headers,
                timeout=5,
            )
            self.assertEqual(denied.status_code, 200)
            self.assertIn("*.ads.example", denied.json()["network"]["deny"])

            removed = requests.post(
                f"{self.base}/security/network",
                json={"action": "remove", "value": "example.com"},
                headers=self.headers,
                timeout=5,
            )
            self.assertEqual(removed.status_code, 200)
            self.assertNotIn("example.com", removed.json()["network"]["allow"])

            bad = requests.post(
                f"{self.base}/security/network",
                json={"action": "nope", "value": "example.com"},
                headers=self.headers,
                timeout=5,
            )
            self.assertEqual(bad.status_code, 400)

    def test_security_command(self):
        with mock.patch.object(
            grid_agent, "load_config", return_value={"security": {}}
        ), mock.patch.object(grid_agent, "save_config") as save:
            response = requests.post(
                f"{self.base}/command",
                json={"command": "/security trusted_local"},
                headers=self.headers,
                timeout=5,
            )
        self.assertEqual(response.status_code, 200)
        output = response.json()["output"]
        self.assertIn("Trusted local: ON", output)
        save.assert_called_once()

    def test_subagents_endpoint_and_command(self):
        db = GridDB(str(self.root / "subagents_api.duckdb"))
        db.log_subagent_run(
            "sub_apicase",
            "researcher",
            "find two sources",
            "completed",
            [{"tool": "web_search", "ok": True}],
            "Found two sources",
            150,
            0,
        )
        config = {"subagents": {"max_turns": 3}}
        try:
            with mock.patch.object(Tools, "db", db), \
                    mock.patch.object(grid_agent, "load_config", return_value=config):
                info = requests.get(
                    f"{self.base}/subagents", headers=self.headers, timeout=5
                ).json()
                self.assertTrue(info["ok"])
                self.assertTrue(info["enabled"])
                self.assertEqual(info["policy"]["max_turns"], 3)
                self.assertIn(
                    "researcher", [row["name"] for row in info["roles"]]
                )
                self.assertEqual(info["counts"]["total"], 1)
                self.assertEqual(info["runs"][0]["id"], "sub_apicase")

                roles_response = requests.post(
                    f"{self.base}/command",
                    json={"command": "/subagents roles"},
                    headers=self.headers,
                    timeout=5,
                )
                self.assertEqual(roles_response.status_code, 200)
                self.assertIn("researcher", roles_response.json()["output"])

                history_response = requests.post(
                    f"{self.base}/command",
                    json={"command": "/subagents history"},
                    headers=self.headers,
                    timeout=5,
                )
                self.assertEqual(history_response.status_code, 200)
                history = history_response.json()["output"]
                self.assertIn("sub_apicase", history)
                self.assertIn("Found two sources", history)

                blocked = requests.post(
                    f"{self.base}/tools/run",
                    json={"name": "subagent", "input": "coder | fix the tests"},
                    headers=self.headers,
                    timeout=5,
                )
                self.assertEqual(blocked.status_code, 409)
                self.assertTrue(blocked.json()["approval_required"])
                self.assertEqual(blocked.json()["risk"], "dangerous")
        finally:
            db.close()

    def test_browser_endpoint_and_command(self):
        config = {
            "browser": {"timeout_seconds": 12},
            "security": {
                "network": {
                    "mode": "allowlist",
                    "allow": ["localhost"],
                    "deny": [],
                    "allow_loopback": True,
                    "allow_private": True,
                }
            },
        }
        with mock.patch.object(grid_agent, "load_config", return_value=config):
            info = requests.get(
                f"{self.base}/browser", headers=self.headers, timeout=5
            ).json()
            self.assertTrue(info["ok"])
            self.assertTrue(info["enabled"])
            self.assertEqual(info["policy"]["timeout_seconds"], 12)
            self.assertIn("playwright_installed", info)
            self.assertIn("system_browser", info)
            self.assertFalse(info["session_active"])

            install = requests.post(
                f"{self.base}/command",
                json={"command": "/browser install"},
                headers=self.headers,
                timeout=5,
            )
            self.assertEqual(install.status_code, 200)
            self.assertIn("pip install playwright", install.json()["output"])

            blocked = requests.post(
                f"{self.base}/command",
                json={"command": "/browser open https://example.com"},
                headers=self.headers,
                timeout=5,
            )
            self.assertEqual(blocked.status_code, 200)
            self.assertIn(
                "Blocked by security.network",
                blocked.json()["output"],
            )

            approval = requests.post(
                f"{self.base}/tools/run",
                json={"name": "browser", "input": "open https://example.com"},
                headers=self.headers,
                timeout=5,
            )
            self.assertEqual(approval.status_code, 409)
            self.assertTrue(approval.json()["approval_required"])

    def test_voice_endpoint_and_command(self):
        manager = mock.Mock()
        manager.is_speaking.return_value = False
        manager.list_voices.return_value = (
            [
                {
                    "name": "Microsoft Zira Desktop",
                    "culture": "en-US",
                    "gender": "Female",
                    "age": "Adult",
                }
            ],
            "",
        )
        manager.speak.return_value = "Speaking with Microsoft Zira Desktop (sapi)."
        engine_info = {
            "engine": "sapi",
            "requested": "auto",
            "available": True,
            "executable": "powershell.exe",
            "reason": "",
        }
        config = {"voice": {"voice": "Microsoft Zira Desktop", "auto_speak": False}}
        saved = []
        with mock.patch("grid_core.voice.get_voice_manager", return_value=manager), \
                mock.patch("grid_core.voice.detect_engine", return_value=engine_info), \
                mock.patch.object(grid_agent, "load_config", return_value=config), \
                mock.patch.object(
                    grid_agent, "save_config",
                    side_effect=lambda update: saved.append(update),
                ):
            info = requests.get(
                f"{self.base}/voice", headers=self.headers, timeout=5
            ).json()
            self.assertTrue(info["ok"])
            self.assertTrue(info["enabled"])
            self.assertEqual(info["engine"], "sapi")
            self.assertEqual(
                info["voices"][0]["name"], "Microsoft Zira Desktop"
            )

            voices = requests.post(
                f"{self.base}/command",
                json={"command": "/voice voices"},
                headers=self.headers,
                timeout=5,
            )
            self.assertEqual(voices.status_code, 200)
            self.assertIn("Microsoft Zira Desktop", voices.json()["output"])

            spoken = requests.post(
                f"{self.base}/command",
                json={"command": "/voice speak Hello there"},
                headers=self.headers,
                timeout=5,
            )
            self.assertEqual(spoken.status_code, 200)
            self.assertIn("Speaking", spoken.json()["output"])
            manager.speak.assert_called_with(
                "Hello there", config, mock.ANY
            )

            auto = requests.post(
                f"{self.base}/command",
                json={"command": "/voice auto on"},
                headers=self.headers,
                timeout=5,
            )
            self.assertEqual(auto.status_code, 200)
            self.assertIn("enabled", auto.json()["output"])
            self.assertEqual(
                saved,
                [{"voice": {
                    "voice": "Microsoft Zira Desktop",
                    "auto_speak": True,
                }}],
            )

            approval = requests.post(
                f"{self.base}/tools/run",
                json={"name": "voice", "input": "speak hello"},
                headers=self.headers,
                timeout=5,
            )
            self.assertEqual(approval.status_code, 409)
            self.assertTrue(approval.json()["approval_required"])
            self.assertEqual(approval.json()["risk"], "local_write")

    def test_tools_info_includes_input_description(self):
        saved = Tools.registry.get("api_echo")
        Tools.registry["api_echo"] = {
            "fn": lambda text: f"api:{text}",
            "desc": "test tool",
            "input_desc": "text to echo",
        }
        try:
            response = requests.get(
                f"{self.base}/tools", headers=self.headers, timeout=5
            )
            self.assertEqual(response.status_code, 200)
            row = next(
                item for item in response.json()["tools"]
                if item["name"] == "api_echo"
            )
            self.assertEqual(row["input_desc"], "text to echo")
        finally:
            if saved is None:
                Tools.registry.pop("api_echo", None)
            else:
                Tools.registry["api_echo"] = saved

    def test_tools_run_requires_approval_for_non_read_tools(self):
        saved_registry = dict(Tools.registry)
        saved_enabled = set(Tools.enabled)
        Tools.registry["api_echo"] = {
            "fn": lambda text: f"api:{text}",
            "desc": "test tool",
            "input_desc": "input",
        }
        Tools.enabled.add("api_echo")
        try:
            blocked = requests.post(
                f"{self.base}/tools/run",
                json={"name": "api_echo", "input": "hello"},
                headers=self.headers,
                timeout=5,
            )
            self.assertEqual(blocked.status_code, 409)
            self.assertTrue(blocked.json()["approval_required"])
            allowed = requests.post(
                f"{self.base}/tools/run",
                json={"name": "api_echo", "input": "hello", "approve": True},
                headers=self.headers,
                timeout=5,
            )
            self.assertEqual(allowed.status_code, 200)
            self.assertEqual(allowed.json()["result"], "api:hello")
        finally:
            Tools.registry.clear()
            Tools.registry.update(saved_registry)
            Tools.enabled.clear()
            Tools.enabled.update(saved_enabled)

    def test_always_approval_is_remembered(self):
        class Stream:
            def send(self, _event):
                return True

        callback = self.server._approval_callback(Stream())
        result = {}

        def ask_once():
            result["value"] = callback("delete_file", "C:/tmp/x", "dangerous")

        thread = threading.Thread(target=ask_once, daemon=True)
        thread.start()
        for _ in range(100):
            if self.server._approvals:
                break
            time.sleep(0.01)
        self.assertTrue(self.server._approvals)
        approval_id = next(iter(self.server._approvals))
        code, payload = self.server._handle_approval(
            approval_id, {"decision": "always"}
        )
        self.assertEqual(code, 200)
        self.assertEqual(payload["decision"], "always")
        thread.join(timeout=2)
        self.assertEqual(result.get("value"), "yes")
        self.assertIn("delete_file", self.server._tool_always)
        self.assertEqual(
            callback("delete_file", "C:/tmp/y", "dangerous"), "yes"
        )

    def test_run_stream_emits_incremental_text(self):
        original = self.orch.process

        def process(prompt, stream=True, stream_cb=None):
            for chunk in ("A" * 70, "B" * 20, "C" * 20):
                if stream_cb is not None:
                    stream_cb(chunk)
            return "A" * 70 + "B" * 20 + "C" * 20

        self.orch.process = process
        try:
            events = self._events(
                {
                    "threadId": "thr_stream",
                    "runId": "run_stream",
                    "messages": [{"id": "m1", "role": "user", "content": "stream"}],
                }
            )
        finally:
            self.orch.process = original
        chunks = [
            event["delta"]
            for event in events
            if event["type"] == "TEXT_MESSAGE_CONTENT"
        ]
        self.assertGreaterEqual(len(chunks), 2)
        self.assertEqual("".join(chunks), "A" * 70 + "B" * 20 + "C" * 20)
        self.assertIn("TEXT_MESSAGE_END", [event["type"] for event in events])

    def test_run_stream_follows_agui_shape(self):
        events = self._events(
            {
                "threadId": "thr_test",
                "runId": "run_test",
                "messages": [{"id": "m1", "role": "user", "content": "hello"}],
            }
        )
        types = [event["type"] for event in events]
        self.assertEqual(types[0], "RUN_STARTED")
        self.assertEqual(events[0]["threadId"], "thr_test")
        self.assertEqual(events[0]["runId"], "run_test")
        self.assertEqual(events[0]["protocolVersion"], "1.0")
        self.assertIn("STEP_STARTED", types)
        self.assertIn("TEXT_MESSAGE_START", types)
        self.assertIn("TEXT_MESSAGE_CONTENT", types)
        self.assertIn("TEXT_MESSAGE_END", types)
        self.assertIn("STEP_FINISHED", types)
        self.assertEqual(types[-1], "RUN_FINISHED")
        self.assertEqual(events[-1]["outcome"], {"type": "success"})
        content = next(
            event["delta"]
            for event in events
            if event["type"] == "TEXT_MESSAGE_CONTENT"
        )
        self.assertEqual(content, "echo: hello")
        for event in events:
            self.assertIn("timestamp", event)
        stats = next(event for event in events if event.get("name") == "grid.stats")
        self.assertGreater(stats["value"]["totalTokens"], 0)
        self.assertGreaterEqual(stats["value"]["durationMs"], 0)
        self.assertEqual(stats["value"]["model"], "fake-model")
        self.assertEqual(self.orch.prompts, ["hello"])

    def test_threads_are_persisted(self):
        self._events(
            {
                "threadId": "thr_persist",
                "messages": [{"id": "m1", "role": "user", "content": "remember this"}],
            }
        )
        listing = requests.get(f"{self.base}/threads", headers=self.headers).json()
        self.assertEqual(listing["threads"][0]["id"], "thr_persist")
        detail = requests.get(
            f"{self.base}/threads/thr_persist", headers=self.headers
        ).json()
        self.assertEqual(detail["thread"]["messages"][-1]["role"], "assistant")
        self.assertIn("remember this", detail["thread"]["messages"][-1]["content"])
        self._events(
            {
                "threadId": "thr_persist",
                "messages": [{"id": "m2", "role": "user", "content": "second turn"}],
            }
        )
        detail = requests.get(
            f"{self.base}/threads/thr_persist", headers=self.headers
        ).json()
        messages = detail["thread"]["messages"]
        self.assertEqual(len(messages), 4)
        self.assertEqual(messages[0]["content"], "remember this")
        self.assertEqual(messages[2]["content"], "second turn")

    def test_clear_threads_only_clears_threads(self):
        self._events(
            {
                "threadId": "thr_clear",
                "messages": [{"id": "m1", "role": "user", "content": "temporary"}],
            }
        )
        before = requests.get(f"{self.base}/threads", headers=self.headers).json()
        self.assertEqual(len(before["threads"]), 1)
        response = requests.post(
            f"{self.base}/threads/clear", headers=self.headers, timeout=5
        )
        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertTrue(payload["ok"])
        self.assertEqual(payload["cleared"], 1)
        after = requests.get(f"{self.base}/threads", headers=self.headers).json()
        self.assertEqual(after["threads"], [])

    def test_delete_thread_only_deletes_target_chat(self):
        self.server.threads.put(
            "thr_keep", [{"role": "user", "content": "keep me"}]
        )
        self.server.threads.put(
            "thr_del", [{"role": "user", "content": "delete me"}]
        )
        missing = requests.delete(
            f"{self.base}/threads/thr_missing",
            headers=self.headers,
            timeout=5,
        )
        self.assertEqual(missing.status_code, 404)
        unauth = requests.delete(
            f"{self.base}/threads/thr_del", timeout=5
        )
        self.assertEqual(unauth.status_code, 401)
        response = requests.delete(
            f"{self.base}/threads/thr_del",
            headers=self.headers,
            timeout=5,
        )
        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertTrue(payload["ok"])
        self.assertEqual(payload["deleted"], "thr_del")
        self.assertIn("Memory", payload["message"])
        rows = requests.get(
            f"{self.base}/threads", headers=self.headers, timeout=5
        ).json()["threads"]
        self.assertEqual([row["id"] for row in rows], ["thr_keep"])
        self.assertEqual(
            requests.get(
                f"{self.base}/threads/thr_del",
                headers=self.headers,
                timeout=5,
            ).status_code,
            404,
        )
        self.assertEqual(
            requests.delete(
                f"{self.base}/threads/thr_del",
                headers=self.headers,
                timeout=5,
            ).status_code,
            404,
        )
        self.assertIsNotNone(self.server.threads.get("thr_keep"))

    def test_tools_run_missing_dependency_requires_package_approval(self):
        original_config = self.server.config
        self.server.config = {
            **original_config,
            "permissions": {"mode": "ask"},
        }
        missing = [("youtube_transcript_api", "youtube-transcript-api")]
        try:
            with mock.patch(
                "grid_core.deps.missing_tool_packages", return_value=missing
            ):
                blocked = requests.post(
                    f"{self.base}/tools/run",
                    json={
                        "name": "youtube_transcript",
                        "input": "https://youtu.be/dQw4w9WgXcQ",
                    },
                    headers=self.headers,
                    timeout=5,
                )
            self.assertEqual(blocked.status_code, 409)
            body = blocked.json()
            self.assertTrue(body["approval_required"])
            self.assertEqual(body["package"], "youtube-transcript-api")
            self.assertIn("installs Python package", body["risk"])

            def fake_execute(name, tool_input):
                allowed, _reason = Tools.current_policy().allow_package_install(
                    "youtube-transcript-api"
                )
                return "package-approved" if allowed else "package-denied"

            with mock.patch(
                "grid_core.deps.missing_tool_packages", return_value=missing
            ), mock.patch.object(Tools, "execute", side_effect=fake_execute):
                allowed = requests.post(
                    f"{self.base}/tools/run",
                    json={
                        "name": "youtube_transcript",
                        "input": "https://youtu.be/dQw4w9WgXcQ",
                        "approve": True,
                    },
                    headers=self.headers,
                    timeout=5,
                )
            self.assertEqual(allowed.status_code, 200)
            self.assertEqual(allowed.json()["result"], "package-approved")
        finally:
            self.server.config = original_config

    def test_tool_result_is_not_duplicated_as_text(self):
        saved_registry = dict(Tools.registry)
        saved_enabled = set(Tools.enabled)
        Tools.registry["fake_echo"] = {
            "fn": lambda text: "tool-output",
            "desc": "test tool",
            "input_desc": "input",
        }
        Tools.enabled.add("fake_echo")
        original = self.orch.process

        def process(prompt, stream=True, stream_cb=None):
            result = Tools.execute("fake_echo", "x")
            return f"[Tool: fake_echo]\n{result}"

        self.orch.process = process
        try:
            events = self._events(
                {
                    "threadId": "thr_tool",
                    "messages": [{"id": "m1", "role": "user", "content": "run fake"}],
                }
            )
        finally:
            self.orch.process = original
            Tools.registry.clear()
            Tools.registry.update(saved_registry)
            Tools.enabled.clear()
            Tools.enabled.update(saved_enabled)
        types = [event["type"] for event in events]
        self.assertIn("TOOL_CALL_RESULT", types)
        self.assertNotIn("TEXT_MESSAGE_CONTENT", types)
        ui_events = [
            event
            for event in events
            if event.get("type") == "CUSTOM" and event.get("name") == "grid.ui"
        ]
        self.assertTrue(ui_events)
        self.assertEqual(ui_events[0]["value"]["root"]["type"], "card")
        detail = requests.get(
            f"{self.base}/threads/thr_tool", headers=self.headers
        ).json()
        messages = detail["thread"]["messages"]
        self.assertEqual([message["role"] for message in messages], ["user", "tool", "assistant"])
        self.assertEqual(messages[1]["name"], "fake_echo")
        self.assertEqual(messages[1]["args"], "x")
        self.assertEqual(messages[1]["content"], "tool-output")
        self.assertEqual(messages[1]["ui"]["type"], "card")

    def test_ui_catalog_and_action(self):
        catalog = requests.get(
            f"{self.base}/ui/catalog", headers=self.headers
        ).json()
        self.assertTrue(catalog["ok"])
        self.assertIn("card", catalog["catalog"])
        self.assertIn("table", catalog["catalog"])
        response = requests.post(
            f"{self.base}/ui/action",
            json={"surfaceId": "tool:test", "action": "noop", "payload": {}},
            headers=self.headers,
            timeout=5,
        )
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.json()["ok"])

    def test_rejects_missing_user_message(self):
        response = requests.post(
            f"{self.base}/agent",
            json={"threadId": "thr_x", "messages": []},
            headers=self.headers,
            timeout=5,
        )
        self.assertEqual(response.status_code, 400)
        self.assertIn("user message", response.json()["error"])

    def test_rejects_bad_thread_id(self):
        response = requests.post(
            f"{self.base}/agent",
            json={
                "threadId": "../escape",
                "messages": [{"role": "user", "content": "hello"}],
            },
            headers=self.headers,
            timeout=5,
        )
        self.assertEqual(response.status_code, 400)

    def test_rea_report_listing_and_detail(self):
        directory = self.refs / "example.com-20260101-000000"
        directory.mkdir(parents=True)
        (directory / "manifest.json").write_text(
            json.dumps(
                {
                    "target": "https://example.com",
                    "host": "example.com",
                    "generated_at": "2026-01-01T00:00:00",
                    "backend": "rea",
                    "authorization": "explicit",
                    "counts": {"endpoints": 3},
                }
            ),
            encoding="utf-8",
        )
        (directory / "report.md").write_text("# Teardown\n\nbody", encoding="utf-8")
        (directory / "screenshot.png").write_bytes(b"\x89PNG\r\n")
        listing = requests.get(
            f"{self.base}/rea/reports", headers=self.headers
        ).json()
        self.assertEqual(listing["reports"][0]["id"], directory.name)
        detail = requests.get(
            f"{self.base}/rea/reports/{directory.name}", headers=self.headers
        ).json()
        self.assertIn("# Teardown", detail["report"]["report"])
        shot = requests.get(
            f"{self.base}/rea/reports/{directory.name}/screenshot",
            headers=self.headers,
        )
        self.assertEqual(shot.status_code, 200)
        self.assertEqual(shot.headers["Content-Type"], "image/png")

    def test_rea_report_rejects_traversal(self):
        response = requests.get(
            f"{self.base}/rea/reports/..%2Fsecret", headers=self.headers
        )
        self.assertEqual(response.status_code, 404)

    def test_approval_decision_wakes_waiter(self):
        event = threading.Event()
        self.server._approvals["apr_test"] = {"event": event, "decision": ""}
        code, payload = self.server._handle_approval(
            "apr_test", {"decision": "approve"}
        )
        self.assertEqual(code, 200)
        self.assertTrue(event.is_set())
        self.assertEqual(payload["decision"], "approve")


class ToolEventTests(unittest.TestCase):
    def setUp(self):
        self.events = []
        self._saved_registry = dict(Tools.registry)
        self._saved_enabled = set(Tools.enabled)

    def tearDown(self):
        Tools.registry.clear()
        Tools.registry.update(self._saved_registry)
        Tools.enabled.clear()
        Tools.enabled.update(self._saved_enabled)
        grid_agent.set_event_sink(None)
        grid_agent.set_policy_override(None)

    def _register(self, name, fn):
        Tools.registry[name] = {
            "fn": fn,
            "desc": "test tool",
            "input_desc": "input",
        }
        Tools.enabled.add(name)

    def test_execute_emits_tool_call_and_result(self):
        self._register("fake_echo", lambda text: f"echo: {text}")
        grid_agent.set_event_sink(self.events.append)
        result = Tools.execute("fake_echo", "hello")
        self.assertEqual(result, "echo: hello")
        types = [event["type"] for event in self.events]
        tool_types = [kind for kind in types if kind.startswith("TOOL_CALL")]
        self.assertEqual(
            tool_types[:4],
            [
                "TOOL_CALL_START",
                "TOOL_CALL_ARGS",
                "TOOL_CALL_END",
                "TOOL_CALL_RESULT",
            ],
        )
        self.assertTrue(
            any(
                event.get("type") == "CUSTOM"
                and event.get("name") == "grid.tool"
                for event in self.events
            )
        )
        call_id = self.events[0]["toolCallId"]
        tool_events = [
            event for event in self.events if event["type"].startswith("TOOL_CALL")
        ]
        self.assertTrue(
            all(event.get("toolCallId") == call_id for event in tool_events)
        )
        self.assertTrue(
            any(
                event.get("type") == "CUSTOM" and event.get("name") == "grid.ui"
                for event in self.events
            )
        )
        self.assertEqual(self.events[0]["toolCallName"], "fake_echo")
        result_event = next(
            event
            for event in self.events
            if event.get("type") == "TOOL_CALL_RESULT"
        )
        self.assertEqual(result_event["content"], "echo: hello")

    def test_rea_result_emits_artifact_event(self):
        self._register(
            "rea",
            lambda _text: "REA complete\nReport: refs/rea/example/report.md",
        )
        grid_agent.set_event_sink(self.events.append)
        Tools.execute("rea", "authorized https://example.com")
        artifacts = [
            event
            for event in self.events
            if event.get("type") == "CUSTOM" and event.get("name") == "grid.artifact"
        ]
        self.assertEqual(len(artifacts), 1)
        self.assertEqual(artifacts[0]["name"], "grid.artifact")
        self.assertEqual(
            artifacts[0]["value"]["path"], "refs/rea/example/report.md"
        )

    def test_policy_override_blocks_without_mutating_global_policy(self):
        self._register("fake_echo", lambda text: f"echo: {text}")

        class Deny:
            def allow(self, _name, _input):
                return False, "requires approval"

        grid_agent.set_policy_override(Deny())
        result = Tools.safe_execute("fake_echo", "hello")
        self.assertIn("[Blocked]", result)
        self.assertIsNone(Tools.policy)


class PairingTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.orch = FakeOrchestrator()
        self.server = GridAPIServer(
            self.orch,
            config={"permissions": {"mode": "read_only"}},
            token="test-token",
            host="127.0.0.1",
            port=0,
            thread_store=ThreadStore(self.root / "threads.json"),
            enable_dna_wake=False,
            refs_dir=self.root / "rea",
        )
        self.assertTrue(self.server.start())
        self.base = f"http://127.0.0.1:{self.server.port}/api/v1"
        self.headers = {"Authorization": "Bearer test-token"}

    def tearDown(self):
        self.server.stop()
        self.tmp.cleanup()

    def _wrong_code(self) -> str:
        code = self.server.pairing.status()["code"]
        return "000000" if code != "000000" else "111111"

    def test_pair_endpoint_is_public_but_rate_limited(self):
        response = requests.post(
            f"{self.base}/pair",
            json={"code": self._wrong_code()},
            timeout=5,
        )
        self.assertEqual(response.status_code, 401)

    def test_pair_with_code_returns_token_and_is_one_time(self):
        code = self.server.pairing.status()["code"]
        response = requests.post(f"{self.base}/pair", json={"code": code}, timeout=5)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["token"], "test-token")

        replay = requests.post(f"{self.base}/pair", json={"code": code}, timeout=5)
        self.assertEqual(replay.status_code, 401)

    def test_pair_code_accepts_spaces_and_hyphens(self):
        code = self.server.pairing.status()["code"]
        spaced = f"{code[:3]}-{code[3:]}"
        response = requests.post(f"{self.base}/pair", json={"code": spaced}, timeout=5)
        self.assertEqual(response.status_code, 200)

    def test_pair_code_endpoint_requires_auth(self):
        self.assertEqual(
            requests.get(f"{self.base}/pair/code", timeout=5).status_code,
            401,
        )
        response = requests.get(f"{self.base}/pair/code", headers=self.headers, timeout=5)
        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertEqual(len(payload["code"]), 6)
        self.assertIn(str(self.server.port), payload["url"])

    def test_rotate_endpoint_requires_auth(self):
        self.assertEqual(
            requests.post(f"{self.base}/pair/rotate", timeout=5).status_code,
            401,
        )
        response = requests.post(
            f"{self.base}/pair/rotate",
            headers=self.headers,
            timeout=5,
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.json()["code"]), 6)

    def test_pairing_manager_expiry_and_attempt_limit(self):
        manager = PairingManager(ttl=60, max_attempts=2)
        code = manager.status()["code"]
        wrong = "000000" if code != "000000" else "111111"
        first = manager.validate(wrong, "10.0.0.2")
        self.assertEqual(first[2], 401)
        second = manager.validate(wrong, "10.0.0.2")
        self.assertEqual(second[2], 401)
        limited = manager.validate(wrong, "10.0.0.2")
        self.assertEqual(limited[2], 429)
        other_ip = manager.validate(wrong, "10.0.0.3")
        self.assertEqual(other_ip[2], 401)

        manager._expires_at = 0
        expired = manager.validate(code, "10.0.0.4")
        self.assertFalse(expired[0])
        self.assertEqual(expired[2], 410)


class DiscoveryTests(unittest.TestCase):
    def test_discovery_responds_with_host_port(self):
        probe = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
        probe.close()

        responder = DiscoveryResponder(
            api_port=8771,
            port=port,
            device_name="test-grid",
        )
        responder.start()
        client = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        client.settimeout(3)
        try:
            time.sleep(0.1)
            client.sendto(b"GRID_DISCOVER", ("127.0.0.1", port))
            data, _ = client.recvfrom(1024)
            payload = json.loads(data.decode("utf-8"))
            self.assertEqual(payload["port"], 8771)
            self.assertEqual(payload["name"], "test-grid")
            self.assertEqual(payload["grid"], 1)
        finally:
            client.close()
            responder.stop()


if __name__ == "__main__":
    unittest.main()
