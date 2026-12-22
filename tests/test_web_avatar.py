import json
import os
import struct
import tempfile
import unittest
from pathlib import Path

from grid_api import GridAPIServer, ThreadStore
from grid_dna import DnaStore

ROOT = Path(__file__).resolve().parent.parent
MODEL = ROOT / "web" / "public" / "models" / "grid_avatar.glb"
DIST_MODEL = ROOT / "web" / "dist" / "models" / "grid_avatar.glb"
WEB_DIST = ROOT / "web" / "dist"

EXPECTED_ANIMATIONS = {"Idle", "Thinking", "Tool", "Approval", "Speaking", "Error"}


def read_glb_json(path: Path) -> dict:
    data = path.read_bytes()
    magic, version, _length = struct.unpack_from("<4sII", data, 0)
    assert magic == b"glTF" and version == 2
    json_length, json_type = struct.unpack_from("<II", data, 12)
    assert json_type == 0x4E4F534A
    return json.loads(data[20 : 20 + json_length])


class AvatarAssetTests(unittest.TestCase):
    def test_glb_is_rigged_animated_and_compressed(self):
        self.assertTrue(MODEL.is_file(), "web/public/models/grid_avatar.glb missing")
        document = read_glb_json(MODEL)
        animations = {anim["name"] for anim in document.get("animations", [])}
        self.assertEqual(animations, EXPECTED_ANIMATIONS)
        self.assertGreaterEqual(len(document.get("skins", [])), 1)
        for skin in document["skins"]:
            self.assertEqual(len(skin["joints"]), 23)
        self.assertIn("EXT_meshopt_compression", document.get("extensionsUsed", []))
        self.assertLess(MODEL.stat().st_size, 1_500_000)
        for animation in document["animations"]:
            durations = []
            for sampler in animation["samplers"]:
                accessor = document["accessors"][sampler["input"]]
                if "max" in accessor:
                    durations.append(accessor["max"][0])
            self.assertGreater(max(durations), 1.0, animation["name"])

    def test_dist_copy_matches_public_model(self):
        self.assertTrue(DIST_MODEL.is_file(), "run `npm run build` in web/ first")
        self.assertEqual(MODEL.read_bytes(), DIST_MODEL.read_bytes())


class FakeBackend:
    type = "ollama"
    model = "fake-model"
    base_url = "http://fake-ollama"

    @staticmethod
    def fetch_models(backend_type, base_url):
        return ["fake-model"]

    def chat(self, messages, temperature=0.3):
        return "ok"


class FakeOrchestrator:
    def __init__(self):
        self.backend = FakeBackend()

    def process(self, prompt, stream=True, stream_cb=None):
        return "ok"


def browser_executable() -> str | None:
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


