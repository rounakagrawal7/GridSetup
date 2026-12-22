"""Verified-outcome evidence store for GRID skills and strategies.

Usage counts alone cannot tell whether a strategy worked. This module records
explicit outcomes only when a verification gate passed (a successful command or
a concrete evidence note), then lets skill suggestions prefer strategies with
proven results. Recording never applies DNA/skill changes; human approval stays
mandatory.
"""

from __future__ import annotations

from grid_core.errors import note_swallowed

import hashlib
import json
import os
import re
import tempfile
import threading
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional

from grid_core.audit import redact_text

_LOCK = threading.RLock()
MAX_OUTCOMES = 1000
MAX_TEXT = 1200
VERIFY_COMMAND_RE = re.compile(
    r"(?i)\b(?:pytest|py\.test|unittest|compileall|npm\s+test|yarn\s+test|"
    r"pnpm\s+test|cargo\s+test|go\s+test|mvn\s+test|gradle\s+test|dotnet\s+test|"
    r"ruff|mypy|pyright|tsc|eslint|shellcheck|git\s+diff\s+--check|verify|"
    r"smoke\s+test)\b"
)
SKILL_NAME_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,63}$")


class OutcomeError(ValueError):
    """Raised for invalid verified-outcome records."""


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def _outcomes_path(config: Optional[Dict[str, Any]] = None, override: Optional[Path | str] = None) -> Path:
    if override:
        return Path(override).expanduser()
    env = str(os.environ.get("GRID_OUTCOMES_FILE") or "").strip()
    if env:
        return Path(os.path.expanduser(env))
    cfg = config if isinstance(config, dict) else {}
    section = cfg.get("verified_outcomes") or cfg.get("outcomes")
    if isinstance(section, dict) and str(section.get("path") or "").strip():
        return Path(os.path.expanduser(str(section["path"]).strip()))
    base = Path(os.environ.get("GRID_WORKDIR") or os.getcwd()).expanduser()
    return base / "refs" / "verified_outcomes.json"


def _empty() -> Dict[str, Any]:
    return {"version": 1, "updated_at": _now(), "outcomes": []}


def _read(path: Path) -> Dict[str, Any]:
    if not path.is_file():
        return _empty()
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return _empty()
    if not isinstance(data, dict) or not isinstance(data.get("outcomes"), list):
        return _empty()
    data.setdefault("version", 1)
    return data


