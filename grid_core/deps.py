"""Runtime dependency installation for optional GRID features.

Installed/generated packages always go into the persistent user package
directory (outside the installer-managed runtime) and are installed with the
*current* interpreter's ``pip``. That keeps runtime self-provisioning working
from source checkouts, the wheel, and the standalone Windows installer, and
survives GRID updates.
"""

from __future__ import annotations

import importlib
import importlib.util
import os
import re
import subprocess
import sys
from pathlib import Path
from typing import Any, Optional, Tuple

from grid_core.errors import note_swallowed
from grid_core.paths import ensure_user_packages_on_path, user_packages_dir

# Conservative single-requirement grammar: PyPI name, optional extras and at
# most one version comparator. Reject paths, URLs, flags and shell syntax.
_PACKAGE_SPEC_RE = re.compile(
    r"^[A-Za-z0-9][A-Za-z0-9._-]{0,99}"
    r"(?:\[[A-Za-z0-9._,\s-]{1,140}\])?"
    r"(?:(?:===|==|~=|!=|<=|>=|<|>)[A-Za-z0-9._*+!-]{1,60})?$"
)

TOOL_PACKAGE_REQUIREMENTS = {
    "youtube_transcript": (
        ("youtube_transcript_api", "youtube-transcript-api"),
    ),
    "screenshot": (("PIL", "pillow"),),
    "data_analyze": (("pandas", "pandas"),),
    "web_fetch": (("requests", "requests"),),
    "http_request": (("requests", "requests"),),
    "mouse_move": (("pyautogui", "pyautogui"),),
    "mouse_click": (("pyautogui", "pyautogui"),),
    "mouse_scroll": (("pyautogui", "pyautogui"),),
    "mouse_pos": (("pyautogui", "pyautogui"),),
    "type_text": (("pyautogui", "pyautogui"),),
    "screen_res": (("pyautogui", "pyautogui"),),
    "document_read": (("markitdown", "markitdown[pdf,docx,xlsx,pptx]"),),
    "micro": (("serial", "pyserial"),),
}

MODULE_TO_PACKAGE = {
    "PIL": "pillow",
    "bs4": "beautifulsoup4",
    "cv2": "opencv-python-headless",
    "ddgs": "ddgs",
    "duckduckgo_search": "duckduckgo-search",
    "fitz": "pymupdf",
    "google": "google-auth",
    "google_auth_oauthlib": "google-auth-oauthlib",
    "googleapiclient": "google-api-python-client",
    "serial": "pyserial",
    "sklearn": "scikit-learn",
    "yaml": "PyYAML",
    "youtube_transcript_api": "youtube-transcript-api",
    "pptx": "python-pptx",
    "docx": "python-docx",
    "faster_whisper": "faster-whisper",
    "pytesseract": "pytesseract",
    "openpyxl": "openpyxl",
    "pyautogui": "pyautogui",
    "keyboard": "keyboard",
    "rtlsdr": "pyrtlsdr",
    "miniupnpc": "miniupnpc",
    "upnpclient": "upnpclient",
    "markitdown": "markitdown",
    "playwright": "playwright",
    "sherlock_project": "sherlock-project",
    "platformio": "platformio",
    "nuclei": "nuclei",
}


def normalize_package_spec(spec: str) -> str:
    """Return a validated PyPI requirement string or raise ``ValueError``."""
    text = str(spec or "").strip().strip("\"'")
    text = re.sub(r"^(?:pip\s+install|install(?:-package)?)\s+", "", text, flags=re.I)
    text = text.strip().strip("\"'")
    if not text:
        raise ValueError(
            "a PyPI package name is required (for example youtube-transcript-api)"
        )
    if len(text) > 180 or not _PACKAGE_SPEC_RE.match(text):
        raise ValueError(
            f"invalid package specification: {spec!r}. "
            "Use a PyPI package name like requests or markitdown[pdf,docx]."
        )
    return text


def package_for_module(module_name: str) -> str:
    """Best-effort PyPI package name for an importable module name."""
    name = str(module_name or "").strip().split(".", 1)[0]
    if not name:
        return ""
    if name in MODULE_TO_PACKAGE:
        return MODULE_TO_PACKAGE[name]
    if name in sys.modules:
        spec = getattr(sys.modules[name], "__spec__", None)
        if spec is not None:
            name = str(getattr(spec, "name", "") or name).split(".", 1)[0]
    return name if _PACKAGE_SPEC_RE.match(name.replace("-", "_")) else ""


def module_available(module_name: str) -> bool:
    name = str(module_name or "").strip()
    if not name:
        return False
    try:
        ensure_user_packages_on_path()
        if name in sys.modules:
            return sys.modules[name] is not None
        importlib.invalidate_caches()
        return importlib.util.find_spec(name) is not None
    except Exception:
        return False


_DOCUMENT_FALLBACK_SUFFIXES = {
    ".txt", ".md", ".markdown", ".log", ".py", ".ini", ".cfg",
    ".yaml", ".yml", ".html", ".htm", ".csv", ".json",
    ".docx", ".xlsx", ".xlsm",
}


