"""Tests for the HTTP/SSE host client used by the TUI."""

import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from grid_tui_host import (
    HostClient,
    HostError,
    normalize_url,
    resolve_token,
)


class FakeResponse:
    def __init__(self, payload=None, lines=None, status_code=200, text=""):
        self._payload = payload if payload is not None else {"ok": True}
        self._lines = lines or []
        self.status_code = status_code
        self.text = text
        self.closed = False

    def json(self):
        return self._payload

    def iter_lines(self, decode_unicode=True):
        for line in self._lines:
            yield line

    def close(self):
        self.closed = True


class TokenResolutionTests(unittest.TestCase):
    def test_explicit_token_wins(self):
        self.assertEqual(resolve_token("abc", "missing-file"), "abc")

    def test_environment_token(self):
        with mock.patch.dict(os.environ, {"GRID_API_TOKEN": "env-token"}, clear=False):
            self.assertEqual(resolve_token(None, "missing-file"), "env-token")

    def test_token_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "token"
            path.write_text("file-token\n", encoding="utf-8")
            self.assertEqual(resolve_token(None, str(path)), "file-token")

    def test_missing_token_is_an_error(self):
        with mock.patch.dict(os.environ, {}, clear=True):
            with self.assertRaises(HostError):
                resolve_token(None, str(Path(tempfile.gettempdir()) / "no-such-token"))

    def test_url_normalization(self):
        self.assertEqual(normalize_url("127.0.0.1:8771"), "http://127.0.0.1:8771")
        self.assertEqual(normalize_url("http://host/"), "http://host")


