import base64
import hashlib
import json
import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

import grid_agent
import grid_dna_skills
from grid_api import GridAPIServer, ThreadStore
from grid_context import context_breakdown
from grid_db import GridDB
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
            "api": {"canvas_file": str(tmp_root / "canvas.json")},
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

    def test_pair_query_auto_login(self):
        sync_playwright, executable = self._require_browser()
        tmp = tempfile.TemporaryDirectory()
        root = Path(tmp.name)
        server = start_server(root, DnaStore(root / "dna"))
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
                    code = server.pairing.status()["code"]
                    page.goto(
                        f"http://127.0.0.1:{server.port}/?pair={code}",
                        wait_until="domcontentloaded",
                    )
                    page.wait_for_selector(".app-shell", timeout=15000)
                    self.assertNotIn("pair=", page.url)
                finally:
                    browser.close()
        finally:
            server.stop()
            tmp.cleanup()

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

    def test_memory_workspace_browse_add_search_edit_forget(self):
        sync_playwright, executable = self._require_browser()
        tmp = tempfile.TemporaryDirectory()
        root = Path(tmp.name)
        dna_store = DnaStore(root / "dna")
        server = start_server(root, dna_store)
        db = GridDB(str(root / "memory_ui.duckdb"))
        db.add_memory_atom(
            "Raxaul airport commissioning target 2029",
            "raxaul airport 2029",
            2,
            source_kind="user",
        )

        class FakeRecaller:
            def __init__(self):
                self.facts = ["Prefers concise answers"]

            def profile_entries(self):
                return [
                    {
                        "layer": "profile",
                        "item_id": hashlib.sha256(fact.encode()).hexdigest()[:32],
                        "text": fact,
                        "provenance": {},
                    }
                    for fact in self.facts
                ]

            def remember(self, fact):
                if fact in self.facts:
                    return f"Already in your profile: {fact}"
                self.facts.append(fact)
                return f"Saved to your profile: {fact}"

            def forget(self, fact):
                matched = [
                    item for item in self.facts if fact.lower() in item.lower()
                ]
                self.facts = [
                    item for item in self.facts if fact.lower() not in item.lower()
                ]
                if not matched:
                    return f"No profile fact matched: {fact}"
                for item in matched:
                    db.add_memory_tombstone("profile", item, "forgotten by user")
                return f"Removed {len(matched)} profile fact(s) matching: {fact}"

        recaller = FakeRecaller()
        config = {"memory": {"semantic": {"provider": "hash", "enabled": True}}}
        try:
            with mock.patch.object(
                grid_agent.Tools, "db", db
            ), mock.patch.object(
                grid_agent.Tools, "recaller", recaller
            ), mock.patch.object(
                grid_agent, "load_config", return_value=config
            ), sync_playwright() as playwright:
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
                    page.fill(".composer-input", "/memory")
                    page.locator(".composer-input").press("Enter")
                    page.wait_for_selector(".memory-workspace", timeout=5000)
                    page.wait_for_selector(".memory-card.layer-atom", timeout=8000)

                    self.assertIn(
                        "Raxaul airport commissioning target 2029",
                        page.locator(".memory-card.layer-atom").inner_text(),
                    )
                    self.assertEqual(page.locator(".memory-card.layer-profile").count(), 1)

                    # Add a durable profile fact.
                    page.locator("#memory-add-fact").fill("Likes dark mode")
                    page.locator(".memory-add-form button", has_text="Add fact").click()
                    page.locator(
                        ".memory-card.layer-profile", has_text="Likes dark mode"
                    ).wait_for(timeout=5000)
                    self.assertIn("Likes dark mode", recaller.facts)

                    # Hybrid recall search.
                    page.locator("#memory-search-input").fill("Raxaul")
                    page.locator(".memory-search-form button", has_text="Search").click()
                    page.wait_for_selector(".memory-search-results", timeout=5000)
                    page.wait_for_selector(".memory-card.search-result", timeout=5000)
                    self.assertIn(
                        "Raxaul airport commissioning target 2029",
                        page.locator(".memory-card.search-result").first.inner_text(),
                    )
                    self.assertIn(
                        "keyword", page.locator(".memory-score-detail").first.inner_text()
                    )
                    page.locator(
                        ".memory-section-head button", has_text="Clear search"
                    ).click()
                    page.wait_for_selector(".memory-search-results", state="detached")

                    # Edit an atom in place.
                    atom_card = page.locator(
                        ".memory-card.layer-atom",
                        has_text="Raxaul airport commissioning target 2029",
                    )
                    atom_card.locator("button", has_text="Edit").click()
                    atom_card.locator("textarea").fill(
                        "Raxaul airport commissioning target 2029 revised"
                    )
                    atom_card.locator("button", has_text="Save atom").click()
                    page.locator(
                        ".memory-card.layer-atom",
                        has_text="Raxaul airport commissioning target 2029 revised",
                    ).wait_for(timeout=5000)

                    # Forget atom -> tombstone listed.
                    atom_card = page.locator(
                        ".memory-card.layer-atom",
                        has_text="Raxaul airport commissioning target 2029 revised",
                    )
                    atom_card.locator("button", has_text="Forget").click()
                    atom_card.locator("button", has_text="Confirm forget").click()
                    page.locator(
                        ".memory-card.layer-atom",
                        has_text="Raxaul airport commissioning target 2029 revised",
                    ).wait_for(state="detached", timeout=5000)
                    page.locator(".memory-tab", has_text="Tombstones").click()
                    tombstone = page.locator(".memory-card.tombstone").first
                    tombstone.wait_for(timeout=5000)
                    self.assertIn(
                        "Raxaul airport commissioning target 2029 revised",
                        tombstone.inner_text(),
                    )

                    # Forget a profile fact.
                    page.locator(".memory-tab", has_text="Profile").click()
                    profile_card = page.locator(
                        ".memory-card.layer-profile", has_text="Prefers concise answers"
                    )
                    profile_card.locator("button", has_text="Forget").click()
                    profile_card.locator("button", has_text="Confirm forget").click()
                    page.locator(
                        ".memory-card.layer-profile", has_text="Prefers concise answers"
                    ).wait_for(state="detached", timeout=5000)
                    self.assertEqual(recaller.facts, ["Likes dark mode"])
                    self.assertEqual(errors, [])
                finally:
                    browser.close()
        finally:
            server.stop()
            db.close()
            tmp.cleanup()

    def test_memory_usermodel_nudges_tabs_and_live_context_meter(self):
        sync_playwright, executable = self._require_browser()
        tmp = tempfile.TemporaryDirectory()
        root = Path(tmp.name)
        dna_store = DnaStore(root / "dna")
        server = start_server(root, dna_store)
        db = GridDB(str(root / "memory_ui2.duckdb"))
        breakdown = context_breakdown(
            [
                {"role": "system", "content": "=== AWAKENING ===\nYou are GRID." + " tool" * 80},
                {
                    "role": "system",
                    "content": (
                        "=== USER PROFILE (durable facts the user shared) ===\n- Prefers concise tables\n\n"
                        "=== USER MODEL (inferred preferences; use gently) ===\n"
                        "- Communication style: Prefers concise tables\n\n"
                        "=== RECALLED MEMORY (relevant context) ===\n- [atom] Raxaul 2029"
                    ),
                },
                {"role": "user", "content": "hello"},
            ],
            context_limit=16384,
        )
        server.orchestrator.last_context_breakdown = breakdown
        server.orchestrator.backend.last_compression = {
            "enabled": True,
            "installed": True,
            "compressed": True,
            "before_tokens": 1200,
            "after_tokens": 900,
        }

        class FakeRecaller:
            def __init__(self):
                self.facts = ["Prefers concise tables"]
                self.nudges = [
                    {
                        "id": "nud_demo1",
                        "text": "Prefers concise tables in answers",
                        "created_at": "2026-12-19T10:00:00",
                        "status": "pending",
                    }
                ]

            def profile_entries(self):
                return [
                    {
                        "layer": "profile",
                        "item_id": hashlib.sha256(fact.encode()).hexdigest()[:32],
                        "text": fact,
                        "provenance": {"source_kind": "user"},
                    }
                    for fact in self.facts
                ]

            def user_model_entries(self):
                if not self.facts:
                    return []
                return [
                    {
                        "dimension": "communication_style",
                        "label": "Communication style",
                        "text": "Prefers concise tables",
                        "confidence": 0.72,
                        "evidence": 2,
                    }
                ]

            def pending_nudges(self):
                return [
                    dict(item)
                    for item in self.nudges
                    if item.get("status", "pending") == "pending"
                ]

            def accept_nudge(self, nudge_id):
                for item in self.nudges:
                    if item["id"] == nudge_id and item.get("status", "pending") == "pending":
                        item["status"] = "accepted"
                        self.facts.append(item["text"])
                        return f"Saved to your profile: {item['text']}"
                return f"No pending memory nudge with id: {nudge_id}"

            def dismiss_nudge(self, nudge_id):
                for item in self.nudges:
                    if item["id"] == nudge_id and item.get("status", "pending") == "pending":
                        item["status"] = "dismissed"
                        return f"Dismissed memory nudge {nudge_id}."
                return f"No pending memory nudge with id: {nudge_id}"

            def remember(self, fact):
                if fact in self.facts:
                    return f"Already in your profile: {fact}"
                self.facts.append(fact)
                return f"Saved to your profile: {fact}"

            def forget(self, fact):
                self.facts = [
                    item for item in self.facts if fact.lower() not in item.lower()
                ]
                return "Removed"

        recaller = FakeRecaller()
        config = {"memory": {"semantic": {"provider": "hash", "enabled": True}}}
        try:
            with mock.patch.object(
                grid_agent.Tools, "db", db
            ), mock.patch.object(
                grid_agent.Tools, "recaller", recaller
            ), mock.patch.object(
                grid_agent, "load_config", return_value=config
            ), sync_playwright() as playwright:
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

                    # Send a chat turn so the live context meter receives grid.stats.context.
                    page.fill(".composer-input", "hello there")
                    page.locator(".composer-input").press("Enter")
                    page.wait_for_selector(
                        ".context-card .context-total-line", timeout=8000
                    )
                    total_line = page.locator(
                        ".context-card .context-total-line"
                    ).inner_text()
                    self.assertIn("of 16.4k tok", total_line)
                    self.assertIn("CONTEXT", page.locator(".context-card").inner_text())
                    self.assertGreaterEqual(page.locator(".context-legend-row").count(), 3)
                    self.assertIn(
                        "saved 300 tok",
                        page.locator(".context-compression").inner_text(),
                    )
                    chip = page.locator(".composer-context-chip")
                    chip.wait_for(timeout=5000)
                    self.assertIn("CTX", chip.inner_text())
                    self.assertIn("16.4k", chip.inner_text())

                    # Open Memory workspace and inspect the User model / Nudges tabs.
                    page.fill(".composer-input", "/memory")
                    page.locator(".composer-input").press("Enter")
                    page.wait_for_selector(".memory-workspace", timeout=5000)
                    page.locator(".memory-tab", has_text="User model").click()
                    page.wait_for_selector(
                        ".memory-card.usermodel-trait", timeout=5000
                    )
                    trait = page.locator(".memory-card.usermodel-trait").first.inner_text()
                    self.assertIn("Prefers concise tables", trait)
                    self.assertIn("72%", trait)

                    page.locator(".memory-tab", has_text="Nudges").click()
                    page.wait_for_selector(".memory-card.nudge-card", timeout=5000)
                    nudge = page.locator(".memory-card.nudge-card").first
                    self.assertIn("Prefers concise tables in answers", nudge.inner_text())
                    nudge.locator("button", has_text="Save to profile").click()
                    page.wait_for_selector(
                        ".workspace-alert.success", timeout=5000
                    )
                    self.assertIn(
                        "Saved to your profile",
                        page.locator(".workspace-alert.success").inner_text(),
                    )
                    page.wait_for_selector(
                        ".memory-card.nudge-card", state="detached", timeout=5000
                    )
                    self.assertIn("Prefers concise tables in answers", recaller.facts)
                    self.assertEqual(errors, [])
                finally:
                    browser.close()
        finally:
            server.stop()
            db.close()
            tmp.cleanup()

    def test_settings_workspace_security_network_and_keys(self):
        sync_playwright, executable = self._require_browser()
        tmp = tempfile.TemporaryDirectory()
        root = Path(tmp.name)
        dna_store = DnaStore(root / "dna")
        server = start_server(root, dna_store)
        state = {
            "security": {},
            "shodan_api_key": "existing-shodan-secret",
        }

        def load_config():
            return dict(state)

        def save_config(update):
            state.update(update)

        try:
            with mock.patch.object(
                grid_agent, "load_config", side_effect=load_config
            ), mock.patch.object(
                grid_agent, "save_config", side_effect=save_config
            ), sync_playwright() as playwright:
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
                    page.fill(".composer-input", "/settings")
                    page.locator(".composer-input").press("Enter")
                    page.wait_for_selector(".settings-workspace", timeout=5000)
                    page.wait_for_selector(".settings-card", timeout=8000)

                    self.assertEqual(page.locator(".settings-quick-card").count(), 3)
                    page.locator(
                        ".settings-card-head .settings-chip", has_text="SAFE MODE"
                    ).wait_for(timeout=5000)
                    page.locator(".settings-key-row").first.wait_for(timeout=5000)
                    self.assertTrue(page.locator("body").inner_text().find("shodan_api_key") >= 0)
                    self.assertNotIn(
                        "existing-shodan-secret", page.locator("body").inner_text()
                    )
                    set_row = page.locator(
                        ".settings-key-row", has_text="shodan_api_key"
                    )
                    self.assertIn("SET", set_row.locator(".settings-key-badge").inner_text())

                    # Allow / remove / deny network patterns.
                    form = page.locator(".settings-network-form")
                    form.locator("input").fill("example.com")
                    form.locator("button", has_text="Allow pattern").click()
                    page.locator(".settings-pattern", has_text="example.com").wait_for(
                        timeout=5000
                    )
                    self.assertIn("example.com", state["security"]["network"]["allow"])
                    page.locator(
                        "button[aria-label='Remove allow rule example.com']"
                    ).click()
                    page.locator(
                        ".settings-pattern", has_text="example.com"
                    ).wait_for(state="detached", timeout=5000)
                    self.assertNotIn("example.com", state["security"]["network"]["allow"])

                    page.locator(".settings-seg button", has_text="Deny").click()
                    form.locator("input").fill("ads.example")
                    form.locator("button", has_text="Deny pattern").click()
                    page.locator(
                        ".settings-pattern.deny", has_text="ads.example"
                    ).wait_for(timeout=5000)
                    self.assertIn("ads.example", state["security"]["network"]["deny"])

                    # Trusted local requires confirmation, then Safe mode restores.
                    page.locator("button", has_text="Enable trusted local").click()
                    page.locator(".settings-confirm").wait_for(timeout=5000)
                    page.locator("button", has_text="Confirm trusted local").click()
                    page.locator(
                        ".settings-card-head .settings-chip", has_text="TRUSTED LOCAL"
                    ).wait_for(timeout=5000)
                    self.assertEqual(state["security"]["network"]["mode"], "open")
                    self.assertEqual(state["security"]["sandbox"]["mode"], "host")
                    page.locator("button", has_text="Use safe mode").click()
                    page.locator(
                        ".settings-card-head .settings-chip", has_text="SAFE MODE"
                    ).wait_for(timeout=5000)
                    self.assertEqual(state["security"]["network"]["mode"], "allowlist")
                    self.assertEqual(state["security"]["sandbox"]["mode"], "auto")

                    # Save and clear an API key without echoing it back.
                    key_row = page.locator(
                        ".settings-key-row", has_text="openai_api_key"
                    )
                    key_input = key_row.locator("input")
                    key_input.fill("sk-test-ui-key")
                    key_row.locator("button", has_text="Save").click()
                    key_row.locator(".settings-key-badge.set").wait_for(timeout=5000)
                    self.assertEqual(state["openai_api_key"], "sk-test-ui-key")
                    self.assertEqual(key_input.input_value(), "")
                    self.assertNotIn("sk-test-ui-key", page.locator("body").inner_text())
                    key_row.locator("button", has_text="Clear").click()
                    key_row.locator(".settings-key-badge.set").wait_for(
                        state="detached", timeout=5000
                    )
                    self.assertEqual(state["openai_api_key"], "")

                    # Quick settings open the existing modals.
                    page.locator(
                        ".settings-quick-card button", has_text="Provider & model"
                    ).click()
                    page.wait_for_selector(".provider-panel", timeout=5000)
                    page.keyboard.press("Escape")
                    page.wait_for_selector(".provider-panel", state="detached", timeout=5000)
                    page.locator(
                        ".settings-quick-card button", has_text="Voice settings"
                    ).click()
                    page.wait_for_selector(".voice-panel", timeout=5000)
                    page.locator(".voice-panel button[aria-label='Close']").click()
                    page.wait_for_selector(".voice-panel", state="detached", timeout=5000)
                    self.assertEqual(errors, [])
                finally:
                    browser.close()
        finally:
            server.stop()
            tmp.cleanup()

    def test_canvas_workspace_notes_pins_drag_and_persistence(self):
        sync_playwright, executable = self._require_browser()
        tmp = tempfile.TemporaryDirectory()
        root = Path(tmp.name)
        dna_store = DnaStore(root / "dna")
        server = start_server(root, dna_store)
        server.threads.put(
            "thr-canvas-1",
            [
                {"role": "user", "content": "Recon Raxaul"},
                {"role": "assistant", "content": "Recon complete."},
            ],
        )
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
                    page.fill(".composer-input", "/canvas")
                    page.locator(".composer-input").press("Enter")
                    page.wait_for_selector(".canvas-workspace", timeout=5000)
                    page.wait_for_selector(".canvas-empty", timeout=5000)

                    # Add and edit a note.
                    page.locator("button", has_text="Add first note").click()
                    note = page.locator(".canvas-node.node-note")
                    note.locator("input.text-input").fill("Mission plan")
                    note.locator("textarea").fill("Recon the perimeter")
                    note.locator("button", has_text="Save note").click()
                    page.locator(
                        ".canvas-node.node-note", has_text="Recon the perimeter"
                    ).wait_for(timeout=5000)
                    canvas_file = root / "canvas.json"
                    for _ in range(50):
                        if canvas_file.exists():
                            break
                        time.sleep(0.1)
                    self.assertTrue(canvas_file.exists())

                    # Drag the note; position persists to the host canvas file.
                    box_before = page.locator(".canvas-node.node-note").bounding_box()
                    self.assertIsNotNone(box_before)
                    page.mouse.move(
                        box_before["x"] + 46, box_before["y"] + 13
                    )
                    page.mouse.down()
                    page.mouse.move(
                        box_before["x"] + 150,
                        box_before["y"] + 75,
                        steps=6,
                    )
                    page.mouse.up()
                    page.wait_for_timeout(800)
                    box_after = page.locator(".canvas-node.node-note").bounding_box()
                    self.assertGreater(box_after["x"], box_before["x"] + 50)
                    saved = json.loads(canvas_file.read_text(encoding="utf-8"))
                    self.assertGreater(saved["nodes"][0]["x"], 50)

                    # Pin a host thread from the palette.
                    page.locator("button", has_text="Pin from host").click()
                    page.wait_for_selector(".canvas-palette", timeout=5000)
                    page.locator(
                        ".canvas-pin-row", has_text="Recon Raxaul"
                    ).wait_for(timeout=5000)
                    page.locator(
                        ".canvas-pin-row", has_text="Recon Raxaul"
                    ).click()
                    page.locator(
                        ".canvas-node.node-thread", has_text="Recon Raxaul"
                    ).wait_for(timeout=5000)
                    self.assertEqual(page.locator(".canvas-node").count(), 2)
                    self.assertIn(
                        "FOCUS",
                        page.locator(
                            ".canvas-pin-row", has_text="Recon Raxaul"
                        ).inner_text(),
                    )
                    page.locator("button[aria-label='Close pin panel']").click()
                    page.wait_for_timeout(800)
                    saved = json.loads(canvas_file.read_text(encoding="utf-8"))
                    self.assertEqual(len(saved["nodes"]), 2)
                    self.assertEqual(saved["nodes"][1]["type"], "thread")
                    self.assertEqual(saved["nodes"][1]["ref"], "thr-canvas-1")

                    # Reload keeps canvas workspace and host-persisted nodes.
                    page.reload(wait_until="networkidle")
                    page.wait_for_selector(".canvas-workspace", timeout=15000)
                    page.locator(
                        ".canvas-node.node-note", has_text="Recon the perimeter"
                    ).wait_for(timeout=8000)
                    self.assertEqual(page.locator(".canvas-node").count(), 2)

                    # Delete the selected thread card with keyboard and verify host save.
                    page.locator(".canvas-node.node-thread").click(
                        position={"x": 130, "y": 54}
                    )
                    page.keyboard.press("Delete")
                    page.wait_for_timeout(800)
                    self.assertEqual(page.locator(".canvas-node").count(), 1)
                    saved = json.loads(canvas_file.read_text(encoding="utf-8"))
                    self.assertEqual(len(saved["nodes"]), 1)
                    self.assertEqual(saved["nodes"][0]["type"], "note")
                    self.assertEqual(saved["nodes"][0]["text"], "Recon the perimeter")
                    self.assertEqual(errors, [])
                finally:
                    browser.close()
        finally:
            server.stop()
            tmp.cleanup()

    def test_attachments_text_image_upload_and_wire_prompt(self):
        sync_playwright, executable = self._require_browser()
        tmp = tempfile.TemporaryDirectory()
        root = Path(tmp.name)
        dna_store = DnaStore(root / "dna")
        server = start_server(root, dna_store)
        png_bytes = base64.b64decode(
            "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII="
        )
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
                    captured: list[dict] = []
                    page.on("pageerror", lambda exc: errors.append(str(exc)))
                    page.on(
                        "console",
                        lambda msg: errors.append(msg.text)
                        if msg.type == "error" and "401" not in msg.text
                        else None,
                    )
                    events = [
                        {"type": "RUN_STARTED", "threadId": "thr-attach", "runId": "run-attach"},
                        {"type": "TEXT_MESSAGE_START", "messageId": "m1", "role": "assistant"},
                        {"type": "TEXT_MESSAGE_CONTENT", "messageId": "m1", "delta": "Attachments received."},
                        {"type": "TEXT_MESSAGE_END", "messageId": "m1"},
                        {"type": "RUN_FINISHED", "threadId": "thr-attach", "runId": "run-attach"},
                    ]
                    sse = "".join(f"data: {json.dumps(event)}\n\n" for event in events)

                    def agent_route(route):
                        captured.append(route.request.post_data_json or {})
                        route.fulfill(
                            status=200,
                            headers={"Content-Type": "text/event-stream"},
                            body=sse,
                        )

                    page.route("**/api/v1/agent", agent_route)
                    self._login(page, server)

                    file_input = page.locator(".composer-area input[type=file]")
                    file_input.set_input_files(
                        {
                            "name": "notes.txt",
                            "mimeType": "text/plain",
                            "buffer": b"alpha beta gamma",
                        }
                    )
                    page.locator(".composer-attachment", has_text="notes.txt").wait_for(
                        timeout=5000
                    )
                    file_input.set_input_files(
                        {
                            "name": "diagram.png",
                            "mimeType": "image/png",
                            "buffer": png_bytes,
                        }
                    )
                    page.locator(".composer-attachment", has_text="diagram.png").wait_for(
                        timeout=8000
                    )
                    self.assertEqual(page.locator(".composer-attachment-thumb").count(), 1)
                    uploads = list((root / "uploads").glob("*diagram.png"))
                    self.assertEqual(len(uploads), 1)
                    self.assertEqual(uploads[0].read_bytes(), png_bytes)
                    uploaded_path = str(uploads[0].resolve())

                    page.fill(".composer-input", "Describe both attachments")
                    page.locator(".composer-input").press("Enter")
                    page.locator(".user-bubble", has_text="Describe both attachments").wait_for(
                        timeout=8000
                    )
                    self.assertEqual(page.locator(".user-attachment-chip").count(), 2)
                    self.assertEqual(page.locator(".composer-attachment").count(), 0)
                    wire = captured[-1]["messages"][0]["content"]
                    self.assertIn("[Attached file: notes.txt]", wire)
                    self.assertIn("alpha beta gamma", wire)
                    self.assertIn(f"[Attached image: {uploaded_path}]", wire)
                    self.assertIn("Use analyze_image on the attached path if needed.", wire)
                    self.assertIn("Describe both attachments", wire)
                    page.locator(".briefing-card", has_text="Attachments received.").wait_for(
                        timeout=8000
                    )

                    # Attachment-only send uses a default prompt; remove flow works.
                    file_input.set_input_files(
                        {
                            "name": "remove-me.txt",
                            "mimeType": "text/plain",
                            "buffer": b"temporary",
                        }
                    )
                    page.locator(
                        ".composer-attachment", has_text="remove-me.txt"
                    ).wait_for(timeout=5000)
                    page.locator(
                        "button[aria-label='Remove remove-me.txt']"
                    ).click()
                    page.locator(
                        ".composer-attachment", has_text="remove-me.txt"
                    ).wait_for(state="detached", timeout=5000)
                    file_input.set_input_files(
                        {
                            "name": "quick.md",
                            "mimeType": "text/markdown",
                            "buffer": b"quick facts",
                        }
                    )
                    page.locator(".composer-attachment", has_text="quick.md").wait_for(
                        timeout=5000
                    )
                    page.locator(".send-btn").click()
                    page.locator(
                        ".user-bubble", has_text="Summarize the attached file."
                    ).wait_for(timeout=8000)
                    wire = captured[-1]["messages"][0]["content"]
                    self.assertIn("[Attached file: quick.md]", wire)
                    self.assertIn("quick facts", wire)
                    self.assertIn("Summarize the attached file.", wire)
                    self.assertEqual(errors, [])
                finally:
                    browser.close()
        finally:
            server.stop()
            tmp.cleanup()

    def test_voice_dictation_browser_and_host_fallback(self):
        sync_playwright, executable = self._require_browser()
        tmp = tempfile.TemporaryDirectory()
        root = Path(tmp.name)
        dna_store = DnaStore(root / "dna")
        server = start_server(root, dna_store)
        try:
            with sync_playwright() as playwright:
                # Path 1: browser SpeechRecognition (no host STT installed).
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
                    page.add_init_script(
                        """
                        (() => {
                          class FakeSpeechRecognition {
                            constructor() {
                              this.continuous = false;
                              this.interimResults = false;
                              this.lang = "";
                              this.onresult = null;
                              this.onerror = null;
                              this.onend = null;
                            }
                            start() {
                              setTimeout(() => {
                                if (this.onresult) {
                                  const alt = { transcript: "hello from browser mic", confidence: 0.9 };
                                  const result = { isFinal: true, length: 1, 0: alt };
                                  this.onresult({ resultIndex: 0, results: [result] });
                                }
                                if (this.onend) this.onend();
                              }, 600);
                            }
                            stop() { if (this.onend) this.onend(); }
                            abort() {}
                          }
                          window.SpeechRecognition = FakeSpeechRecognition;
                          window.webkitSpeechRecognition = FakeSpeechRecognition;
                        })();
                        """
                    )
                    self._login(page, server)
                    page.locator(".composer-mic-btn").click()
                    page.wait_for_selector(".dictation-bar", timeout=15000)
                    for _ in range(80):
                        if "hello from browser mic" in page.locator(".composer-input").input_value():
                            break
                        time.sleep(0.1)
                    self.assertIn(
                        "hello from browser mic",
                        page.locator(".composer-input").input_value(),
                    )
                    page.wait_for_timeout(250)
                    self.assertEqual(page.locator(".dictation-bar").count(), 0)
                    self.assertEqual(errors, [])
                finally:
                    browser.close()

                # Path 2: host STT recording fallback when browser recognition is absent.
                browser = playwright.chromium.launch(
                    executable_path=executable,
                    headless=True,
                    args=["--use-gl=angle", "--enable-webgl", "--ignore-gpu-blocklist"],
                )
                try:
                    page = browser.new_context(
                        viewport={"width": 1440, "height": 920}
                    ).new_page()
                    errors = []
                    transcript_requests: list[dict] = []
                    page.on("pageerror", lambda exc: errors.append(str(exc)))
                    page.on(
                        "console",
                        lambda msg: errors.append(msg.text)
                        if msg.type == "error" and "401" not in msg.text
                        else None,
                    )
                    page.add_init_script(
                        """
                        (() => {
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
                            }
                            static isTypeSupported() { return true; }
                            start() { this.state = "recording"; }
                            stop() {
                              this.state = "inactive";
                              if (this.ondataavailable) {
                                this.ondataavailable({ data: new Blob(["fake-audio-bytes"], { type: this.mimeType }) });
                              }
                              if (this.onstop) this.onstop();
                            }
                          }
                          window.MediaRecorder = FakeMediaRecorder;
                        })();
                        """
                    )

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
                        transcript_requests.append(route.request.post_data_json or {})
                        route.fulfill(
                            status=200,
                            content_type="application/json",
                            body=json.dumps(
                                {
                                    "ok": True,
                                    "text": "host transcribed words",
                                    "backend": "faster_whisper",
                                    "model": "base",
                                    "language": "en",
                                }
                            ),
                        )

                    page.route("**/api/v1/stt/status", stt_status_route)
                    page.route("**/api/v1/stt/transcribe", stt_transcribe_route)
                    self._login(page, server)
                    for _ in range(40):
                        title = page.locator(".composer-mic-btn").get_attribute("title") or ""
                        if "Host Whisper" in title:
                            break
                        time.sleep(0.1)
                    self.assertIn(
                        "Host Whisper",
                        page.locator(".composer-mic-btn").get_attribute("title") or "",
                    )
                    page.locator(".composer-mic-btn").click()
                    page.locator(".dictation-bar", has_text="Listening").wait_for(
                        timeout=15000
                    )
                    page.locator(".composer-mic-btn.recording").wait_for(timeout=15000)
                    page.locator(".composer-mic-btn").click()
                    for _ in range(80):
                        if "host transcribed words" in page.locator(".composer-input").input_value():
                            break
                        time.sleep(0.1)
                    self.assertIn(
                        "host transcribed words",
                        page.locator(".composer-input").input_value(),
                    )
                    self.assertEqual(len(transcript_requests), 1)
                    self.assertTrue(transcript_requests[0].get("audio_base64"))
                    self.assertEqual(
                        transcript_requests[0].get("mime"), "audio/webm;codecs=opus"
                    )
                    self.assertEqual(errors, [])
                finally:
                    browser.close()
        finally:
            server.stop()
            tmp.cleanup()

    def test_provider_modal_switches_provider_and_model(self):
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

                    import json as _json

                    model_lists = {
                        "ollama": ["gemma4:e4b", "gemma4:12b-it-qat"],
                        "lm_studio": ["qwen2.5-7b-instruct"],
                        "magnitude": [
                            "local:12b-qat-it-dequant-safetensors-q4_0:ca73d27ba30a"
                        ],
                        "openrouter": [
                            "openai/gpt-4o-mini",
                            "openai/gpt-4o",
                            "anthropic/claude-3.5-sonnet",
                            "anthropic/claude-3.7-sonnet",
                            "google/gemini-2.0-flash",
                            "google/gemini-2.5-pro",
                            "meta-llama/llama-3.3-70b",
                            "deepseek/deepseek-chat",
                            "mistralai/mistral-large",
                        ],
                        "openai": ["gpt-4o-mini", "gpt-4o"],
                    }
                    provider_names = {
                        "ollama": "Ollama",
                        "lm_studio": "LM Studio",
                        "magnitude": "Magnitude",
                        "openrouter": "OpenRouter",
                        "openai": "OpenAI",
                    }
                    state = {
                        "ok": True,
                        "provider": "ollama",
                        "model": "gemma4:e4b",
                        "base_url": "http://localhost:11434",
                        "providers": [
                            {
                                "id": "ollama",
                                "name": "Ollama",
                                "description": "Local models on this machine",
                                "default_url": "http://localhost:11434",
                                "needs_key": False,
                                "available": True,
                                "key_set": True,
                            },
                            {
                                "id": "lm_studio",
                                "name": "LM Studio",
                                "description": "Local OpenAI-compatible server",
                                "default_url": "http://localhost:1234/v1",
                                "needs_key": False,
                                "available": True,
                                "key_set": True,
                            },
                            {
                                "id": "magnitude",
                                "name": "Magnitude",
                                "description": "Optional local server (run `magnitude serve`)",
                                "default_url": "http://127.0.0.1:10100/inference/v1",
                                "needs_key": False,
                                "key_optional": True,
                                "available": True,
                                "key_set": False,
                            },
                            {
                                "id": "openrouter",
                                "name": "OpenRouter",
                                "description": "Cloud models via openrouter.ai",
                                "default_url": "https://openrouter.ai/api/v1",
                                "needs_key": True,
                                "available": True,
                                "key_set": False,
                            },
                            {
                                "id": "openai",
                                "name": "OpenAI",
                                "description": "OpenAI or OpenAI-compatible API",
                                "default_url": "https://api.openai.com/v1",
                                "needs_key": True,
                                "available": True,
                                "key_set": False,
                            },
                        ],
                    }
                    model_posts: list[dict] = []
                    provider_posts: list[dict] = []
                    provider_model_posts: list[dict] = []

                    def provider_route(route):
                        req = route.request
                        body = (req.post_data_json or {}) if req.method == "POST" else {}
                        if req.url.rstrip("/").endswith("/provider/models"):
                            provider_model_posts.append(body)
                            provider = body.get("provider", "")
                            option = next(
                                (p for p in state["providers"] if p["id"] == provider),
                                None,
                            )
                            if (
                                option
                                and option["needs_key"]
                                and not option["key_set"]
                                and not body.get("api_key")
                            ):
                                route.fulfill(
                                    status=400,
                                    content_type="application/json",
                                    body=_json.dumps(
                                        {
                                            "ok": False,
                                            "error": f"{option['name']} API key is required",
                                        }
                                    ),
                                )
                                return
                            if option and body.get("api_key"):
                                option["key_set"] = True
                            route.fulfill(
                                status=200,
                                content_type="application/json",
                                body=_json.dumps(
                                    {
                                        "ok": True,
                                        "provider": provider,
                                        "base_url": body.get("base_url", ""),
                                        "models": model_lists.get(provider, []),
                                    }
                                ),
                            )
                            return
                        if req.method == "POST":
                            provider_posts.append(body)
                            provider = body.get("provider", "")
                            state["provider"] = provider
                            state["model"] = body.get("model", "")
                            state["base_url"] = body.get("base_url", "")
                            for option in state["providers"]:
                                if option["id"] == provider and body.get("api_key"):
                                    option["key_set"] = True
                            route.fulfill(
                                status=200,
                                content_type="application/json",
                                body=_json.dumps(
                                    {
                                        "ok": True,
                                        "provider": provider,
                                        "model": state["model"],
                                        "base_url": state["base_url"],
                                        "message": f"Switched to {provider_names.get(provider, provider)} · {state['model']}",
                                    }
                                ),
                            )
                            return
                        route.fulfill(
                            status=200,
                            content_type="application/json",
                            body=_json.dumps(state),
                        )

                    def model_route(route):
                        req = route.request
                        if req.method == "POST":
                            body = req.post_data_json or {}
                            model_posts.append(body)
                            state["model"] = body.get("model", "")
                            route.fulfill(
                                status=200,
                                content_type="application/json",
                                body=_json.dumps(
                                    {
                                        "ok": True,
                                        "model": state["model"],
                                        "backend": state["provider"],
                                    }
                                ),
                            )
                            return
                        route.fulfill(
                            status=200,
                            content_type="application/json",
                            body=_json.dumps(
                                {
                                    "ok": True,
                                    "model": state["model"],
                                    "backend": state["provider"],
                                    "models": model_lists.get(state["provider"], []),
                                }
                            ),
                        )

                    page.route("**/api/v1/provider**", provider_route)
                    page.route("**/api/v1/model", model_route)
                    self._login(page, server)
                    page.wait_for_selector(".sidebar .provider-select-btn", timeout=10000)
                    self.assertIn(
                        "Ollama", page.locator(".sidebar .provider-select-btn").inner_text()
                    )
                    self.assertIn(
                        "OLLAMA // LOCAL",
                        page.locator(".orb-side .brain-chip").inner_text(),
                    )

                    # Open modal from the sidebar provider control.
                    page.locator(".sidebar .provider-select-btn").click()
                    modal = page.locator(".provider-panel")
                    modal.wait_for(timeout=5000)
                    self.assertEqual(modal.locator(".provider-option").count(), 5)
                    self.assertIn(
                        "Magnitude",
                        " ".join(modal.locator(".provider-option").all_inner_texts()),
                    )
                    self.assertIn(
                        "ACTIVE",
                        modal.locator(".provider-option", has_text="Ollama").inner_text(),
                    )
                    self.assertIn(
                        "KEY MISSING",
                        modal.locator(
                            ".provider-option", has_text="OpenRouter"
                        ).inner_text(),
                    )
                    self.assertIn(
                        "ACTIVE",
                        modal.locator(".provider-model-row.current").inner_text(),
                    )

                    # Magnitude exposes an optional remote API key field.
                    modal.locator(".provider-option", has_text="Magnitude").click()
                    self.assertEqual(
                        modal.locator("#provider-api-key").get_attribute("placeholder"),
                        "Paste Magnitude API key (optional)",
                    )
                    self.assertIn(
                        "Optional for local Magnitude",
                        modal.locator(".field-help").inner_text(),
                    )
                    modal.locator(".provider-option", has_text="Ollama").click()
                    modal.locator(
                        ".provider-model-row", has_text="gemma4:e4b"
                    ).wait_for(timeout=5000)

                    # Quick model switch within the current provider uses /model.
                    modal.locator(
                        ".provider-model-row", has_text="gemma4:12b-it-qat"
                    ).click()
                    modal.locator(".primary-btn", has_text="Use model").click()
                    page.wait_for_selector(".provider-panel", state="detached", timeout=5000)
                    self.assertEqual(model_posts[-1].get("model"), "gemma4:12b-it-qat")
                    page.wait_for_function(
                        """() => (document.querySelector('.sidebar .model-name')?.textContent || '').includes('gemma4:12b-it-qat')""",
                        timeout=5000,
                    )
                    self.assertIn(
                        "gemma4:12b-it-qat",
                        page.locator(".sidebar .model-name").inner_text(),
                    )

                    # Open again from the OrbDeck brain chip and switch provider.
                    page.locator(".orb-side .brain-chip").click()
                    modal = page.locator(".provider-panel")
                    modal.wait_for(timeout=5000)
                    modal.locator(".provider-option", has_text="OpenRouter").click()
                    self.assertEqual(modal.locator(".provider-model-row").count(), 0)
                    self.assertIn(
                        "Enter the OpenRouter API key",
                        modal.locator(".provider-model-list").inner_text(),
                    )
                    modal.locator("#provider-api-key").fill("sk-or-test-12345")
                    modal.locator("button", has_text="Load").click()
                    modal.locator(".provider-model-row").first.wait_for(timeout=5000)
                    self.assertEqual(provider_model_posts[-1].get("provider"), "openrouter")
                    self.assertEqual(
                        provider_model_posts[-1].get("api_key"), "sk-or-test-12345"
                    )
                    # Filter narrows the model list.
                    modal.locator(".provider-filter").fill("claude")
                    modal.locator(
                        ".provider-model-row", has_text="anthropic/claude-3.5-sonnet"
                    ).click()
                    self.assertEqual(modal.locator(".provider-model-row").count(), 2)
                    modal.locator(".primary-btn", has_text="Switch to OpenRouter").click()
                    page.wait_for_selector(".provider-panel", state="detached", timeout=5000)
                    self.assertEqual(provider_posts[-1].get("provider"), "openrouter")
                    self.assertEqual(
                        provider_posts[-1].get("model"),
                        "anthropic/claude-3.5-sonnet",
                    )
                    self.assertEqual(
                        provider_posts[-1].get("base_url"),
                        "https://openrouter.ai/api/v1",
                    )
                    self.assertEqual(
                        provider_posts[-1].get("api_key"), "sk-or-test-12345"
                    )
                    self.assertIn(
                        "OpenRouter",
                        page.locator(".sidebar .provider-select-btn").inner_text(),
                    )
                    self.assertIn(
                        "REMOTE",
                        page.locator(".sidebar .local-badge").inner_text(),
                    )
                    self.assertEqual(
                        "anthropic/claude-3.5-sonnet",
                        page.locator(".sidebar .model-name").inner_text(),
                    )
                    self.assertIn(
                        "OPENROUTER // CLOUD",
                        page.locator(".orb-side .brain-chip").inner_text(),
                    )

                    # Escape closes the modal.
                    page.locator(".orb-side .brain-chip").click()
                    page.locator(".provider-panel").wait_for(timeout=5000)
                    page.keyboard.press("Escape")
                    page.wait_for_selector(".provider-panel", state="detached", timeout=5000)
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