def missing_tool_packages(
    tool_name: str, tool_input: str = ""
) -> list[Tuple[str, str]]:
    """Return missing ``(import_name, pip_name)`` pairs for a self-provisioning tool."""
    name = str(tool_name or "").strip().lower()
    if name == "document_read":
        raw = str(tool_input or "").strip().strip('"').strip("'")
        if Path(raw).suffix.lower() in _DOCUMENT_FALLBACK_SUFFIXES:
            return []
    if name == "micro":
        first = str(tool_input or "").strip().split(maxsplit=1)[0].lower()
        if first in {"tcp", "wifi", "network", "disconnect", "info", "help", "?"}:
            return []
    missing: list[Tuple[str, str]] = []
    for import_name, pip_name in TOOL_PACKAGE_REQUIREMENTS.get(name, ()):
        if not module_available(import_name):
            missing.append((import_name, pip_name))
    return missing


def _print(console: Any, message: str) -> None:
    if console is not None:
        try:
            console.print(message)
            return
        except Exception as exc:
            note_swallowed(exc, "grid_core.deps._print")
    print(re.sub(r"\[/?[a-zA-Z0-9_# =.,'-]+\]", "", message))


def pip_install(
    pip_name: str,
    console: Any = None,
    executable: Optional[str] = None,
    target: Optional[Path] = None,
    timeout: float = 300.0,
) -> bool:
    """Install a PyPI requirement into GRID's persistent user package dir."""
    try:
        package = normalize_package_spec(pip_name)
    except ValueError as exc:
        _print(console, f"  [red][x] {exc}[/red]")
        return False
    destination = Path(target).expanduser().resolve() if target else user_packages_dir()
    try:
        destination.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        _print(console, f"  [red][x] Could not create {destination}: {exc}[/red]")
        return False
    ensure_user_packages_on_path()
    python_exe = str(executable or sys.executable)
    command = [
        python_exe,
        "-m",
        "pip",
        "install",
        "--disable-pip-version-check",
        "--no-input",
        "--upgrade",
        "--target",
        str(destination),
        package,
    ]
    env = os.environ.copy()
    env["PYTHONUTF8"] = "1"
    env["PYTHONIOENCODING"] = "utf-8"
    _print(console, f"  [yellow]-> Installing [bold]{package}[/bold] with {python_exe}...[/yellow]")
    try:
        result = subprocess.run(
            command,
            capture_output=True,
            text=True,
            timeout=timeout,
            env=env,
            check=False,
        )
        if result.returncode == 0:
            importlib.invalidate_caches()
            ensure_user_packages_on_path()
            _print(
                console,
                f"  [green][+] [bold]{package}[/bold] installed into {destination}[/green]",
            )
            return True
        _print(console, f"  [red][x] Failed to install {package}[/red]")
        details = (result.stderr or result.stdout or "").strip().splitlines()
        for line in details[-5:]:
            _print(console, f"    [dim red]{line}[/dim red]")
        return False
    except subprocess.TimeoutExpired:
        _print(console, f"  [red][x] Installation of {package} timed out[/red]")
        return False
    except Exception as exc:
        _print(console, f"  [red][x] Error installing {package}: {exc}[/red]")
        return False


def ensure_tool_package(
    import_name: str,
    pip_name: str,
    purpose: str = "",
    tool_name: str = "",
) -> Tuple[bool, str]:
    """Install a tool dependency using the active GRID permission policy.

    Used by feature modules that import a Python package lazily. It keeps the
    approval flow and persistent package path identical to ``grid_tools``.
    """
    if import_name and module_available(import_name):
        return True, f"{import_name} is already available"
    policy = None
    try:
        from grid_tools import Tools

        policy = Tools.current_policy()
    except Exception:
        policy = None
    ok, message = install_missing_package(
        import_name,
        pip_name,
        policy=policy,
        purpose=purpose,
        tool_name=tool_name,
    )
    if ok:
        importlib.invalidate_caches()
        ensure_user_packages_on_path()
    return ok, message


def install_missing_package(
    import_name: str,
    pip_name: Optional[str] = None,
    *,
    console: Any = None,
    policy: Any = None,
    purpose: str = "",
    tool_name: str = "",
    approved: bool = False,
) -> Tuple[bool, str]:
    """Install one missing optional dependency after policy approval.

    Returns ``(ok, message)``. When ``policy`` is supplied the install always
    goes through ``PermissionPolicy.allow_package_install`` unless the caller
    already approved the outer ``install_package`` tool call.
    """
    if import_name and module_available(import_name):
        ensure_user_packages_on_path()
        return True, f"{import_name} is already available"
    try:
        package = normalize_package_spec(
            pip_name or package_for_module(import_name)
        )
    except ValueError as exc:
        return False, str(exc)
    if not approved:
        if policy is None:
            return False, (
                "installing a Python package requires approval, but no approver is attached"
            )
        allowed, reason = policy.allow_package_install(
            package, purpose=str(purpose or ""), tool_name=str(tool_name or "")
        )
        if not allowed:
            return False, f"package install not approved ({reason})"
    if pip_install(package, console=console):
        importlib.invalidate_caches()
        ensure_user_packages_on_path()
        return True, f"installed {package} into {user_packages_dir()}"
    return False, f"could not install {package} with pip"
