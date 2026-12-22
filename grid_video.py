"""Local video editing tool backed by the bundled ffmpeg-skill engine.

The MIT-licensed ffmpeg-skill scripts live under ``third_party/ffmpeg_skill/``.
This module exposes them as GRID's ``video`` tool with a friendly command
surface, safety defaults and no network access. Requires ``ffmpeg`` and
``ffprobe`` on PATH (bundled scripts enforce their own input/output rules).
"""

from __future__ import annotations

from grid_core.errors import note_swallowed

import ast
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
from pathlib import Path
from typing import List, Optional

ROOT = Path(__file__).resolve().parent

ANSI_RE = re.compile(r"\x1b\[[0-?]*[ -/]*[@-~]")
MAX_OUTPUT_CHARS = 100_000
DEFAULT_TIMEOUT = 600.0


def _vendor_dir() -> Path:
    """Locate bundled ffmpeg-skill sources in a clone, installer or wheel."""
    local = ROOT / "third_party" / "ffmpeg_skill"
    if local.exists():
        return local
    try:
        from grid_core import paths as grid_paths

        for candidate in (
            grid_paths._bundled_source() / "third_party" / "ffmpeg_skill",
            grid_paths.runtime_home() / "third_party" / "ffmpeg_skill",
        ):
            if candidate.exists():
                return candidate
    except Exception as exc:
        note_swallowed(exc, "grid_video._vendor_dir")
    return local
INSTALL_HINT = (
    "FFmpeg is required. Install it and reopen GRID: "
    "Windows `winget install Gyan.FFmpeg` (or `choco install ffmpeg`), "
    "macOS `brew install ffmpeg`, Linux `sudo apt install ffmpeg`."
)

