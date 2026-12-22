#!/usr/bin/env python3
"""Read-only context diet audit for GRID.

Scans common agent/project context surfaces (instructions, README/docs,
SKILL.md files and references) for oversized files and duplicated lines, then
suggests a trim plan. Uses only the Python standard library; never edits,
deletes or uploads files.

Examples:
  python skill_library/context-diet/scripts/context_audit.py .
  python skill_library/context-diet/scripts/context_audit.py . --json
  python skill_library/context-diet/scripts/context_audit.py docs skill_library --max-lines 200
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple

KNOWN_NAMES = {
    "agents.md",
    "claude.md",
    "gemini.md",
    "readme.md",
    "design.md",
    "grid_persona.md".lower(),
    "memory.md",
    ".cursorrules",
    "opencode.jsonc",
    "opencode.example.jsonc",
}
PROMPT_NAMES = {
    "agents.md",
    "claude.md",
    "gemini.md",
    ".cursorrules",
    "grid_persona.md",
    "memory.md",
    "opencode.jsonc",
    "opencode.example.jsonc",
}
SKIP_DIRS = {
    ".git",
    ".hg",
    ".svn",
    ".venv",
    "venv",
    "node_modules",
    "__pycache__",
    ".pytest_cache",
    ".mypy_cache",
    ".ruff_cache",
    ".gradle",
    ".idea",
    ".kotlin",
    "dist",
    "build",
    "third_party",
    "external",
    "refs",
    "logs",
    "run",
    "pb_data",
    "picdata",
    "ctf_range",
    "art",
    ".next",
    "coverage",
    "htmlcov",
}
SKIP_NAMES = {
    ".ds_store",
    "thumbs.db",
    "package-lock.json",
    "pnpm-lock.yaml",
    "yarn.lock",
}
SECRET_SUFFIXES = {".key", ".pem", ".p12", ".pfx", ".crt", ".cer", ".der"}
TEXT_SUFFIXES = {".md", ".mdx", ".txt", ".json", ".jsonc", ".yaml", ".yml", ".toml"}
CONFIG_SUFFIXES = {".json", ".jsonc", ".yaml", ".yml", ".toml"}
MAX_FILE_BYTES = 1_500_000
MAX_SCANNED_FILES = 600
SKIP_LINE_PREFIXES = ("#", "|", "```", "---", "<", ">")


def _is_secret_name(name: str) -> bool:
    lower = name.lower()
    return (
        lower.startswith(".env")
        or lower in {".netrc", ".npmrc", ".pypirc", "id_rsa", "id_dsa", "id_ed25519"}
        or any(lower.endswith(suffix) for suffix in SECRET_SUFFIXES)
    )


def _display_path(path: Path, base: Path) -> str:
    try:
        return path.resolve().relative_to(base).as_posix()
    except ValueError:
        return path.resolve().as_posix()


def _candidate(path: Path) -> bool:
    name = path.name.lower()
    if name in SKIP_NAMES or _is_secret_name(name):
        return False
    suffix = path.suffix.lower()
    if name in KNOWN_NAMES or name == "skill.md":
        return True
    if suffix in {".md", ".mdx"}:
        return True
    if suffix == ".txt":
        return any(
            part in {"docs", "doc", "skill_library", "skills", "references", ".opencode", ".cursor", ".claude"}
            for part in path.parts
        )
    if suffix in CONFIG_SUFFIXES:
        return name.startswith("opencode") or any(
            part in {".opencode", ".cursor", ".claude", "skill_library", "skills"}
            for part in path.parts
        )
    return False


def _category(path: Path, display: str) -> str:
    name = path.name.lower()
    parts = set(path.parts)
    if name in PROMPT_NAMES or parts & {".opencode", ".cursor", ".claude"}:
        return "prompt"
    if name == "skill.md":
        return "skill"
    if path.suffix.lower() in CONFIG_SUFFIXES:
        return "config"
    if "references" in parts or ("skill_library" in parts and name != "skill.md"):
        return "reference"
    return "doc"


def collect_files(targets: Iterable[str]) -> Tuple[List[Tuple[Path, str]], int, int]:
    resolved_targets: List[Path] = []
    for raw in targets:
        path = Path(raw).expanduser()
        if not path.exists():
            raise FileNotFoundError(f"path not found: {raw}")
        resolved_targets.append(path)
    base = Path.cwd().resolve()
    seen: set[Path] = set()
    collected: List[Tuple[Path, str]] = []
    skipped_large = 0
    for target in resolved_targets:
        if target.is_file():
            files = [target]
        else:
            files = []
            for root, dirs, names in os.walk(target, followlinks=False):
                dirs[:] = sorted(
                    d
                    for d in dirs
                    if d not in SKIP_DIRS
                    and (
                        d in {".opencode", ".cursor", ".claude"}
                        or not d.startswith(".")
                    )
                )
                for filename in sorted(names):
                    files.append(Path(root) / filename)
        for path in files:
            if not path.is_file() or path.is_symlink():
                continue
            resolved = path.resolve()
            if resolved in seen or not _candidate(path):
                continue
            if any(part in SKIP_DIRS for part in resolved.parts):
                continue
            try:
                size = resolved.stat().st_size
            except OSError:
                continue
            if size > MAX_FILE_BYTES:
                skipped_large += 1
                continue
            seen.add(resolved)
            collected.append((resolved, _display_path(resolved, base)))
            if len(collected) >= MAX_SCANNED_FILES:
                return sorted(collected, key=lambda item: item[1]), skipped_large, len(seen)
    return sorted(collected, key=lambda item: item[1]), skipped_large, len(seen)


def _normalize_line(line: str) -> str:
    return re.sub(r"\s+", " ", line).strip()


def audit(
    targets: Iterable[str],
    *,
    max_lines: int = 250,
    max_chars: int = 12000,
    budget_tokens: int = 2000,
    min_duplicate_chars: int = 50,
    duplicate_limit: int = 20,
) -> Dict[str, Any]:
    files, skipped_large, collected_count = collect_files(targets)
    file_rows: List[Dict[str, Any]] = []
    line_map: Dict[str, Dict[str, Any]] = {}
    skill_stats: Dict[str, Dict[str, Any]] = {}
    contents: Dict[str, str] = {}
    for path, display in files:
        try:
            raw = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        if "\x00" in raw:
            continue
        chars = len(raw)
        lines = raw.splitlines()
        tokens = max(1, round(chars / 4))
        category = _category(path, display)
        oversized = len(lines) > max_lines or chars > max_chars
        file_rows.append(
            {
                "path": display,
                "category": category,
                "lines": len(lines),
                "chars": chars,
                "estimated_tokens": tokens,
                "max_line_chars": max((len(line) for line in lines), default=0),
                "oversized": oversized,
            }
        )
        contents[display] = raw
        parts = Path(display).parts
        skill_name = ""
        if len(parts) >= 2 and (
            "skill_library" in parts or "skills" in parts
        ):
            # .../<skills or skill_library>/<name>/...
            for marker in ("skill_library", "skills"):
                if marker in parts:
                    index = parts.index(marker)
                    if index + 2 < len(parts):
                        skill_name = parts[index + 1]
                    break
        if path.name.lower() == "skill.md" and skill_name:
            stat = skill_stats.setdefault(
                skill_name,
                {
                    "name": skill_name,
                    "skill_files": 0,
                    "skill_lines": 0,
                    "skill_chars": 0,
                    "skill_tokens": 0,
                    "reference_files": 0,
                    "reference_lines": 0,
                    "reference_chars": 0,
                    "reference_tokens": 0,
                },
            )
            stat["skill_files"] += 1
            stat["skill_lines"] += len(lines)
            stat["skill_chars"] += chars
            stat["skill_tokens"] += tokens
        elif skill_name:
            stat = skill_stats.setdefault(
                skill_name,
                {
                    "name": skill_name,
                    "skill_files": 0,
                    "skill_lines": 0,
                    "skill_chars": 0,
                    "skill_tokens": 0,
                    "reference_files": 0,
                    "reference_lines": 0,
                    "reference_chars": 0,
                    "reference_tokens": 0,
                },
            )
            stat["reference_files"] += 1
            stat["reference_lines"] += len(lines)
            stat["reference_chars"] += chars
            stat["reference_tokens"] += tokens
        for line in lines:
            normalized = _normalize_line(line)
            if len(normalized) < min_duplicate_chars:
                continue
            if normalized.startswith(SKIP_LINE_PREFIXES):
                continue
            entry = line_map.setdefault(
                normalized,
                {"count": 0, "files": set(), "preview": normalized[:180]},
            )
            entry["count"] += 1
            entry["files"].add(display)

    duplicates: List[Dict[str, Any]] = []
    for entry in line_map.values():
        if len(entry["files"]) < 2:
            continue
        duplicates.append(
            {
                "preview": entry["preview"],
                "files": sorted(entry["files"]),
                "occurrences": entry["count"],
                "saved_tokens_if_merged": max(1, round(len(entry["preview"]) * (len(entry["files"]) - 1) / 4)),
            }
        )
    duplicates.sort(
        key=lambda row: (
            -len(row["files"]),
            -row["occurrences"],
            -row["saved_tokens_if_merged"],
            row["preview"],
        )
    )
    duplicates = duplicates[:duplicate_limit]

    largest = sorted(file_rows, key=lambda row: (-row["chars"], row["path"]))[:15]
    oversized_rows = [row for row in file_rows if row["oversized"]]
    oversized_rows.sort(key=lambda row: (-row["chars"], row["path"]))
    total_chars = sum(row["chars"] for row in file_rows)
    total_lines = sum(row["lines"] for row in file_rows)
    total_tokens = sum(row["estimated_tokens"] for row in file_rows)
    always_on_tokens = sum(
        row["estimated_tokens"] for row in file_rows if row["category"] == "prompt"
    )
    skill_tokens = sum(
        row["estimated_tokens"] for row in file_rows if row["category"] == "skill"
    )
    reference_tokens = sum(
        row["estimated_tokens"] for row in file_rows if row["category"] == "reference"
    )
    skills = sorted(
        skill_stats.values(),
        key=lambda row: (-(row["skill_tokens"] + row["reference_tokens"]), row["name"]),
    )

    suggestions: List[str] = []
    if always_on_tokens > budget_tokens:
        suggestions.append(
            f"Always-on prompt/instruction files total ~{always_on_tokens} tokens "
            f"(budget ~{budget_tokens}). Keep only active rules; move catalogs and history "
            "into references/ or docs/."
        )
    for row in oversized_rows[:10]:
        action = "Trim or split"
        if row["category"] == "prompt":
            action = "Shorten"
        suggestions.append(
            f"{action} {row['path']} ({row['lines']} lines, {row['chars']} chars, "
            f"~{row['estimated_tokens']} tokens): keep decisions and indexes, move detail "
            "to a topic-scoped reference loaded on demand."
        )
    for skill in skills:
        if skill["skill_lines"] > 300 or skill["skill_chars"] > 10000:
            suggestions.append(
                f"Skill {skill['name']} SKILL.md is {skill['skill_lines']} lines "
                f"(~{skill['skill_tokens']} tokens); move examples/edge cases into "
                "references/ and keep a short index."
            )
    if duplicates:
        duplicate_files = sorted({path for row in duplicates for path in row["files"]})
        suggestions.append(
            f"Consolidate {len(duplicates)} repeated line block(s) found across "
            f"{len(duplicate_files)} files into one canonical source and link from "
            "the other files; resolve any conflicting copies before deleting."
        )
    if not suggestions:
        suggestions.append(
            "No obvious context bloat at the current thresholds. Re-run after edits."
        )

    return {
        "ok": True,
        "targets": [str(target) for target in targets],
        "scanned_files": collected_count,
        "included_files": len(file_rows),
        "skipped_large_files": skipped_large,
        "totals": {
            "files": len(file_rows),
            "lines": total_lines,
            "chars": total_chars,
            "estimated_tokens": total_tokens,
            "always_on_tokens": always_on_tokens,
            "skill_tokens": skill_tokens,
            "reference_tokens": reference_tokens,
        },
        "thresholds": {
            "max_lines": max_lines,
            "max_chars": max_chars,
            "budget_tokens": budget_tokens,
            "min_duplicate_chars": min_duplicate_chars,
        },
        "files": sorted(file_rows, key=lambda row: (-row["chars"], row["path"])),
        "largest_files": largest,
        "duplicate_lines": duplicates,
        "skills": skills,
        "suggestions": suggestions,
        "local_only": True,
    }


def render_markdown(report: Dict[str, Any]) -> str:
    totals = report["totals"]
    lines = [
        "GRID Context Diet audit",
        "",
        f"Scanned {report['included_files']} file(s) · {totals['lines']} lines · "
        f"{totals['chars']} chars · ~{totals['estimated_tokens']} estimated tokens",
        f"Always-on prompt files: ~{totals['always_on_tokens']} tokens · "
        f"SKILL.md bodies: ~{totals['skill_tokens']} tokens · "
        f"references: ~{totals['reference_tokens']} tokens",
        "",
        "Largest files:",
    ]
    if report["largest_files"]:
        for row in report["largest_files"][:10]:
            flag = " [oversized]" if row["oversized"] else ""
            lines.append(
                f"- {row['path']}{flag} — {row['lines']} lines, {row['chars']} chars, "
                f"~{row['estimated_tokens']} tokens ({row['category']})"
            )
    else:
        lines.append("- (no text context files found)")
    lines.append("")
    lines.append(f"Duplicated lines across files: {len(report['duplicate_lines'])}")
    for row in report["duplicate_lines"][:8]:
        lines.append(
            f"- {row['preview']} — {row['occurrences']}x in {', '.join(row['files'])}"
        )
    lines.append("")
    lines.append(f"Skills with context: {len(report['skills'])}")
    for row in report["skills"][:8]:
        lines.append(
            f"- {row['name']}: SKILL.md {row['skill_lines']} lines "
            f"(~{row['skill_tokens']} tokens); {row['reference_files']} reference file(s) "
            f"(~{row['reference_tokens']} tokens)"
        )
    lines.append("")
    lines.append("Suggested diet plan:")
    for index, suggestion in enumerate(report["suggestions"], start=1):
        lines.append(f"{index}. {suggestion}")
    lines.append("")
    lines.append("Read-only audit; nothing was changed. Get approval before deleting content.")
    return "\n".join(lines) + "\n"


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="context_audit.py",
        description="Read-only context bloat audit (instruction files, docs, SKILL.md, references)",
    )
    parser.add_argument("paths", nargs="*", default=["."], help="files or directories to scan")
    parser.add_argument("--json", action="store_true", help="emit JSON instead of Markdown")
    parser.add_argument("--max-lines", type=int, default=250, help="flag files above this line count")
    parser.add_argument("--max-chars", type=int, default=12000, help="flag files above this char count")
    parser.add_argument(
        "--budget-tokens",
        type=int,
        default=2000,
        help="always-on prompt token budget (rough chars/4 estimate)",
    )
    parser.add_argument(
        "--min-duplicate-chars",
        type=int,
        default=50,
        help="minimum normalized line length considered for duplicates",
    )
    parser.add_argument("--strict", action="store_true", help="exit 1 when oversized files or duplicates are found")
    return parser


def main(argv: Optional[List[str]] = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if callable(reconfigure):
            try:
                reconfigure(encoding="utf-8", errors="replace")
            except (OSError, ValueError):
                pass
    args = _build_parser().parse_args(argv)
    targets = args.paths or ["."]
    try:
        report = audit(
            targets,
            max_lines=max(1, args.max_lines),
            max_chars=max(100, args.max_chars),
            budget_tokens=max(100, args.budget_tokens),
            min_duplicate_chars=max(10, args.min_duplicate_chars),
        )
    except FileNotFoundError as exc:
        print(str(exc), file=sys.stderr)
        return 2
    if args.json:
        print(json.dumps(report, indent=2, ensure_ascii=False))
    else:
        print(render_markdown(report), end="")
    if args.strict and (
        report["duplicate_lines"]
        or any(row["oversized"] for row in report["files"])
        or report["totals"]["always_on_tokens"] > report["thresholds"]["budget_tokens"]
    ):
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
