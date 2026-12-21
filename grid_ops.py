"""GRID operations & hygiene tool/CLI: audit --fix, storage, prune, diagnostics.

Tool usage (approval-gated in agent runs):
  ops audit [--fix]        Security/config audit; --fix applies safe fixes
  ops storage              Storage usage vs budgets
  ops briefing [options]   Storage briefing with disk free space, largest files,
                           optional --path DIR, and 7-day trend (records snapshot)
  ops prune                Archive + remove oldest files over storage budgets
  ops diagnostics [path]   Build a redacted diagnostics/support zip
  ops help

Standalone CLI:
  python grid_ops.py audit [--fix]
  python grid_ops.py storage
  python grid_ops.py briefing [--no-record] [--days N] [--json] [--path DIR]
  python grid_ops.py prune --apply
  python grid_ops.py diagnostics [--output logs/diag.zip]
"""

from __future__ import annotations

import json
import shlex
import sys
from pathlib import Path
from typing import Any, Dict, Optional, Tuple

from grid_core.config import load_config
from grid_core.ops import (
    DEFAULT_BRIEFING_DAYS,
    audit_and_fix,
    audit_text,
    diagnostics_bundle,
    prune_report_text,
    prune_storage,
    sandbox_doctor,
    sandbox_doctor_text,
    storage_briefing,
    storage_briefing_text,
    storage_report_text,
)

HELP_TEXT = """GRID ops & hygiene

Usage:
  ops audit [--fix]        Security/config audit; --fix applies safe fixes
                           (close open network allowlist, remove * wildcards,
                           reset host sandbox to docker/auto)
  ops doctor [--json]      Local sandbox doctor: Docker, execution backends and
                           Linux Landlock availability/enforcement status
  ops storage              Show refs/logs/run/archive usage vs budgets
  ops briefing [options]   Read-only storage briefing: disk free space, GRID
                           budgets, largest files, optional focus folder and
                           trend vs earlier snapshots. Records a lightweight
                           snapshot by default; use --no-record to skip.
                           Options: --json, --no-record, --days N, --path DIR
  ops prune                Archive+remove oldest files over budgets (approval)
  ops diagnostics [path]   Create redacted support zip (default logs/)
  ops help                 Show this help

Config (config.json "storage"):
  refs_mb, logs_mb, run_mb, archive_mb (defaults 500/100/100/500),
  prune_min_age_hours (24), audit_tail_lines (200).

Protected paths are never pruned: refs/dna, refs/life, refs/rea, refs/uploads,
refs/last30days, refs soak/state files, run/storage_history.json, and active
run files. `ops briefing` never moves or deletes files.
"""


def _parse_briefing_args(rest: str) -> Dict[str, Any]:
    try:
        tokens = shlex.split(rest, posix=False)
    except ValueError as exc:
        raise ValueError(f"could not parse options: {exc}") from exc
    tokens = [token.strip().strip('"').strip("'") for token in tokens]
    options: Dict[str, Any] = {
        "path": None,
        "record": True,
        "days": DEFAULT_BRIEFING_DAYS,
        "json": False,
    }
    index = 0
    while index < len(tokens):
        token = tokens[index]
        if token in ("--json",):
            options["json"] = True
        elif token in ("--no-record", "--read-only"):
            options["record"] = False
        elif token == "--record":
            options["record"] = True
        elif token in ("--days", "--path"):
            if index + 1 >= len(tokens):
                raise ValueError(f"{token} requires a value")
            value = tokens[index + 1]
            index += 1
            if token == "--days":
                try:
                    options["days"] = max(1, min(365, int(value)))
                except ValueError as exc:
                    raise ValueError("--days must be an integer") from exc
            else:
                options["path"] = value
        elif token.startswith("--days="):
            try:
                options["days"] = max(1, min(365, int(token.split("=", 1)[1])))
            except ValueError as exc:
                raise ValueError("--days must be an integer") from exc
        elif token.startswith("--path="):
            options["path"] = token.split("=", 1)[1]
        elif token.startswith("--"):
            raise ValueError(f"unknown briefing option: {token}")
        elif options["path"] is None:
            options["path"] = token
        else:
            raise ValueError(f"unexpected argument: {token}")
        index += 1
    return options


def _base_dir() -> Path:
    mod = sys.modules.get("grid_tools")
    tools = getattr(mod, "Tools", None)
    if tools is not None and getattr(tools, "workspace", None):
        return Path(str(tools.workspace)).expanduser()
    import os

    return Path(os.environ.get("GRID_WORKDIR") or os.getcwd()).expanduser()


