import json
import tempfile
import unittest
from pathlib import Path

import requests

from grid_api import GridAPIServer, ThreadStore
from grid_core.plugins import PluginError, PluginManager, validate_manifest
from grid_dna import DnaStore


def make_plugin(root: Path, plugin_id: str = "demo-pack", *, kind: str = "content", extra: dict | None = None) -> Path:
    folder = root / f"src-{plugin_id}"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "prompts").mkdir(exist_ok=True)
    (folder / "prompts" / "welcome.md").write_text("Use concise project briefings.\n", encoding="utf-8")
    manifest = {
        "id": plugin_id,
        "name": "Demo Pack",
        "version": "1.0.0",
        "description": "Demo content plugin",
        "author": "GRID tests",
        "license": "MIT",
        "api_version": "1",
        "kind": kind,
        "permissions": ["prompts"],
    }
    if extra:
        manifest.update(extra)
    (folder / "grid-plugin.json").write_text(json.dumps(manifest), encoding="utf-8")
    return folder


class PluginRuntimeTests(unittest.TestCase):
    def test_manifest_validation_rejects_unsafe_plugins(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            ok = make_plugin(root)
            manifest = validate_manifest(ok)
            self.assertEqual(manifest["id"], "demo-pack")
            self.assertEqual(manifest["files"], ["prompts/welcome.md"])

            for bad in (
                {"license": "Proprietary"},
                {"version": "1.0"},
                {"kind": "tool"},
                {"permissions": ["shell"]},
                {"id": "../evil"},
            ):
                folder = make_plugin(root, f"bad-{abs(hash(str(bad))) % 100000}", extra=bad)
                with self.assertRaises(PluginError):
                    validate_manifest(folder)

            exe = make_plugin(root, "with-script")
            (exe / "run.py").write_text("print('hi')\n", encoding="utf-8")
            with self.assertRaises(PluginError):
                validate_manifest(exe)

    def test_install_lifecycle_tamper_and_active_content(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            manager = PluginManager(root / "plugins")
            source = make_plugin(root)
            row = manager.install(source)
            self.assertEqual(row["id"], "demo-pack")
            self.assertFalse(row["enabled"])
            self.assertTrue(row["integrity_ok"])
            self.assertEqual(manager.active_content(), [])
            with self.assertRaises(PluginError):
                manager.install(source)

            enabled = manager.set_enabled("demo-pack", True)
            self.assertTrue(enabled["enabled"])
            active = manager.active_content()
            self.assertEqual(active[0]["id"], "demo-pack")
            self.assertIn("concise project briefings", active[0]["files"]["prompts/welcome.md"])

            # Tampering disables the plugin and blocks re-enabling.
            target = root / "plugins" / "installed" / "demo-pack" / "prompts" / "welcome.md"
            target.write_text("tampered", encoding="utf-8")
            listed = manager.list_plugins()[0]
            self.assertFalse(listed["integrity_ok"])
            self.assertFalse(listed["enabled"])
            with self.assertRaises(PluginError):
                manager.set_enabled("demo-pack", True)

            self.assertTrue(manager.remove("demo-pack"))
            self.assertEqual(manager.list_plugins(), [])
            self.assertFalse((root / "plugins" / "installed" / "demo-pack").exists())
            with self.assertRaises(PluginError):
                manager.remove("demo-pack")


class FakeBackend:
    type = "ollama"
    model = "fake-model"
    base_url = "http://fake-ollama"


class FakeOrchestrator:
    def __init__(self):
        self.backend = FakeBackend()

    def process(self, prompt, stream=True, stream_cb=None):
        return "ok"


class PluginAPITests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.server = GridAPIServer(
            FakeOrchestrator(),
            config={
                "permissions": {"mode": "read_only"},
                "plugins": {"dir": str(self.root / "plugins")},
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
            refs_dir=self.root / "rea",
        )
        self.assertTrue(self.server.start())
        self.base = f"http://127.0.0.1:{self.server.port}/api/v1"
        self.headers = {"Authorization": "Bearer test-token"}

    def tearDown(self):
        self.server.stop()
        self.tmp.cleanup()

    def test_plugin_endpoints_install_enable_disable_remove(self):
        self.assertEqual(requests.get(f"{self.base}/plugins", timeout=5).status_code, 401)
        listing = requests.get(f"{self.base}/plugins", headers=self.headers, timeout=5).json()
        self.assertEqual(listing["count"], 0)

        source = make_plugin(self.root)
        installed = requests.post(
            f"{self.base}/plugins/install",
            headers=self.headers,
            json={"path": str(source)},
            timeout=5,
        )
        self.assertEqual(installed.status_code, 200)
        self.assertFalse(installed.json()["plugin"]["enabled"])

        bad = requests.post(
            f"{self.base}/plugins/install",
            headers=self.headers,
            json={"path": str(self.root / "missing")},
            timeout=5,
        )
        self.assertEqual(bad.status_code, 400)

        for action, expected in (("enable", True), ("disable", False)):
            response = requests.post(
                f"{self.base}/plugins/action",
                headers=self.headers,
                json={"id": "demo-pack", "action": action},
                timeout=5,
            )
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.json()["plugin"]["enabled"], expected)
        listing = requests.get(f"{self.base}/plugins", headers=self.headers, timeout=5).json()
        self.assertEqual(listing["count"], 1)
        self.assertEqual(listing["plugins"][0]["name"], "Demo Pack")
        self.assertEqual(listing["active_content"], [])

        removed = requests.post(
            f"{self.base}/plugins/action",
            headers=self.headers,
            json={"id": "demo-pack", "action": "remove"},
            timeout=5,
        )
        self.assertEqual(removed.status_code, 200)
        self.assertTrue(removed.json()["removed"])
        self.assertEqual(
            requests.get(f"{self.base}/plugins", headers=self.headers, timeout=5).json()["count"],
            0,
        )


if __name__ == "__main__":
    unittest.main()
