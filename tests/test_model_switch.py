import contextlib
import io
import unittest
from types import SimpleNamespace
from unittest import mock

from grid_agent import (
    LLMBackend,
    MAGNITUDE_DEFAULT_URL,
    _match_model_name,
    ensure_server,
    run_checks,
)


class ModelResolutionTests(unittest.TestCase):
    def test_exact_model_name(self):
        self.assertEqual(
            _match_model_name("gemma4:12b-it-qat", ["gemma4:12b-it-qat"]),
            ("gemma4:12b-it-qat", []),
        )

    def test_unique_substring_resolves(self):
        match, matches = _match_model_name(
            "12b",
            ["gemma4:12b-it-qat", "gemma4:e4b", "gemma4:e2b"],
        )
        self.assertEqual(match, "gemma4:12b-it-qat")
        self.assertEqual(matches, [])

    def test_ambiguous_substring_lists_matches(self):
        match, matches = _match_model_name(
            "gemma",
            ["gemma4:12b-it-qat", "gemma4:e4b", "gemma4:e2b"],
        )
        self.assertIsNone(match)
        self.assertEqual(len(matches), 3)

    def test_missing_model(self):
        self.assertEqual(
            _match_model_name("qwen3:14b", ["gemma4:e4b"]),
            (None, []),
        )


class FakeOllamaClient:
    def __init__(self):
        self.kwargs = None

    def chat(self, **kwargs):
        self.kwargs = kwargs
        return {
            "message": {"content": "ok"},
            "prompt_eval_count": 1,
            "eval_count": 1,
        }


class ThinkOptionTests(unittest.TestCase):
    def test_think_defaults_to_false_and_is_sent(self):
        with mock.patch("grid_agent.load_config", return_value={}), \
                mock.patch.object(LLMBackend, "_init_client", return_value=None):
            backend = LLMBackend("ollama", "gemma4:12b-it-qat", "http://localhost:11434")
        backend._client = FakeOllamaClient()
        backend.chat([{"role": "user", "content": "hi"}])
        self.assertIs(backend._client.kwargs["think"], False)
        self.assertEqual(backend.stream_timeout, 900)

    def test_think_can_be_enabled(self):
        with mock.patch(
            "grid_agent.load_config",
            return_value={"think": True, "stream_timeout_seconds": 600},
        ), mock.patch.object(LLMBackend, "_init_client", return_value=None):
            backend = LLMBackend("ollama", "gemma4:12b-it-qat", "http://localhost:11434")
        self.assertTrue(backend.think)
        self.assertEqual(backend.stream_timeout, 600)


class FakeStreamingClient:
    def __init__(self, chunks=("Hel", "lo", " world"), error=None):
        self._chunks = chunks
        self._error = error
        self.last_kwargs = None
        self.chat = SimpleNamespace(
            completions=SimpleNamespace(create=self._create),
        )

    def _create(self, **kwargs):
        self.last_kwargs = kwargs
        for content in self._chunks:
            yield SimpleNamespace(
                choices=[SimpleNamespace(delta=SimpleNamespace(content=content))],
                usage=None,
            )
        if self._error:
            raise RuntimeError(self._error)


class StreamTests(unittest.TestCase):
    def _backend(self):
        with mock.patch("grid_agent.load_config", return_value={}), \
                mock.patch.object(LLMBackend, "_init_client", return_value=None):
            return LLMBackend("lm_studio", "fake-model", "http://localhost:1234/v1")

    def test_chat_stream_yields_incremental_chunks(self):
        backend = self._backend()
        backend._client = FakeStreamingClient()
        chunks = list(backend.chat_stream([{"role": "user", "content": "hi"}]))
        self.assertEqual(chunks, ["Hel", "lo", " world"])

    def test_chat_stream_reports_error_after_partial_output(self):
        backend = self._backend()
        backend._client = FakeStreamingClient(chunks=("partial",), error="boom")
        chunks = list(backend.chat_stream([{"role": "user", "content": "hi"}]))
        self.assertEqual(chunks[0], "partial")
        self.assertTrue(chunks[-1].startswith("[Stream Error: boom]"))