class AvatarPreviewBrowserTests(unittest.TestCase):
    def test_preview_control_cycles_states_in_deck_and_fullscreen(self):
        try:
            from playwright.sync_api import sync_playwright
        except ImportError:
            self.skipTest("playwright is not installed")
        if not (WEB_DIST / "index.html").is_file():
            self.skipTest("web/dist is not built")
        executable = browser_executable()
        if not executable:
            self.skipTest("no local Chrome/Edge executable found")

        tmp = tempfile.TemporaryDirectory()
        root = Path(tmp.name)
        server = GridAPIServer(
            FakeOrchestrator(),
            config={
                "permissions": {"mode": "read_only"},
                "web": {
                    "dist_dir": str(WEB_DIST),
                    "session_ttl_seconds": 600,
                },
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
        base = f"http://127.0.0.1:{server.port}"
        try:
            with sync_playwright() as playwright:
                browser = playwright.chromium.launch(
                    executable_path=executable,
                    headless=True,
                    args=[
                        "--use-gl=angle",
                        "--enable-webgl",
                        "--ignore-gpu-blocklist",
                    ],
                )
                try:
                    page = browser.new_context(
                        viewport={"width": 1440, "height": 920}
                    ).new_page()
                    errors: list[str] = []
                    page.on("pageerror", lambda exc: errors.append(str(exc)))
                    page.on(
                        "console",
                        lambda msg: errors.append(msg.text)
                        if msg.type == "error" and "401" not in msg.text
                        else None,
                    )
                    page.goto(base + "/", wait_until="networkidle")
                    page.wait_for_timeout(400)
                    page.fill("#pair-code", server.pairing.status()["code"])
                    page.click("button[type=submit]")
                    page.wait_for_selector(".app-shell", timeout=15000)
                    page.wait_for_selector(
                        ".orb-wrap .avatar-core canvas", timeout=15000
                    )
                    page.wait_for_timeout(500)

                    expected = [
                        "idle",
                        "thinking",
                        "tool",
                        "approval",
                        "speaking",
                        "error",
                    ]
                    for state in expected:
                        page.locator(".preview-toggle").click()
                        page.wait_for_timeout(350)
                        classes = page.locator(
                            ".orb-wrap .avatar-core"
                        ).get_attribute("class")
                        self.assertIn(f"state-{state}", classes or "")
                        self.assertIn(
                            "ANIM PREVIEW",
                            page.locator(".orb-hud-tag.tag-b").inner_text(),
                        )
                    # One more click returns to live state (idle) and clears badge.
                    page.locator(".preview-toggle").click()
                    page.wait_for_timeout(350)
                    self.assertNotIn(
                        "ANIM PREVIEW",
                        page.locator(".orb-hud-tag.tag-b").inner_text(),
                    )
                    self.assertIn(
                        "state-idle",
                        page.locator(".orb-wrap .avatar-core").get_attribute("class")
                        or "",
                    )

                    # Hiding the sidebar must keep the compact avatar strip
                    # intact and fully inside the orb deck.
                    page.locator("button[title='Hide sidebars']").click()
                    page.wait_for_timeout(250)
                    self.assertIn(
                        "chrome-hidden",
                        page.locator(".app-shell").get_attribute("class") or "",
                    )
                    deck_box = page.locator(".orb-deck").bounding_box()
                    orb_box = page.locator(".orb-wrap").bounding_box()
                    self.assertIsNotNone(deck_box)
                    self.assertIsNotNone(orb_box)
                    self.assertLess(deck_box["height"], 160)
                    self.assertLess(orb_box["width"], 100)
                    self.assertLess(orb_box["height"], 100)
                    self.assertGreaterEqual(orb_box["x"], deck_box["x"] - 1)
                    self.assertGreaterEqual(orb_box["y"], deck_box["y"] - 1)
                    self.assertLessEqual(
                        orb_box["x"] + orb_box["width"], deck_box["x"] + deck_box["width"] + 1
                    )
                    self.assertLessEqual(
                        orb_box["y"] + orb_box["height"], deck_box["y"] + deck_box["height"] + 1
                    )
                    page.locator("button[title='Show sidebars']").click()
                    page.wait_for_timeout(200)
                    self.assertNotIn(
                        "chrome-hidden",
                        page.locator(".app-shell").get_attribute("class") or "",
                    )

                    # Fullscreen preview control advances independently.
                    page.locator(".core-launch-btn").click()
                    page.wait_for_selector(".core-focus", timeout=5000)
                    page.wait_for_selector(
                        ".focus-stage .avatar-core canvas", timeout=15000
                    )
                    page.locator(".focus-preview").click()
                    page.wait_for_timeout(400)
                    self.assertIn(
                        "state-idle",
                        page.locator(".core-focus").get_attribute("class") or "",
                    )
                    self.assertIn(
                        "preview: idle",
                        page.locator(".focus-preview").inner_text().lower(),
                    )
                    page.locator(".focus-preview").click()
                    page.wait_for_timeout(400)
                    self.assertIn(
                        "state-thinking",
                        page.locator(".core-focus").get_attribute("class") or "",
                    )
                    self.assertEqual(errors, [])
                finally:
                    browser.close()
        finally:
            server.stop()
            tmp.cleanup()


if __name__ == "__main__":
    unittest.main()
