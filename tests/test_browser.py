import tempfile
import unittest
from pathlib import Path
from unittest import mock

from grid_core import browser as browser_mod
from grid_core.browser import (
    BROWSER_COMMANDS,
    BrowserManager,
    BrowserUnavailable,
    PlaywrightSession,
    browser_command,
    browser_policy,
    browser_status_text,
    normalize_url,
    parse_browser_command,
)
from grid_permissions import PermissionPolicy, browser_is_read_only, classify_tool
from grid_subcommands import subcommands_for
from grid_tools import Tools


class FakeRoute:
    def __init__(self, url):
        self.request = type("Request", (), {"url": url})()
        self.aborted = None
        self.continued = False

    def abort(self, code):
        self.aborted = code

    def continue_(self):
        self.continued = True


class FakeLocator:
    def __init__(self, page, selector):
        self.page = page
        self.selector = selector

    @property
    def first(self):
        return self

    def inner_text(self, timeout=None):
        self.page.calls.append(("inner_text", self.selector, timeout))
        return self.page.texts.get(self.selector, "Hello\n\n  World  ")

    def fill(self, value, timeout=None):
        self.page.calls.append(("fill", self.selector, value))

    def click(self, timeout=None):
        self.page.calls.append(("click", self.selector))
        self.page.url = self.page.click_url

    def select_option(self, value, timeout=None):
        self.page.calls.append(("select_option", self.selector, value))

    def evaluate(self, expression):
        self.page.calls.append(("evaluate", self.selector, expression))
        return f"<div id='{self.selector.lstrip('#')}'>x</div>"

    def evaluate_all(self, expression):
        self.page.calls.append(("evaluate_all", self.selector))
        return [
            {"text": "Docs", "href": "https://example.com/docs"},
            {"text": "Docs", "href": "https://example.com/docs"},
            {"text": "Home", "href": "https://example.com/"},
        ]

    def wait_for(self, state=None, timeout=None):
        self.page.calls.append(("wait_for", self.selector, state))


class FakeResponse:
    def __init__(self, status=200):
        self.status = status


class FakePage:
    def __init__(self, url="about:blank", title="Fixture"):
        self.url = url
        self.title_value = title
        self.click_url = "https://example.com/next"
        self.closed = False
        self.texts = {}
        self.calls = []
        self.viewport = None

    def is_closed(self):
        return self.closed

    def close(self):
        self.closed = True

    def title(self):
        return self.title_value

    def locator(self, selector):
        return FakeLocator(self, selector)

    def set_default_timeout(self, timeout):
        pass

    def set_default_navigation_timeout(self, timeout):
        pass

    def goto(self, url, wait_until=None, timeout=None):
        self.calls.append(("goto", url, wait_until, timeout))
        self.url = url
        return FakeResponse(200)

    def go_back(self, wait_until=None, timeout=None):
        self.calls.append(("go_back",))
        self.url = "https://example.com/prev"
        return FakeResponse(200)

    def go_forward(self, wait_until=None, timeout=None):
        self.calls.append(("go_forward",))
        self.url = "https://example.com/next"
        return FakeResponse(200)

    def reload(self, wait_until=None, timeout=None):
        self.calls.append(("reload",))
        return FakeResponse(204)

    def content(self):
        return "<html><body>Fixture</body></html>"

    def screenshot(self, path=None, full_page=False):
        self.calls.append(("screenshot", path, full_page))
        Path(path).write_bytes(b"png")

    def pdf(self, path=None):
        self.calls.append(("pdf", path))
        Path(path).write_bytes(b"%PDF-1.4")

    @property
    def keyboard(self):
        page = self

        class Keyboard:
            def press(self, key):
                page.calls.append(("press", key))

        return Keyboard()

    def wait_for_timeout(self, millis):
        self.calls.append(("wait_for_timeout", millis))


class FakeContext:
    def __init__(self, pages):
        self.pages = list(pages)
        self.routes = []

    def route(self, pattern, handler):
        self.routes.append((pattern, handler))

    def new_page(self):
        page = FakePage(url="about:blank")
        self.pages.append(page)
        return page


