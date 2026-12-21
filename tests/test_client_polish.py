import json
import os
import tempfile
import time
import unittest
from pathlib import Path

import requests

from grid_api import GridAPIServer, ThreadStore
from grid_dna import DnaStore

ROOT = Path(__file__).resolve().parent.parent
WEB_DIST = ROOT / "web" / "dist"


class FakeBackend:
    type = "ollama"
    model = "fake-model"
    base_url = "http://fake-ollama"

    def __init__(self):
        self.chat_calls = []

    @staticmethod
    def fetch_models(backend_type, base_url):
        return ["fake-model"]

    def chat(self, messages, temperature=0.2):
        self.chat_calls.append(messages)
        return "It changed the old line to the new line."


class FakeOrchestrator:
    def __init__(self):
        self.backend = FakeBackend()

    def process(self, prompt, stream=True, stream_cb=None):
        if stream and callable(stream_cb):
            stream_cb(f"echo: {prompt}")
        return f"echo: {prompt}"


def browser_executable():
    candidates = [
        os.environ.get("GRID_CHROME_PATH", ""),
        r"C:\Program Files\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
    ]
    for candidate in candidates:
        if candidate and Path(candidate).is_file():
            return candidate
    return None


def start_server(
    root: Path,
    *,
    max_context: int = 12000,
    max_question: int = 4000,
) -> GridAPIServer:
    config = {
        "permissions": {"mode": "read_only"},
        "plugins": {"dir": str(root / "plugins")},
        "api": {
            "canvas_file": str(root / "canvas.json"),
            "side_chat_max_context_chars": max_context,
            "side_chat_max_question_chars": max_question,
        },
        "web": {"dist_dir": str(WEB_DIST), "session_ttl_seconds": 600},
        "dna": {
            "token_file": str(root / "dna_token"),
            "max_turns_per_room": 20,
            "token_budget_per_room": 1_000_000,
        },
    }
    config_path = root / "config.json"
    config_path.write_text(json.dumps(config, indent=2), encoding="utf-8")
    server = GridAPIServer(
        FakeOrchestrator(),
        config=config,
        token="test-token",
        host="127.0.0.1",
        port=0,
        thread_store=ThreadStore(root / "threads.json"),
        dna_store=DnaStore(root / "dna"),
        enable_dna_wake=False,
        refs_dir=root / "rea",
        config_path=config_path,
    )
    if not server.start():
        raise RuntimeError("could not start test server")
    return server


class ClientPolishAPITests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.server = start_server(self.root, max_context=800, max_question=300)
        self.base = f"http://127.0.0.1:{self.server.port}"
        self.api = f"{self.base}/api/v1"
        self.headers = {"Authorization": "Bearer test-token"}

    def tearDown(self):
        self.server.stop()
        self.tmp.cleanup()

    def test_pwa_manifest_service_worker_headers_and_index_meta(self):
        manifest = requests.get(f"{self.base}/manifest.webmanifest", timeout=5)
        self.assertEqual(manifest.status_code, 200)
        self.assertIn("manifest+json", manifest.headers.get("Content-Type", ""))
        data = manifest.json()
        self.assertEqual(data["name"], "GRID Command Deck")
        self.assertEqual(data["start_url"], "/")
        self.assertEqual(data["display"], "standalone")
        self.assertTrue(any(icon["src"] == "/grid-mark.svg" for icon in data["icons"]))

        worker = requests.get(f"{self.base}/sw.js", timeout=5)
        self.assertEqual(worker.status_code, 200)
        self.assertIn("javascript", worker.headers.get("Content-Type", ""))
        self.assertEqual(worker.headers.get("Service-Worker-Allowed"), "/")
        self.assertIn("no-store", worker.headers.get("Cache-Control", ""))
        self.assertIn("grid-shell", worker.text)
        self.assertIn("/api/", worker.text)

        index = requests.get(f"{self.base}/", timeout=5)
        self.assertEqual(index.status_code, 200)
        self.assertIn('rel="manifest"', index.text)
        self.assertIn("apple-mobile-web-app-capable", index.text)
        self.assertIn("/assets/", index.text)

    def test_side_chat_endpoint_auth_context_caps_and_failures(self):
        url = f"{self.api}/agent/side"
        payload = {
            "threadId": "thr_side",
            "question": "What changed?",
            "context": [
                {"kind": "user", "text": "please rename the variable"},
                {"kind": "assistant", "text": "A" * 1200},
                {"kind": "tool", "name": "write_file", "result": "B" * 400},
            ],
        }
        response = requests.post(url, json=payload, headers=self.headers, timeout=5)
        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertTrue(body["ok"])
        self.assertEqual(body["answer"], "It changed the old line to the new line.")
        self.assertLessEqual(body["context_chars"], 800)
        call = self.server.orchestrator.backend.chat_calls[-1]
        self.assertEqual(call[0]["role"], "system")
        self.assertIn("side-chat", call[0]["content"])
        self.assertIn("What changed?", call[1]["content"])
        self.assertIn("please rename the variable", call[1]["content"])
        self.assertNotIn("B" * 100, call[1]["content"])

        empty = requests.post(
            url, json={"question": "   "}, headers=self.headers, timeout=5
        )
        self.assertEqual(empty.status_code, 400)
        long_question = requests.post(
            url, json={"question": "q" * 301}, headers=self.headers, timeout=5
        )
        self.assertEqual(long_question.status_code, 400)
        self.assertIn("too long", long_question.json()["error"])
        no_auth = requests.post(
            url,
            json={"question": "hello"},
            headers={"Origin": "http://127.0.0.1:9"},
            timeout=5,
        )
        self.assertIn(no_auth.status_code, (401, 403))

        self.server.orchestrator.backend = object()
        unavailable = requests.post(
            url, json={"question": "hello"}, headers=self.headers, timeout=5
        )
        self.assertEqual(unavailable.status_code, 503)


class ClientPolishBrowserTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.server = start_server(self.root)
        self.base = f"http://127.0.0.1:{self.server.port}"
        self.errors: list[str] = []
        self._pw = None
        self._browser = None
        self._context = None
        self.page = None

    def tearDown(self):
        try:
            if self._context is not None:
                self._context.close()
        finally:
            try:
                if self._browser is not None:
                    self._browser.close()
            finally:
                try:
                    if self._pw is not None:
                        self._pw.__exit__(None, None, None)
                finally:
                    self.server.stop()
                    self.tmp.cleanup()

    def _open_page(self, init_script: str = ""):
        try:
            from playwright.sync_api import sync_playwright
        except ImportError:
            self.skipTest("playwright is not installed")
        if not (WEB_DIST / "index.html").is_file():
            self.skipTest("web/dist is not built")
        executable = browser_executable()
        if not executable:
            self.skipTest("no local Chrome/Edge executable found")
        self._pw = sync_playwright()
        playwright = self._pw.__enter__()
        self._browser = playwright.chromium.launch(
            executable_path=executable,
            headless=True,
            args=["--use-gl=angle", "--enable-webgl", "--ignore-gpu-blocklist"],
        )
        self._context = self._browser.new_context(
            viewport={"width": 1440, "height": 960}
        )
        page = self._context.new_page()
        self.page = page
        page.on("pageerror", lambda exc: self.errors.append(str(exc)))
        if init_script:
            page.add_init_script(init_script)
        page.goto(self.base + "/", wait_until="networkidle")
        page.wait_for_timeout(300)
        page.fill("#pair-code", self.server.pairing.status()["code"])
        page.click("button[type=submit]")
        page.wait_for_selector(".app-shell", timeout=15000)
        return page

    def test_diffs_ghost_suggestion_side_chat_and_notifications(self):
        diff_text = (
            "Updated the parser:\n\n"
            "```diff\n"
            "--- a/demo.py\n"
            "+++ b/demo.py\n"
            "@@ -1 +1 @@\n"
            "-old line\n"
            "+new line\n"
            "```\n\n"
            "The change is ready for review."
        )
        self.server.threads.put(
            "thr_polish",
            [
                {"role": "user", "content": "Rename old to new"},
                {"role": "assistant", "content": diff_text},
            ],
        )
        init_script = """
            (() => {
              try { localStorage.setItem("grid.web.activeThread", "thr_polish"); } catch (_) {}
              class FakeNotification {
                constructor(title, options) {
                  this.title = title;
                  this.options = options || {};
                  window.__gridNotifications = window.__gridNotifications || [];
                  window.__gridNotifications.push({ title, body: this.options.body || "", tag: this.options.tag || "" });
                }
                close() {}
                static permission = "granted";
                static requestPermission() { return Promise.resolve("granted"); }
              }
              window.Notification = FakeNotification;
            })();
        """
        page = self._open_page(init_script)
        page.wait_for_selector(".diff-view", timeout=10000)
        self.assertGreaterEqual(page.locator(".diff-add").count(), 1)
        self.assertGreaterEqual(page.locator(".diff-del").count(), 1)
        self.assertIn("new line", page.locator(".diff-view").inner_text())
        self.assertNotIn("-old line", page.locator(".briefing-card").inner_text())

        ghost = page.locator(".ghost-suggestion")
        ghost.wait_for(timeout=5000)
        self.assertIn(
            "Review this diff and summarize the key changes", ghost.inner_text()
        )
        page.locator(".composer-input").click()
        page.keyboard.press("Tab")
        self.assertEqual(
            page.locator(".composer-input").input_value(),
            "Review this diff and summarize the key changes",
        )
        self.assertEqual(page.locator(".ghost-suggestion").count(), 0)
        page.locator(".composer-input").fill("")

        page.locator(".side-chat-launch").click()
        panel = page.locator(".side-chat-panel")
        panel.wait_for(timeout=5000)
        self.assertIn("SIDE CHAT", panel.inner_text())
        page.locator(".side-chat-input").fill("What changed in this thread?")
        page.locator(".side-chat-input").press("Enter")
        page.wait_for_selector(".side-chat-message.assistant:not(.pending)", timeout=10000)
        self.assertIn(
            "It changed the old line to the new line.",
            page.locator(".side-chat-message.assistant").inner_text(),
        )
        self.assertGreaterEqual(
            len(self.server.orchestrator.backend.chat_calls), 1
        )
        side_messages = self.server.orchestrator.backend.chat_calls[-1]
        self.assertIn("Rename old to new", side_messages[1]["content"])
        self.assertIn("What changed in this thread?", side_messages[1]["content"])
        page.locator('.side-chat-head button[aria-label="Close side chat"]').click()
        self.assertEqual(page.locator(".side-chat-panel").count(), 0)

        toggle = page.locator(".notify-toggle")
        toggle.wait_for(timeout=5000)
        self.assertEqual(toggle.get_attribute("aria-pressed"), "false")
        toggle.click()
        page.wait_for_function(
            """() => localStorage.getItem("grid.web.notifications") === "1" """,
            timeout=5000,
        )
        self.assertEqual(toggle.get_attribute("aria-pressed"), "true")
        page.evaluate(
            """() => {
              Object.defineProperty(document, "hidden", { configurable: true, get: () => true });
            }"""
        )
        page.locator(".composer-input").fill("hello after enabling notifications")
        page.locator(".send-btn").click()
        page.wait_for_function(
            "() => (window.__gridNotifications || []).length > 0", timeout=10000
        )
        notifications = page.evaluate("() => window.__gridNotifications || []")
        self.assertTrue(
            any(
                item.get("title") == "GRID finished"
                and "hello after enabling notifications" in item.get("body", "")
                for item in notifications
            ),
            notifications,
        )
        self.assertEqual(self.errors, [])

    def test_slash_autocomplete_uses_host_catalog_and_nested_subcommands(self):
        page = self._open_page()
        composer = page.locator(".composer-input")
        composer.click()
        composer.fill("/sche")
        palette = page.locator(".slash-palette")
        palette.wait_for(timeout=5000)
        self.assertIn("/schedule", palette.inner_text())
        composer.fill("/schedule ")
        page.wait_for_function(
            "() => document.querySelector('.slash-palette')?.innerText.includes('add')",
            timeout=5000,
        )
        self.assertIn("add", palette.inner_text())
        composer.fill("/life goal ")
        page.wait_for_function(
            "() => document.querySelector('.slash-palette')?.innerText.includes('done')",
            timeout=5000,
        )
        text = palette.inner_text()
        self.assertIn("add", text)
        self.assertIn("done", text)
        composer.fill("/ops ")
        page.wait_for_function(
            "() => document.querySelector('.slash-palette')?.innerText.includes('storage')",
            timeout=5000,
        )
        self.assertIn("diagnostics", palette.inner_text())
        composer.fill("/canvas")
        palette.wait_for(timeout=5000)
        self.assertIn("/canvas", palette.inner_text())
        self.assertEqual(self.errors, [])

    def test_settings_shows_plugins_card_and_catalog_import(self):
        page = self._open_page()
        page.locator(".workspace-tab", has_text="Settings").click()
        card = page.locator(".plugins-card")
        card.wait_for(timeout=5000)
        self.assertIn("Plugins", card.inner_text())
        self.assertIn("No plugins installed yet", card.inner_text())
        catalog_row = page.locator('.plugin-catalog-row[data-catalog="grid-text-stats"]')
        catalog_row.wait_for(timeout=5000)
        self.assertIn("grid-text-stats", catalog_row.inner_text())
        self.assertIn("AVAILABLE", catalog_row.inner_text())
        catalog_row.locator(".plugin-catalog-import-btn").click()
        catalog_row.locator(".plugin-catalog-confirm-btn").click()
        installed = page.locator('.plugin-row[data-plugin="text-stats"]')
        installed.wait_for(timeout=10000)
        self.assertIn("DISABLED", installed.inner_text())
        self.assertIn("VERIFIED", installed.inner_text())
        self.assertIn("plugin_text_stats", installed.inner_text())
        installed.locator(".plugin-toggle-btn").click()
        page.wait_for_function(
            "() => document.querySelector('.plugin-row[data-plugin=\"text-stats\"]')?.innerText.includes('ENABLED')",
            timeout=10000,
        )
        installed.locator(".plugin-tool-row input").fill("hello world hello")
        installed.locator(".plugin-run-btn").click()
        result = page.locator(".plugin-result")
        result.wait_for(timeout=10000)
        self.assertIn('"words": 3', result.inner_text())
        self.assertEqual(self.errors, [])


if __name__ == "__main__":
    unittest.main()
