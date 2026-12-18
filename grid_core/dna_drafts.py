"""Auto-drafted DNA skill proposals from repeated gaps / complex tasks.

Drafts are deliberately staged **procedure-only** packages under
``refs/dna/drafts/<draft-id>/`` with status ``pending_review``. Nothing is
adopted automatically: a human must call approve (CLI/API) which re-runs the
same ``validate_package`` → ``apply_package`` → ``verify_applied`` →
``write_genome`` pipeline used by Level 2 DNA proposals. Rejecting a draft only
updates its record.
"""

from __future__ import annotations

import hashlib
import json
import re
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from grid_dna_skills import (
    apply_package,
    remove_applied,
    validate_package,
    verify_applied,
    write_genome,
)

DRAFT_ID_RE = re.compile(r"^draft-[a-f0-9]{12}$")
SLUG_RE = re.compile(r"[^a-z0-9]+")


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def slugify(text: str, fallback: str = "skill") -> str:
    slug = SLUG_RE.sub("-", str(text or "").lower()).strip("-")
    slug = re.sub(r"-{2,}", "-", slug)[:40].strip("-")
    if not slug or not slug[0].isalpha():
        slug = f"{fallback}-{slug}".strip("-") if slug else fallback
    return slug


def drafts_root(
    dna_root: Optional[Path | str] = None,
    config: Optional[Dict[str, Any]] = None,
) -> Path:
    if config and isinstance(config.get("dna"), dict):
        override = str(config["dna"].get("draft_root") or "").strip()
        if override:
            return Path(override).expanduser()
    if dna_root:
        return Path(dna_root).expanduser() / "drafts"
    try:
        import grid_dna

        return Path(grid_dna.DNA_DIR) / "drafts"
    except Exception:
        return Path("refs") / "dna" / "drafts"


def _draft_dir(root: Path, draft_id: str) -> Path:
    if not DRAFT_ID_RE.match(str(draft_id or "")):
        raise ValueError("invalid draft id")
    return root / draft_id


