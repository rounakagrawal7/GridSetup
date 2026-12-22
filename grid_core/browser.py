"""Local browser automation for GRID.

Uses an optional Playwright Python installation with the system Chrome/Edge when
available. All network access from the browser (top-level and subresources) is
checked against ``security.network``; blocked requests are aborted and reported.
The browser runs in a dedicated worker thread so a persistent session can be
shared safely by the TUI, API server and tool worker threads.
"""

from __future__ import annotations

from grid_core.errors import note_swallowed

import atexit
import importlib.util
import os
import queue
import re
import threading
import time
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple
from urllib.parse import urlparse

from grid_core.config import load_config
from grid_core.security import egress_allowed

DEFAULT_BROWSER_POLICY: Dict[str, Any] = {
    "enabled": True,
    "headless": True,
    "engine": "auto",
    "executable_path": "",
    "timeout_seconds": 30,
    "viewport_width": 1280,
    "viewport_height": 800,
    "user_agent": "",
    "ignore_https_errors": False,
    "screenshot_dir": "refs/browser",
    "full_page_screenshots": False,
    "max_text_chars": 12000,
    "max_links": 100,
}

BROWSER_COMMANDS: Tuple[str, ...] = (
    "status",
    "install",
    "open",
    "newtab",
    "tabs",
    "tab",
    "closetab",
    "close",
    "back",
    "forward",
    "reload",
    "info",
    "text",
    "html",
    "links",
    "click",
    "fill",
    "select",
    "press",
    "wait",
    "screenshot",
    "pdf",
)

_ALIASES = {
    "goto": "open",
    "navigate": "open",
    "type": "fill",
    "quit": "close",
    "title": "info",
    "url": "info",
    "help": "status",
}