HELP_TEXT = """GRID video editor (bundled ffmpeg-skill, MIT; local ffmpeg/ffprobe only)

Usage:
  video list                         List bundled tools
  video doctor                       Check ffmpeg/ffprobe availability
  video contract [tool]              Tool contract summary, or one tool's JSON schema
  video mcp                          Print a GRID mcp_servers preset
  video <tool> [options]             Run any bundled tool (pass --help for its options)

Common tools:
  probe      Inspect media: duration, resolution, fps, codecs, audio
  cut        Cut clips / segments (lossless stream copy preferred)
  fit        Fit to duration (speed/trim) and/or aspect (9:16, 1:1, 16:9)
  join       Join clips with matching codec parameters
  caption    Captions: burn-in, SRT, karaoke, auto-transcribe
  loudness   Measure or normalize loudness (EBU R128)
  silence    Detect or remove silences
  audio      Denoise, EQ, compression, ducking, fades
  export     Platform exports (YouTube / Shorts / TikTok / etc.)
  check      Delivery QC checks
  verify     Verify an output file against its source
  render     Whole-edit project render
  scenes     Scene detection
  crop / cropdetect / overlay / graphics / color / speedramp / stabilize / ...

Examples:
  video probe clip.mp4 --json
  video cut clip.mp4 --start 5 --duration 30 -o refs/video/short.mp4
  video fit clip.mp4 --aspect 9:16 --fit crop --width 1080 -o vertical.mp4
  video loudness clip.mp4 -I -14 --tp -1 -o normalized.mp4
  video caption clip.mp4 --help
  video check output.mp4 --json

Notes:
  - Output goes to a new path; sources are protected (pass --overwrite to replace an output).
  - Prefer --dry-run to preview the FFmpeg command and --json for structured results.
  - After editing, verify the output with `video probe` / `video verify`.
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


def _cap(text: str, limit: int = MAX_OUTPUT_CHARS) -> str:
    if len(text) <= limit:
        return text
    return (
        text[:limit].rstrip()
        + f"\n\n[Output truncated at {limit:,} characters. Re-run with a narrower query, "
        "`--json`, or inspect the saved output file.]"
    )


def _split_args(text: str) -> List[str]:
    """Split a GRID tool input string, preserving Windows paths and quotes."""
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


def _script_files() -> List[Path]:
    scripts_dir = _vendor_dir() / "scripts"
    if not scripts_dir.is_dir():
        return []
    return sorted(
        path
        for path in scripts_dir.glob("*.py")
        if path.is_file() and not path.name.startswith("_")
    )


def _describe_script(path: Path) -> str:
    try:
        tree = ast.parse(path.read_text(encoding="utf-8", errors="replace"))
    except (OSError, SyntaxError):
        return ""
    doc = ast.get_docstring(tree) or ""
    for line in doc.splitlines():
        line = line.strip()
        if line:
            return line if len(line) <= 120 else line[:117].rstrip() + "..."
    return ""


def _list_text() -> str:
    scripts = _script_files()
    if not scripts:
        return (
            f"Bundled video scripts are missing at {_vendor_dir() / 'scripts'}. "
            "Reinstall GRID or check third_party/ffmpeg_skill/."
        )
    lines = [f"Bundled video tools ({len(scripts)}):"]
    for path in scripts:
        desc = _describe_script(path)
        lines.append(f"  {path.stem:<14} {desc}".rstrip())
    lines.append("")
    lines.append("Run `video <tool> --help` for options or `video help` for common workflows.")
    return "\n".join(lines)


def _tool_version(binary: str) -> tuple[Optional[str], str]:
    resolved = shutil.which(binary)
    if not resolved:
        return None, ""
    try:
        result = subprocess.run(
            [resolved, "-version"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=15,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return resolved, ""
    first = _clean(result.stdout).splitlines()[0] if result.stdout else ""
    return resolved, first


def _doctor_text() -> str:
    ffmpeg_path, ffmpeg_version = _tool_version("ffmpeg")
    ffprobe_path, ffprobe_version = _tool_version("ffprobe")
    scripts = _script_files()
    mcp_server = _vendor_dir() / "mcp" / "server.py"
    lines = [
        "GRID video engine",
        "  engine:       third_party/ffmpeg_skill (ffmpeg-skill, MIT)",
        f"  scripts:      {len(scripts)} tools" if scripts else "  scripts:      MISSING",
        f"  mcp server:   {'present' if mcp_server.is_file() else 'MISSING'}",
        f"  python:       {sys.version.split()[0]} ({sys.executable})",
        f"  ffmpeg:       {ffmpeg_version or 'NOT FOUND'}"
        + (f"\n                {ffmpeg_path}" if ffmpeg_path else ""),
        f"  ffprobe:      {ffprobe_version or 'NOT FOUND'}"
        + (f"\n                {ffprobe_path}" if ffprobe_path else ""),
    ]
    if ffmpeg_path and ffprobe_path and scripts:
        lines.append("  status:       ready")
    else:
        lines.append("  status:       not ready")
        if not ffmpeg_path or not ffprobe_path:
            lines.append("  fix:          " + INSTALL_HINT)
        if not scripts:
            lines.append("  fix:          reinstall GRID (bundled scripts missing)")
    return "\n".join(lines)


def _mcp_text() -> str:
    mcp_server = _vendor_dir() / "mcp" / "server.py"
    if not mcp_server.is_file():
        return f"MCP server missing at {mcp_server}"
    preset = {
        "mcp_servers": {
            "ffmpeg_skill": {
                "command": sys.executable,
                "args": [str(mcp_server)],
                "enabled": True,
                "timeout": 600,
            }
        }
    }
    return (
        "GRID MCP preset for the bundled ffmpeg-skill server\n"
        "(merge into `mcp_servers` in config.json, then restart GRID; "
        "exposes 12 core tools by default, set FFMPEG_SKILL_MCP_FULL=1 for all):\n\n"
        + json.dumps(preset, indent=2)
    )


def _run_python(script: Path, args: List[str], timeout: float) -> str:
    env = os.environ.copy()
    env["PYTHONIOENCODING"] = "utf-8"
    env["PYTHONUTF8"] = "1"
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    try:
        result = subprocess.run(
            [sys.executable, str(script), *args],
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
            f"video {script.stem} timed out after {int(timeout)}s. "
            "Try a shorter clip, a faster preset (--preset veryfast), or raise GRID_VIDEO_TIMEOUT."
        )
    except OSError as exc:
        return f"Could not run video {script.stem}: {exc}"
    stdout = _clean(result.stdout)
    stderr = _clean(result.stderr)
    if result.returncode != 0:
        body = "\n".join(part for part in (stdout, stderr) if part).strip()
        if not body:
            body = f"(no output, exit code {result.returncode})"
        return _cap(f"video {script.stem} failed (exit {result.returncode}):\n{body}")
    text = stdout or stderr
    if stdout and stderr:
        warnings = [
            line.strip()
            for line in stderr.splitlines()
            if "warning" in line.lower() or "deprecat" in line.lower()
        ]
        if warnings:
            text = stdout + "\n\nWarnings:\n" + "\n".join(warnings[:8])
    return _cap(text) if text.strip() else f"video {script.stem}: done (no output)"


def _contract_text(args: List[str]) -> str:
    contract_script = _vendor_dir() / "scripts" / "_contract.py"
    if not contract_script.is_file():
        return f"Contract helper missing at {contract_script}"
    timeout = min(DEFAULT_TIMEOUT, 180.0)
    if args and not args[0].startswith("-"):
        tool = args[0].strip()
        if not re.fullmatch(r"[a-z0-9_]+", tool) or tool.startswith("_"):
            return f"Invalid tool name '{tool}'. Use `video list` to see tool names."
    env = os.environ.copy()
    env["PYTHONIOENCODING"] = "utf-8"
    env["PYTHONUTF8"] = "1"
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    command = (
        ["--json", "--tool", args[0], *args[1:]]
        if args and not args[0].startswith("-")
        else ["--json", "--static"]
    )
    try:
        result = subprocess.run(
            [sys.executable, str(contract_script), *command],
            cwd=str(ROOT),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            env=env,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        return f"Could not read the video tool contract: {exc}"
    if result.returncode != 0:
        tail = _clean(result.stderr or result.stdout)[-2000:]
        return f"video contract failed (exit {result.returncode}):\n{tail}"
    try:
        data = json.loads(result.stdout)
    except json.JSONDecodeError as exc:
        return f"Could not parse the video tool contract: {exc}"
    if args and not args[0].startswith("-"):
        tool = args[0].strip()
        tools = data.get("tools") or []
        caps = data.get("capabilities") or {}
        compact = {
            "contract_version": data.get("contract_version"),
            "tool": tools[0] if tools else None,
            "verification_policy": data.get("verification_policy"),
            "capabilities": {
                key: caps.get(key)
                for key in ("required", "missing", "missing_optional")
                if caps.get(key) is not None
            },
        }
        return _cap(json.dumps(compact, indent=2, ensure_ascii=False))
    tools = data.get("tools") or []
    lines = [
        f"ffmpeg-skill contract v{data.get('contract_version', '?')} - {len(tools)} tools",
        "Run `video contract <tool>` for one tool's full JSON schema, or `video <tool> --help`.",
        "",
    ]
    for tool in tools:
        name = str(tool.get("name") or "?")
        desc = str(tool.get("description") or "").strip().replace("\n", " ")
        if len(desc) > 150:
            desc = desc[:147].rstrip() + "..."
        lines.append(f"  {name:<14} {desc}".rstrip())
    return "\n".join(lines)


def video_main(input_str: str = "") -> str:
    """GRID tool entrypoint for local video editing (bundled ffmpeg-skill)."""
    raw = str(input_str or "").strip()
    if not raw:
        return HELP_TEXT
    try:
        args = _split_args(raw)
    except ValueError as exc:
        return f"Could not parse video arguments: {exc}"
    if not args:
        return HELP_TEXT
    command = args[0].lower()
    rest = args[1:]
    if command in ("help", "--help", "-h", "?"):
        return HELP_TEXT
    if command in ("list", "tools"):
        return _list_text()
    if command == "doctor":
        return _doctor_text()
    if command in ("contract", "schema"):
        return _contract_text(rest)
    if command in ("mcp", "mcp-preset"):
        return _mcp_text()
    if not re.fullmatch(r"[a-z0-9_]+", command) or command.startswith("_"):
        return f"Unknown video command '{args[0]}'. Use `video list` or `video help`."
    script = _vendor_dir() / "scripts" / f"{command}.py"
    if not script.is_file():
        return (
            f"Unknown video command '{args[0]}'. Use `video list` to see bundled tools "
            "or `video help` for common workflows."
        )
    if not any(flag in rest for flag in ("--help", "-h")) and not (
        shutil.which("ffmpeg") and shutil.which("ffprobe")
    ):
        return INSTALL_HINT
    try:
        timeout = float(os.environ.get("GRID_VIDEO_TIMEOUT") or DEFAULT_TIMEOUT)
    except ValueError:
        timeout = DEFAULT_TIMEOUT
    return _run_python(script, rest, timeout)


if __name__ == "__main__":  # pragma: no cover - manual helper
    print(video_main(" ".join(sys.argv[1:]) or "help"))
