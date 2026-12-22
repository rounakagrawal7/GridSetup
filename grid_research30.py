"""Recent social/web research tool backed by the bundled last30days-skill engine.

The MIT-licensed engine lives under ``third_party/last30days/`` (stdlib only,
Python 3.12+). GRID defaults to the pure-Python engine (no hidden Rust binary
download) and disables browser-cookie access unless the user opts in with
``--allow-browser-cookies``. Reports save under ``refs/last30days/`` in the
workspace by default.
"""

from __future__ import annotations

from grid_core.errors import note_swallowed

import json
import os
import re
import shlex
import subprocess
import sys
from pathlib import Path
from typing import List, Optional

ROOT = Path(__file__).resolve().parent

ANSI_RE = re.compile(r"\x1b\[[0-?]*[ -/]*[@-~]")
MAX_OUTPUT_CHARS = 60_000
DEFAULT_TIMEOUT = 300.0


def _vendor_dir() -> Path:
    """Locate the bundled last30days engine in a clone, installer or wheel."""
    local = ROOT / "third_party" / "last30days"
    if local.exists():
        return local
    try:
        from grid_core import paths as grid_paths

        for candidate in (
            grid_paths._bundled_source() / "third_party" / "last30days",
            grid_paths.runtime_home() / "third_party" / "last30days",
        ):
            if candidate.exists():
                return candidate
    except Exception as exc:
        note_swallowed(exc, "grid_research30._vendor_dir")
    return local


def _engine_path() -> Path:
    return _vendor_dir() / "scripts" / "last30days.py"

HELP_TEXT = """last30days — research what people said in the last 30 days

Usage:
  last30days <topic> [flags]        Research a topic (network required)
  last30days <topic> --quick        Fast pass with core sources
  last30days <topic> --emit json    Machine-readable JSON output (md/compact/html too)
  last30days diagnose               Check which sources/keys are configured
  last30days help                   Show this help

Examples:
  last30days "AI video editors" --quick
  last30days "NVIDIA earnings reaction" --emit json --days 30
  last30days "best budget mirrorless camera" --search reddit,hackernews,youtube
  last30days "Claude Code vs Cursor" --quick
  last30days "hiring signals for AI infra startups" --plan plan.json

Sources (availability varies by network/keys; run `diagnose`):
  Reddit, X/Twitter, YouTube, TikTok, Instagram, Hacker News, Polymarket,
  GitHub, arXiv, dev.to, Bluesky, news/RSS, podcasts, jobs, Trustpilot, Amazon, ...

Useful flags passed to the engine:
  --quick | --deep | --days N | --emit {json,md,compact,context,html,brief}
  --search <sources> | --plan <file-or-json> | --output <file>
  --followup-topic <topic> --followup-run <id> | --no-verify-freshness
  --allow-browser-cookies            Opt in to local browser cookies (OFF by default)

Environment (optional, never pasted into prompts):
  BRAVE_API_KEY / SERPER_API_KEY, SCRAPECREATORS_API_KEY, XAI_API_KEY,
  X_BEARER_TOKEN, OPENROUTER_API_KEY, APIFY_API_TOKEN, GITHUB_TOKEN, ...
  LAST30DAYS_ENGINE=auto|rust        Use the optional native core (may download)

Defaults applied by GRID:
  - pure-Python engine (LAST30DAYS_ENGINE=python) unless you set the env var
  - --no-browser-cookies unless --allow-browser-cookies is passed
  - output saved under refs/last30days/ unless --save-dir is supplied
"""


def _workspace() -> Path:
    mod = sys.modules.get("grid_tools")
    tools = getattr(mod, "Tools", None)
    ws = getattr(tools, "workspace", None)
    if ws:
        return Path(str(ws)).expanduser()
    return Path(os.environ.get("GRID_WORKDIR") or os.getcwd()).expanduser()


def _clean(text: str) -> str:
    return ANSI_RE.sub("", str(text or "")).replace("\r\n", "\n").replace("\r", "\n").strip()


def _split_args(text: str) -> List[str]:
    raw = str(text or "").strip()
    if not raw:
        return []
    lexer = shlex.shlex(raw, posix=False)
    lexer.whitespace_split = True
    lexer.commenters = ""
    out: List[str] = []
    for token in lexer:
        if len(token) >= 2 and token[0] == token[-1] and token[0] in ("'", '"'):
            token = token[1:-1]
        out.append(token)
    return out


def _looks_like_json(text: str) -> bool:
    stripped = text.lstrip()
    return stripped.startswith("{") or stripped.startswith("[")