def browser_policy(config: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    override: Dict[str, Any] = {}
    if isinstance(config, dict):
        if isinstance(config.get("browser"), dict):
            override = config["browser"]
        elif any(key in config for key in DEFAULT_BROWSER_POLICY):
            override = config
    policy = dict(DEFAULT_BROWSER_POLICY)
    if isinstance(override, dict):
        policy.update(override)
    policy["enabled"] = bool(policy.get("enabled", True))
    policy["headless"] = bool(policy.get("headless", True))
    policy["ignore_https_errors"] = bool(
        policy.get("ignore_https_errors", False)
    )
    policy["full_page_screenshots"] = bool(
        policy.get("full_page_screenshots", False)
    )
    policy["engine"] = str(policy.get("engine") or "auto").strip().lower()
    if policy["engine"] not in ("auto", "chromium", "chrome", "msedge"):
        policy["engine"] = "auto"
    policy["executable_path"] = str(policy.get("executable_path") or "").strip()
    policy["user_agent"] = str(policy.get("user_agent") or "").strip()
    policy["screenshot_dir"] = str(
        policy.get("screenshot_dir") or "refs/browser"
    ).strip()

    def _clamp(key: str, default: int, low: int, high: int) -> int:
        try:
            value = int(policy.get(key, default))
        except (TypeError, ValueError):
            value = default
        return max(low, min(high, value))

    policy["timeout_seconds"] = _clamp("timeout_seconds", 30, 5, 180)
    policy["viewport_width"] = _clamp("viewport_width", 1280, 320, 3840)
    policy["viewport_height"] = _clamp("viewport_height", 800, 240, 2160)
    policy["max_text_chars"] = _clamp("max_text_chars", 12000, 500, 50000)
    policy["max_links"] = _clamp("max_links", 100, 1, 500)
    return policy


def parse_browser_command(spec: str) -> Tuple[str, str]:
    text = str(spec or "").strip()
    if not text:
        return "status", ""
    parts = text.split(None, 1)
    action = parts[0].lower()
    action = _ALIASES.get(action, action)
    arg = parts[1].strip() if len(parts) > 1 else ""
    return action, arg


def _is_private_host(host: str) -> bool:
    import ipaddress

    host = (host or "").lower().strip("[]")
    if host in {"localhost", "127.0.0.1", "::1"}:
        return True
    if host.endswith((".localhost", ".local", ".test", ".internal")):
        return True
    try:
        address = ipaddress.ip_address(host)
        return address.is_private or address.is_loopback or address.is_link_local
    except ValueError:
        return False


def normalize_url(raw: str) -> str:
    text = str(raw or "").strip().strip("\"'")
    if not text:
        raise ValueError("URL is required.")
    if "://" not in text:
        host = text.split("/", 1)[0].split(":", 1)[0].lower()
        scheme = "http" if _is_private_host(host) else "https"
        text = f"{scheme}://{text}"
    parsed = urlparse(text)
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        raise ValueError("Only http:// and https:// URLs are supported.")
    if parsed.username or parsed.password:
        raise ValueError("URLs must not contain embedded credentials.")
    return text


def playwright_available() -> bool:
    try:
        return importlib.util.find_spec("playwright") is not None
    except (ImportError, ValueError):
        return False


def find_system_browser(engine: str = "auto") -> str:
    configured = str(
        os.environ.get("GRID_BROWSER_EXECUTABLE") or ""
    ).strip()
    if configured and Path(configured).exists():
        return configured
    chrome = [
        os.path.join(
            os.environ.get("ProgramFiles", ""),
            "Google", "Chrome", "Application", "chrome.exe",
        ),
        os.path.join(
            os.environ.get("ProgramFiles(x86)", ""),
            "Google", "Chrome", "Application", "chrome.exe",
        ),
        "/usr/bin/google-chrome",
        "/usr/bin/chromium",
        "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
    ]
    edge = [
        os.path.join(
            os.environ.get("ProgramFiles(x86)", ""),
            "Microsoft", "Edge", "Application", "msedge.exe",
        ),
        os.path.join(
            os.environ.get("ProgramFiles", ""),
            "Microsoft", "Edge", "Application", "msedge.exe",
        ),
        "/usr/bin/microsoft-edge",
        "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge",
    ]
    if engine == "msedge":
        ordered = edge + chrome
    else:
        ordered = chrome + edge
    for path in ordered:
        if path and Path(path).exists():
            return path
    return ""


def _install_help(policy: Dict[str, Any]) -> str:
    system_browser = find_system_browser(policy.get("engine", "auto"))
    lines = [
        "Browser automation uses the optional Playwright Python package.",
        '1. pip install playwright    (or: pip install -e ".[browser]")',
        "2. python -m playwright install chromium",
    ]
    if system_browser:
        lines.append(
            f"System browser detected: {system_browser}. With engine=auto GRID "
            "uses it, so step 2 can be skipped."
        )
    else:
        lines.append(
            "No system Chrome/Edge was detected; run step 2 to download "
            "Playwright Chromium."
        )
    lines.append("3. Run: browser status")
    return "\n".join(lines)


def browser_install_text(config: Optional[Dict[str, Any]] = None) -> str:
    return _install_help(browser_policy(config))


def browser_status_dict(
    config: Optional[Dict[str, Any]] = None,
    manager: Optional["BrowserManager"] = None,
) -> Dict[str, Any]:
    policy = browser_policy(config)
    system_browser = (
        policy["executable_path"]
        if policy["executable_path"] and Path(policy["executable_path"]).exists()
        else find_system_browser(policy["engine"])
    )
    session_active = False
    session_info: Dict[str, Any] = {}
    if manager is not None:
        session_active = manager.is_active()
        session_info = manager.session_info()
    return {
        "enabled": policy["enabled"],
        "playwright_installed": playwright_available(),
        "system_browser": system_browser,
        "session_active": session_active,
        "session": session_info,
        "policy": policy,
    }


def browser_status_text(
    config: Optional[Dict[str, Any]] = None,
    manager: Optional["BrowserManager"] = None,
) -> str:
    status = browser_status_dict(config, manager)
    policy = status["policy"]
    lines = [
        f"Browser automation: {'enabled' if status['enabled'] else 'disabled'} "
        f"(headless={policy['headless']}, engine={policy['engine']}, "
        f"timeout={policy['timeout_seconds']}s)",
        f"Playwright package: {'installed' if status['playwright_installed'] else 'missing'}",
        f"System browser: {status['system_browser'] or '(not detected)'}",
    ]
    if status["session_active"]:
        info = status["session"] or {}
        title = str(info.get("title") or "").strip()
        url = str(info.get("url") or "").strip()
        lines.append(
            f"Session: active | tabs={info.get('tabs', 1)} | url={url or '(none)'} "
            f"| title={title or '(none)'}"
        )
    else:
        lines.append("Session: inactive")
    if not status["playwright_installed"]:
        lines.append("")
        lines.append(_install_help(policy))
    return "\n".join(lines)


def _resolve_artifact_path(
    raw: str,
    suffix: str,
    policy: Dict[str, Any],
    workspace: str,
) -> Path:
    text = str(raw or "").strip().strip("\"'")
    if text:
        path = Path(os.path.expanduser(text))
        if not path.is_absolute():
            path = Path(workspace or os.getcwd()) / path
        if path.suffix.lower() != suffix:
            if path.suffix:
                path = path.with_suffix(suffix)
            else:
                path = path.with_suffix(suffix)
    else:
        base = Path(os.path.expanduser(policy["screenshot_dir"]))
        if not base.is_absolute():
            base = Path(workspace or os.getcwd()) / base
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        path = base / f"browser_{stamp}_{uuid.uuid4().hex[:6]}{suffix}"
    path = path.expanduser()
    path.parent.mkdir(parents=True, exist_ok=True)
    return path.resolve()


class BrowserUnavailable(RuntimeError):
    pass


class PlaywrightSession:
    """One live Playwright browser/context/page set, owned by the worker thread."""

    def __init__(self, config: Optional[Dict[str, Any]], workspace: str = ""):
        self._config = dict(config or {})
        self._workspace = str(workspace or os.getcwd())
        self._policy = browser_policy(self._config)
        self._pw_cm = None
        self._pw = None
        self._browser = None
        self._context = None
        self._page = None
        self._blocked: List[Tuple[str, str]] = []
        self.start()

    def start(self) -> None:
        if not playwright_available():
            raise BrowserUnavailable(
                "Playwright is not installed. Run: pip install playwright "
                "(or python -m playwright install chromium if no system browser)."
            )
        try:
            from playwright.sync_api import sync_playwright
        except Exception as exc:
            raise BrowserUnavailable(f"Playwright import failed: {exc}")
        policy = self._policy
        try:
            self._pw_cm = sync_playwright()
            self._pw = self._pw_cm.__enter__()
            launch_kwargs: Dict[str, Any] = {
                "headless": bool(policy["headless"]),
            }
            executable = policy["executable_path"]
            if executable and Path(executable).exists():
                launch_kwargs["executable_path"] = executable
            elif policy["engine"] == "chrome":
                launch_kwargs["channel"] = "chrome"
            elif policy["engine"] == "msedge":
                launch_kwargs["channel"] = "msedge"
            elif policy["engine"] == "auto":
                found = find_system_browser("auto")
                if found:
                    launch_kwargs["executable_path"] = found
            self._browser = self._pw.chromium.launch(**launch_kwargs)
            context_kwargs: Dict[str, Any] = {
                "viewport": {
                    "width": policy["viewport_width"],
                    "height": policy["viewport_height"],
                },
                "ignore_https_errors": bool(policy["ignore_https_errors"]),
                "accept_downloads": False,
            }
            if policy["user_agent"]:
                context_kwargs["user_agent"] = policy["user_agent"]
            self._context = self._browser.new_context(**context_kwargs)
            self._context.route("**/*", self._route)
            self._page = self._context.new_page()
            self._set_page_timeouts(self._page)
        except Exception as exc:
            self._close_partial()
            raise BrowserUnavailable(
                f"Could not start Chromium: {str(exc)[:300]}. "
                "Install a browser with: python -m playwright install chromium "
                "or install Chrome/Edge."
            )

    def _close_partial(self) -> None:
        for obj in (self._context, self._browser):
            try:
                if obj is not None:
                    obj.close()
            except Exception as exc:
                note_swallowed(exc, "browser.PlaywrightSession._close_partial")
        try:
            if self._pw_cm is not None:
                self._pw_cm.__exit__(None, None, None)
        except Exception as exc:
            note_swallowed(exc, "browser.PlaywrightSession._close_partial")
        self._pw_cm = None
        self._pw = None
        self._browser = None
        self._context = None
        self._page = None

    def close(self) -> None:
        self._close_partial()

    def configure(self, config: Optional[Dict[str, Any]], workspace: str) -> None:
        self._config = dict(config or {})
        self._workspace = str(workspace or self._workspace or os.getcwd())
        self._policy = browser_policy(self._config)

    def _set_page_timeouts(self, page: Any) -> None:
        timeout_ms = self._policy["timeout_seconds"] * 1000
        try:
            page.set_default_timeout(timeout_ms)
            page.set_default_navigation_timeout(timeout_ms)
        except Exception as exc:
            note_swallowed(exc, "browser.PlaywrightSession._set_page_timeouts")

    def _route(self, route: Any) -> None:
        try:
            url = route.request.url
        except Exception:
            try:
                route.continue_()
            except Exception as exc:
                note_swallowed(exc, "browser.PlaywrightSession._route")
            return
        try:
            parsed = urlparse(str(url))
        except Exception:
            parsed = None
        scheme = parsed.scheme if parsed is not None else ""
        if scheme in ("data", "blob", "about"):
            try:
                route.continue_()
            except Exception as exc:
                note_swallowed(exc, "browser.PlaywrightSession._route")
            return
        if scheme in ("http", "https"):
            allowed, reason = egress_allowed(
                str(url),
                self._config,
                resolve=True,
                fail_open_on_dns_error=True,
            )
            if not allowed:
                if len(self._blocked) < 100:
                    self._blocked.append((str(url), reason))
                try:
                    route.abort("blockedbyclient")
                except Exception as exc:
                    note_swallowed(exc, "browser.PlaywrightSession._route")
                return
        else:
            if len(self._blocked) < 100:
                self._blocked.append(
                    (str(url), f"scheme {scheme or '(none)'} is not allowed")
                )
            try:
                route.abort("blockedbyclient")
            except Exception as exc:
                note_swallowed(exc, "browser.PlaywrightSession._route")
            return
        try:
            route.continue_()
        except Exception as exc:
            note_swallowed(exc, "browser.PlaywrightSession._route")

    def _ensure_page(self) -> Any:
        if self._context is None:
            raise RuntimeError("browser session is closed")
        pages = self._live_pages()
        if self._page is None or self._page.is_closed():
            self._page = pages[-1] if pages else self._context.new_page()
        self._set_page_timeouts(self._page)
        return self._page

    def _live_pages(self) -> List[Any]:
        if self._context is None:
            return []
        try:
            return [page for page in self._context.pages if not page.is_closed()]
        except Exception:
            return []

    def info_dict(self) -> Dict[str, Any]:
        pages = self._live_pages()
        page = self._page
        if page is None or (hasattr(page, "is_closed") and page.is_closed()):
            page = pages[-1] if pages else None
        url = ""
        title = ""
        if page is not None:
            try:
                url = str(page.url or "")
            except Exception:
                url = ""
            try:
                title = str(page.title() or "")
            except Exception:
                title = ""
        return {
            "active": self._context is not None,
            "url": url,
            "title": title[:200],
            "tabs": len(pages),
        }

    def _blocked_note(self, before: int) -> str:
        added = self._blocked[before:]
        if not added:
            return ""
        first_reason = added[0][1] or "blocked by security.network"
        return (
            f"\nBlocked {len(added)} browser request(s) by security.network: "
            f"{first_reason}"
        )

    def execute(self, action: str, arg: str) -> str:
        self._set_page_timeouts(self._ensure_page())
        before = len(self._blocked)
        try:
            result = self._dispatch(action, arg)
        except Exception as exc:
            if len(self._blocked) > before:
                reason = self._blocked[before][1] or "blocked by security.network"
                return f"Blocked by security.network: {reason}"
            return f"Error: browser {action} failed: {str(exc)[:400]}"
        return result + self._blocked_note(before)

    def _dispatch(self, action: str, arg: str) -> str:
        page = self._ensure_page()
        if action == "open":
            return self._navigate(arg)
        if action == "newtab":
            self._page = self._context.new_page()
            self._set_page_timeouts(self._page)
            if arg:
                return self._navigate(arg)
            return f"Opened new tab: {self.info_dict().get('tabs', 1)} (about:blank)"
        if action == "tabs":
            return self._tabs()
        if action == "tab":
            return self._select_tab(arg)
        if action == "closetab":
            return self._close_tab(arg)
        if action == "back":
            return self._history(page, "back")
        if action == "forward":
            return self._history(page, "forward")
        if action == "reload":
            response = page.reload(
                wait_until="domcontentloaded",
                timeout=self._policy["timeout_seconds"] * 1000,
            )
            status = getattr(response, "status", "(no response)")
            return f"Reloaded: {page.url} (status {status})\nTitle: {page.title()}"
        if action == "info":
            info = self.info_dict()
            return (
                f"URL: {info.get('url') or '(none)'}\n"
                f"Title: {info.get('title') or '(none)'}\n"
                f"Tabs: {info.get('tabs', 1)}"
            )
        if action == "text":
            return self._text(page, arg)
        if action == "html":
            return self._html(page, arg)
        if action == "links":
            return self._links(page, arg)
        if action == "click":
            if not arg:
                return "Usage: click <selector>"
            page.locator(arg).first.click(
                timeout=self._policy["timeout_seconds"] * 1000
            )
            info = self.info_dict()
            return (
                f"Clicked: {arg}\nURL: {info.get('url') or '(none)'}\n"
                f"Title: {info.get('title') or '(none)'}"
            )
        if action == "fill":
            return self._fill(page, arg)
        if action == "select":
            return self._select(page, arg)
        if action == "press":
            if not arg:
                return "Usage: press <key>"
            page.keyboard.press(arg)
            return f"Pressed: {arg}"
        if action == "wait":
            return self._wait(page, arg)
        if action == "screenshot":
            path = _resolve_artifact_path(
                arg, ".png", self._policy, self._workspace
            )
            page.screenshot(
                path=str(path),
                full_page=bool(self._policy["full_page_screenshots"]),
            )
            info = self.info_dict()
            return (
                f"Artifact: {path}\n"
                f"Screenshot saved for {info.get('url') or page.url}"
            )
        if action == "pdf":
            path = _resolve_artifact_path(
                arg, ".pdf", self._policy, self._workspace
            )
            page.pdf(path=str(path))
            return f"Artifact: {path}\nPDF saved for {page.url}"
        return f"Error: unknown browser command '{action}'"

    def _navigate(self, raw_url: str) -> str:
        if not raw_url:
            return "Usage: open <url>"
        url = normalize_url(raw_url)
        page = self._ensure_page()
        response = page.goto(
            url,
            wait_until="domcontentloaded",
            timeout=self._policy["timeout_seconds"] * 1000,
        )
        status = getattr(response, "status", "(no response)")
        try:
            title = page.title()
        except Exception:
            title = ""
        return (
            f"Opened: {page.url}\nTitle: {title or '(no title)'}\n"
            f"Status: {status}"
        )

    def _history(self, page: Any, direction: str) -> str:
        timeout_ms = self._policy["timeout_seconds"] * 1000
        if direction == "back":
            response = page.go_back(
                wait_until="domcontentloaded", timeout=timeout_ms
            )
        else:
            response = page.go_forward(
                wait_until="domcontentloaded", timeout=timeout_ms
            )
        if response is None:
            return f"No {direction} history."
        status = getattr(response, "status", "(no response)")
        return (
            f"Went {direction}: {page.url} (status {status})\n"
            f"Title: {page.title()}"
        )

    def _tabs(self) -> str:
        pages = self._live_pages()
        if not pages:
            return "No open tabs."
        current = self._ensure_page()
        lines = [f"Tabs ({len(pages)}):"]
        for index, tab in enumerate(pages, 1):
            try:
                url = str(tab.url or "(blank)")
            except Exception:
                url = "(unavailable)"
            try:
                title = str(tab.title() or "")
            except Exception:
                title = ""
            marker = "*" if tab == current else " "
            lines.append(
                f"{marker} {index}. {url}" + (f" - {title[:120]}" if title else "")
            )
        return "\n".join(lines)

    def _select_tab(self, arg: str) -> str:
        if not arg.strip().isdigit():
            return "Usage: tab <number>"
        pages = self._live_pages()
        index = int(arg.strip())
        if index < 1 or index > len(pages):
            return f"Error: tab {index} out of range (1-{len(pages)})."
        self._page = pages[index - 1]
        self._set_page_timeouts(self._page)
        info = self.info_dict()
        return (
            f"Switched to tab {index}: {info.get('url') or '(none)'}\n"
            f"Title: {info.get('title') or '(none)'}"
        )

    def _close_tab(self, arg: str) -> str:
        pages = self._live_pages()
        if not pages:
            return "No open tabs."
        index = len(pages)
        if arg.strip():
            if not arg.strip().isdigit():
                return "Usage: closetab [number]"
            index = int(arg.strip())
            if index < 1 or index > len(pages):
                return f"Error: tab {index} out of range (1-{len(pages)})."
        target = pages[index - 1]
        try:
            target.close()
        except Exception as exc:
            note_swallowed(exc, "browser.PlaywrightSession._close_tab")
        remaining = self._live_pages()
        if remaining:
            self._page = remaining[min(index - 1, len(remaining) - 1)]
            self._set_page_timeouts(self._page)
            return (
                f"Closed tab {index}. {len(remaining)} tab(s) remain.\n"
                f"Active: {self.info_dict().get('url') or '(none)'}"
            )
        self._page = None
        return "Closed the last tab. The next command creates a fresh tab."

    def _text(self, page: Any, selector: str) -> str:
        target = selector or "body"
        raw = page.locator(target).first.inner_text(
            timeout=self._policy["timeout_seconds"] * 1000
        )
        text = "\n".join(
            line.rstrip() for line in str(raw or "").splitlines() if line.strip()
        )
        limit = self._policy["max_text_chars"]
        if len(text) > limit:
            text = text[:limit].rstrip() + "\n...[truncated]"
        return (
            f"Text from {page.url} ({target}):\n"
            + (text or "(no visible text)")
        )

    def _html(self, page: Any, selector: str) -> str:
        if selector:
            content = str(
                page.locator(selector).first.evaluate("el => el.outerHTML")
            )
            label = f"{page.url} ({selector})"
        else:
            content = str(page.content())
            label = page.url
        limit = self._policy["max_text_chars"]
        if len(content) > limit:
            content = content[:limit].rstrip() + "\n...[truncated]"
        return f"HTML from {label}:\n{content}"

    def _links(self, page: Any, selector: str) -> str:
        target = selector or "a"
        rows = page.locator(target).evaluate_all(
            "els => els.map(e => ({"
            "text: (e.innerText || e.textContent || '').trim(),"
            "href: e.href || ''"
            "}))"
        )
        lines = []
        seen = set()
        for row in rows or []:
            href = str((row or {}).get("href") or "").strip()
            text = re.sub(r"\s+", " ", str((row or {}).get("text") or "")).strip()
            if not href or href in seen:
                continue
            seen.add(href)
            lines.append(
                f"{len(lines) + 1}. {text[:120] or '(no text)'} - {href}"
            )
            if len(lines) >= self._policy["max_links"]:
                break
        if not lines:
            return f"No links found for selector '{target}'."
        return f"Links on {page.url}:\n" + "\n".join(lines)

    def _fill(self, page: Any, arg: str) -> str:
        if "|" not in arg:
            return "Usage: fill <selector> | <value>"
        selector, value = arg.split("|", 1)
        selector = selector.strip()
        if not selector:
            return "Usage: fill <selector> | <value>"
        page.locator(selector).first.fill(
            value.strip(),
            timeout=self._policy["timeout_seconds"] * 1000,
        )
        return f"Filled: {selector} ({len(value.strip())} chars)"

    def _select(self, page: Any, arg: str) -> str:
        if "|" not in arg:
            return "Usage: select <selector> | <value>"
        selector, value = arg.split("|", 1)
        selector = selector.strip()
        if not selector:
            return "Usage: select <selector> | <value>"
        page.locator(selector).first.select_option(
            value.strip(),
            timeout=self._policy["timeout_seconds"] * 1000,
        )
        return f"Selected: {selector} = {value.strip()[:120]}"

    def _wait(self, page: Any, arg: str) -> str:
        value = arg.strip()
        if not value:
            return "Usage: wait <milliseconds|selector>"
        if value.isdigit():
            millis = max(0, min(30000, int(value)))
            page.wait_for_timeout(millis)
            return f"Waited {millis}ms."
        page.locator(value).first.wait_for(
            state="visible",
            timeout=self._policy["timeout_seconds"] * 1000,
        )
        return f"Element visible: {value}"


def _default_session_factory(
    config: Optional[Dict[str, Any]], workspace: str
) -> PlaywrightSession:
    return PlaywrightSession(config, workspace)


def _session_signature(policy: Dict[str, Any]) -> Tuple[Any, ...]:
    return (
        policy["headless"],
        policy["engine"],
        policy["executable_path"],
        policy["viewport_width"],
        policy["viewport_height"],
        policy["user_agent"],
        policy["ignore_https_errors"],
    )


class BrowserManager:
    """Serializes Playwright work on one dedicated thread and keeps a session."""

    def __init__(
        self,
        session_factory: Optional[Callable[[Optional[Dict[str, Any]], str], Any]] = None,
    ):
        self._session_factory = session_factory or _default_session_factory
        self._queue: "queue.Queue[Any]" = queue.Queue()
        self._lock = threading.Lock()
        self._thread: Optional[threading.Thread] = None
        self._active = False
        self._info: Dict[str, Any] = {}

    def _ensure_worker(self) -> None:
        with self._lock:
            if self._thread is not None and self._thread.is_alive():
                return
            self._thread = threading.Thread(
                target=self._worker_loop,
                name="grid-browser",
                daemon=True,
            )
            self._thread.start()

    def _worker_loop(self) -> None:
        session = None
        signature: Tuple[Any, ...] = ()
        while True:
            job = self._queue.get()
            if job is None:
                break
            action, arg, config, workspace, event, box = job
            try:
                if action == "close":
                    if session is not None:
                        try:
                            session.close()
                        except Exception as exc:
                            note_swallowed(exc, "browser.BrowserManager._worker_loop")
                    session = None
                    signature = ()
                    with self._lock:
                        self._active = False
                        self._info = {}
                    box["result"] = "Browser session closed."
                else:
                    policy = browser_policy(config)
                    desired = _session_signature(policy)
                    if session is not None and signature != desired:
                        try:
                            session.close()
                        except Exception as exc:
                            note_swallowed(exc, "browser.BrowserManager._worker_loop")
                        session = None
                    if session is None:
                        session = self._session_factory(config, workspace)
                        signature = desired
                    configure = getattr(session, "configure", None)
                    if callable(configure):
                        configure(config, workspace)
                    result = str(session.execute(action, arg) or "")
                    info_fn = getattr(session, "info_dict", None)
                    info = info_fn() if callable(info_fn) else {}
                    with self._lock:
                        self._active = True
                        self._info = dict(info or {})
                    box["result"] = result
            except BrowserUnavailable as exc:
                if session is not None:
                    try:
                        session.close()
                    except Exception as exc:
                        note_swallowed(exc, "browser.BrowserManager._worker_loop")
                    session = None
                with self._lock:
                    self._active = False
                    self._info = {}
                box["result"] = f"Error: {exc}"
            except Exception as exc:
                box["result"] = f"Error: browser {action} failed: {exc}"
            event.set()
        if session is not None:
            try:
                session.close()
            except Exception as exc:
                note_swallowed(exc, "browser.BrowserManager._worker_loop")
        with self._lock:
            self._active = False
            self._info = {}

    def is_active(self) -> bool:
        with self._lock:
            return bool(self._active)

    def session_info(self) -> Dict[str, Any]:
        with self._lock:
            return dict(self._info)

    def run(
        self,
        spec: str,
        *,
        config: Optional[Dict[str, Any]] = None,
        workspace: str = "",
        cancel_check: Optional[Callable[[], bool]] = None,
    ) -> str:
        action, arg = parse_browser_command(spec)
        policy = browser_policy(config)
        if action == "status":
            return browser_status_text(config, self)
        if action == "install":
            return browser_install_text(config)
        if action not in BROWSER_COMMANDS:
            return (
                f"Error: unknown browser command '{action}'. "
                "Use: " + ", ".join(BROWSER_COMMANDS)
            )
        if not policy["enabled"]:
            return (
                "Error: browser automation is disabled "
                "(set browser.enabled=true to enable)."
            )
        if cancel_check is not None and cancel_check():
            return "Cancelled by user."
        if action in ("open", "newtab") and arg:
            try:
                url = normalize_url(arg)
            except ValueError as exc:
                return f"Error: {exc}"
            allowed, reason = egress_allowed(
                url,
                config or {},
                resolve=True,
                fail_open_on_dns_error=True,
            )
            if not allowed:
                return f"Blocked by security.network: {reason}"
            arg = url
        if action == "close" and not self.is_active():
            with self._lock:
                thread_alive = self._thread is not None and self._thread.is_alive()
            if not thread_alive:
                return "Browser session is not open."
        self._ensure_worker()
        event = threading.Event()
        box: Dict[str, Any] = {}
        self._queue.put(
            (
                action,
                arg,
                dict(config or {}),
                str(workspace or os.getcwd()),
                event,
                box,
            )
        )
        deadline = time.monotonic() + policy["timeout_seconds"] + 20
        while not event.wait(0.1):
            if cancel_check is not None and cancel_check():
                return "Cancelled by user."
            if time.monotonic() > deadline:
                return (
                    f"Error: browser {action} timed out waiting for the "
                    "browser worker."
                )
        return str(box.get("result") or "")

    def shutdown(self) -> None:
        with self._lock:
            thread = self._thread
            self._thread = None
        if thread is None or not thread.is_alive():
            return
        self._queue.put(None)
        thread.join(timeout=5.0)


_MANAGER_LOCK = threading.Lock()
_MANAGER: Optional[BrowserManager] = None


def get_browser_manager() -> BrowserManager:
    global _MANAGER
    with _MANAGER_LOCK:
        if _MANAGER is None:
            _MANAGER = BrowserManager()
        return _MANAGER


def reset_browser_manager() -> None:
    global _MANAGER
    with _MANAGER_LOCK:
        manager = _MANAGER
        _MANAGER = None
    if manager is not None:
        manager.shutdown()


atexit.register(lambda: reset_browser_manager())


def browser_tool(spec: str) -> str:
    """Registry tool entry point."""
    from grid_tools import Tools

    try:
        config = load_config() or {}
    except Exception:
        config = {}
    token = getattr(Tools, "cancel_token", None)
    return get_browser_manager().run(
        spec,
        config=config,
        workspace=str(getattr(Tools, "workspace", "") or os.getcwd()),
        cancel_check=(
            (lambda: bool(token.is_set()))
            if token is not None
            else None
        ),
    )


def browser_command(
    args: str,
    *,
    config: Optional[Dict[str, Any]] = None,
    workspace: str = "",
    cancel_check: Optional[Callable[[], bool]] = None,
) -> str:
    """Slash-command entry point (user initiated, still follows egress policy)."""
    cfg = config
    if cfg is None:
        try:
            cfg = load_config() or {}
        except Exception:
            cfg = {}
    return get_browser_manager().run(
        args or "status",
        config=cfg,
        workspace=workspace or os.getcwd(),
        cancel_check=cancel_check,
    )
