import json
import shutil
import tempfile
import unittest
from pathlib import Path

import requests

from grid_api import GridAPIServer, ThreadStore
from grid_core.plugins import PluginError, PluginManager, validate_manifest
from grid_dna import DnaStore

ROOT = Path(__file__).resolve().parent.parent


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


class ToolPluginTests(unittest.TestCase):
    def _make_tool(self, root: Path, plugin_id: str, source: str, *, extra: dict | None = None) -> Path:
        folder = root / f"src-{plugin_id}"
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "plugin.py").write_text(source, encoding="utf-8")
        manifest = {
            "id": plugin_id,
            "name": "Demo Tool",
            "version": "1.0.0",
            "description": "Demo computation tool",
            "author": "GRID tests",
            "license": "MIT",
            "api_version": "1",
            "kind": "tool",
            "entry": "plugin.py",
            "permissions": ["tool"],
        }
        if extra:
            manifest.update(extra)
        (folder / "grid-plugin.json").write_text(json.dumps(manifest), encoding="utf-8")
        return folder

    def test_tool_plugin_runs_only_when_enabled_and_tamper_checked(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            manager = PluginManager(root / "plugins")
            source = self._make_tool(
                root,
                "echo-tool",
                "def run(input):\n    return 'echo:' + input.upper()\n",
            )
            row = manager.install(source)
            self.assertEqual(row["kind"], "tool")
            self.assertEqual(row["tool_name"], "plugin_echo_tool")
            self.assertFalse(row["enabled"])
            with self.assertRaises(PluginError):
                manager.run_tool("echo-tool", "hello")
            manager.set_enabled("echo-tool", True)
            self.assertEqual(manager.run_tool("echo-tool", "hello"), "echo:HELLO")
            self.assertEqual(manager.active_tools()[0]["tool_name"], "plugin_echo_tool")

            target = root / "plugins" / "installed" / "echo-tool" / "plugin.py"
            target.write_text("def run(input):\n    return 'tampered'\n", encoding="utf-8")
            with self.assertRaises(PluginError):
                manager.run_tool("echo-tool", "hello")

    def test_tool_plugin_manifest_rejects_dangerous_requests(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            bad_perm = self._make_tool(
                root, "net-tool", "def run(input):\n    return input\n",
                extra={"permissions": ["tool", "network"]},
            )
            with self.assertRaises(PluginError):
                validate_manifest(bad_perm)
            traversal = self._make_tool(
                root, "escape-tool", "def run(input):\n    return input\n",
                extra={"entry": "../escape.py"},
            )
            with self.assertRaises(PluginError):
                validate_manifest(traversal)
            helper = self._make_tool(root, "helper-tool", "def run(input):\n    return input\n")
            (helper / "helper.py").write_text("x = 1\n", encoding="utf-8")
            with self.assertRaises(PluginError):
                validate_manifest(helper)

    def test_tool_plugin_worker_blocks_io_network_and_enforces_timeout(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            manager = PluginManager(root / "plugins")
            io_tool = self._make_tool(
                root,
                "io-tool",
                "def run(input):\n"
                "    try:\n"
                "        open('secret.txt').read()\n"
                "        return 'LEAKED'\n"
                "    except PermissionError:\n"
                "        return 'blocked-open'\n",
            )
            manager.install(io_tool)
            manager.set_enabled("io-tool", True)
            self.assertEqual(manager.run_tool("io-tool", ""), "blocked-open")

            net_tool = self._make_tool(
                root,
                "net-tool",
                "def run(input):\n"
                "    try:\n"
                "        import socket\n"
                "        return 'LEAKED'\n"
                "    except PermissionError:\n"
                "        return 'blocked-socket'\n",
            )
            manager.install(net_tool)
            manager.set_enabled("net-tool", True)
            self.assertEqual(manager.run_tool("net-tool", ""), "blocked-socket")

            slow = self._make_tool(
                root,
                "slow-tool",
                "def run(input):\n    while True:\n        pass\n",
            )
            manager.install(slow)
            manager.set_enabled("slow-tool", True)
            with self.assertRaises(PluginError):
                manager.run_tool("slow-tool", "", timeout=0.3)

    def test_enabled_tool_plugin_joins_agent_registry_with_approval(self):
        from grid_core.prompt import build_compact_prompt
        from grid_permissions import PermissionPolicy
        from grid_tools import Tools

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            manager = PluginManager(root / "plugins")
            source = self._make_tool(
                root,
                "agent-echo",
                "def run(input):\n    return 'echo:' + input.upper()\n",
            )
            manager.install(source)
            saved = Tools.plugin_manager
            Tools.plugin_manager = manager
            try:
                self.assertNotIn("plugin_agent_echo", Tools.all_registry())
                manager.set_enabled("agent-echo", True)
                self.assertIn("plugin_agent_echo", Tools.all_registry())
                self.assertTrue(Tools.is_enabled("plugin_agent_echo"))
                self.assertIn("plugin_agent_echo", Tools.runtime_enabled())
                self.assertIn("plugin_agent_echo", Tools._tool_search("agent echo plugin"))
                self.assertIn("plugin_agent_echo", Tools._tool_describe("plugin_agent_echo"))

                prompt = build_compact_prompt(
                    registry=Tools.all_registry(),
                    enabled=Tools.runtime_enabled(),
                    identity="GRID",
                    backend_type="ollama",
                    model="test-model",
                    native_tools=True,
                    settings={},
                )
                self.assertIn("plugin_agent_echo", prompt["text"])
                self.assertIn("Plugins", prompt["text"])

                with Tools.policy_scope(PermissionPolicy({"mode": "read_only"})):
                    self.assertIn(
                        "[Blocked]", Tools.safe_execute("plugin_agent_echo", "hi")
                    )
                with Tools.policy_scope(PermissionPolicy({"mode": "ask"})):
                    self.assertIn(
                        "[Blocked]", Tools.safe_execute("plugin_agent_echo", "hi")
                    )
                calls = []
                policy = PermissionPolicy(
                    {"mode": "ask"},
                    approval_callback=lambda name, arg, risk: calls.append((name, risk)) or "y",
                )
                with Tools.policy_scope(policy):
                    self.assertEqual(
                        Tools.safe_execute("plugin_agent_echo", "hi"), "echo:HI"
                    )
                    self.assertEqual(
                        Tools.safe_execute(
                            "tool_call",
                            '{"tool": "plugin_agent_echo", "input": "yo"}',
                        ),
                        "echo:YO",
                    )
                self.assertEqual(calls[0][0], "plugin_agent_echo")
                self.assertEqual(calls[0][1], "confirm")

                manager.set_enabled("agent-echo", False)
                self.assertNotIn("plugin_agent_echo", Tools.all_registry())
                self.assertFalse(Tools.is_enabled("plugin_agent_echo"))
            finally:
                Tools.plugin_manager = saved

    def test_catalog_browses_and_imports_local_plugin_disabled(self):
        from grid_core.plugin_catalog import (
            catalog_info_text,
            catalog_list_text,
            import_catalog_entry,
            plugin_catalog_entries,
        )

        with tempfile.TemporaryDirectory() as tmp:
            manager = PluginManager(Path(tmp) / "plugins")
            entries = {row["id"]: row for row in plugin_catalog_entries(plugin_manager=manager)}
            self.assertIn("grid-text-stats", entries)
            self.assertFalse(entries["grid-text-stats"]["installed"])
            self.assertEqual(entries["grid-text-stats"]["status"], "importable")
            self.assertIn("grid-text-stats", catalog_list_text("text stats", plugin_manager=manager))
            info = catalog_info_text("grid-text-stats", plugin_manager=manager)
            self.assertIn("local-only", info)
            self.assertIn("plugin id:   text-stats", info)

            result = import_catalog_entry("grid-text-stats", plugin_manager=manager)
            self.assertTrue(result["ok"], result)
            self.assertFalse(result["plugin"]["enabled"])
            self.assertEqual(result["plugin_id"], "text-stats")
            self.assertTrue(manager.info("text-stats")["integrity_ok"])

            manager.set_enabled("text-stats", True)
            output = manager.run_tool("text-stats", "hello world hello")
            self.assertIn('"words": 3', output)
            self.assertIn('"term": "hello"', output)

            again = import_catalog_entry("grid-text-stats", plugin_manager=manager)
            self.assertFalse(again["ok"])
            self.assertIn("already installed", again["error"])
            installed = {
                row["id"]: row for row in plugin_catalog_entries(plugin_manager=manager)
            }
            self.assertTrue(installed["grid-text-stats"]["installed"])
            self.assertIn("installed", catalog_list_text("text stats", plugin_manager=manager))
            self.assertIn("grid-text-stats", catalog_info_text("grid-text-stats", plugin_manager=manager))
            refused = import_catalog_entry("context-mode", plugin_manager=manager)
            self.assertFalse(refused["ok"])
            self.assertIn("not importable", refused["error"])

    def test_plugin_install_ignores_generated_bytecode_cache(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            manager = PluginManager(root / "plugins")
            source = self._make_tool(
                root,
                "cached-tool",
                "def run(input):\n    return 'ok:' + input\n",
            )
            cache = source / "__pycache__"
            cache.mkdir()
            (cache / "plugin.cpython-312.pyc").write_bytes(b"\x00\x01")
            (source / "plugin.pyo").write_bytes(b"\x00")
            row = manager.install(source)
            self.assertTrue(row["integrity_ok"])
            installed = manager.plugin_dir("cached-tool")
            self.assertFalse((installed / "__pycache__").exists())
            self.assertFalse((installed / "plugin.pyo").exists())
            manager.set_enabled("cached-tool", True)
            self.assertEqual(manager.run_tool("cached-tool", "value"), "ok:value")

    def test_catalog_import_ignores_bytecode_cache_in_checkout(self):
        from grid_core.plugin_catalog import import_catalog_entry

        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            source = repo / "examples" / "plugins" / "text-stats"
            shutil.copytree(ROOT / "examples" / "plugins" / "text-stats", source)
            cache = source / "__pycache__"
            cache.mkdir(exist_ok=True)
            (cache / "plugin.cpython-312.pyc").write_bytes(b"\x00")
            manager = PluginManager(repo / "installed-plugins")
            result = import_catalog_entry(
                "grid-text-stats", plugin_manager=manager, repo_root=repo
            )
            self.assertTrue(result["ok"], result)
            self.assertTrue(result["plugin"]["integrity_ok"])
            self.assertFalse(
                (manager.plugin_dir("text-stats") / "__pycache__").exists()
            )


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

    def test_plugin_slash_command_surface(self):
        tool = ToolPluginTests()._make_tool(
            self.root,
            "cli-tool",
            "def run(input):\n    return 'cli:' + input\n",
        )
        commands = requests.get(
            f"{self.base}/commands", headers=self.headers, timeout=5
        ).json()
        catalog = {row["name"]: row for row in commands["commands"]}
        self.assertIn("/plugins", catalog)
        self.assertIn("run", [sub["name"] for sub in catalog["/plugins"]["subcommands"]])

        def run_command(command):
            response = requests.post(
                f"{self.base}/command",
                headers=self.headers,
                json={"command": command},
                timeout=5,
            )
            self.assertEqual(response.status_code, 200, response.text)
            return response.json()["output"]

        self.assertIn("Installed", run_command(f"/plugins install {tool}"))
        self.assertIn("now enabled", run_command("/plugins enable cli-tool"))
        self.assertEqual(run_command("/plugins run cli-tool | hi"), "cli:hi")
        self.assertIn("cli-tool", run_command("/plugins list"))
        self.assertIn("now disabled", run_command("/plugins disable cli-tool"))
        self.assertIn("Removed", run_command("/plugins remove cli-tool"))

    def test_plugin_catalog_endpoints_and_import(self):
        catalog = requests.get(
            f"{self.base}/plugins/catalog", headers=self.headers, timeout=5
        )
        self.assertEqual(catalog.status_code, 200)
        entries = {row["id"]: row for row in catalog.json()["entries"]}
        self.assertIn("grid-text-stats", entries)
        self.assertFalse(entries["grid-text-stats"]["installed"])
        self.assertEqual(entries["grid-text-stats"]["status"], "importable")

        imported = requests.post(
            f"{self.base}/plugins/catalog/import",
            headers=self.headers,
            json={"id": "grid-text-stats"},
            timeout=5,
        )
        self.assertEqual(imported.status_code, 200, imported.text)
        payload = imported.json()
        self.assertTrue(payload["ok"])
        self.assertEqual(payload["plugin_id"], "text-stats")
        self.assertFalse(payload["plugin"]["enabled"])

        listing = requests.get(
            f"{self.base}/plugins", headers=self.headers, timeout=5
        ).json()
        self.assertEqual(listing["count"], 1)
        self.assertEqual(listing["plugins"][0]["id"], "text-stats")
        self.assertFalse(listing["plugins"][0]["enabled"])

        catalog_after = requests.get(
            f"{self.base}/plugins/catalog", headers=self.headers, timeout=5
        ).json()
        by_id = {row["id"]: row for row in catalog_after["entries"]}
        self.assertTrue(by_id["grid-text-stats"]["installed"])

        repeated = requests.post(
            f"{self.base}/plugins/catalog/import",
            headers=self.headers,
            json={"id": "grid-text-stats"},
            timeout=5,
        )
        self.assertEqual(repeated.status_code, 400)
        refused = requests.post(
            f"{self.base}/plugins/catalog/import",
            headers=self.headers,
            json={"id": "context-mode"},
            timeout=5,
        )
        self.assertEqual(refused.status_code, 400)

    def test_plugin_tool_run_endpoint(self):
        tool = ToolPluginTests()._make_tool(
            self.root,
            "api-tool",
            "def run(input):\n    return 'tool:' + input\n",
        )
        installed = requests.post(
            f"{self.base}/plugins/install",
            headers=self.headers,
            json={"path": str(tool)},
            timeout=5,
        )
        self.assertEqual(installed.status_code, 200)
        disabled = requests.post(
            f"{self.base}/plugins/tool/run",
            headers=self.headers,
            json={"id": "api-tool", "input": "hi"},
            timeout=5,
        )
        self.assertEqual(disabled.status_code, 400)
        requests.post(
            f"{self.base}/plugins/action",
            headers=self.headers,
            json={"id": "api-tool", "action": "enable"},
            timeout=5,
        )
        result = requests.post(
            f"{self.base}/plugins/tool/run",
            headers=self.headers,
            json={"id": "api-tool", "input": "hi"},
            timeout=5,
        )
        self.assertEqual(result.status_code, 200)
        self.assertEqual(result.json()["result"], "tool:hi")


if __name__ == "__main__":
    unittest.main()
