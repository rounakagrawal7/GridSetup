"""Local skill usage/outcome tracking and refine suggestions.

Stored as JSON under ``refs/skill_usage.json`` (never uploaded). Counts are
informational only: suggestions always require a human to review and approve a
DNA/skill change; this module never edits or applies skills by itself.
"""

from __future__ import annotations

import json
import os
import re
import threading
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

USAGE_NAME_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,63}$")
MAX_SKILL_ROWS = 300
_LOCK = threading.RLock()


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def usage_path(override: Optional[Path | str] = None) -> Path:
    if override:
        return Path(override).expanduser()
    base = Path(os.environ.get("GRID_WORKDIR") or os.getcwd()).expanduser()
    return base / "refs" / "skill_usage.json"


def _empty() -> Dict[str, Any]:
    return {"version": 1, "updated_at": _now(), "skills": {}}


def _read(path: Path) -> Dict[str, Any]:
    if not path.is_file():
        return _empty()
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return _empty()
    if not isinstance(data, dict) or not isinstance(data.get("skills"), dict):
        return _empty()
    data.setdefault("version", 1)
    return data


def _write(path: Path, data: Dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    tmp.replace(path)


def _row(data: Dict[str, Any], name: str) -> Dict[str, Any]:
    skills = data.setdefault("skills", {})
    row = skills.get(name)
    if not isinstance(row, dict):
        row = {
            "loads": 0,
            "reads": 0,
            "successes": 0,
            "failures": 0,
            "dna_applied": 0,
            "verified_successes": 0,
            "verified_failures": 0,
            "last_used": "",
            "last_verified": "",
            "last_error": "",
        }
        skills[name] = row
    row.setdefault("verified_successes", 0)
    row.setdefault("verified_failures", 0)
    row.setdefault("last_verified", "")
    return row


def record_skill_usage(
    name: str,
    event: str = "load",
    ok: bool = True,
    note: str = "",
    path: Optional[Path | str] = None,
) -> bool:
    """Increment one local usage counter. Unknown/invalid events are ignored."""
    clean = str(name or "").strip().lower()
    if not USAGE_NAME_RE.match(clean):
        return False
    kind = str(event or "load").strip().lower()
    if kind not in ("load", "read", "success", "failure", "outcome", "dna_applied"):
        return False
    file_path = usage_path(path)
    with _LOCK:
        data = _read(file_path)
        row = _row(data, clean)
        if kind == "load":
            row["loads"] = int(row.get("loads") or 0) + 1
        elif kind == "read":
            row["reads"] = int(row.get("reads") or 0) + 1
        elif kind == "dna_applied":
            row["dna_applied"] = int(row.get("dna_applied") or 0) + 1
        elif kind == "success":
            row["successes"] = int(row.get("successes") or 0) + 1
        elif kind == "failure":
            row["failures"] = int(row.get("failures") or 0) + 1
        elif kind == "outcome":
            key = "successes" if ok else "failures"
            row[key] = int(row.get(key) or 0) + 1
            if not ok and note:
                row["last_error"] = str(note)[:300]
        row["last_used"] = _now()
        if isinstance(data.get("skills"), dict) and len(data["skills"]) > MAX_SKILL_ROWS:
            ordered = sorted(
                data["skills"].items(),
                key=lambda item: str((item[1] or {}).get("last_used") or ""),
                reverse=True,
            )[:MAX_SKILL_ROWS]
            data["skills"] = dict(ordered)
        data["updated_at"] = _now()
        _write(file_path, data)
    return True


def record_skill_outcome(
    name: str,
    ok: bool,
    note: str = "",
    path: Optional[Path | str] = None,
) -> bool:
    return record_skill_usage(name, "outcome", ok=ok, note=note, path=path)


def record_verified_outcome(
    name: str,
    ok: bool = True,
    note: str = "",
    path: Optional[Path | str] = None,
) -> bool:
    """Record a verification-gated outcome for a skill (not just usage count)."""
    clean = str(name or "").strip().lower()
    if not USAGE_NAME_RE.match(clean):
        return False
    file_path = usage_path(path)
    with _LOCK:
        data = _read(file_path)
        row = _row(data, clean)
        if ok:
            row["verified_successes"] = int(row.get("verified_successes") or 0) + 1
        else:
            row["verified_failures"] = int(row.get("verified_failures") or 0) + 1
            if note:
                row["last_error"] = str(note)[:300]
        row["last_verified"] = _now()
        row["last_used"] = _now()
        data["updated_at"] = _now()
        _write(file_path, data)
    return True


def load_usage(path: Optional[Path | str] = None) -> Dict[str, Any]:
    with _LOCK:
        return _read(usage_path(path))


def usage_rows(path: Optional[Path | str] = None) -> List[Dict[str, Any]]:
    data = load_usage(path)
    rows = []
    for name, info in (data.get("skills") or {}).items():
        if not isinstance(info, dict):
            continue
        rows.append(
            {
                "name": name,
                "loads": int(info.get("loads") or 0),
                "reads": int(info.get("reads") or 0),
                "successes": int(info.get("successes") or 0),
                "failures": int(info.get("failures") or 0),
                "dna_applied": int(info.get("dna_applied") or 0),
                "verified_successes": int(info.get("verified_successes") or 0),
                "verified_failures": int(info.get("verified_failures") or 0),
                "last_used": str(info.get("last_used") or ""),
                "last_verified": str(info.get("last_verified") or ""),
                "last_error": str(info.get("last_error") or ""),
            }
        )
    rows.sort(
        key=lambda row: (row["loads"] + row["reads"], row["last_used"]),
        reverse=True,
    )
    return rows


def usage_report_text(limit: int = 20, path: Optional[Path | str] = None) -> str:
    rows = usage_rows(path)
    if not rows:
        return (
            "No skill usage recorded yet. Loaded SKILL.md skills are tracked in "
            "refs/skill_usage.json."
        )
    total_loads = sum(row["loads"] for row in rows)
    total_reads = sum(row["reads"] for row in rows)
    lines = [
        f"Skill usage ({len(rows)} tracked, {total_loads} loads, {total_reads} reads):",
        "  skill                     loads reads  ok fail  verified  last used",
    ]
    for row in rows[: max(1, int(limit))]:
        verified = (
            f"{row.get('verified_successes', 0)}/{row.get('verified_failures', 0)}"
        )
        lines.append(
            f"  {row['name'][:24]:<24} {row['loads']:>5} {row['reads']:>5} "
            f"{row['successes']:>3} {row['failures']:>4}  {verified:>8}  "
            f"{row['last_used'] or '-'}"
        )
    suggestions = usage_suggestions(path=path)
    if suggestions:
        lines.append("")
        lines.extend(suggestions)
    return "\n".join(lines)


def usage_suggestions(
    min_loads: int = 3,
    max_items: int = 8,
    path: Optional[Path | str] = None,
) -> List[str]:
    """Static suggestions only — any change still needs human-approved DNA."""
    rows = usage_rows(path)
    suggestions: List[str] = []
    proven = sorted(
        (row for row in rows if row.get("verified_successes", 0) > 0),
        key=lambda row: (-int(row.get("verified_successes") or 0), row.get("last_verified", "")),
    )
    for row in proven[:3]:
        suggestions.append(
            f"- {row['name']}: {row['verified_successes']} verified success(es) — "
            "proven strategy; keep using it and consider a human-reviewed DNA/skill "
            "refinement only after reviewing the evidence (human approval required)."
        )
    for row in rows:
        name = row["name"]
        loads, reads = row["loads"], row["reads"]
        successes, failures = row["successes"], row["failures"]
        if loads >= min_loads and not row["dna_applied"] and row.get("verified_successes", 0) == 0:
            suggestions.append(
                f"- {name}: loaded {loads}x with no DNA refinement yet — review it "
                f"with `/jobs show {name}` or draft an improvement via `/dna` "
                "(human approval required)."
            )
        if failures >= 2 and successes <= failures:
            suggestions.append(
                f"- {name}: {failures} recorded failure(s) vs {successes} success — "
                "inspect recent results with `/jobs show` / skill usage before "
                f"refining; last error: {row['last_error'][:120] or '(none)'}"
            )
        if len(suggestions) >= max_items:
            break
    if suggestions:
        return [
            "Refine suggestions (informational; no skill is changed automatically):"
        ] + suggestions[:max_items]
    return []


def suggestions_text(path: Optional[Path | str] = None) -> str:
    suggestions = usage_suggestions(path=path)
    if not suggestions:
        return (
            "No skill refinement suggestions yet. Suggestions appear after repeated "
            "skill loads or recorded failures."
        )
    return "\n".join(suggestions)
