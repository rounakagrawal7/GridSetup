import base64
import json
import os
import subprocess
import sys
import tempfile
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


def git(args, cwd):
    return subprocess.run(
        ["git", *args],
        cwd=str(cwd),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=True,
    )


def make_repo(root: Path) -> Path:
    repo = root / "repo"
    repo.mkdir()
    (repo / "README.md").write_text("hello\n", encoding="utf-8", newline="\n")
    (repo / "test_sample.py").write_text(
        "import unittest\n"
        "from pathlib import Path\n\n"
        "class TestFeature(unittest.TestCase):\n"
        "    def test_feature(self):\n"
        "        self.assertTrue(Path('feature.txt').is_file())\n",
        encoding="utf-8",
        newline="\n",
    )
    git(["init", "-q"], repo)
    git(["config", "user.email", "test@example.com"], repo)
    git(["config", "user.name", "Test"], repo)
    git(["config", "core.autocrlf", "false"], repo)
    git(["add", "."], repo)
    git(["commit", "-q", "-m", "init"], repo)
    return repo


def start_server(root: Path, repo: Path) -> GridAPIServer:
    server = GridAPIServer(
        FakeOrchestrator(),
        config={
            "permissions": {"mode": "read_only"},
            "api": {"canvas_file": str(root / "canvas.json")},
            "web": {"dist_dir": str(WEB_DIST), "session_ttl_seconds": 600},
            "dna": {
                "token_file": str(root / "dna_token"),
                "max_turns_per_room": 20,
                "token_budget_per_room": 1_000_000,
            },
            "design_review": {"dir": str(root / "design_reviews")},
            "fleet": {"repo": str(repo), "dir": str(root / "fleet")},
        },
        token="test-token",
        host="127.0.0.1",
        port=0,
        thread_store=ThreadStore(root / "threads.json"),
        dna_store=DnaStore(root / "dna"),
        enable_dna_wake=False,
        refs_dir=root / "rea",
    )
    if not server.start():
        raise RuntimeError("could not start test server")
    return server