def _cap(text: str, limit: int = MAX_OUTPUT_CHARS) -> str:
    if len(text) <= limit:
        return text
    return (
        text[:limit].rstrip()
        + f"\n\n[Output truncated at {limit:,} characters. Full report/raw files are saved "
        "under refs/last30days/ or the --save-dir path; narrow the query or use --emit json/--quick.]"
    )


def _extract_saved_lines(stderr: str) -> List[str]:
    notes: List[str] = []
    for line in stderr.splitlines():
        clean = line.strip()
        if "Saved output to" in clean or "Follow-up cache ID" in clean:
            notes.append(clean)
    return notes


def _python_ok() -> Optional[str]:
    """Return an error message when the engine's Python 3.12+ requirement is unmet."""
    if os.environ.get("LAST30DAYS_PYTHON"):
        return None
    if sys.version_info < (3, 12):
        return (
            "The bundled last30days engine needs Python 3.12+ "
            "(GRID's Windows installer bundles 3.12). "
            "Set LAST30DAYS_PYTHON to a Python 3.12+ interpreter or run GRID with one."
        )
    return None


def research30_main(input_str: str = "") -> str:
    """GRID tool entrypoint for recent (last 30 days) social/web research."""
    raw = str(input_str or "").strip()
    if not raw:
        return HELP_TEXT
    try:
        tokens = _split_args(raw)
    except ValueError as exc:
        return f"Could not parse last30days arguments: {exc}"
    if not tokens:
        return HELP_TEXT
    if tokens[0].lower() in ("help", "--help", "-h", "?"):
        return HELP_TEXT
    engine = _engine_path()
    if not engine.is_file():
        return (
            f"The bundled last30days engine is missing at {engine}. "
            "Reinstall GRID or check third_party/last30days/."
        )
    version_error = _python_ok()
    if version_error:
        return version_error

    if tokens[0].lower() == "doctor":
        tokens = ["--diagnose", *tokens[1:]]

    allow_cookies = "--allow-browser-cookies" in tokens
    if allow_cookies:
        tokens = [token for token in tokens if token != "--allow-browser-cookies"]
    if not allow_cookies and "--no-browser-cookies" not in tokens:
        tokens.append("--no-browser-cookies")

    has_save_dir = any(
        token == "--save-dir" or token.startswith("--save-dir=") for token in tokens
    )
    if not has_save_dir:
        save_dir = _workspace() / "refs" / "last30days"
        try:
            save_dir.mkdir(parents=True, exist_ok=True)
        except OSError:
            pass
        tokens.extend(["--save-dir", str(save_dir)])

    env = os.environ.copy()
    env.setdefault("LAST30DAYS_ENGINE", "python")
    env["PYTHONIOENCODING"] = "utf-8"
    env["PYTHONUTF8"] = "1"
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    python_exe = os.environ.get("LAST30DAYS_PYTHON") or sys.executable
    try:
        timeout = float(os.environ.get("GRID_LAST30DAYS_TIMEOUT") or DEFAULT_TIMEOUT)
    except ValueError:
        timeout = DEFAULT_TIMEOUT

    try:
        result = subprocess.run(
            [python_exe, str(engine), *tokens],
            cwd=str(_workspace()),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            env=env,
            check=False,
        )
    except subprocess.TimeoutExpired:
        return (
            f"last30days timed out after {int(timeout)}s. Try `--quick`, a narrower topic, "
            "or raise GRID_LAST30DAYS_TIMEOUT."
        )
    except OSError as exc:
        return f"Could not run the last30days engine: {exc}"

    stdout = _clean(result.stdout)
    stderr = _clean(result.stderr)
    if result.returncode != 0:
        if stdout and _looks_like_json(stdout):
            return _cap(stdout)
        body = stdout or stderr or f"(no output, exit code {result.returncode})"
        if stdout and stderr:
            body = f"{stdout}\n\n[stderr]\n{stderr}"
        return _cap(f"last30days failed (exit {result.returncode}):\n{body}")

    if _looks_like_json(stdout):
        return _cap(stdout)
    notes = _extract_saved_lines(stderr)
    output = stdout or stderr
    if not output.strip():
        output = "last30days completed with no output."
    if notes:
        output = output.rstrip() + "\n\n" + "\n".join(notes)
    return _cap(output)


if __name__ == "__main__":  # pragma: no cover - manual helper
    print(research30_main(" ".join(sys.argv[1:]) or "help"))
