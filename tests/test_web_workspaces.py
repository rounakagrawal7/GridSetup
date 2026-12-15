import os
import tempfile
import unittest
from pathlib import Path

import grid_dna_skills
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


def start_server(tmp_root: Path, dna_store: DnaStore) -> GridAPIServer:
    server = GridAPIServer(
        FakeOrchestrator(),
        config={
            "permissions": {"mode": "read_only"},
            "web": {"dist_dir": str(WEB_DIST), "session_ttl_seconds": 600},
            "dna": {
                "token_file": str(tmp_root / "dna_token"),
                "max_turns_per_room": 20,
                "token_budget_per_room": 1_000_000,
            },
        },
        token="test-token",
        host="127.0.0.1",
        port=0,
        thread_store=ThreadStore(tmp_root / "threads.json"),
        dna_store=dna_store,
        enable_dna_wake=False,
        refs_dir=tmp_root / "rea",
    )
    if not server.start():
        raise RuntimeError("could not start test server")
    return server


class WebWorkspaceBrowserTests(unittest.TestCase):
    def _require_browser(self):
        try:
            from playwright.sync_api import sync_playwright
        except ImportError:
            self.skipTest("playwright is not installed")
        if not (WEB_DIST / "index.html").is_file():
            self.skipTest("web/dist is not built")
        executable = browser_executable()
        if not executable:
            self.skipTest("no local Chrome/Edge executable found")
        return sync_playwright, executable

    def _login(self, page, server):
        page.goto(f"http://127.0.0.1:{server.port}/", wait_until="networkidle")
        page.wait_for_timeout(400)
        page.fill("#pair-code", server.pairing.status()["code"])
        page.click("button[type=submit]")
        page.wait_for_selector(".app-shell", timeout=15000)

    def test_life_workspace_controls_with_mocked_host(self):
        sync_playwright, executable = self._require_browser()
        tmp = tempfile.TemporaryDirectory()
        root = Path(tmp.name)
        dna_store = DnaStore(root / "dna")
        server = start_server(root, dna_store)
        try:
            with sync_playwright() as playwright:
                browser = playwright.chromium.launch(
                    executable_path=executable,
                    headless=True,
                    args=["--use-gl=angle", "--enable-webgl", "--ignore-gpu-blocklist"],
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

                    state = {
                        "ok": True,
                        "running": True,
                        "paused": False,
                        "status": "running",
                        "started_at": "2026-12-16T10:15:00",
                        "goal": "Map the home lab",
                        "events": [
                            "Cycle 1 started",
                            "Running tool: web_search",
                            "[life error] sample failure",
                        ],
                        "status_text": "GRID Life - status\n  State: running",
                        "goals_text": "GRID Life - active goals\n - g-1 Map the home lab",
                        "diary_text": "Dear diary, today I mapped the lab.",
                        "error": "",
                    }
                    actions: list[tuple[str, dict]] = []

                    def life_route(route):
                        request = route.request
                        if request.method == "POST":
                            action = request.url.rstrip("/").rsplit("/", 1)[-1]
                            body = request.post_data_json or {}
                            actions.append((action, body))
                            if action == "pause":
                                state.update(paused=True, status="paused")
                            elif action == "resume":
                                state.update(paused=False, status="running")
                            elif action == "stop":
                                state.update(running=False, paused=False, status="idle")
                            elif action == "start":
                                state.update(
                                    running=True,
                                    paused=False,
                                    status="running",
                                    started_at="2026-12-16T11:00:00",
                                    goal=body.get("focus") or "Autonomous goal",
                                    events=["Cycle 1 started"],
                                )
                            route.fulfill(
                                status=200,
                                content_type="application/json",
                                body=__import__("json").dumps({"ok": True, **state}),
                            )
                            return
                        route.fulfill(
                            status=200,
                            content_type="application/json",
                            body=__import__("json").dumps(state),
                        )

                    page.route("**/api/v1/life/**", life_route)
                    self._login(page, server)
                    page.locator(".workspace-tab", has_text="Life").click()
                    page.wait_for_selector(".life-workspace", timeout=5000)
                    page.wait_for_selector(".life-event", timeout=5000)

                    self.assertIn(
                        "RUNNING", page.locator(".life-state-pill").inner_text()
                    )
                    self.assertEqual(page.locator(".life-event").count(), 3)
                    self.assertIn(
                        "Map the home lab",
                        page.locator(".life-hero").inner_text(),
                    )
                    self.assertIn(
                        "State: running",
                        page.locator(".life-info-body").inner_text(),
                    )

                    page.locator(".life-tab", has_text="goals").click()
                    self.assertIn(
                        "g-1 Map the home lab",
                        page.locator(".life-info-body").inner_text(),
                    )
                    page.locator(".life-tab", has_text="diary").click()
                    self.assertIn(
                        "Dear diary",
                        page.locator(".life-info-body").inner_text(),
                    )

                    page.locator(".life-actions .ghost-btn", has_text="Pause").click()
                    page.locator(".life-state-pill", has_text="PAUSED").wait_for(
                        timeout=5000
                    )
                    page.locator(".life-actions .ghost-btn", has_text="Resume").click()
                    page.locator(".life-state-pill", has_text="RUNNING").wait_for(
                        timeout=5000
                    )
                    page.locator(".life-actions .ghost-btn", has_text="Stop").click()
                    page.locator(".life-state-pill", has_text="IDLE").wait_for(
                        timeout=5000
                    )
                    page.fill("#life-focus", "Audit memory provenance")
                    page.locator(".life-actions .primary-btn").click()
                    page.locator(".life-state-pill", has_text="RUNNING").wait_for(
                        timeout=5000
                    )
                    self.assertEqual(page.input_value("#life-focus"), "")
                    self.assertEqual(
                        [item[0] for item in actions],
                        ["pause", "resume", "stop", "start"],
                    )
                    self.assertEqual(actions[-1][1].get("focus"), "Audit memory provenance")
                    self.assertEqual(errors, [])
                finally:
                    browser.close()
        finally:
            server.stop()
            tmp.cleanup()

    def test_dna_workspace_room_flow_and_proposal_review(self):
        sync_playwright, executable = self._require_browser()
        tmp = tempfile.TemporaryDirectory()
        root = Path(tmp.name)
        old_staging = grid_dna_skills.STAGING_DIR
        grid_dna_skills.STAGING_DIR = root / "staging"
        dna_store = DnaStore(root / "dna")
        proposal_id = "prop-abcdef123456"
        proposal_dir = root / "staging" / proposal_id
        package_root = proposal_dir / "demo"
        package_root.mkdir(parents=True)
        (package_root / "SKILL.md").write_text(
            "# Demo skill\n\nA seeded proposal preview.\n", encoding="utf-8"
        )
        grid_dna_skills.save_proposal(
            {
                "id": proposal_id,
                "room_id": "pending",
                "request": "demo skill",
                "status": "proposed",
                "report": {
                    "ok": True,
                    "name": "demo",
                    "kind": "procedure",
                    "description": "Demo proposal",
                    "package_root": str(package_root),
                    "files": {"demo/SKILL.md": "abc"},
                    "tests": {"ran": True, "ok": True, "output": "1 passed"},
                },
            }
        )
        room = dna_store.create_room("Seeded review")
        dna_store.add_message(
            room["id"], "user", "chat", "Please review this proposal."
        )
        dna_store.add_message(
            room["id"],
            "opencode",
            "proposal",
            "Level 2 proposal: demo (procedure)\nDemo proposal\nFiles: 1 · tests pass",
            {
                "proposal_id": proposal_id,
                "name": "demo",
                "kind": "procedure",
                "files": 1,
                "file_list": ["demo/SKILL.md"],
                "preview": "# Demo skill\n\nA seeded proposal preview.\n",
                "tests_ok": True,
                "tests_ran": True,
                "tests_output": "1 passed",
                "attempts": 1,
            },
        )
        dna_store.set_status(room["id"], "review")
        proposal = grid_dna_skills.load_proposal(proposal_id)
        proposal["room_id"] = room["id"]
        grid_dna_skills.save_proposal(proposal)

        server = start_server(root, dna_store)
        try:
            with sync_playwright() as playwright:
                browser = playwright.chromium.launch(
                    executable_path=executable,
                    headless=True,
                    args=["--use-gl=angle", "--enable-webgl", "--ignore-gpu-blocklist"],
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
                    self._login(page, server)
                    # `/dna` from the chat composer opens the DNA workspace.
                    page.fill(".composer-input", "/dna")
                    page.locator(".composer-input").press("Enter")
                    page.wait_for_selector(".dna-workspace", timeout=5000)
                    page.wait_for_selector(".dna-message", timeout=8000)

                    self.assertIn(
                        "Seeded review",
                        page.locator(".dna-room-row.active").inner_text(),
                    )
                    self.assertIn(
                        "REVIEW", page.locator(".dna-room-status").inner_text()
                    )
                    self.assertEqual(page.locator(".dna-message").count(), 2)
                    proposal_card = page.locator(".dna-message.kind-proposal")
                    self.assertIn(
                        "procedure · 1 files · tests pass",
                        proposal_card.inner_text(),
                    )
                    proposal_card.locator("button", has_text="Details").click()
                    self.assertIn(
                        "demo/SKILL.md", proposal_card.inner_text()
                    )
                    self.assertIn(
                        "A seeded proposal preview.",
                        proposal_card.inner_text(),
                    )
                    proposal_card.locator("button", has_text="Load file diff").click()
                    page.wait_for_selector(".dna-diff-file", timeout=5000)
                    self.assertIn(
                        "A seeded proposal preview.",
                        page.locator(".dna-diff-file").inner_text(),
                    )

                    # Request changes shows inline notes box and can cancel.
                    proposal_card.locator(
                        "button", has_text="Request changes"
                    ).click()
                    self.assertIn(
                        "Changes requested",
                        proposal_card.inner_text(),
                    )
                    proposal_card.locator("button", has_text="Cancel").click()

                    # Sending a plain room message persists through the real API.
                    page.fill(".dna-composer-input", "hello dna room")
                    page.locator(".dna-composer-actions .ghost-btn", has_text="Send").click()
                    page.locator(".dna-message").nth(2).wait_for(timeout=5000)
                    self.assertEqual(page.locator(".dna-message").count(), 3)
                    self.assertIn(
                        "hello dna room",
                        page.locator(".dna-message.sender-user").last.inner_text(),
                    )
                    rooms_payload = __import__("requests").get(
                        f"http://127.0.0.1:{server.port}/api/v1/dna/rooms",
                        headers={"Authorization": "Bearer test-token"},
                        timeout=5,
                    ).json()
                    self.assertEqual(rooms_payload["rooms"][0]["message_count"], 3)

                    # Propose / gap forms toggle open and closed.
                    page.locator(".dna-composer-tools .ghost-btn").nth(0).click()
                    self.assertEqual(page.locator(".dna-inline-form").count(), 1)
                    page.locator(".dna-composer-tools .ghost-btn").nth(1).click()
                    self.assertIn(
                        "RECORD GAP", page.locator(".dna-inline-form").inner_text()
                    )
                    page.locator(".dna-inline-form button", has_text="Cancel").click()
                    self.assertEqual(page.locator(".dna-inline-form").count(), 0)

                    # New room + reject proposal flow.
                    proposal_card.locator("button", has_text="Reject").click()
                    page.wait_for_selector(".dna-reviewed", timeout=5000)
                    self.assertIn(
                        "REJECTED", page.locator(".dna-room-status").inner_text()
                    )
                    page.locator(".dna-room-controls .primary-btn").click()
                    page.locator(".dna-room-row").nth(1).wait_for(timeout=5000)
                    page.locator(
                        ".dna-messages .workspace-empty",
                        has_text="No messages yet",
                    ).wait_for(timeout=5000)
                    # Archive active empty room: next active room opens.
                    active_row = page.locator(".dna-room-row.active")
                    active_row.locator("button[aria-label='Archive room']").click()
                    page.locator(".dna-room-row.active", has_text="Seeded review").wait_for(
                        timeout=5000
                    )
                    self.assertEqual(page.locator(".dna-room-row").count(), 1)
                    page.locator(".dna-room-controls .ghost-btn", has_text="Archived").click()
                    page.locator(".dna-room-row.archived").wait_for(timeout=5000)
                    self.assertEqual(page.locator(".dna-room-row").count(), 2)
                    self.assertIn(
                        "archived",
                        page.locator(".dna-room-row.archived").inner_text(),
                    )
                    self.assertEqual(errors, [])
                finally:
                    browser.close()
        finally:
            server.stop()
            grid_dna_skills.STAGING_DIR = old_staging
            tmp.cleanup()


if __name__ == "__main__":
    unittest.main()