class FakeSession:
    def __init__(self, config=None, workspace=""):
        self.config = config
        self.workspace = workspace
        self.calls = []
        self.configured = []
        self.closed = False
        self.info = {"active": True, "url": "http://127.0.0.1/", "title": "Fake", "tabs": 1}

    def configure(self, config, workspace):
        self.configured.append((config, workspace))

    def execute(self, action, arg):
        self.calls.append((action, arg))
        return f"fake {action}:{arg}"

    def info_dict(self):
        return dict(self.info)

    def close(self):
        self.closed = True


class BrowserPolicyAndParseTests(unittest.TestCase):
    def test_policy_defaults_and_clamps(self):
        policy = browser_policy({})
        self.assertTrue(policy["enabled"])
        self.assertTrue(policy["headless"])
        self.assertEqual(policy["engine"], "auto")
        self.assertEqual(policy["timeout_seconds"], 30)
        clamped = browser_policy(
            {
                "browser": {
                    "enabled": False,
                    "headless": False,
                    "engine": "weird",
                    "timeout_seconds": 999,
                    "viewport_width": 10,
                    "viewport_height": 9999,
                    "max_text_chars": 10,
                    "max_links": 0,
                }
            }
        )
        self.assertFalse(clamped["enabled"])
        self.assertFalse(clamped["headless"])
        self.assertEqual(clamped["engine"], "auto")
        self.assertEqual(clamped["timeout_seconds"], 180)
        self.assertEqual(clamped["viewport_width"], 320)
        self.assertEqual(clamped["viewport_height"], 2160)
        self.assertEqual(clamped["max_text_chars"], 500)
        self.assertEqual(clamped["max_links"], 1)

    def test_parse_aliases_and_commands(self):
        self.assertEqual(parse_browser_command(""), ("status", ""))
        self.assertEqual(
            parse_browser_command("goto https://example.com"),
            ("open", "https://example.com"),
        )
        self.assertEqual(
            parse_browser_command("type #q | hello"),
            ("fill", "#q | hello"),
        )
        self.assertEqual(parse_browser_command("title"), ("info", ""))
        self.assertEqual(
            parse_browser_command("screenshot refs/browser/a.png"),
            ("screenshot", "refs/browser/a.png"),
        )

    def test_normalize_url(self):
        self.assertEqual(normalize_url("example.com"), "https://example.com")
        self.assertEqual(
            normalize_url("localhost:8000/app"), "http://localhost:8000/app"
        )
        self.assertEqual(
            normalize_url("http://127.0.0.1:8000/"), "http://127.0.0.1:8000/"
        )
        for bad in ("", "ftp://example.com", "https://user:pass@example.com"):
            with self.assertRaises(ValueError):
                normalize_url(bad)

    def test_route_enforces_egress_policy(self):
        session = PlaywrightSession.__new__(PlaywrightSession)
        session._config = {
            "security": {
                "network": {
                    "mode": "allowlist",
                    "allow": ["example.com"],
                    "deny": [],
                    "allow_loopback": True,
                    "allow_private": True,
                }
            }
        }
        session._blocked = []
        allowed = FakeRoute("https://example.com/app.js")
        session._route(allowed)
        self.assertTrue(allowed.continued)
        self.assertIsNone(allowed.aborted)

        blocked = FakeRoute("https://cdn.evil.test/tracker.js")
        session._route(blocked)
        self.assertEqual(blocked.aborted, "blockedbyclient")
        self.assertFalse(blocked.continued)
        self.assertEqual(len(session._blocked), 1)
        self.assertIn("evil.test", session._blocked[0][0])

        data = FakeRoute("data:image/png;base64,AAAA")
        session._route(data)
        self.assertTrue(data.continued)
        self.assertIsNone(data.aborted)

        file_url = FakeRoute("file:///C:/secret.txt")
        session._route(file_url)
        self.assertEqual(file_url.aborted, "blockedbyclient")
        self.assertIn("scheme file is not allowed", session._blocked[-1][1])

    def test_missing_playwright_reports_install_help(self):
        policy = browser_policy({})
        with mock.patch.object(browser_mod, "playwright_available", return_value=False), \
                mock.patch.object(browser_mod, "find_system_browser", return_value=""):
            text = browser_status_text({})
            self.assertIn("Playwright package: missing", text)
            self.assertIn("pip install playwright", text)
            with self.assertRaises(BrowserUnavailable):
                PlaywrightSession({})

    def test_input_risk_and_permission_policy(self):
        self.assertEqual(classify_tool("browser"), "external")
        self.assertTrue(browser_is_read_only("status"))
        self.assertTrue(browser_is_read_only("title"))
        self.assertFalse(browser_is_read_only("open https://example.com"))
        self.assertFalse(browser_is_read_only("click button"))
        policy = PermissionPolicy({"mode": "read_only"})
        self.assertTrue(policy.allow("browser", "text main")[0])
        self.assertFalse(policy.allow("browser", "open https://example.com")[0])

    def test_tool_registration_and_subcommands(self):
        self.assertIn("browser", Tools.registry)
        self.assertIn("browser:", Tools.SCHEMA)
        self.assertEqual(len(BROWSER_COMMANDS), 22)
        rows = subcommands_for("browser")
        names = [row["name"] for row in rows]
        for expected in BROWSER_COMMANDS:
            self.assertIn(expected, names)
        self.assertEqual(len(names), 22)
        self.assertEqual(
            next(row for row in rows if row["name"] == "open")["template"],
            "open ",
        )


class BrowserManagerTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.addCleanup(self.tmp.cleanup)

    def test_egress_blocks_before_starting_worker(self):
        sessions = []
        manager = BrowserManager(
            session_factory=lambda config, workspace: sessions.append(
                FakeSession(config, workspace)
            )
            or sessions[-1]
        )
        self.addCleanup(manager.shutdown)
        result = manager.run(
            "open https://example.com",
            config={"security": {}},
            workspace=str(self.root),
        )
        self.assertTrue(result.startswith("Blocked by security.network:"))
        self.assertEqual(sessions, [])
        self.assertFalse(manager.is_active())

    def test_disabled_browser_fails_closed(self):
        manager = BrowserManager(session_factory=FakeSession)
        self.addCleanup(manager.shutdown)
        result = manager.run(
            "open http://127.0.0.1:8000",
            config={"browser": {"enabled": False}},
            workspace=str(self.root),
        )
        self.assertIn("disabled", result)
        self.assertFalse(manager.is_active())

    def test_worker_reuses_session_and_closes(self):
        sessions = []

        def factory(config, workspace):
            session = FakeSession(config, workspace)
            sessions.append(session)
            return session

        manager = BrowserManager(session_factory=factory)
        self.addCleanup(manager.shutdown)
        first = manager.run(
            "open http://127.0.0.1:8000/demo",
            config={"security": {}},
            workspace=str(self.root),
        )
        self.assertIn("fake open:http://127.0.0.1:8000/demo", first)
        self.assertEqual(len(sessions), 1)
        self.assertTrue(manager.is_active())
        self.assertEqual(manager.session_info()["title"], "Fake")
        second = manager.run(
            "text main",
            config={"security": {}},
            workspace=str(self.root),
        )
        self.assertIn("fake text:main", second)
        self.assertEqual(len(sessions), 1)
        closed = manager.run(
            "close",
            config={"security": {}},
            workspace=str(self.root),
        )
        self.assertIn("closed", closed.lower())
        self.assertTrue(sessions[0].closed)
        self.assertFalse(manager.is_active())

    def test_status_and_install_do_not_start_browser(self):
        sessions = []
        manager = BrowserManager(
            session_factory=lambda config, workspace: sessions.append(
                FakeSession(config, workspace)
            )
            or sessions[-1]
        )
        self.addCleanup(manager.shutdown)
        with mock.patch.object(browser_mod, "playwright_available", return_value=False), \
                mock.patch.object(browser_mod, "find_system_browser", return_value=""):
            status = manager.run("status", config={}, workspace=str(self.root))
            help_text = manager.run("install", config={}, workspace=str(self.root))
        self.assertIn("Playwright package: missing", status)
        self.assertIn("pip install playwright", help_text)
        self.assertEqual(sessions, [])

    def test_browser_command_wrapper_uses_config(self):
        manager = BrowserManager(session_factory=FakeSession)
        self.addCleanup(manager.shutdown)
        with mock.patch.object(
            browser_mod, "get_browser_manager", return_value=manager
        ):
            result = browser_command(
                "open http://127.0.0.1:9000",
                config={"security": {}},
                workspace=str(self.root),
            )
        self.assertIn("fake open:http://127.0.0.1:9000", result)


class PlaywrightSessionLogicTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.addCleanup(self.tmp.cleanup)
        self.page = FakePage(url="https://example.com/", title="Example")
        self.context = FakeContext([self.page])
        self.session = PlaywrightSession.__new__(PlaywrightSession)
        self.session._config = {
            "security": {
                "network": {
                    "mode": "open",
                    "allow": [],
                    "deny": [],
                    "allow_loopback": True,
                    "allow_private": True,
                }
            }
        }
        self.session._workspace = str(self.root)
        self.session._policy = browser_policy({"security": {"network": {"mode": "open"}}})
        self.session._blocked = []
        self.session._context = self.context
        self.session._page = self.page
        self.session._browser = None
        self.session._pw = None
        self.session._pw_cm = None

    def test_text_html_and_links(self):
        text = self.session.execute("text", "main")
        self.assertIn("Text from https://example.com/ (main):", text)
        self.assertIn("Hello", text)
        self.assertIn("World", text)
        html = self.session.execute("html", "#app")
        self.assertIn("<div id='app'>x</div>", html)
        links = self.session.execute("links", "")
        self.assertIn("1. Docs - https://example.com/docs", links)
        self.assertEqual(links.count("https://example.com/docs"), 1)
        self.assertIn("2. Home - https://example.com/", links)

    def test_fill_select_click_press_wait(self):
        filled = self.session.execute("fill", "#q | GRID browser")
        self.assertIn("Filled: #q", filled)
        self.assertNotIn("GRID browser", filled)
        self.assertIn(("fill", "#q", "GRID browser"), self.page.calls)

        selected = self.session.execute("select", "#lang | en")
        self.assertIn("Selected: #lang = en", selected)
        self.assertIn(("select_option", "#lang", "en"), self.page.calls)

        clicked = self.session.execute("click", "button.go")
        self.assertIn("Clicked: button.go", clicked)
        self.assertIn("https://example.com/next", clicked)

        self.assertIn("Pressed: Enter", self.session.execute("press", "Enter"))
        self.assertIn("Waited 25ms.", self.session.execute("wait", "25"))
        self.assertIn("Element visible: main", self.session.execute("wait", "main"))

    def test_navigation_history_info_and_tabs(self):
        opened = self.session.execute("open", "http://127.0.0.1:8000/demo")
        self.assertIn("Opened: http://127.0.0.1:8000/demo", opened)
        self.assertIn("Title: Example", opened)
        self.assertIn("Status: 200", opened)

        info = self.session.execute("info", "")
        self.assertIn("URL: http://127.0.0.1:8000/demo", info)
        self.assertIn("Tabs: 1", info)

        self.assertIn("Went back:", self.session.execute("back", ""))
        self.assertIn("Went forward:", self.session.execute("forward", ""))
        self.assertIn("Reloaded:", self.session.execute("reload", ""))

        new_tab = self.session.execute("newtab", "")
        self.assertIn("Opened new tab: 2", new_tab)
        tabs = self.session.execute("tabs", "")
        self.assertIn("Tabs (2):", tabs)
        switched = self.session.execute("tab", "1")
        self.assertIn("Switched to tab 1", switched)
        closed = self.session.execute("closetab", "2")
        self.assertIn("Closed tab 2", closed)

    def test_screenshot_and_pdf_artifacts(self):
        shot = self.session.execute("screenshot", "shots/page.png")
        self.assertTrue(shot.startswith("Artifact: "))
        path = Path(shot.splitlines()[0].split(":", 1)[1].strip())
        self.assertTrue(path.is_file())
        self.assertEqual(path.name, "page.png")
        self.assertTrue(str(path).startswith(str(self.root.resolve())))

        pdf = self.session.execute("pdf", "docs/page")
        self.assertTrue(pdf.startswith("Artifact: "))
        pdf_path = Path(pdf.splitlines()[0].split(":", 1)[1].strip())
        self.assertTrue(pdf_path.is_file())
        self.assertEqual(pdf_path.suffix, ".pdf")

    def test_blocked_subrequest_note_is_appended(self):
        session = self.session
        original_wait = self.page.wait_for_timeout

        def wait_and_block(millis):
            original_wait(millis)
            session._blocked.append(
                (
                    "https://evil.test/x.js",
                    "host evil.test is not in security.network.allow (mode=allowlist)",
                )
            )

        self.page.wait_for_timeout = wait_and_block
        text = session.execute("wait", "1")
        self.assertIn("Waited 1ms.", text)
        self.assertIn("Blocked 1 browser request(s) by security.network", text)


if __name__ == "__main__":
    unittest.main()
