import unittest
from types import SimpleNamespace
from unittest import mock

from grid_agent import LLMBackend, _match_model_name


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
        self.chat = SimpleNamespace(
            completions=SimpleNamespace(create=self._create),
        )

    def _create(self, **_kwargs):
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


if __name__ == "__main__":
    unittest.main()