class FakeOpenAIClient:
    def __init__(
        self,
        base_url="",
        api_key="",
        models=("local:model-a", "local:model-b"),
    ):
        self.base_url = base_url
        self.api_key = api_key
        self._models = list(models)
        self.last_kwargs = None
        self.chat = SimpleNamespace(
            completions=SimpleNamespace(create=self._create),
        )
        self.models = SimpleNamespace(list=self._list)

    def _create(self, **kwargs):
        self.last_kwargs = kwargs
        return SimpleNamespace(
            choices=[SimpleNamespace(message=SimpleNamespace(content="answer"))],
            usage=SimpleNamespace(prompt_tokens=2, completion_tokens=3),
        )

    def _list(self):
        return [SimpleNamespace(id=model) for model in self._models]


class MagnitudePresetTests(unittest.TestCase):
    def _backend(self, cfg=None):
        with mock.patch("grid_agent.load_config", return_value=cfg or {}), \
                mock.patch.object(LLMBackend, "_init_client", return_value=None):
            return LLMBackend("magnitude", "local:model", MAGNITUDE_DEFAULT_URL)

    def test_reasoning_effort_defaults_to_none_for_chat_and_stream(self):
        backend = self._backend()
        self.assertEqual(backend.reasoning_effort, "none")
        backend._client = FakeOpenAIClient()
        self.assertEqual(
            backend.chat([{"role": "user", "content": "hi"}]), "answer"
        )
        self.assertEqual(
            backend._client.last_kwargs.get("extra_body"),
            {"reasoning_effort": "none"},
        )
        backend._client = FakeStreamingClient()
        self.assertEqual(
            list(backend.chat_stream([{"role": "user", "content": "hi"}])),
            ["Hel", "lo", " world"],
        )
        self.assertEqual(
            backend._client.last_kwargs.get("extra_body"),
            {"reasoning_effort": "none"},
        )

    def test_reasoning_effort_config_values(self):
        cases = {
            "high": {"reasoning_effort": "high"},
            "low": {"reasoning_effort": "low"},
            "off": {"reasoning_effort": "none"},
            None: {"reasoning_effort": "none"},
            "": None,
            "auto": None,
            "provider-default": None,
        }
        for configured, expected in cases.items():
            with self.subTest(configured=configured):
                cfg = (
                    {}
                    if configured is None
                    else {"magnitude_reasoning_effort": configured}
                )
                backend = self._backend(cfg)
                backend._client = FakeOpenAIClient()
                backend.chat([{"role": "user", "content": "hi"}])
                extra = backend._client.last_kwargs.get("extra_body")
                self.assertEqual(extra, expected)

    def test_other_backends_ignore_magnitude_reasoning_effort(self):
        with mock.patch(
            "grid_agent.load_config",
            return_value={"magnitude_reasoning_effort": "high"},
        ), mock.patch.object(LLMBackend, "_init_client", return_value=None):
            backend = LLMBackend("lm_studio", "fake-model", "http://localhost:1234/v1")
        self.assertEqual(backend.reasoning_effort, "")
        backend._client = FakeOpenAIClient()
        backend.chat([{"role": "user", "content": "hi"}])
        self.assertNotIn("extra_body", backend._client.last_kwargs)

    def test_client_uses_local_placeholder_or_saved_remote_key(self):
        for cfg, expected in (
            ({}, "magnitude-local"),
            ({"magnitude_api_key": "remote-secret"}, "remote-secret"),
        ):
            with self.subTest(expected=expected):
                captured = {}

                def factory(base_url, api_key):
                    captured["base_url"] = base_url
                    captured["api_key"] = api_key
                    return SimpleNamespace()

                with mock.patch("grid_agent.load_config", return_value=cfg), \
                        mock.patch("grid_agent.OpenAI", side_effect=factory, create=True), \
                        mock.patch("grid_agent.HAS_OPENAI", True):
                    LLMBackend("magnitude", "local:model", MAGNITUDE_DEFAULT_URL)
                self.assertEqual(captured["base_url"], MAGNITUDE_DEFAULT_URL)
                self.assertEqual(captured["api_key"], expected)

    def test_fetch_models_uses_magnitude_key_and_lists_ids(self):
        for cfg, expected_key in (
            ({}, "magnitude-local"),
            ({"magnitude_api_key": "remote-secret"}, "remote-secret"),
        ):
            with self.subTest(expected_key=expected_key):
                created = {}

                def factory(base_url, api_key):
                    client = FakeOpenAIClient(base_url, api_key)
                    created["client"] = client
                    return client

                with mock.patch("grid_agent.load_config", return_value=cfg), \
                        mock.patch("grid_agent.OpenAI", side_effect=factory, create=True), \
                        mock.patch("grid_agent.HAS_OPENAI", True):
                    models = LLMBackend.fetch_models(
                        "magnitude", MAGNITUDE_DEFAULT_URL
                    )
                self.assertEqual(models, ["local:model-a", "local:model-b"])
                self.assertEqual(created["client"].api_key, expected_key)
                self.assertEqual(created["client"].base_url, MAGNITUDE_DEFAULT_URL)

    def test_ensure_server_never_starts_magnitude(self):
        with mock.patch("grid_agent._port_open", return_value=True), \
                mock.patch("grid_agent.console.print"):
            self.assertEqual(ensure_server("magnitude"), MAGNITUDE_DEFAULT_URL)
        with mock.patch("grid_agent._port_open", return_value=False), \
                mock.patch(
                    "grid_agent.subprocess.Popen",
                    side_effect=AssertionError("must not auto-start"),
                ), \
                mock.patch("grid_agent.console.print") as printed:
            self.assertEqual(ensure_server("magnitude"), "")
        text = " ".join(
            str(call.args[0]) for call in printed.call_args_list if call.args
        )
        self.assertIn("magnitude serve", text)
        self.assertIn("never auto-starts", text)

    def test_check_reports_magnitude_setup_hint_when_offline(self):
        cfg = {
            "backend_type": "magnitude",
            "base_url": MAGNITUDE_DEFAULT_URL,
            "model": "local:model-a",
        }
        buffer = io.StringIO()
        with mock.patch("grid_agent.load_config", return_value=cfg), \
                mock.patch("grid_agent.HAS_OPENAI", True), \
                mock.patch(
                    "grid_agent._probe_models_http",
                    return_value=(False, [], "Connection refused"),
                ), contextlib.redirect_stdout(buffer):
            run_checks(SimpleNamespace())
        output = buffer.getvalue()
        self.assertIn("FAIL  Magnitude reachable", output)
        self.assertIn("start with: magnitude serve", output)

    def test_check_lists_magnitude_model_when_reachable(self):
        cfg = {
            "backend_type": "magnitude",
            "base_url": MAGNITUDE_DEFAULT_URL,
            "model": "local:model-a",
        }
        buffer = io.StringIO()
        with mock.patch("grid_agent.load_config", return_value=cfg), \
                mock.patch("grid_agent.HAS_OPENAI", True), \
                mock.patch(
                    "grid_agent._probe_models_http",
                    return_value=(True, ["local:model-a"], ""),
                ), contextlib.redirect_stdout(buffer):
            run_checks(SimpleNamespace())
        output = buffer.getvalue()
        self.assertIn("PASS  Magnitude reachable", output)
        self.assertIn("PASS  model local:model-a", output)

    def test_chat_connection_error_includes_setup_hint(self):
        backend = self._backend()

        class FailingClient:
            def __init__(self):
                self.chat = SimpleNamespace(
                    completions=SimpleNamespace(create=self._create),
                )

            def _create(self, **kwargs):
                raise RuntimeError("Connection error.")

        backend._client = FailingClient()
        result = backend.chat([{"role": "user", "content": "hi"}])
        self.assertIn("Connection error.", result)
        self.assertIn("magnitude serve", result)


if __name__ == "__main__":
    unittest.main()