class WebWorkflowBrowserTests(unittest.TestCase):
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

    def test_meeting_notes_workspace_create_search_and_calendar(self):
        sync_playwright, executable = self._require_browser()
        tmp = tempfile.TemporaryDirectory()
        root = Path(tmp.name)
        repo = make_repo(root)
        server = start_server(root, repo)
        try:
            playwright = sync_playwright().start()
            browser = playwright.chromium.launch(
                executable_path=executable,
                headless=True,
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
                page.locator(".workspace-tab", has_text="Meetings").click()
                page.wait_for_selector(".meetings-workspace", timeout=5000)
                self.assertIn(
                    "LOCAL-FIRST MEETING NOTES",
                    page.locator(".meetings-workspace .workflow-hero").inner_text(),
                )
                page.locator(
                    ".meetings-workspace .workflow-list-pane button",
                    has_text="New",
                ).click()
                page.fill("#meeting-title", "Weekly launch sync")
                page.fill("#meeting-attendees", "Alice, Bob")
                page.fill("#meeting-tags", "launch, api")
                page.fill(
                    "#meeting-transcript",
                    "[00:00] Alice: We decided to ship the beta on Friday.\n"
                    "[00:10] Bob: Action: Bob will update the pricing page by 2026-12-24.",
                )
                page.locator(
                    ".meetings-workspace .workflow-form button",
                    has_text="Save meeting notes",
                ).click()
                page.wait_for_selector(".meeting-detail h2", timeout=10000)
                self.assertIn(
                    "Weekly launch sync",
                    page.locator(".meeting-detail h2").inner_text(),
                )
                self.assertIn(
                    "update the pricing page",
                    page.locator(".meeting-items-actions").inner_text(),
                )
                self.assertIn(
                    "ship the beta on Friday",
                    page.locator(".meeting-items-decisions").inner_text(),
                )
                self.assertIn(
                    "launch", page.locator(".workflow-meta-chips").inner_text().lower()
                )
                self.assertEqual(page.locator(".workflow-list-row").count(), 1)

                page.fill("#meeting-search", "pricing")
                page.locator(".workflow-search-form button", has_text="Search").click()
                page.wait_for_function(
                    "() => document.querySelector('.workflow-pane-head strong')?.innerText.includes('Search: pricing')",
                    timeout=10000,
                )
                self.assertEqual(page.locator(".workflow-list-row").count(), 1)
                self.assertIn(
                    "Weekly launch sync",
                    page.locator(".workflow-list-row").first.inner_text(),
                )

                with page.expect_download(timeout=10000) as download_info:
                    page.locator(
                        ".meeting-detail button", has_text="Download .ics"
                    ).click()
                download = download_info.value
                self.assertTrue(download.suggested_filename.endswith(".ics"))
                self.assertEqual(errors, [])
            finally:
                browser.close()
                playwright.stop()
        finally:
            server.stop()
            tmp.cleanup()

    def test_pilot_workspace_plan_approval_countdown_cancel_and_dry_run(self):
        sync_playwright, executable = self._require_browser()
        tmp = tempfile.TemporaryDirectory()
        root = Path(tmp.name)
        repo = make_repo(root)
        server = start_server(root, repo)
        try:
            playwright = sync_playwright().start()
            browser = playwright.chromium.launch(
                executable_path=executable,
                headless=True,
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
                page.locator(".workspace-tab", has_text="Pilot").click()
                page.wait_for_selector(".pilot-workspace", timeout=5000)
                page.locator(
                    ".pilot-workspace .workflow-list-pane button",
                    has_text="New plan",
                ).click()
                page.fill("#pilot-title", "Review form plan")
                page.fill("#pilot-goal", "Observe and fill a draft form")
                page.fill(
                    "#pilot-actions",
                    json.dumps(
                        [
                            {"kind": "observe"},
                            {
                                "kind": "type_text",
                                "params": {"text": "Submit form"},
                            },
                        ]
                    ),
                )
                page.locator(
                    ".pilot-workspace .workflow-form button",
                    has_text="Create plan",
                ).click()
                page.wait_for_selector(".pilot-detail h2", timeout=10000)
                self.assertIn(
                    "Review form plan", page.locator(".pilot-detail h2").inner_text()
                )
                self.assertIn("DRY-RUN", page.locator(".pilot-detail").inner_text())
                self.assertEqual(page.locator(".pilot-action-card").count(), 2)
                self.assertIn(
                    "3s cancel",
                    page.locator(".pilot-action-card").nth(1).inner_text().lower(),
                )

                page.locator(
                    "button", has_text="Request sequence approval"
                ).click()
                page.wait_for_selector(".pilot-approval-card", timeout=10000)
                self.assertIn(
                    "requested",
                    page.locator(".pilot-approval-card").inner_text().lower(),
                )
                page.locator(
                    ".pilot-approval-card button", has_text="Approve"
                ).click()
                page.wait_for_selector(".pilot-countdown", timeout=10000)
                self.assertIn(
                    "Cancel window",
                    page.locator(".pilot-countdown").inner_text(),
                )
                page.locator(
                    ".pilot-approval-card button", has_text="Cancel countdown"
                ).click()
                page.wait_for_selector(
                    ".pilot-approval-card .workflow-chip.status-cancelled",
                    timeout=10000,
                )

                page.locator(
                    "button", has_text="Request sequence approval"
                ).click()
                page.wait_for_selector(".pilot-approval-card", timeout=10000)
                page.locator(
                    ".pilot-approval-card button", has_text="Approve"
                ).click()
                page.wait_for_selector(".pilot-countdown", timeout=10000)
                page.wait_for_function(
                    "() => document.querySelector('.pilot-countdown')?.innerText.includes('Ready to run')",
                    timeout=8000,
                )
                page.locator(
                    ".pilot-controls button", has_text="Simulate run"
                ).click()
                page.wait_for_selector(".workspace-alert.success", timeout=10000)
                self.assertIn(
                    "Dry-run simulated 2 action(s)",
                    page.locator(".workspace-alert.success").inner_text(),
                )
                page.wait_for_function(
                    "() => document.querySelectorAll('.pilot-action-card').length === 2 && "
                    "Array.from(document.querySelectorAll('.pilot-action-card')).every(el => el.innerText.toLowerCase().includes('dry_run'))",
                    timeout=10000,
                )
                page.locator(".pilot-controls button", has_text="Stop").click()
                page.wait_for_function(
                    "() => document.querySelector('.pilot-detail')?.innerText.includes('STOPPED')",
                    timeout=10000,
                )
                self.assertEqual(errors, [])
            finally:
                browser.close()
                playwright.stop()
        finally:
            server.stop()
            tmp.cleanup()

    def test_reviews_design_workspace_sandbox_comment_and_approve(self):
        sync_playwright, executable = self._require_browser()
        tmp = tempfile.TemporaryDirectory()
        root = Path(tmp.name)
        repo = make_repo(root)
        server = start_server(root, repo)
        try:
            playwright = sync_playwright().start()
            browser = playwright.chromium.launch(
                executable_path=executable,
                headless=True,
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
                    if msg.type == "error"
                    and "401" not in msg.text
                    and "Blocked script execution" not in msg.text
                    else None,
                )
                self._login(page, server)
                page.locator(".workspace-tab", has_text="Reviews").click()
                page.wait_for_selector(".reviews-workspace", timeout=5000)
                page.locator(
                    ".reviews-workspace .workflow-list-pane button",
                    has_text="New review",
                ).click()
                page.fill("#design-title", "Landing hero directions")
                page.fill("#design-brief", "Two copy and layout options")
                page.fill(
                    "#design-variants",
                    json.dumps(
                        {
                            "variants": [
                                {
                                    "name": "Compact hero",
                                    "description": "Tighter copy",
                                    "html": (
                                        "<!doctype html><html><body>"
                                        "<h1>Compact hero</h1>"
                                        "<script>parent.__designPwned = true;</script>"
                                        "</body></html>"
                                    ),
                                },
                                {
                                    "name": "Bold hero",
                                    "description": "Bigger type",
                                    "html": "<div><h1>Bold hero</h1></div>",
                                },
                            ]
                        }
                    ),
                )
                page.locator(
                    ".reviews-workspace .workflow-form button",
                    has_text="Create review",
                ).click()
                page.wait_for_selector(".design-variant-card", timeout=10000)
                self.assertEqual(page.locator(".design-variant-card").count(), 2)
                iframe = page.locator(".design-variant-card iframe").first
                self.assertEqual(iframe.get_attribute("sandbox"), "")
                self.assertEqual(iframe.get_attribute("referrerpolicy"), "no-referrer")
                self.assertIn("Compact hero", iframe.get_attribute("srcdoc") or "")
                page.wait_for_timeout(300)
                self.assertIsNone(page.evaluate("window.__designPwned ?? null"))

                second = page.locator(".design-variant-card").nth(1)
                second.locator(".design-select-btn").click()
                second.locator(".design-comment-form input").fill(
                    "Make the call to action blue."
                )
                second.locator("button", has_text="Comment").click()
                page.wait_for_selector(".design-comment", timeout=10000)
                self.assertIn(
                    "Make the call to action blue",
                    page.locator(".design-variant-card").nth(1).inner_text(),
                )
                page.fill(
                    ".design-approval-bar input", "Ship the bold direction."
                )
                page.locator(
                    ".design-approval-bar button", has_text="Approve selected"
                ).click()
                page.wait_for_selector(".design-decision-banner", timeout=10000)
                banner = page.locator(".design-decision-banner").inner_text()
                self.assertIn("Approved: Bold hero", banner)
                self.assertIn("decision.json written", banner)
                self.assertEqual(page.locator(".design-comment-form").count(), 0)
                self.assertEqual(errors, [])
            finally:
                browser.close()
                playwright.stop()
        finally:
            server.stop()
            tmp.cleanup()

    def test_reviews_fleet_workspace_card_screenshot_approve_apply(self):
        sync_playwright, executable = self._require_browser()
        tmp = tempfile.TemporaryDirectory()
        root = Path(tmp.name)
        repo = make_repo(root)
        fleet_root = root / "fleet"
        server = start_server(root, repo)
        try:
            playwright = sync_playwright().start()
            browser = playwright.chromium.launch(
                executable_path=executable,
                headless=True,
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
                page.locator(".workspace-tab", has_text="Reviews").click()
                page.wait_for_selector(".reviews-workspace", timeout=5000)
                page.locator(".workflow-tab", has_text="Coding Fleet").click()
                page.wait_for_selector(
                    ".reviews-workspace .workflow-list-pane button:has-text('New session')",
                    timeout=5000,
                )
                page.locator(
                    ".reviews-workspace .workflow-list-pane button",
                    has_text="New session",
                ).click()
                page.fill("#fleet-title", "Add feature flag")
                page.fill("#fleet-agent", "opencode")
                page.fill("#fleet-prompt", "Add feature.txt and update README")
                page.locator(
                    ".reviews-workspace .workflow-form button",
                    has_text="Create worktree session",
                ).click()
                page.wait_for_selector(".fleet-detail h2", timeout=15000)
                self.assertIn(
                    "Add feature flag",
                    page.locator(".fleet-detail h2").inner_text(),
                )
                session_file = next(fleet_root.glob("*/session.json"))
                session = json.loads(session_file.read_text(encoding="utf-8"))
                worktree = Path(session["worktree"])
                (worktree / "feature.txt").write_text(
                    "feature content\n", encoding="utf-8", newline="\n"
                )
                (worktree / "README.md").write_text(
                    "hello\nworld\n", encoding="utf-8", newline="\n"
                )
                page.fill(
                    ".fleet-review-controls input",
                    f'"{sys.executable}" test_sample.py',
                )
                page.locator(
                    ".fleet-detail button", has_text="Capture card"
                ).click()
                page.wait_for_selector(".fleet-card-sections", timeout=20000)
                self.assertIn("PASSED", page.locator(".fleet-detail").inner_text())
                self.assertIn(
                    "feature.txt", page.locator(".fleet-files").inner_text()
                )

                png = base64.b64decode(
                    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII="
                )
                shot = root / "shot.png"
                shot.write_bytes(png)
                attached = requests.post(
                    f"http://127.0.0.1:{server.port}/api/v1/fleet/sessions/{session['id']}/action",
                    json={"action": "screenshot", "path": str(shot), "caption": "Preview"},
                    headers={"Authorization": "Bearer test-token"},
                    timeout=10,
                )
                self.assertEqual(attached.status_code, 200, attached.text)
                page.locator(
                    ".workflow-list-pane button[title='Refresh fleet sessions']"
                ).click()
                page.wait_for_selector(".fleet-screenshots img", timeout=10000)
                page.wait_for_function(
                    "() => { const img = document.querySelector('.fleet-screenshots img'); return img && img.naturalWidth > 0; }",
                    timeout=10000,
                )

                page.locator(
                    ".fleet-approval-bar"
                ).get_by_role("button", name="Approve", exact=True).click()
                page.wait_for_function(
                    "() => document.querySelector('.fleet-detail')?.innerText.toLowerCase().includes('approval: approved')",
                    timeout=10000,
                )
                page.locator(
                    ".fleet-approval-bar button", has_text="Apply approved diff"
                ).click()
                page.locator(
                    ".fleet-approval-bar button",
                    has_text="Confirm apply to main tree",
                ).click()
                page.wait_for_selector(".design-decision-banner", timeout=15000)
                self.assertIn(
                    "Applied to the main working tree",
                    page.locator(".design-decision-banner").inner_text(),
                )
                self.assertTrue((repo / "feature.txt").is_file())
                self.assertEqual(errors, [])
            finally:
                browser.close()
                playwright.stop()
        finally:
            server.stop()
            tmp.cleanup()


if __name__ == "__main__":
    unittest.main()