class HostClientTests(unittest.TestCase):
    def test_health_and_model_requests(self):
        client = HostClient("http://host", "token")
        response = FakeResponse({"ok": True, "model": "m"})
        with mock.patch("grid_tui_host.requests.request", return_value=response) as req:
            self.assertEqual(client.health()["model"], "m")
        args, kwargs = req.call_args
        self.assertEqual(args[0], "GET")
        self.assertEqual(args[1], "http://host/api/v1/health")
        self.assertEqual(kwargs["headers"]["Authorization"], "Bearer token")

    def test_set_model_posts_json(self):
        client = HostClient("http://host", "token")
        response = FakeResponse({"ok": True, "model": "new"})
        with mock.patch("grid_tui_host.requests.request", return_value=response) as req:
            client.set_model("new")
        args, kwargs = req.call_args
        self.assertEqual(args[0], "POST")
        self.assertEqual(kwargs["json"], {"model": "new"})

    def test_dna_decision_paths(self):
        client = HostClient("http://host", "token")
        response = FakeResponse({"ok": True, "status": "rejected"})
        with mock.patch("grid_tui_host.requests.request", return_value=response) as req:
            client.dna_decision("prop-abc", "changes", "fix tests")
        args, kwargs = req.call_args
        self.assertEqual(
            args[1], "http://host/api/v1/dna/proposals/prop-abc/request-changes"
        )
        self.assertEqual(kwargs["json"], {"notes": "fix tests"})

    def test_approve_posts_decision(self):
        client = HostClient("http://host", "token")
        response = FakeResponse({"ok": True})
        with mock.patch("grid_tui_host.requests.request", return_value=response) as req:
            client.approve("apr-1", "approve")
        args, kwargs = req.call_args
        self.assertEqual(args[1], "http://host/api/v1/approvals/apr-1")
        self.assertEqual(kwargs["json"], {"decision": "approve"})

    def test_run_reads_sse_events(self):
        client = HostClient("http://host", "token")
        lines = [
            "",
            ": ping",
            'data: {"type": "RUN_STARTED", "threadId": "thr-1"}',
            'data: {"type": "TEXT_MESSAGE_CONTENT", "delta": "hello"}',
            'data: {"type": "RUN_FINISHED", "threadId": "thr-1"}',
        ]
        response = FakeResponse({"ok": True}, lines=lines)
        events = []
        with mock.patch("grid_tui_host.requests.post", return_value=response) as post:
            client.run("hi", "thr-1", events.append)
        args, kwargs = post.call_args
        self.assertEqual(args[0], "http://host/api/v1/agent")
        self.assertEqual(kwargs["json"]["messages"][0]["content"], "hi")
        self.assertEqual([event["type"] for event in events], [
            "RUN_STARTED", "TEXT_MESSAGE_CONTENT", "RUN_FINISHED"
        ])

    def test_cancel_closes_active_stream(self):
        client = HostClient("http://host", "token")
        response = FakeResponse({"ok": True})
        client._active = response
        client.cancel()
        self.assertTrue(response.closed)

    def test_steer_and_cancel_post_to_run_endpoints(self):
        client = HostClient("http://host", "token")
        client.active_run_id = "run-1"
        response = FakeResponse({"ok": True, "runId": "run-1", "queued": "focus"})
        with mock.patch("grid_tui_host.requests.request", return_value=response) as req:
            payload = client.steer("focus")
        self.assertTrue(payload["ok"])
        args, kwargs = req.call_args
        self.assertEqual(args, ("POST", "http://host/api/v1/agent/steer"))
        self.assertEqual(kwargs["json"], {"runId": "run-1", "text": "focus"})
        cancel_response = FakeResponse({"ok": True, "cancelled": True})
        with mock.patch(
            "grid_tui_host.requests.request", return_value=cancel_response
        ) as req:
            client.cancel("run-1")
        args, kwargs = req.call_args
        self.assertEqual(args, ("POST", "http://host/api/v1/agent/cancel"))
        self.assertEqual(kwargs["json"], {"runId": "run-1"})

    def test_resume_streams_events_after_sequence(self):
        client = HostClient("http://host", "token")
        lines = [
            'data: {"type": "TEXT_MESSAGE_CONTENT", "delta": "more", "seq": 4}',
            'data: {"type": "RUN_FINISHED", "threadId": "thr-1", "runId": "run-1", "seq": 5}',
        ]
        response = FakeResponse({"ok": True}, lines=lines)
        events = []
        with mock.patch("grid_tui_host.requests.post", return_value=response) as post:
            client.resume("run-1", "thr-1", events.append, after=3)
        args, kwargs = post.call_args
        self.assertEqual(args[0], "http://host/api/v1/agent/resume")
        self.assertEqual(
            kwargs["json"],
            {"runId": "run-1", "threadId": "thr-1", "after": 3},
        )
        self.assertEqual(
            [event["type"] for event in events],
            ["TEXT_MESSAGE_CONTENT", "RUN_FINISHED"],
        )

    def test_run_reconnects_after_stream_drop(self):
        client = HostClient("http://host", "token")
        first = FakeResponse(
            {"ok": True},
            lines=[
                'data: {"type": "RUN_STARTED", "threadId": "thr-1", "runId": "run-1", "seq": 1}',
                'data: {"type": "TEXT_MESSAGE_CONTENT", "delta": "part", "seq": 2}',
            ],
        )
        second = FakeResponse(
            {"ok": True},
            lines=[
                'data: {"type": "TEXT_MESSAGE_CONTENT", "delta": " two", "seq": 3}',
                'data: {"type": "RUN_FINISHED", "threadId": "thr-1", "runId": "run-1", "seq": 4}',
            ],
        )
        events = []
        with mock.patch(
            "grid_tui_host.requests.post", side_effect=[first, second]
        ) as post:
            client.run("hi", "thr-1", events.append, run_id="run-1")
        self.assertEqual(post.call_count, 2)
        self.assertEqual(post.call_args_list[0].args[0], "http://host/api/v1/agent")
        self.assertEqual(
            post.call_args_list[1].args[0], "http://host/api/v1/agent/resume"
        )
        self.assertEqual(post.call_args_list[1].kwargs["json"]["after"], 2)
        self.assertEqual(
            [event["type"] for event in events],
            ["RUN_STARTED", "TEXT_MESSAGE_CONTENT", "TEXT_MESSAGE_CONTENT", "RUN_FINISHED"],
        )


if __name__ == "__main__":
    unittest.main()
