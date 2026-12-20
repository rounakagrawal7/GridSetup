import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

import requests

from grid_api import GridAPIServer, ThreadStore
from grid_dna import DnaStore
from grid_subcommands import (
    build_command_catalog,
    nested_subcommands_for,
    subcommands_for,
)


class FakeBackend:
    type = "ollama"
    model = "fake-model"
    base_url = "http://fake-ollama"


class FakeOrchestrator:
    def __init__(self):
        self.backend = FakeBackend()
        self.Tools = SimpleNamespace(
            registry={
                "osint": {"desc": "OSINT search tool"},
                "video": {"desc": "Tool description ignored for host command"},
            },
            enabled={"osint", "video"},
        )

    def process(self, prompt, stream=True, stream_cb=None):
        return "ok"


class CommandCatalogTests(unittest.TestCase):
    def test_catalog_covers_host_tools_subcommands_and_nesting(self):
        rows = build_command_catalog(
            [
                {"name": "osint", "description": "OSINT search tool"},
                {"name": "video", "description": "video tool"},
            ]
        )
        by_name = {row["name"]: row for row in rows}
        self.assertIn("/schedule", by_name)
        self.assertEqual(by_name["/schedule"]["source"], "host")
        self.assertIn("add", [sub["name"] for sub in by_name["/schedule"]["subcommands"]])
        self.assertIn("/gateway", by_name)
        self.assertIn("send", [sub["name"] for sub in by_name["/gateway"]["subcommands"]])
        self.assertIn("/osint", by_name)
        self.assertEqual(by_name["/osint"]["source"], "tool")
        # `/video` stays host-owned because the host has a local handler.
        self.assertEqual(by_name["/video"]["source"], "host")
        memory = {sub["name"] for sub in by_name["/memory"]["subcommands"]}
        self.assertIn("context", memory)
        self.assertIn("nudges", memory)
        life = {sub["name"]: sub for sub in by_name["/life"]["subcommands"]}
        self.assertIn("goal", life)
        self.assertEqual(
            [sub["name"] for sub in life["goal"].get("subcommands", [])],
            ["add", "done"],
        )
        self.assertEqual(
            [row["name"] for row in nested_subcommands_for("life", "commitment")],
            ["add", "done"],
        )
        self.assertTrue(subcommands_for("schedule"))

    def test_commands_endpoint_requires_auth_and_serves_catalog(self):
        tmp = tempfile.TemporaryDirectory()
        root = Path(tmp.name)
        server = GridAPIServer(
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
        self.assertTrue(server.start())
        base = f"http://127.0.0.1:{server.port}/api/v1"
        try:
            self.assertEqual(requests.get(f"{base}/commands", timeout=5).status_code, 401)
            response = requests.get(
                f"{base}/commands",
                headers={"Authorization": "Bearer test-token"},
                timeout=5,
            )
            self.assertEqual(response.status_code, 200)
            payload = response.json()
            self.assertTrue(payload["ok"])
            by_name = {row["name"]: row for row in payload["commands"]}
            self.assertGreater(payload["count"], 30)
            self.assertIn("/schedule", by_name)
            self.assertIn("/osint", by_name)
            self.assertEqual(by_name["/osint"]["source"], "tool")
            life = {sub["name"]: sub for sub in by_name["/life"]["subcommands"]}
            self.assertEqual(
                [sub["name"] for sub in life["goal"]["subcommands"]],
                ["add", "done"],
            )
        finally:
            server.stop()
            tmp.cleanup()


if __name__ == "__main__":
    unittest.main()