def _write_json(path: Path, data: Dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(data, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )


def _load_record(directory: Path) -> Optional[Dict[str, Any]]:
    path = directory / "draft.json"
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    return data if isinstance(data, dict) else None


def get_draft(
    draft_id: str,
    dna_root: Optional[Path | str] = None,
    config: Optional[Dict[str, Any]] = None,
) -> Optional[Dict[str, Any]]:
    root = drafts_root(dna_root, config)
    try:
        directory = _draft_dir(root, draft_id)
    except ValueError:
        return None
    return _load_record(directory)


def list_drafts(
    dna_root: Optional[Path | str] = None,
    config: Optional[Dict[str, Any]] = None,
    status: Optional[str] = None,
    limit: int = 50,
) -> List[Dict[str, Any]]:
    root = drafts_root(dna_root, config)
    if not root.is_dir():
        return []
    rows: List[Dict[str, Any]] = []
    for path in root.glob("draft-*/draft.json"):
        record = _load_record(path.parent)
        if not record:
            continue
        if status and str(record.get("status") or "") != status:
            continue
        rows.append(record)
    rows.sort(key=lambda row: str(row.get("created_at") or ""), reverse=True)
    return rows[: max(1, int(limit))]


def _source_key(source: str, text: str) -> str:
    digest = hashlib.sha256(
        f"{source}\n{' '.join(str(text or '').lower().split())}".encode("utf-8")
    ).hexdigest()[:16]
    return f"{source}:{digest}"


def _existing_for_source(
    root: Path,
    source_key: str,
) -> Optional[Dict[str, Any]]:
    if not root.is_dir():
        return None
    rows: List[Dict[str, Any]] = []
    for path in root.glob("draft-*/draft.json"):
        record = _load_record(path.parent)
        if record:
            rows.append(record)
    rows.sort(key=lambda row: str(row.get("created_at") or ""), reverse=True)
    for record in rows:
        if record.get("source_key") == source_key and record.get("status") in (
            "pending_review",
            "approved",
        ):
            return record
    return None


def create_draft(
    *,
    name: str,
    description: str,
    body: str,
    source: str,
    source_key: str,
    meta: Optional[Dict[str, Any]] = None,
    dna_root: Optional[Path | str] = None,
    config: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Create a staged procedure-only draft package (never applied)."""
    root = drafts_root(dna_root, config)
    existing = _existing_for_source(root, source_key)
    if existing:
        return existing
    slug = slugify(name)
    draft_id = "draft-" + uuid.uuid4().hex[:12]
    directory = root / draft_id
    package = directory / slug
    package.mkdir(parents=True, exist_ok=True)
    description = " ".join(str(description or "").split())[:900]
    skill_text = (
        "---\n"
        f"name: {slug}\n"
        f"description: {json.dumps(description, ensure_ascii=False)}\n"
        "license: MIT\n"
        "---\n\n"
        + str(body or "").strip()
        + "\n"
    )
    (package / "SKILL.md").write_text(skill_text, encoding="utf-8")
    _write_json(
        package / "manifest.json",
        {
            "name": slug,
            "kind": "procedure",
            "description": description[:500],
            "permissions": [],
            "source": source,
        },
    )
    report = validate_package(directory)
    record: Dict[str, Any] = {
        "id": draft_id,
        "name": slug,
        "description": description,
        "source": source,
        "source_key": source_key,
        "status": "pending_review" if report.get("ok") else "invalid",
        "created_at": _now(),
        "updated_at": _now(),
        "valid": bool(report.get("ok")),
        "errors": list(report.get("errors") or []),
        "applied": None,
        "verification": None,
        "meta": meta if isinstance(meta, dict) else {},
    }
    _write_json(directory / "draft.json", record)
    return record


def create_draft_from_gap_group(
    gaps: List[Dict[str, Any]],
    *,
    dna_root: Optional[Path | str] = None,
    config: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Draft a procedure skill from repeated capability-gap reports."""
    complete = [gap for gap in gaps if isinstance(gap, dict)]
    first = complete[0] if complete else {}
    meta = first.get("meta") if isinstance(first.get("meta"), dict) else {}
    task = str(meta.get("task") or first.get("content") or "recurring task").strip()
    expected = str(meta.get("expected") or "").strip()
    actual = str(meta.get("actual") or "").strip()
    tool = str(meta.get("tool") or "").strip()
    suggested = str(meta.get("suggested_help") or "").strip()
    evidence = str(meta.get("evidence") or "").strip()
    attempts = sum(int(g.get("meta", {}).get("attempts") or 0) for g in complete)
    name = f"gap-{slugify(task)}"
    description = (
        f"Handle recurring capability gap for: {task}. Drafted from {len(complete)} "
        "gap report(s); review before adoption."
    )
    steps = [
        f"1. Restate the task and success criteria: {task}",
        "2. Check whether an existing GRID tool or skill already covers this; prefer it.",
    ]
    if suggested:
        steps.append(f"3. Suggested approach from gap reports: {suggested}")
    else:
        steps.append(
            "3. Break the task into small steps, use the closest local tool, and record "
            "concrete evidence for each claim."
        )
    steps.extend(
        [
            f"4. Verification: confirm the result matches expected output"
            + (f" ({expected})" if expected else "")
            + "; do not invent results or claim success without evidence.",
            "5. If tooling is still missing, record a new structured gap with what "
            "failed and enough detail to extend the skill.",
        ]
    )
    body = [
        f"# {name}",
        "",
        "## When to use",
        f"Use when the task matches: {task}. This draft came from repeated observed gaps.",
        "",
        "## Observed gap",
        f"- Expected: {expected or '(not supplied)'}",
        f"- Actual: {actual or '(not supplied)'}",
        f"- Tool/command: {tool or '(not supplied)'}",
        f"- Attempts reported: {attempts or 'not supplied'}",
        f"- Evidence: {evidence or '(not supplied)'}",
        f"- Suggested help: {suggested or '(not supplied)'}",
        "",
        "## Procedure",
        *steps,
        "",
        "## Guardrails",
        "- Only operate on systems/data the user owns or explicitly authorized.",
        "- Report uncertainty and exact evidence; never fabricate tool results.",
        "- This is an auto-drafted procedure awaiting human review; it grants no new "
        "tool permissions.",
    ]
    return create_draft(
        name=name,
        description=description,
        body="\n".join(body),
        source="gap",
        source_key=_source_key("gap", task),
        meta={
            "task": task,
            "gap_count": len(complete),
            "correlation": meta.get("correlation", ""),
            "suggested_help": suggested,
        },
        dna_root=dna_root,
        config=config,
    )


def maybe_draft_from_gaps(
    dna_store: Any,
    room_id: str,
    gap_message: Dict[str, Any],
    *,
    threshold: int = 2,
    dna_root: Optional[Path | str] = None,
    config: Optional[Dict[str, Any]] = None,
) -> Optional[Dict[str, Any]]:
    """Create a draft once the same task has at least ``threshold`` complete gaps."""
    meta = gap_message.get("meta") if isinstance(gap_message.get("meta"), dict) else {}
    if not meta.get("complete"):
        return None
    task_key = " ".join(
        str(meta.get("task") or "").lower().split()
    )
    if not task_key:
        return None
    matches: List[Dict[str, Any]] = []
    try:
        rooms = dna_store.list_rooms(include_archived=True)
    except Exception:
        rooms = []
    for room in rooms:
        room_key = room.get("id") if isinstance(room, dict) else None
        if not room_key:
            continue
        try:
            _room, messages = dna_store.get_room(room_key, 0)
        except Exception:
            continue
        for message in messages or []:
            if not isinstance(message, dict) or message.get("kind") != "gap":
                continue
            other_meta = message.get("meta") if isinstance(message.get("meta"), dict) else {}
            if not other_meta.get("complete"):
                continue
            other_task = " ".join(str(other_meta.get("task") or "").lower().split())
            if other_task == task_key:
                matches.append(message)
    if len(matches) < max(1, int(threshold)):
        return None
    source_root = (
        Path(dna_store.root)
        if getattr(dna_store, "root", None)
        else (Path(dna_root) if dna_root else None)
    )
    root = drafts_root(source_root, config)
    source_key = _source_key("gap", task_key)
    existing = _existing_for_source(root, source_key)
    if existing:
        return existing
    draft_root = (
        dna_root
        if dna_root
        else Path(dna_store.root)
        if getattr(dna_store, "root", None)
        else None
    )
    return create_draft_from_gap_group(
        matches,
        dna_root=draft_root,
        config=config,
    )


def maybe_draft_from_complex_task(
    task: str,
    tool_chain: List[Tuple[str, str, str]],
    *,
    outcome: str = "",
    dna_root: Optional[Path | str] = None,
    config: Optional[Dict[str, Any]] = None,
) -> Optional[Dict[str, Any]]:
    """Draft a procedure from a long multi-tool task (never auto-adopted)."""
    clean_task = " ".join(str(task or "").split())
    if len(clean_task) < 12 or not tool_chain:
        return None
    root = drafts_root(dna_root, config)
    source_key = _source_key("task", clean_task)
    existing = _existing_for_source(root, source_key)
    if existing:
        return existing
    name = f"task-{slugify(clean_task)}"
    description = (
        f"Workflow learned from a multi-step task: {clean_task[:220]}. "
        "Auto-drafted for human review before adoption."
    )
    lines = [
        f"# {name}",
        "",
        "## When to use",
        f"Use for tasks like: {clean_task}",
        "",
        "## Workflow observed",
    ]
    for index, item in enumerate(tool_chain[:12], start=1):
        tool_name, tool_input, result = (list(item) + ["", "", ""])[:3]
        preview = " ".join(str(result or "").split())[:180]
        lines.append(
            f"{index}. Call `{tool_name}` with input: `{str(tool_input or '')[:140]}`"
            + (f" -> {preview}" if preview else "")
        )
    if outcome:
        lines.extend(["", "## Result summary", " ".join(str(outcome).split())[:1200]])
    lines.extend(
        [
            "",
            "## Verify before reporting",
            "- Re-check the key result with an independent probe when possible.",
            "- Quote concrete paths, numbers and sources; state uncertainty explicitly.",
            "- Only operate on data/systems the user owns or authorized.",
            "- Auto-drafted from a complex task; review and edit before adopting via DNA.",
        ]
    )
    return create_draft(
        name=name,
        description=description,
        body="\n".join(lines),
        source="complex_task",
        source_key=source_key,
        meta={
            "task": clean_task[:1000],
            "tools": [str(item[0]) for item in tool_chain[:12]],
            "tool_count": len(tool_chain),
        },
        dna_root=dna_root,
        config=config,
    )


def reject_draft(
    draft_id: str,
    note: str = "",
    *,
    dna_root: Optional[Path | str] = None,
    config: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    root = drafts_root(dna_root, config)
    try:
        directory = _draft_dir(root, draft_id)
    except ValueError as exc:
        return {"ok": False, "error": str(exc)}
    record = _load_record(directory)
    if record is None:
        return {"ok": False, "error": f"draft not found: {draft_id}"}
    if record.get("status") == "approved":
        return {"ok": False, "error": "draft is already approved"}
    record["status"] = "rejected"
    record["updated_at"] = _now()
    record["reject_note"] = str(note or "").strip()[:500]
    _write_json(directory / "draft.json", record)
    return {"ok": True, "draft": record}


def approve_draft(
    draft_id: str,
    tools: Any,
    approver: str = "user",
    *,
    dna_root: Optional[Path | str] = None,
    config: Optional[Dict[str, Any]] = None,
    skills_dir: Optional[Path | str] = None,
    generations_dir: Optional[Path | str] = None,
) -> Dict[str, Any]:
    """Human approval: re-validate, apply, verify and record the genome."""
    root = drafts_root(dna_root, config)
    try:
        directory = _draft_dir(root, draft_id)
    except ValueError as exc:
        return {"ok": False, "error": str(exc)}
    record = _load_record(directory)
    if record is None:
        return {"ok": False, "error": f"draft not found: {draft_id}"}
    if record.get("status") != "pending_review":
        return {
            "ok": False,
            "error": f"draft is {record.get('status') or 'not pending review'}",
        }
    report = validate_package(directory)
    if not report.get("ok"):
        record["status"] = "invalid"
        record["errors"] = list(report.get("errors") or [])
        record["updated_at"] = _now()
        _write_json(directory / "draft.json", record)
        return {
            "ok": False,
            "error": "draft validation failed: " + "; ".join(record["errors"]),
        }
    try:
        applied = apply_package(report, tools, skills_dir=skills_dir)
    except Exception as exc:
        return {"ok": False, "error": f"apply failed: {exc}"}
    verification = verify_applied(report, tools, skills_dir=skills_dir)
    if not verification.get("ok"):
        remove_applied(report.get("name", ""), tools, skills_dir=skills_dir)
        record["status"] = "failed"
        record["verification"] = verification
        record["updated_at"] = _now()
        _write_json(directory / "draft.json", record)
        return {"ok": False, "error": "verification failed; rolled back"}
    approver = str(approver or "user").strip() or "user"
    try:
        genome = write_genome(
            report,
            draft_id,
            "drafts",
            approver,
            applied,
            verification,
            generations_dir=generations_dir,
            tools=tools,
        )
    except Exception as exc:
        remove_applied(report.get("name", ""), tools, skills_dir=skills_dir)
        return {"ok": False, "error": f"genome record failed: {exc}"}
    record["status"] = "approved"
    record["updated_at"] = _now()
    record["decided_at"] = _now()
    record["approver"] = approver
    record["applied"] = applied
    record["verification"] = verification
    record["genome"] = genome
    _write_json(directory / "draft.json", record)
    return {"ok": True, "draft": record, "applied": applied, "genome": genome}


def format_drafts_text(drafts: Optional[List[Dict[str, Any]]]) -> str:
    rows = list(drafts or [])
    if not rows:
        return "No auto-drafted DNA proposals yet."
    lines = [f"Auto-drafted DNA proposals ({len(rows)}):"]
    for row in rows:
        desc = " ".join(str(row.get("description") or "").split())[:110]
        lines.append(
            f"- {row.get('id')} [{row.get('status', '?')}] {row.get('name', '?')} "
            f"({row.get('source', '?')}) — {desc}"
        )
    lines.append(
        "Review with `dna_cli.py draft <id>`; approve with "
        "`dna_cli.py draft-approve <id>` (human approval required)."
    )
    return "\n".join(lines)
