import json
import unittest
from pathlib import Path
from unittest import mock

import grid_agent
import grid_api
from grid_api import API_KEY_FIELDS, PROVIDERS, PROVIDER_KEY_FIELDS, PROVIDER_REQUIRED_KEYS

ROOT = Path(__file__).resolve().parent.parent
NEW_PROVIDERS = ("gemini", "groq", "deepseek", "xai", "mistral")


class ProviderBreadthTests(unittest.TestCase):
    def test_cloud_presets_are_wired_across_config_and_api(self):
        rows = {row["id"]: row for row in PROVIDERS}
        config = json.loads((ROOT / "config.example.json").read_text(encoding="utf-8"))
        for provider in NEW_PROVIDERS:
            self.assertIn(provider, rows)
            row = rows[provider]
            self.assertTrue(row["needs_key"])
            self.assertTrue(row["default_url"].startswith("https://"))
            self.assertIn(provider, grid_agent.OPENAI_COMPATIBLE_BACKENDS)
            self.assertEqual(
                grid_agent.OPENAI_PROVIDER_DEFAULT_URLS[provider],
                row["default_url"],
            )
            key_field = PROVIDER_KEY_FIELDS[provider]
            self.assertIn(key_field, API_KEY_FIELDS)
            self.assertIn(key_field, config)
            self.assertIn(provider, PROVIDER_REQUIRED_KEYS)

    def test_fetch_models_uses_provider_key_mapping(self):
        created = {}

        class FakeModels:
            def list(self):
                return [mock.Mock(id="demo-model")]

        class FakeClient:
            def __init__(self, base_url, api_key):
                created["base_url"] = base_url
                created["api_key"] = api_key
                self.models = FakeModels()

        cfg = {"groq_api_key": "groq-test-key"}
        with mock.patch.object(grid_agent, "HAS_OPENAI", True), \
                mock.patch.object(grid_agent, "OpenAI", FakeClient, create=True), \
                mock.patch.object(grid_agent, "load_config", return_value=cfg):
            models = grid_agent.LLMBackend.fetch_models(
                "groq", "https://api.groq.com/openai/v1"
            )
        self.assertEqual(models, ["demo-model"])
        self.assertEqual(created["api_key"], "groq-test-key")


if __name__ == "__main__":
    unittest.main()