def _load_config(base: Optional[Path] = None) -> Dict[str, Any]:
    base = base or _base_dir()
    path = base / "config.json"
    if path.is_file():
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                return data
        except (OSError, json.JSONDecodeError):
            pass
    try:
        return load_config() or {}
    except Exception:
        return {}


def _save_config(base: Path, config: Dict[str, Any]) -> str:
    path = base / "config.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(config, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    return str(path)


def _run_ops_command(
    command: str,
    rest: str,
    *,
    base_dir: Optional[Path] = None,
    allow_prune: bool = True,
) -> str:
    base = base_dir or _base_dir()
    config = _load_config(base)
    if command == "audit":
        fix = "--fix" in rest.split()
        result = audit_and_fix(config, base, apply=fix)
        text = audit_text(result["findings"], result["fixes"] if fix else None)
        if fix and result.get("changed"):
            saved = _save_config(base, result["config"])
            text += f"\nSaved fixes to {saved}"
        elif fix and not result.get("fixes"):
            text += "\nNo safe automatic fixes were needed."
        return text
    if command == "doctor":
        report = sandbox_doctor(config, base)
        if "--json" in rest.split():
            return json.dumps(report, indent=2, ensure_ascii=False)
        return sandbox_doctor_text(report)
    if command == "storage":
        return storage_report_text(config, base)
    if command == "briefing":
        try:
            options = _parse_briefing_args(rest)
            report = storage_briefing(
                config,
                base,
                path=options["path"],
                record=bool(options["record"]),
                history_days=int(options["days"]),
            )
        except (OSError, ValueError) as exc:
            return f"Storage briefing failed: {exc}"
        if options.get("json"):
            return json.dumps(report, indent=2, ensure_ascii=False)
        return storage_briefing_text(report)
    if command == "prune":
        if not allow_prune:
            report = prune_storage(config, base, apply=False)
            return prune_report_text(report)
        report = prune_storage(config, base, apply=True)
        return prune_report_text(report)
    if command == "diagnostics":
        output = rest.strip().strip('"').strip("'") or None
        result = diagnostics_bundle(config, base, output=output)
        if not result.get("ok"):
            return f"Diagnostics failed: {result.get('error')}"
        return (
            f"Diagnostics bundle written to {result['path']} "
            f"({result['size_bytes']} bytes)\n"
            "files: " + ", ".join(result.get("files") or [])
        )
    return "Unknown ops command. Use `ops help`."


def ops_main(input_str: str = "") -> str:
    raw = str(input_str or "").strip()
    if not raw or raw.lower() in ("help", "--help", "-h", "?"):
        return HELP_TEXT
    parts = raw.split(maxsplit=1)
    command = parts[0].lower()
    rest = parts[1].strip() if len(parts) > 1 else ""
    if command in ("list", "status"):
        return _run_ops_command("storage", rest)
    if command not in ("audit", "doctor", "storage", "briefing", "prune", "diagnostics"):
        return f"Unknown ops command '{parts[0]}'. Use `ops help`."
    return _run_ops_command(command, rest)


def _cli_main(argv: Optional[list[str]] = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if not args or args[0] in ("help", "--help", "-h"):
        print(HELP_TEXT)
        return 0
    command = args[0].lower()
    rest = " ".join(args[1:])
    if command == "audit":
        print(_run_ops_command("audit", rest))
        return 0
    if command == "doctor":
        print(_run_ops_command("doctor", rest))
        return 0
    if command == "storage":
        print(_run_ops_command("storage", rest))
        return 0
    if command == "briefing":
        print(_run_ops_command("briefing", rest))
        return 0
    if command == "prune":
        apply = "--apply" in args[1:] or "--yes" in args[1:]
        text = _run_ops_command("prune", "", allow_prune=apply)
        if not apply:
            print(text)
            print("\nRe-run with --apply to archive and remove the listed files.")
        else:
            print(text)
        return 0
    if command == "diagnostics":
        output = ""
        if "--output" in args[1:]:
            idx = args.index("--output")
            output = args[idx + 1] if idx + 1 < len(args) else ""
        print(_run_ops_command("diagnostics", output))
        return 0
    print(f"Unknown command '{args[0]}'. Use `python grid_ops.py help`.")
    return 2


if __name__ == "__main__":  # pragma: no cover - manual helper
    raise SystemExit(_cli_main())
