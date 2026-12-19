import json
import tempfile
import threading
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

    @staticmethod
    def fetch_models(backend_type, base_url):
        return ["fake-model"]


class FakeOrchestrator:
    def __init__(self):
        self.backend = FakeBackend()
        self.prompts = []

    def process(self, prompt, stream=True, stream_cb=None):
        self.prompts.append(prompt)
        if stream and callable(stream_cb):
            stream_cb(f"echo: {prompt}")
        return f"echo: {prompt}"


def browser_executable():
    import os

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


def start_server(root: Path) -> GridAPIServer:
    config = {
        "permissions": {"mode": "read_only"},
        "api": {"canvas_file": str(root / "canvas.json")},
        "web": {"dist_dir": str(WEB_DIST), "session_ttl_seconds": 600},
        "dna": {
            "token_file": str(root / "dna_token"),
            "max_turns_per_room": 20,
            "token_budget_per_room": 1_000_000,
        },
        "gateway": {
            "channels": {
                "webhook": {
                    "enabled": True,
                    "url": "https://bridge.test/hook",
                    "inbound_secret": "hook-shh",
                    "allowed_user_ids": ["local"],
                },
                "slack": {
                    "enabled": False,
                    "webhook_url": "",
                    "inbound_secret": "",
                    "allowed_user_ids": [],
                    "allowed_channel_ids": [],
                },
            }
        },
        "scheduler": {
            "enabled": True,
            "store_file": str(root / "schedules.json"),
            "poll_interval_seconds": 0.5,
        },
        "updates": {
            "enabled": True,
            "repo": "rounakagrawal7/GridSetup",
            "download_dir": str(root / "updates"),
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


class WebPhaseFeatureTests(unittest.TestCase):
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
        page.on(
            "console",
            lambda msg: self.errors.append(msg.text)
            if msg.type == "error" and "401" not in msg.text
            else None,
        )
        if init_script:
            page.add_init_script(init_script)
        page.goto(self.base + "/", wait_until="networkidle")
        page.wait_for_timeout(400)
        page.fill("#pair-code", self.server.pairing.status()["code"])
        page.click("button[type=submit]")
        page.wait_for_selector(".app-shell", timeout=15000)
        return page

    def _wait_until(self, predicate, timeout: float = 8.0, message: str = ""):
        deadline = time.time() + timeout
        while time.time() < deadline:
            try:
                if predicate():
                    return
            except Exception:
                pass
            try:
                # Pump Playwright's event loop so page.route handlers and
                # timers keep running while polling.
                if self.page is not None:
                    self.page.wait_for_timeout(45)
                else:
                    time.sleep(0.05)
            except Exception:
                time.sleep(0.05)
        self.fail(message or "condition was not met in time")

    def test_voice_mode_and_wake_word_browser(self):
        page = self._open_page(
            """
            (() => {
              try { localStorage.setItem("grid.sound.enabled.v1", "false"); } catch (_) {}
              window.__allRecs = [];
              class FakeSpeechRecognition {
                constructor() {
                  this.continuous = false;
                  this.interimResults = false;
                  this.lang = "";
                  this.onresult = null;
                  this.onerror = null;
                  this.onend = null;
                  this._active = false;
                  window.__allRecs.push(this);
                }
                start() {
                  this._active = true;
                }
                stop() {
                  this._active = false;
                  if (this.onend) this.onend();
                }
                abort() {
                  this._active = false;
                }
                emit(text, isFinal = true) {
                  const alt = { transcript: text, confidence: 0.95 };
                  const result = { isFinal, length: 1, 0: alt, [0]: alt };
                  if (this.onresult) this.onresult({ resultIndex: 0, results: [result] });
                }
              }
              window.SpeechRecognition = FakeSpeechRecognition;
              window.webkitSpeechRecognition = FakeSpeechRecognition;
              window.__emitVoice = (text, isFinal = true) => {
                const rec = [...window.__allRecs].reverse().find((item) => item._active && item.onresult);
                if (!rec) return false;
                rec.emit(text, isFinal);
                return true;
              };
              window.__hasActiveRec = () =>
                window.__allRecs.some((item) => item._active && item.onresult);
              window.__spoken = [];
              window.SpeechSynthesisUtterance = class {
                constructor(text) {
                  this.text = text;
                  this.onstart = null;
                  this.onend = null;
                  this.onerror = null;
                }
              };
              Object.defineProperty(window, "speechSynthesis", {
                configurable: true,
                value: {
                  getVoices: () => [],
                  addEventListener: () => {},
                  removeEventListener: () => {},
                  cancel: () => {},
                  speak: (utterance) => {
                    window.__spoken.push(String(utterance.text || ""));
                    setTimeout(() => utterance.onstart && utterance.onstart(), 5);
                    setTimeout(() => utterance.onend && utterance.onend(), 70);
                  },
                },
              });
            })();
            """
        )
        # Voice conversation mode: continuous listening, auto-send, auto-speak.
        page.locator(".voice-mode-toggle").click()
        page.wait_for_selector(".voice-mode-panel", timeout=5000)
        self._wait_until(
            lambda: "Listening" in page.locator(".voice-phase").inner_text(),
            message="voice mode should enter listening state",
        )
        self._wait_until(
            lambda: page.evaluate("window.__hasActiveRec()"),
            message="fake speech recognition should be active",
        )
        self.assertTrue(page.evaluate("window.__emitVoice('what is the weather today')"))
        self._wait_until(
            lambda: any("what is the weather today" in p for p in self.server.orchestrator.prompts),
            message="voice command should be auto-submitted to the agent",
        )
        self._wait_until(
            lambda: "echo: what is the weather today" in page.locator(".chat-stream").inner_text(),
            message="agent reply should render in chat",
        )
        self._wait_until(
            lambda: any("echo: what is the weather today" in text for text in page.evaluate("window.__spoken")),
            message="voice mode should auto-speak the reply",
        )

        # Turn off conversation mode and switch to wake-word mode.
        page.locator(".voice-mode-toggle").click()
        page.wait_for_selector(".voice-mode-panel", state="detached", timeout=5000)
        page.locator(".wake-toggle").click()
        page.wait_for_selector(".voice-mode-panel", timeout=5000)
        self._wait_until(
            lambda: "Say “Hey GRID”" in page.locator(".voice-phase").inner_text(),
            message="wake mode should show the wake prompt",
        )
        self._wait_until(
            lambda: page.evaluate("window.__hasActiveRec()"),
            message="wake listener should become active",
        )
        # Speech without the wake phrase is ignored.
        self.assertTrue(page.evaluate("window.__emitVoice('just chatting around')"))
        page.wait_for_timeout(1400)
        self.assertEqual(
            sum(1 for p in self.server.orchestrator.prompts if "just chatting" in p), 0
        )
        # Wake phrase alone pauses for a command, then command is submitted.
        self.assertTrue(page.evaluate("window.__emitVoice('Hey GRID')"))
        self._wait_until(
            lambda: "Listening for your command" in page.locator(".voice-phase").inner_text(),
            timeout=4.0,
            message="wake phrase should transition to command listening",
        )
        page.wait_for_timeout(1300)
        self.assertIn("Listening for your command", page.locator(".voice-phase").inner_text())
        self._wait_until(
            lambda: page.evaluate("window.__hasActiveRec()"),
            message="wake listener should stay active while awaiting command",
        )
        self.assertTrue(page.evaluate("window.__emitVoice('turn on the lights')"))
        self._wait_until(
            lambda: "turn on the lights" in self.server.orchestrator.prompts,
            message="post-wake command should be submitted",
        )
        self._wait_until(
            lambda: "echo: turn on the lights" in page.locator(".chat-stream").inner_text(),
            message="post-wake reply should render",
        )
        self._wait_until(
            lambda: any("echo: turn on the lights" in text for text in page.evaluate("window.__spoken")),
            message="wake reply should be spoken",
        )
        self.assertEqual(self.errors, [])

    def test_voice_mode_host_stt_fallback(self):
        page = self._open_page(
            """
            (() => {
              try { localStorage.setItem("grid.sound.enabled.v1", "false"); } catch (_) {}
              try {
                Object.defineProperty(window, "SpeechRecognition", { value: undefined, configurable: true });
                Object.defineProperty(window, "webkitSpeechRecognition", { value: undefined, configurable: true });
              } catch (_) {
                window.SpeechRecognition = undefined;
                window.webkitSpeechRecognition = undefined;
              }
              Object.defineProperty(navigator, "mediaDevices", {
                value: {
                  getUserMedia: async () => ({ getTracks: () => [{ stop() {} }] }),
                },
                configurable: true,
              });
              class FakeMediaRecorder {
                constructor(stream, options) {
                  this.stream = stream;
                  this.mimeType = (options && options.mimeType) || "audio/webm";
                  this.state = "inactive";
                  this.ondataavailable = null;
                  this.onstop = null;
                  this.onerror = null;
                  this._timer = null;
                }
                static isTypeSupported() { return true; }
                start() {
                  this.state = "recording";
                  this._timer = setTimeout(() => {
                    if (this.state === "inactive") return;
                    this.state = "inactive";
                    if (this.ondataavailable) {
                      this.ondataavailable({ data: new Blob(["voice-chunk"], { type: this.mimeType }) });
                    }
                    if (this.onstop) this.onstop();
                  }, 90);
                }
                stop() {
                  if (this.state === "inactive") return;
                  this.state = "inactive";
                  if (this._timer) clearTimeout(this._timer);
                  if (this.onstop) this.onstop();
                }
              }
              window.MediaRecorder = FakeMediaRecorder;
              window.__spoken = [];
              window.SpeechSynthesisUtterance = class {
                constructor(text) {
                  this.text = text;
                  this.onstart = null;
                  this.onend = null;
                  this.onerror = null;
                }
              };
              Object.defineProperty(window, "speechSynthesis", {
                configurable: true,
                value: {
                  getVoices: () => [],
                  addEventListener: () => {},
                  removeEventListener: () => {},
                  cancel: () => {},
                  speak: (utterance) => {
                    window.__spoken.push(String(utterance.text || ""));
                    setTimeout(() => utterance.onstart && utterance.onstart(), 5);
                    setTimeout(() => utterance.onend && utterance.onend(), 70);
                  },
                },
              });
            })();
            """
        )
        state = {"text": ""}
        transcribe_calls = []

        def stt_status_route(route):
            route.fulfill(
                status=200,
                content_type="application/json",
                body=json.dumps(
                    {
                        "ok": True,
                        "enabled": True,
                        "engine": "auto",
                        "available": True,
                        "backend": "faster_whisper",
                        "model": "base",
                        "language": "",
                        "install_hint": "",
                    }
                ),
            )

        def stt_transcribe_route(route):
            text = state["text"]
            state["text"] = ""
            transcribe_calls.append(text)
            route.fulfill(
                status=200,
                content_type="application/json",
                body=json.dumps(
                    {
                        "ok": True,
                        "text": text,
                        "backend": "faster_whisper",
                        "model": "base",
                        "language": "en",
                    }
                ),
            )

        page.route("**/api/v1/stt/status", stt_status_route)
        page.route("**/api/v1/stt/transcribe", stt_transcribe_route)
        page.locator(".wake-toggle").click()
        page.wait_for_selector(".voice-mode-panel", timeout=5000)
        self._wait_until(
            lambda: "chunked" in page.locator(".voice-engine-label").inner_text().lower(),
            message="host STT fallback engine should be shown",
        )
        state["text"] = "Hey GRID"
        self._wait_until(
            lambda: "Listening for your command" in page.locator(".voice-phase").inner_text(),
            timeout=6.0,
            message="host STT wake phrase should be detected",
        )
        state["text"] = "hello from host voice"
        self._wait_until(
            lambda: "hello from host voice" in self.server.orchestrator.prompts,
            timeout=8.0,
            message="host STT voice command should be submitted",
        )
        self._wait_until(
            lambda: "echo: hello from host voice" in page.locator(".chat-stream").inner_text(),
            message="host voice reply should render",
        )
        self.assertTrue(transcribe_calls)
        self._wait_until(
            lambda: any("echo: hello from host voice" in text for text in page.evaluate("window.__spoken")),
            message="host voice reply should be spoken",
        )
        self.assertEqual(self.errors, [])

    def test_settings_updates_messaging_and_schedules_ui(self):
        sent = []
        self.server.gateway._transport = (
            lambda url, payload, timeout: sent.append((url, payload)) or {"ok": True}
        )
        page = self._open_page(
            """
            (() => {
              try { localStorage.setItem("grid.sound.enabled.v1", "false"); } catch (_) {}
            })();
            """
        )
        update_state = {"stage": 0, "downloaded": False}

        def update_status_route(route):
            route.fulfill(
                status=200,
                content_type="application/json",
                body=json.dumps(
                    {
                        "ok": True,
                        "enabled": True,
                        "current": "3.0.0",
                        "latest": "",
                        "update_available": False,
                        "repo": "rounakagrawal7/GridSetup",
                        "checked_at": 0,
                        "downloaded": None,
                    }
                ),
            )

        def update_check_route(route):
            update_state["stage"] = 1
            route.fulfill(
                status=200,
                content_type="application/json",
                body=json.dumps(
                    {
                        "ok": True,
                        "enabled": True,
                        "current": "3.0.0",
                        "latest": "3.2.0",
                        "update_available": True,
                        "repo": "rounakagrawal7/GridSetup",
                        "asset": {"name": "GRID-Setup-3.2.0.exe", "size": 10485760},
                        "notes": "Big release notes",
                        "checked_at": time.time(),
                        "downloaded": None,
                    }
                ),
            )

        def update_download_route(route):
            update_state["downloaded"] = True
            route.fulfill(
                status=200,
                content_type="application/json",
                body=json.dumps(
                    {
                        "ok": True,
                        "downloaded": {
                            "name": "GRID-Setup-3.2.0.exe",
                            "size": 10485760,
                            "sha256": "a" * 64,
                            "digest_verified": True,
                        },
                        "message": "Downloaded GRID-Setup-3.2.0.exe.",
                    }
                ),
            )

        def update_install_route(route):
            route.fulfill(
                status=200,
                content_type="application/json",
                body=json.dumps(
                    {
                        "ok": True,
                        "started": True,
                        "name": "GRID-Setup-3.2.0.exe",
                        "message": "Installer started.",
                    }
                ),
            )

        page.route("**/api/v1/update/status", update_status_route)
        page.route("**/api/v1/update/check", update_check_route)
        page.route("**/api/v1/update/download", update_download_route)
        page.route("**/api/v1/update/install", update_install_route)

        page.locator(".composer-input").fill("/settings")
        page.locator(".composer-input").press("Enter")
        page.wait_for_selector(".settings-workspace", timeout=5000)

        # Updates card flow.
        page.wait_for_selector(".update-card", timeout=5000)
        self._wait_until(
            lambda: "v3.0.0" in page.locator(".update-card").inner_text(),
            message="update card should show the current version",
        )
        page.locator(".update-check-btn").click()
        page.wait_for_selector(".update-available", timeout=5000)
        self.assertIn("3.2.0", page.locator(".update-available").inner_text())
        self.assertIn("Big release notes", page.locator(".update-available").inner_text())
        page.locator(".update-download-btn").click()
        page.wait_for_selector(".update-downloaded", timeout=5000)
        page.locator(".update-install-btn").click()
        self._wait_until(
            lambda: "Installer started." in page.locator(".update-card").inner_text(),
            message="installer started notice should show",
        )
        self.assertEqual(update_state["stage"], 1)
        self.assertTrue(update_state["downloaded"])

        # Gateway channel configuration (write-only secrets, no echo).
        page.wait_for_selector(".messaging-card", timeout=5000)
        page.locator('.gateway-channel-row[data-channel="slack"]').click()
        page.locator('input[name="gateway-slack-webhook_url"]').fill(
            "https://hooks.slack.test/services/abc"
        )
        page.locator('input[name="gateway-slack-allowed_user_ids"]').fill("U123")
        page.locator(".gateway-save-btn").click()
        self._wait_until(
            lambda: "Saved Slack" in page.locator(".messaging-card").inner_text(),
            message="Slack save notice should appear",
        )
        self.assertNotIn(
            "hooks.slack.test", page.locator("body").inner_text()
        )
        slack_row = page.locator('.gateway-channel-row[data-channel="slack"]')
        self.assertIn("SEND", slack_row.inner_text())
        saved = json.loads((self.root / "config.json").read_text(encoding="utf-8"))
        self.assertEqual(
            saved["gateway"]["channels"]["slack"]["webhook_url"],
            "https://hooks.slack.test/services/abc",
        )
        self.assertTrue(saved["gateway"]["channels"]["slack"]["enabled"])
        # Reload created a fresh gateway hub; re-attach the fake transport
        # before sending so the test never reaches the network.
        self.server.gateway._transport = (
            lambda url, payload, timeout: sent.append((url, payload)) or {"ok": True}
        )
        # Send a test message through the configured channel.
        page.locator(".gateway-test-channel").select_option("slack")
        page.locator(".gateway-test-text").fill("hello from the UI")
        page.locator(".gateway-test-send-btn").click()
        self._wait_until(
            lambda: "Sent via slack." in page.locator(".messaging-card").inner_text(),
            message="gateway send notice should appear",
        )
        self.assertEqual(sent[-1][1]["text"], "hello from the UI")

        # Scheduled prompt lifecycle.
        page.locator(".schedule-prompt-input").fill("Morning brief")
        page.locator(".schedule-when-input").fill("in 10m")
        page.locator(".schedule-channel-select").select_option("slack")
        page.locator(".schedule-add-btn").click()
        page.wait_for_selector(".schedule-row", timeout=5000)
        row = page.locator(".schedule-row").first
        row_text = row.inner_text()
        self.assertIn("Morning brief", row_text)
        self.assertIn("active", row_text.lower())
        self.assertIn("via slack", row_text.lower())
        row.locator(".schedule-pause-btn").click()
        self._wait_until(
            lambda: "paused" in page.locator(".schedule-row").first.inner_text().lower(),
            message="schedule should pause",
        )
        page.locator(".schedule-row").first.locator(".schedule-resume-btn").click()
        self._wait_until(
            lambda: "active" in page.locator(".schedule-row").first.inner_text().lower(),
            message="schedule should resume",
        )
        page.locator(".schedule-row").first.locator(".schedule-run-btn").click()
        self._wait_until(
            lambda: "echo: Morning brief" in page.locator(".schedule-row").first.inner_text(),
            timeout=8.0,
            message="schedule run should show the reply",
        )
        self.assertTrue(
            any(
                p["text"].endswith("echo: Morning brief") and "Morning brief" in p["text"]
                for _u, p in sent
            )
        )
        page.locator(".schedule-row").first.locator(".schedule-remove-btn").click()
        page.wait_for_selector(".schedule-row", state="detached", timeout=5000)
        self.assertEqual(self.errors, [])

    def test_cinematic_mode_and_voice_modal_controls(self):
        page = self._open_page(
            """
            (() => {
              try { localStorage.setItem("grid.sound.enabled.v1", "false"); } catch (_) {}
            })();
            """
        )
        page.locator(".cinematic-launch-btn").click()
        page.wait_for_selector(".cinematic-overlay", timeout=5000)
        self.assertIn("CINEMATIC CORE", page.locator(".cinematic-overlay").inner_text())
        page.wait_for_selector(".cinematic-waveform", timeout=5000)
        self.assertIn("state-idle", page.locator(".cinematic-overlay").get_attribute("class") or "")
        page.keyboard.press("Escape")
        page.wait_for_selector(".cinematic-overlay", state="detached", timeout=5000)
        page.keyboard.press("c")
        page.wait_for_selector(".cinematic-overlay", timeout=5000)
        page.locator(".cinematic-exit").click()
        page.wait_for_selector(".cinematic-overlay", state="detached", timeout=5000)

        # Voice modal exposes voice mode, wake word and interface sound toggles.
        page.locator(".composer-input").fill("/settings")
        page.locator(".composer-input").press("Enter")
        page.wait_for_selector(".settings-workspace", timeout=5000)
        page.locator(".settings-quick-card button", has_text="Voice settings").click()
        page.wait_for_selector(".voice-panel", timeout=5000)
        text = page.locator(".voice-panel").inner_text()
        lowered = text.lower()
        self.assertIn("voice conversation & wake word", lowered)
        self.assertIn("voice mode off", lowered)
        self.assertIn("wake word off", lowered)
        self.assertIn("interface sound effects", lowered)
        self.assertIn("cinematic", lowered)
        page.locator(".voice-panel button[aria-label='Close']").click()
        page.wait_for_selector(".voice-panel", state="detached", timeout=5000)
        self.assertEqual(self.errors, [])

    def test_steering_active_run_from_composer(self):
        state = {
            "started": threading.Event(),
            "release": threading.Event(),
            "steered": [],
        }
        original = self.server.orchestrator.process

        def process(
            prompt,
            stream=True,
            stream_cb=None,
            steer_provider=None,
            checkpoint=None,
            resume_state=None,
        ):
            if callable(stream_cb):
                stream_cb("working adjusted")
            state["started"].set()
            state["release"].wait(timeout=8)
            texts = (
                list(steer_provider() or [])
                if callable(steer_provider)
                else []
            )
            state["steered"].extend(str(text) for text in texts)
            return "working adjusted"

        self.server.orchestrator.process = process
        try:
            page = self._open_page()
            page.locator(".composer-input").fill("start task")
            page.locator(".composer-input").press("Enter")
            self.assertTrue(state["started"].wait(6))
            page.wait_for_selector(".status-pill.running", timeout=5000)
            page.locator(".composer-input").fill("change course")
            page.locator(".composer-input").press("Enter")
            page.locator(
                ".note-row", has_text="Steering queued"
            ).wait_for(timeout=5000)
            state["release"].set()
            page.locator(
                ".briefing-card", has_text="working adjusted"
            ).wait_for(timeout=8000)
            self.assertEqual(state["steered"], ["change course"])
            self.assertIn(
                "Steering applied",
                page.locator(".chat-stream").inner_text(),
            )
            self.assertEqual(self.errors, [])
        finally:
            state["release"].set()
            self.server.orchestrator.process = original

    def test_web_attaches_to_active_run_and_reconnects(self):
        state = {"started": threading.Event(), "release": threading.Event()}
        original = self.server.orchestrator.process

        def process(
            prompt,
            stream=True,
            stream_cb=None,
            steer_provider=None,
            checkpoint=None,
            resume_state=None,
        ):
            state["started"].set()
            state["release"].wait(timeout=8)
            if callable(stream_cb):
                stream_cb("resumed attached answer")
            return "resumed attached answer"

        self.server.orchestrator.process = process
        api_thread = None
        try:
            page = self._open_page()
            base = f"http://127.0.0.1:{self.server.port}/api/v1"
            headers = {"Authorization": "Bearer test-token"}
            api_events = []

            def run_api():
                with requests.post(
                    base + "/agent",
                    json={
                        "threadId": "thr_web_attach",
                        "runId": "run_web_attach",
                        "displayPrompt": "attached task",
                        "messages": [
                            {
                                "id": "m1",
                                "role": "user",
                                "content": "attached task",
                            }
                        ],
                    },
                    headers=headers,
                    stream=True,
                    timeout=15,
                ) as response:
                    for line in response.iter_lines(
                        chunk_size=1, decode_unicode=True
                    ):
                        if not line or not line.startswith("data:"):
                            continue
                        try:
                            event = json.loads(line[5:].strip())
                        except json.JSONDecodeError:
                            continue
                        api_events.append(event)
                        if event.get("type") in ("RUN_FINISHED", "RUN_ERROR"):
                            break

            api_thread = threading.Thread(target=run_api, daemon=True)
            api_thread.start()
            self.assertTrue(state["started"].wait(6))
            page.locator(".attach-banner").wait_for(timeout=10000)
            self.assertIn(
                "attached task", page.locator(".attach-banner").inner_text()
            )
            route_state = {"calls": 0}

            def resume_route(route):
                route_state["calls"] += 1
                if route_state["calls"] == 1:
                    route.fulfill(
                        status=503,
                        content_type="application/json",
                        body='{"ok":false,"error":"host restarting"}',
                    )
                else:
                    route.continue_()

            page.route("**/api/v1/agent/resume", resume_route)
            page.locator(".attach-banner button", has_text="Attach").click()
            page.locator(
                ".reconnect-banner", has_text="Connection lost"
            ).wait_for(timeout=5000)
            state["release"].set()
            page.locator(
                ".briefing-card", has_text="resumed attached answer"
            ).wait_for(timeout=10000)
            page.wait_for_selector(
                ".reconnect-banner", state="detached", timeout=5000
            )
            self.assertGreaterEqual(route_state["calls"], 2)
            api_thread.join(timeout=8)
            self.assertFalse(api_thread.is_alive())
            unexpected = [
                error
                for error in self.errors
                if "503" not in error and "404" not in error
            ]
            self.assertEqual(unexpected, [])
        finally:
            state["release"].set()
            self.server.orchestrator.process = original


if __name__ == "__main__":
    unittest.main()