def _write(path: Path, data: Dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temp_name = tempfile.mkstemp(prefix=".tmp-", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(json.dumps(data, indent=2, ensure_ascii=False) + "\n")
        os.replace(temp_name, path)
    except Exception:
        try:
            os.unlink(temp_name)
        except OSError:
            pass
        raise


def _clean(value: Any, limit: int = MAX_TEXT) -> str:
    return redact_text(str(value or "")).strip()[:limit]


def _validated_verification(verification: Any) -> Dict[str, Any]:
    if not isinstance(verification, dict):
        raise OutcomeError("verification object with evidence is required")
    if verification.get("passed") is not True:
        raise OutcomeError("only a passed verification can be recorded as a verified outcome")
    commands = []
    raw_commands = verification.get("commands")
    if isinstance(raw_commands, dict):
        raw_commands = [raw_commands]
    if isinstance(raw_commands, (list, tuple)):
        for item in raw_commands:
            if not isinstance(item, dict):
                continue
            command = _clean(item.get("command") or item.get("cmd"), 300)
            try:
                exit_code = int(item.get("exit_code", item.get("returncode", 0)))
            except (TypeError, ValueError):
                exit_code = 1
            if not command:
                continue
            if exit_code != 0:
                raise OutcomeError("verification command did not exit 0")
            commands.append(
                {
                    "command": command,
                    "exit_code": 0,
                    "output": _clean(item.get("output") or item.get("result") or "", 800),
                }
            )
    evidence = _clean(
        verification.get("evidence")
        or verification.get("note")
        or verification.get("summary")
        or "",
        800,
    )
    if not commands and not evidence:
        raise OutcomeError(
            "verification evidence required: provide a passing command or an evidence note"
        )
    if isinstance(verification.get("commands"), (list, tuple, dict)):
        supplied = verification.get("commands")
        if supplied and not commands:
            raise OutcomeError("verification commands are invalid or empty")
    return {
        "passed": True,
        "commands": commands,
        "evidence": evidence,
        "verifier": _clean(verification.get("verifier") or verification.get("source") or "", 80),
    }


def record_verified_outcome(
    strategy: str,
    verification: Any,
    *,
    success: bool = True,
    skill: str = "",
    tool_chain: Optional[Iterable[str]] = None,
    summary: str = "",
    source: str = "manual",
    tokens: int = 0,
    duration_seconds: float = 0.0,
    config: Optional[Dict[str, Any]] = None,
    path: Optional[Path | str] = None,
    skill_usage_path: Optional[Path | str] = None,
) -> Dict[str, Any]:
    """Append one verified outcome after validating explicit evidence."""
    if not success:
        raise OutcomeError("only successful verified outcomes are recorded here")
    clean_strategy = _clean(strategy, 120)
    if len(clean_strategy) < 2:
        raise OutcomeError("strategy name is required")
    checked = _validated_verification(verification)
    clean_skill = str(skill or "").strip().lower()
    if clean_skill and not SKILL_NAME_RE.match(clean_skill):
        raise OutcomeError(f"invalid skill name: {skill!r}")
    chain = [
        _clean(name, 60)
        for name in (tool_chain or [])
        if str(name or "").strip()
    ]
    clean_summary = _clean(summary, 600)
    record = {
        "id": f"vo-{uuid.uuid4().hex[:12]}",
        "created_at": _now(),
        "strategy": clean_strategy,
        "skill": clean_skill,
        "summary": clean_summary,
        "tool_chain": chain[:40],
        "verification": checked,
        "source": _clean(source or "manual", 40) or "manual",
        "tokens": max(0, int(tokens or 0)),
        "duration_seconds": round(max(0.0, float(duration_seconds or 0.0)), 3),
    }
    fingerprint_source = json.dumps(
        {
            "strategy": clean_strategy,
            "skill": clean_skill,
            "commands": [c["command"] for c in checked["commands"]],
            "evidence": checked["evidence"],
            "summary": clean_summary,
        },
        sort_keys=True,
        ensure_ascii=False,
    )
    record["fingerprint"] = hashlib.sha256(fingerprint_source.encode("utf-8")).hexdigest()[:24]
    file_path = _outcomes_path(config, path)
    with _LOCK:
        data = _read(file_path)
        outcomes = list(data.get("outcomes") or [])
        outcomes.append(record)
        if len(outcomes) > MAX_OUTCOMES:
            outcomes = outcomes[-MAX_OUTCOMES:]
        data["outcomes"] = outcomes
        data["version"] = 1
        data["updated_at"] = _now()
        _write(file_path, data)
    if clean_skill:
        try:
            from grid_core import skill_usage

            skill_usage.record_verified_outcome(
                clean_skill,
                True,
                note=f"{clean_strategy}: {clean_summary or checked['evidence']}"[:300],
                path=skill_usage_path,
            )
        except Exception as exc:
            note_swallowed(exc, "verified_outcomes.record_verified_outcome")
    return {"ok": True, "recorded": True, "outcome": record, "path": str(file_path)}


def load_outcomes(
    config: Optional[Dict[str, Any]] = None,
    path: Optional[Path | str] = None,
) -> Dict[str, Any]:
    with _LOCK:
        return _read(_outcomes_path(config, path))


def list_outcomes(
    limit: int = 50,
    config: Optional[Dict[str, Any]] = None,
    path: Optional[Path | str] = None,
) -> List[Dict[str, Any]]:
    rows = list(load_outcomes(config, path).get("outcomes") or [])
    try:
        limit = max(1, min(500, int(limit)))
    except (TypeError, ValueError):
        limit = 50
    return list(reversed(rows[-limit:]))


def preferred_strategies(
    limit: int = 8,
    config: Optional[Dict[str, Any]] = None,
    path: Optional[Path | str] = None,
) -> List[Dict[str, Any]]:
    rows = list(load_outcomes(config, path).get("outcomes") or [])
    grouped: Dict[str, Dict[str, Any]] = {}
    for row in rows:
        if not isinstance(row, dict):
            continue
        key = str(row.get("skill") or row.get("strategy") or "").strip()
        if not key:
            continue
        entry = grouped.setdefault(
            key,
            {
                "name": key,
                "strategy": str(row.get("strategy") or key),
                "skill": str(row.get("skill") or ""),
                "verified_successes": 0,
                "last_verified": "",
                "last_summary": "",
                "tool_chain": [],
            },
        )
        entry["verified_successes"] += 1
        entry["last_verified"] = str(row.get("created_at") or entry["last_verified"])
        entry["last_summary"] = str(row.get("summary") or entry["last_summary"])
        for tool in row.get("tool_chain") or []:
            if tool and tool not in entry["tool_chain"]:
                entry["tool_chain"].append(tool)
    result = sorted(
        grouped.values(),
        key=lambda item: (-int(item["verified_successes"]), item["last_verified"]),
        reverse=False,
    )
    return result[: max(1, int(limit))]


def _output_looks_failed(text: Any) -> bool:
    low = str(text or "").strip().lower()
    if not low:
        return True
    if low.startswith(("error", "blocked", "[blocked]", "permission denied", "failed")):
        return True
    if "traceback (most recent call last)" in low:
        return True
    # "0 failed"/"0 failures"/"0 errors" is success; positive failure counts fail.
    if re.search(r"\b[1-9]\d*\s+(?:failed|failures?|errors?)\b", low):
        return True
    if re.search(r"(?<!0 )\bfailed\b", low) and "0 failed" not in low:
        return True
    if "\nerror:" in "\n" + low or "exit code 1" in low:
        return True
    return False


def detect_verification(tool_chain: Iterable[Any]) -> Optional[Dict[str, Any]]:
    """Find a passing verification command among a completed tool chain."""
    commands: List[Dict[str, Any]] = []
    names: List[str] = []
    for entry in tool_chain or []:
        if isinstance(entry, dict):
            name = str(entry.get("tool") or entry.get("name") or "")
            tool_input = str(entry.get("input") or "")
            result = str(entry.get("result") or "")
        elif isinstance(entry, (list, tuple)) and len(entry) >= 3:
            name = str(entry[0] or "")
            tool_input = str(entry[1] or "")
            result = str(entry[2] or "")
        else:
            continue
        names.append(name)
        if name not in ("run_command", "run_code", "shell", "bash"):
            continue
        if not VERIFY_COMMAND_RE.search(tool_input):
            continue
        if _output_looks_failed(result):
            return None
        commands.append(
            {
                "command": _clean(tool_input, 300),
                "exit_code": 0,
                "output": _clean(result, 800),
            }
        )
    if not commands:
        return None
    return {
        "passed": True,
        "commands": commands,
        "evidence": "verification command completed successfully",
        "verifier": "auto-detect",
    }


def maybe_record_from_tool_chain(
    user_input: str,
    tool_chain: Iterable[Any],
    *,
    final: str = "",
    config: Optional[Dict[str, Any]] = None,
    path: Optional[Path | str] = None,
    source: str = "orchestrator",
) -> Dict[str, Any]:
    """Record an outcome automatically when a tool chain contains a passing verification."""
    cfg = config if isinstance(config, dict) else {}
    section = cfg.get("verified_outcomes") or cfg.get("outcomes")
    section = section if isinstance(section, dict) else {}
    if section.get("auto_record") is False:
        return {"ok": True, "recorded": False, "reason": "auto_record disabled"}
    chain = list(tool_chain or [])
    verification = detect_verification(chain)
    if verification is None:
        return {"ok": True, "recorded": False, "reason": "no passing verification detected"}
    names: List[str] = []
    skill = ""
    for entry in chain:
        if isinstance(entry, dict):
            name = str(entry.get("tool") or entry.get("name") or "")
            tool_input = str(entry.get("input") or "")
        elif isinstance(entry, (list, tuple)) and len(entry) >= 3:
            name = str(entry[0] or "")
            tool_input = str(entry[1] or "")
        else:
            continue
        if name and name not in names:
            names.append(name)
        if name == "skill_load" and not skill:
            candidate = tool_input.strip().split()[0].strip("\"'").lower()
            if SKILL_NAME_RE.match(candidate):
                skill = candidate
    strategy = skill or "tool-chain:" + "+".join(names[:6] or ["unknown"])
    summary = _clean(user_input, 240)
    if final:
        summary = _clean(
            (summary + " -> " + _clean(final, 160)).strip(" ->"), 480
        )
    try:
        return record_verified_outcome(
            strategy,
            verification,
            skill=skill,
            tool_chain=names,
            summary=summary,
            source=source,
            config=cfg,
            path=path,
        )
    except OutcomeError as exc:
        return {"ok": False, "recorded": False, "error": str(exc)}


def outcomes_report_text(
    limit: int = 20,
    config: Optional[Dict[str, Any]] = None,
    path: Optional[Path | str] = None,
) -> str:
    rows = list_outcomes(limit=limit, config=config, path=path)
    if not rows:
        return (
            "No verified outcomes recorded yet. Record one with a passing "
            "verification command or explicit evidence."
        )
    lines = [f"Verified outcomes ({len(rows)} shown):"]
    for row in rows:
        verification = row.get("verification") or {}
        commands = verification.get("commands") or []
        evidence = verification.get("evidence") or ""
        proof = commands[0]["command"] if commands else evidence[:120]
        skill = f" [skill: {row.get('skill')}]" if row.get("skill") else ""
        lines.append(
            f"- {row.get('id')} {row.get('strategy')}{skill}: {row.get('summary') or '(no summary)'}"
        )
        lines.append(f"    verified: {proof}")
    preferred = preferred_strategies(limit=6, config=config, path=path)
    if preferred:
        lines.append("")
        lines.append("Preferred proven strategies:")
        for item in preferred:
            lines.append(
                f"  - {item['name']}: {item['verified_successes']} verified success(es); "
                f"last {item['last_verified']}"
            )
        lines.append("  Changes to skills/DNA still require human approval.")
    return "\n".join(lines)
