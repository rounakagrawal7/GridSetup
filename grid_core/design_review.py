"""Local Design Review sessions for GRID.

A coding agent or operator creates a review session with 2-6 UI/copy/motion
variants (HTML). A token-protected loopback server renders each variant in a
strictly sandboxed iframe (no scripts, no network, no same-origin access). The
user can comment, edit, choose and approve; only then is ``decision.json``
written and implementation may proceed.

All state lives under ``refs/design_reviews/<session_id>/`` (protected from
ops prune). No uploads, cloud calls or automatic browser launch happen.
"""

from __future__ import annotations

import hashlib
import hmac
import html as html_lib
import json
import os
import re
import secrets
import tempfile
import threading
import time
import uuid
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import parse_qs, quote, urlparse

from grid_core.errors import note_swallowed


DEFAULT_DIR = Path("refs") / "design_reviews"
MIN_VARIANTS = 2
MAX_VARIANTS = 6
MAX_HTML_BYTES = 300_000
MAX_TEXT_CHARS = 8000
MAX_VARIANT_ID_LEN = 32
ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{2,80}$")
VARIANT_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,31}$")
LOOPBACK_HOSTS = {"127.0.0.1", "localhost", "::1"}
REVIEW_PAGE_CSP = (
    "default-src 'none'; style-src 'unsafe-inline'; img-src data:; "
    "font-src data:; form-action 'self'; frame-src 'self'; base-uri 'none'"
)
PREVIEW_CSP = (
    "default-src 'none'; style-src 'unsafe-inline'; img-src data:; "
    "font-src data:; media-src data:; base-uri 'none'; form-action 'none'; "
    "frame-ancestors 'self'"
)


class DesignReviewError(ValueError):
    """Raised for invalid design review sessions or operations."""


def _now_iso() -> str:
    return datetime.now().replace(microsecond=0).isoformat()


def _write_atomic(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temp_name = tempfile.mkstemp(prefix=".tmp-", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(text)
        os.replace(temp_name, path)
    except Exception:
        try:
            os.unlink(temp_name)
        except OSError:
            pass
        raise


def _clean_text(value: Any, limit: int) -> str:
    text = str(value or "").strip()
    return text[:limit]


def _validate_session_id(value: Any) -> str:
    session_id = str(value or "").strip()
    if not session_id or not ID_RE.fullmatch(session_id) or ".." in session_id:
        raise DesignReviewError(f"invalid review session id: {value!r}")
    return session_id


def _validate_variant_id(value: Any) -> str:
    variant_id = str(value or "").strip()
    if (
        not variant_id
        or not VARIANT_ID_RE.fullmatch(variant_id)
        or ".." in variant_id
    ):
        raise DesignReviewError(f"invalid variant id: {value!r}")
    return variant_id


def _normalize_variants(raw: Any) -> List[Dict[str, Any]]:
    if not isinstance(raw, (list, tuple)):
        raise DesignReviewError("variants must be a list")
    items = list(raw)
    if len(items) < MIN_VARIANTS:
        raise DesignReviewError(
            f"design review needs at least {MIN_VARIANTS} variants"
        )
    if len(items) > MAX_VARIANTS:
        raise DesignReviewError(
            f"design review supports at most {MAX_VARIANTS} variants"
        )
    variants: List[Dict[str, Any]] = []
    seen_ids = set()
    for index, raw_item in enumerate(items, start=1):
        if not isinstance(raw_item, dict):
            raise DesignReviewError("each variant must be an object")
        html = str(raw_item.get("html") or "")
        if not html.strip():
            raise DesignReviewError(f"variant {index} has empty html")
        size = len(html.encode("utf-8"))
        if size > MAX_HTML_BYTES:
            raise DesignReviewError(
                f"variant {index} html is too large ({size} bytes; max {MAX_HTML_BYTES})"
            )
        variant_id = str(raw_item.get("id") or f"v{index}").strip()
        variant_id = _validate_variant_id(variant_id)
        if variant_id in seen_ids:
            raise DesignReviewError(f"duplicate variant id: {variant_id}")
        seen_ids.add(variant_id)
        name = _clean_text(raw_item.get("name") or f"Variant {index}", 120)
        if not name:
            name = f"Variant {index}"
        variants.append(
            {
                "id": variant_id,
                "name": name,
                "description": _clean_text(raw_item.get("description") or "", 2000),
                "notes": _clean_text(raw_item.get("notes") or "", 2000),
                "html": html,
                "revision": 1,
                "created_at": _now_iso(),
                "updated_at": _now_iso(),
            }
        )
    return variants


class DesignReviewStore:
    """File-backed local store for design review sessions."""

    def __init__(
        self,
        root: Optional[Path | str] = None,
        config: Optional[Dict[str, Any]] = None,
    ):
        cfg = config if isinstance(config, dict) else {}
        review_cfg = cfg.get("design_review") if isinstance(cfg.get("design_review"), dict) else {}
        configured = str(review_cfg.get("dir") or "").strip()
        if root is not None:
            base = Path(root)
        elif configured:
            base = Path(os.path.expanduser(configured))
        else:
            base = DEFAULT_DIR
        if not base.is_absolute():
            base = Path.cwd() / base
        self.root = base.resolve()

    def _session_dir(self, session_id: str) -> Path:
        sid = _validate_session_id(session_id)
        path = (self.root / sid).resolve()
        try:
            path.relative_to(self.root)
        except ValueError as exc:
            raise DesignReviewError("session path escapes storage root") from exc
        return path

    def _session_path(self, session_id: str) -> Path:
        return self._session_dir(session_id) / "session.json"

    def _save(self, session: Dict[str, Any]) -> Dict[str, Any]:
        session["updated_at"] = _now_iso()
        path = self._session_path(str(session["id"]))
        payload = json.dumps(session, indent=2, ensure_ascii=False) + "\n"
        _write_atomic(path, payload)
        return session

    def create(
        self,
        title: str,
        brief: str = "",
        variants: Any = None,
        *,
        context: str = "",
        session_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        normalized = _normalize_variants(variants)
        clean_title = _clean_text(title, 160) or "Design review"
        clean_brief = _clean_text(brief, MAX_TEXT_CHARS)
        clean_context = _clean_text(context, 4000)
        sid = _validate_session_id(session_id) if session_id else self._new_id()
        directory = self._session_dir(sid)
        if (directory / "session.json").exists():
            raise DesignReviewError(f"review session already exists: {sid}")
        now = _now_iso()
        session = {
            "version": 1,
            "id": sid,
            "title": clean_title,
            "brief": clean_brief,
            "context": clean_context,
            "status": "open",
            "created_at": now,
            "updated_at": now,
            "selected_variant": "",
            "variants": normalized,
            "comments": [],
            "history": [
                {
                    "kind": "created",
                    "at": now,
                    "actor": "agent",
                    "detail": f"{len(normalized)} variants",
                }
            ],
            "decision_file": "",
        }
        directory.mkdir(parents=True, exist_ok=True)
        self._save(session)
        if clean_brief:
            _write_atomic(directory / "brief.md", f"# {clean_title}\n\n{clean_brief}\n")
        return session

    def _new_id(self) -> str:
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        candidate = f"dr-{stamp}-{uuid.uuid4().hex[:4]}"
        guard = 0
        while (self.root / candidate).exists() and guard < 50:
            candidate = f"dr-{stamp}-{uuid.uuid4().hex[:4]}"
            guard += 1
        return candidate

    def load(self, session_id: str) -> Optional[Dict[str, Any]]:
        path = self._session_path(session_id)
        if not path.is_file():
            return None
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise DesignReviewError(f"review session is not readable: {exc}") from exc
        if not isinstance(data, dict):
            raise DesignReviewError("review session is invalid")
        return data

    def require(self, session_id: str) -> Dict[str, Any]:
        session = self.load(session_id)
        if session is None:
            raise DesignReviewError(f"design review not found: {session_id}")
        return session

    def list(self, limit: int = 30) -> List[Dict[str, Any]]:
        try:
            limit = max(1, min(200, int(limit)))
        except (TypeError, ValueError):
            limit = 30
        if not self.root.is_dir():
            return []
        rows: List[Dict[str, Any]] = []
        for directory in self.root.iterdir():
            if not directory.is_dir():
                continue
            path = directory / "session.json"
            if not path.is_file():
                continue
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                continue
            if not isinstance(data, dict) or not data.get("id"):
                continue
            rows.append(
                {
                    "id": str(data["id"]),
                    "title": str(data.get("title") or ""),
                    "status": str(data.get("status") or "open"),
                    "created_at": str(data.get("created_at") or ""),
                    "updated_at": str(data.get("updated_at") or ""),
                    "variants": len(data.get("variants") or []),
                    "comments": len(data.get("comments") or []),
                    "selected_variant": str(data.get("selected_variant") or ""),
                }
            )
        rows.sort(key=lambda row: row.get("updated_at") or row.get("created_at") or "", reverse=True)
        return rows[:limit]

    @staticmethod
    def _find_variant(session: Dict[str, Any], variant_id: str) -> Dict[str, Any]:
        vid = _validate_variant_id(variant_id)
        for variant in session.get("variants") or []:
            if variant.get("id") == vid:
                return variant
        raise DesignReviewError(f"variant not found: {variant_id}")

    @staticmethod
    def _ensure_open(session: Dict[str, Any]) -> None:
        if str(session.get("status") or "open") != "open":
            raise DesignReviewError("review already approved; create a new session for changes")

    def add_comment(
        self,
        session_id: str,
        variant_id: str,
        text: str,
        *,
        author: str = "user",
    ) -> Dict[str, Any]:
        session = self.require(session_id)
        self._ensure_open(session)
        self._find_variant(session, variant_id)
        clean = _clean_text(text, MAX_TEXT_CHARS)
        if not clean:
            raise DesignReviewError("comment text is required")
        comments = session.setdefault("comments", [])
        comment = {
            "id": f"c{len(comments) + 1}",
            "variant_id": _validate_variant_id(variant_id),
            "author": _clean_text(author, 80) or "user",
            "text": clean,
            "created_at": _now_iso(),
        }
        comments.append(comment)
        session.setdefault("history", []).append(
            {
                "kind": "comment",
                "at": comment["created_at"],
                "actor": comment["author"],
                "detail": f"{comment['variant_id']}: {clean[:120]}",
            }
        )
        self._save(session)
        return comment

    def edit_variant(
        self,
        session_id: str,
        variant_id: str,
        *,
        html: Optional[str] = None,
        name: Optional[str] = None,
        description: Optional[str] = None,
        notes: Optional[str] = None,
        actor: str = "user",
    ) -> Dict[str, Any]:
        session = self.require(session_id)
        self._ensure_open(session)
        variant = self._find_variant(session, variant_id)
        changed: List[str] = []
        if html is not None:
            html_text = str(html)
            if not html_text.strip():
                raise DesignReviewError("variant html cannot be empty")
            if len(html_text.encode("utf-8")) > MAX_HTML_BYTES:
                raise DesignReviewError(
                    f"variant html is too large (max {MAX_HTML_BYTES} bytes)"
                )
            if html_text != variant.get("html"):
                variant["html"] = html_text
                changed.append("html")
        if name is not None:
            clean_name = _clean_text(name, 120)
            if not clean_name:
                raise DesignReviewError("variant name cannot be empty")
            if clean_name != variant.get("name"):
                variant["name"] = clean_name
                changed.append("name")
        if description is not None:
            clean_description = _clean_text(description, 2000)
            if clean_description != variant.get("description"):
                variant["description"] = clean_description
                changed.append("description")
        if notes is not None:
            clean_notes = _clean_text(notes, 2000)
            if clean_notes != variant.get("notes"):
                variant["notes"] = clean_notes
                changed.append("notes")
        if not changed:
            return variant
        now = _now_iso()
        variant["revision"] = int(variant.get("revision") or 1) + 1
        variant["updated_at"] = now
        session.setdefault("history", []).append(
            {
                "kind": "edit",
                "at": now,
                "actor": _clean_text(actor, 80) or "user",
                "detail": f"{variant['id']}: {','.join(changed)}",
            }
        )
        self._save(session)
        return variant

    def approve(
        self,
        session_id: str,
        variant_id: str,
        *,
        notes: str = "",
        approved_by: str = "user",
    ) -> Dict[str, Any]:
        session = self.require(session_id)
        self._ensure_open(session)
        variant = self._find_variant(session, variant_id)
        now = _now_iso()
        clean_notes = _clean_text(notes, MAX_TEXT_CHARS)
        html = str(variant.get("html") or "")
        decision = {
            "version": 1,
            "session_id": session["id"],
            "title": session.get("title") or "",
            "brief": session.get("brief") or "",
            "context": session.get("context") or "",
            "selected_variant": variant["id"],
            "selected": {
                "id": variant["id"],
                "name": variant.get("name") or variant["id"],
                "description": variant.get("description") or "",
                "notes": variant.get("notes") or "",
                "html": html,
                "html_sha256": hashlib.sha256(html.encode("utf-8")).hexdigest(),
                "revision": int(variant.get("revision") or 1),
            },
            "notes": clean_notes,
            "comments": list(session.get("comments") or []),
            "approved_at": now,
            "approved_by": _clean_text(approved_by, 80) or "user",
        }
        session["status"] = "approved"
        session["selected_variant"] = variant["id"]
        session["approved_at"] = now
        session["decision_file"] = "decision.json"
        session.setdefault("history", []).append(
            {
                "kind": "approved",
                "at": now,
                "actor": decision["approved_by"],
                "detail": variant["id"],
            }
        )
        directory = self._session_dir(session["id"])
        _write_atomic(
            directory / "decision.json",
            json.dumps(decision, indent=2, ensure_ascii=False) + "\n",
        )
        self._save(session)
        return decision

    def decision(self, session_id: str) -> Optional[Dict[str, Any]]:
        directory = self._session_dir(session_id)
        path = directory / "decision.json"
        if not path.is_file():
            return None
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise DesignReviewError(f"decision file is not readable: {exc}") from exc
        return data if isinstance(data, dict) else None


# -- HTML rendering ------------------------------------------------------

def _page_shell(title: str, body: str) -> str:
    safe_title = html_lib.escape(title, quote=True)
    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="referrer" content="no-referrer">
<title>{safe_title}</title>
<style>
:root {{
  color-scheme: dark;
  --bg: #0c0c0e; --panel: #18181a; --panel-solid: #1c1c1e;
  --border: rgba(255,255,255,0.09); --border-strong: rgba(255,255,255,0.18);
  --text: #f5f5f7; --text-soft: #d1d1d6; --muted: #98989d; --dim: #636366;
  --accent: #0a84ff; --accent-bright: #409cff; --amber: #ff9f0a;
  --red: #ff453a; --success: #30d158;
  --font-display: -apple-system, BlinkMacSystemFont, "SF Pro Text",
    "Segoe UI Variable Text", "Segoe UI", Inter, system-ui, sans-serif;
  --font-mono: "SF Mono", "JetBrains Mono", "Cascadia Mono", Consolas, monospace;
}}
* {{ box-sizing: border-box; }}
body {{
  margin: 0; background: var(--bg); color: var(--text);
  font-family: var(--font-display); font-size: 14px; line-height: 1.45;
  letter-spacing: -0.005em;
}}
a {{ color: var(--accent-bright); }}
header {{
  padding: 18px 22px; border-bottom: 1px solid var(--border);
  background: #0f0f11; display: flex; flex-wrap: wrap; gap: 12px;
  align-items: center; justify-content: space-between;
}}
h1 {{ margin: 0; font-size: 17px; font-weight: 700; letter-spacing: -0.02em; }}
h2 {{ margin: 0 0 8px; font-size: 15px; font-weight: 600; }}
h3 {{ margin: 0; font-size: 14px; font-weight: 600; }}
main {{ max-width: 1280px; margin: 0 auto; padding: 18px 22px 48px; }}
.muted {{ color: var(--muted); font-size: 12px; }}
.meta {{ color: var(--dim); font-size: 11px; }}
.badge {{
  display: inline-flex; padding: 3px 9px; border-radius: 999px;
  background: rgba(255,255,255,0.06); color: var(--text-soft); font-size: 11px;
  font-weight: 600;
}}
.badge.approved {{ background: rgba(48,209,88,0.14); color: #8ce99a; }}
.badge.open {{ background: rgba(10,132,255,0.18); color: #8ec5ff; }}
.brief {{
  margin: 14px 0 18px; padding: 12px 14px; border: 1px solid var(--border);
  border-radius: 12px; background: rgba(255,255,255,0.035); white-space: pre-wrap;
}}
.grid {{ display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 16px; }}
@media (max-width: 900px) {{ .grid {{ grid-template-columns: 1fr; }} }}
.card {{
  border: 1px solid var(--border); border-radius: 16px; background: var(--panel);
  padding: 14px; display: flex; flex-direction: column; gap: 10px;
}}
.preview {{
  width: 100%; height: 420px; border: 1px solid var(--border-strong);
  border-radius: 12px; background: #0f0f11;
}}
textarea, input[type="text"] {{
  width: 100%; background: rgba(255,255,255,0.06);
  border: 1px solid var(--border); border-radius: 10px; color: var(--text);
  padding: 8px 10px; font-family: var(--font-display); font-size: 13px;
}}
textarea {{ min-height: 72px; resize: vertical; }}
.code {{
  font-family: var(--font-mono); font-size: 12px; min-height: 150px;
}}
button {{
  border: none; border-radius: 10px; background: var(--accent); color: #fff;
  font-family: var(--font-display); font-size: 12.5px; font-weight: 600;
  padding: 8px 14px; cursor: pointer;
}}
button.ghost {{ background: rgba(255,255,255,0.06); color: var(--text-soft); }}
button:hover {{ filter: brightness(1.08); }}
form {{ display: flex; flex-direction: column; gap: 8px; margin: 0; }}
.comment {{
  padding: 8px 10px; border-radius: 10px; background: rgba(255,255,255,0.04);
  border: 1px solid var(--border); white-space: pre-wrap;
}}
.comment-by {{ color: var(--muted); font-size: 11px; margin-bottom: 3px; }}
details summary {{ cursor: pointer; color: var(--text-soft); font-size: 12.5px; }}
.approve {{
  margin-top: 20px; padding: 16px; border-radius: 16px;
  border: 1px solid var(--border-strong); background: var(--panel);
}}
.choice {{ display: flex; gap: 8px; align-items: center; margin: 6px 0; }}
.error {{
  color: #ffb3ac; background: rgba(255,69,58,0.12);
  border: 1px solid rgba(255,69,58,0.28); border-radius: 10px; padding: 8px 10px;
}}
pre {{ white-space: pre-wrap; word-break: break-word; }}
</style>
</head>
<body>{body}</body>
</html>
"""


def _variant_comments(session: Dict[str, Any], variant_id: str) -> List[Dict[str, Any]]:
    return [
        comment
        for comment in session.get("comments") or []
        if comment.get("variant_id") == variant_id
    ]


def render_review_page(
    session: Dict[str, Any],
    token: str,
    *,
    error: str = "",
) -> str:
    """Render one review page with sandboxed iframes and plain HTML forms."""
    sid = html_lib.escape(str(session["id"]), quote=True)
    token_q = html_lib.escape(token, quote=True)
    approved = str(session.get("status") or "open") == "approved"
    status = "approved" if approved else "open"
    title = html_lib.escape(str(session.get("title") or "Design review"), quote=True)
    base_q = f"token={quote(token)}&session={quote(str(session['id']))}"
    parts: List[str] = [
        "<header>",
        f"<div><h1>{title}</h1>"
        f'<div class="meta">Session {sid} &middot; {html_lib.escape(str(session.get("created_at") or ""))}</div></div>',
        f'<div><span class="badge {status}">{status}</span> '
        f'<a href="/decision/{sid}?token={token_q}">decision.json</a> '
        f'<a href="/?token={token_q}">all reviews</a></div>',
        "</header>",
        "<main>",
    ]
    if error:
        parts.append(f'<p class="error">{html_lib.escape(error)}</p>')
    if session.get("brief"):
        parts.append(
            '<div class="brief">'
            + html_lib.escape(str(session.get("brief")))
            + "</div>"
        )
    if approved:
        decision = session.get("decision") if isinstance(session.get("decision"), dict) else {}
        selected = str(session.get("selected_variant") or "")
        note_text = str(decision.get("notes") or session.get("approved_notes") or "")
        parts.append(
            '<div class="brief"><strong>Approved:</strong> '
            + html_lib.escape(selected)
            + f" at {html_lib.escape(str(session.get('approved_at') or ''))}"
            + (f"<br>Notes: {html_lib.escape(note_text)}" if note_text else "")
            + "<br>This decision is final. Create a new session for further changes.</div>"
        )
    parts.append('<div class="grid">')
    for variant in session.get("variants") or []:
        vid = str(variant.get("id") or "")
        safe_vid = html_lib.escape(vid, quote=True)
        name = html_lib.escape(str(variant.get("name") or vid))
        description = html_lib.escape(str(variant.get("description") or ""))
        preview_url = (
            f"/preview/{sid}/{safe_vid}?token={token_q}"
        )
        parts.append('<section class="card">')
        parts.append(f"<h2>{name}</h2>")
        if description:
            parts.append(f'<div class="muted">{description}</div>')
        parts.append(
            f'<iframe class="preview" sandbox="" referrerpolicy="no-referrer" '
            f'title="{name} preview" src="{html_lib.escape(preview_url, quote=True)}"></iframe>'
        )
        parts.append(
            f'<div class="meta">id {safe_vid} &middot; revision {int(variant.get("revision") or 1)}</div>'
        )
        if variant.get("notes"):
            parts.append(
                f'<div class="muted">Notes: {html_lib.escape(str(variant.get("notes")))}</div>'
            )
        comments = _variant_comments(session, vid)
        for comment in comments:
            parts.append(
                '<div class="comment"><div class="comment-by">'
                + html_lib.escape(str(comment.get("author") or "user"))
                + " &middot; "
                + html_lib.escape(str(comment.get("created_at") or ""))
                + "</div>"
                + html_lib.escape(str(comment.get("text") or ""))
                + "</div>"
            )
        if not approved:
            parts.append(
                '<form method="post" action="/action">'
                f'<input type="hidden" name="token" value="{token_q}">'
                f'<input type="hidden" name="session" value="{sid}">'
                f'<input type="hidden" name="variant" value="{safe_vid}">'
                '<input type="hidden" name="action" value="comment">'
                '<textarea name="text" required placeholder="Pin a comment on this variant"></textarea>'
                '<button class="ghost" type="submit">Post comment</button>'
                "</form>"
            )
            parts.append("<details><summary>Edit variant copy / HTML</summary>")
            parts.append(
                '<form method="post" action="/action">'
                f'<input type="hidden" name="token" value="{token_q}">'
                f'<input type="hidden" name="session" value="{sid}">'
                f'<input type="hidden" name="variant" value="{safe_vid}">'
                '<input type="hidden" name="action" value="edit">'
                f'<label class="muted">Name<input type="text" name="name" value="{name}"></label>'
                '<label class="muted">Description'
                f'<textarea name="description">{description}</textarea></label>'
                '<label class="muted">Notes'
                f'<textarea name="notes">{html_lib.escape(str(variant.get("notes") or ""))}</textarea></label>'
                '<label class="muted">HTML (sandboxed; scripts and network are blocked)'
                f'<textarea class="code" name="html">{html_lib.escape(str(variant.get("html") or ""))}</textarea></label>'
                '<button class="ghost" type="submit">Save edit</button>'
                "</form></details>"
            )
        parts.append("</section>")
    parts.append("</div>")
    if not approved:
        parts.append('<section class="approve">')
        parts.append("<h2>Choose and approve</h2>")
        parts.append(
            '<p class="muted">Approve only after comparing the variants. '
            "Approval writes <code>decision.json</code> and locks edits.</p>"
        )
        parts.append(
            '<form method="post" action="/action">'
            f'<input type="hidden" name="token" value="{token_q}">'
            f'<input type="hidden" name="session" value="{sid}">'
            '<input type="hidden" name="action" value="approve">'
        )
        for variant in session.get("variants") or []:
            vid = html_lib.escape(str(variant.get("id") or ""), quote=True)
            name = html_lib.escape(str(variant.get("name") or variant.get("id")))
            checked = " checked" if vid == session.get("selected_variant") else ""
            parts.append(
                f'<label class="choice"><input type="radio" name="variant" value="{vid}" '
                f'required{checked}> {name}</label>'
            )
        parts.append(
            '<textarea name="notes" placeholder="Approval notes or follow-up instructions"></textarea>'
            '<button type="submit">Approve selected variant</button>'
            "</form></section>"
        )
    parts.append(
        '<p class="meta">Loopback only &middot; token protected &middot; previews are '
        "sandboxed (no scripts, no same-origin, CSP default-src none) &middot; nothing is uploaded.</p>"
    )
    parts.append("</main>")
    return _page_shell(f"Design review: {session.get('title') or ''}", "\n".join(parts))


def render_review_list(store: DesignReviewStore, token: str) -> str:
    token_q = html_lib.escape(token, quote=True)
    rows = store.list(limit=100)
    parts = [
        "<header><div><h1>GRID Design Reviews</h1>"
        '<div class="meta">Loopback only &middot; token protected &middot; local files under refs/design_reviews/</div></div></header>',
        "<main>",
    ]
    if not rows:
        parts.append('<p class="muted">No design review sessions yet. Create one with <code>grid_design_review.py create</code>.</p>')
    else:
        parts.append('<div style="display:flex;flex-direction:column;gap:10px">')
        for row in rows:
            sid = html_lib.escape(row["id"], quote=True)
            href = f"/?token={token_q}&amp;session={sid}"
            parts.append(
                '<div class="card" style="padding:12px">'
                f'<h2><a href="{href}">{html_lib.escape(row["title"])}</a></h2>'
                f'<span class="badge {html_lib.escape(row["status"])}">{html_lib.escape(row["status"])}</span> '
                f'<span class="meta">{sid} &middot; {row["variants"]} variants &middot; '
                f'{row["comments"]} comments &middot; {html_lib.escape(row["created_at"])}</span>'
                "</div>"
            )
        parts.append("</div>")
    parts.append("</main>")
    return _page_shell("GRID Design Reviews", "\n".join(parts))


# -- loopback review server ---------------------------------------------

class DesignReviewServer:
    """Token-protected local HTTP server for reviewing one design session."""

    def __init__(
        self,
        store: Optional[DesignReviewStore] = None,
        session_id: Optional[str] = None,
        *,
        host: str = "127.0.0.1",
        port: int = 0,
        token: Optional[str] = None,
    ):
        if str(host).strip().lower() not in LOOPBACK_HOSTS:
            raise DesignReviewError("design review server must bind to a loopback host")
        self.store = store or DesignReviewStore()
        self.session_id = (
            _validate_session_id(session_id) if session_id else ""
        )
        if self.session_id:
            self.store.require(self.session_id)
        self.host = str(host)
        self.port = int(port)
        self.token = token or secrets.token_urlsafe(24)
        self._httpd: Optional[ThreadingHTTPServer] = None
        self._thread: Optional[threading.Thread] = None

    @property
    def bound_port(self) -> int:
        if self._httpd is None:
            raise DesignReviewError("server is not running")
        return int(self._httpd.server_address[1])

    def url_for(self, session_id: Optional[str] = None) -> str:
        sid = session_id or self.session_id
        base = f"http://{self.host}:{self.bound_port}/?token={quote(self.token)}"
        return base + (f"&session={quote(sid)}" if sid else "")

    def _make_handler(self):
        outer = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"
            server_version = "GRIDDesignReview/1.0"

            def log_message(self, fmt, *args):
                return

            def _send_html(self, status: int, body: str, csp: str = REVIEW_PAGE_CSP):
                raw = body.encode("utf-8")
                self.send_response(status)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Security-Policy", csp)
                self.send_header("X-Content-Type-Options", "nosniff")
                self.send_header("Referrer-Policy", "no-referrer")
                self.send_header("Cache-Control", "no-store")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                try:
                    self.wfile.write(raw)
                except OSError:
                    pass

            def _send_json(self, status: int, payload: Dict[str, Any]):
                raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
                self.send_response(status)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("X-Content-Type-Options", "nosniff")
                self.send_header("Referrer-Policy", "no-referrer")
                self.send_header("Cache-Control", "no-store")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                try:
                    self.wfile.write(raw)
                except OSError:
                    pass

            def _authorized(self, query: Dict[str, List[str]], form_token: str = "") -> bool:
                candidates = [form_token, str(query.get("token", [""])[0])]
                auth = str(self.headers.get("Authorization") or "").strip()
                if auth.lower().startswith("bearer "):
                    candidates.append(auth[7:].strip())
                return any(
                    candidate and hmac.compare_digest(str(candidate), outer.token)
                    for candidate in candidates
                )

            def _default_session(self, query: Dict[str, List[str]]) -> str:
                return str(query.get("session", [""])[0]) or outer.session_id

            def do_GET(self):
                parsed = urlparse(self.path)
                query = parse_qs(parsed.query)
                if not self._authorized(query):
                    self._send_json(401, {"ok": False, "error": "unauthorized"})
                    return
                path = parsed.path.rstrip("/") or "/"
                if path == "/":
                    sid = self._default_session(query)
                    if not sid:
                        self._send_html(200, render_review_list(outer.store, outer.token))
                        return
                    session = outer.store.load(sid)
                    if session is None:
                        self._send_html(404, _page_shell("Not found", "<main><p>Review session not found.</p></main>"))
                        return
                    decision = outer.store.decision(sid)
                    if decision is not None:
                        session = dict(session)
                        session["decision"] = decision
                    self._send_html(200, render_review_page(session, outer.token))
                    return
                if path.startswith("/preview/"):
                    parts = path.split("/")
                    if len(parts) != 4:
                        self._send_html(404, "Not found")
                        return
                    sid, vid = parts[2], parts[3]
                    try:
                        session = outer.store.require(sid)
                        variant = outer.store._find_variant(session, vid)
                    except DesignReviewError:
                        self._send_html(404, "Not found")
                        return
                    self._send_html(200, str(variant.get("html") or ""), csp=PREVIEW_CSP)
                    return
                if path.startswith("/decision/"):
                    sid = path[len("/decision/"):]
                    try:
                        decision = outer.store.decision(sid)
                    except DesignReviewError as exc:
                        self._send_json(400, {"ok": False, "error": str(exc)})
                        return
                    if decision is None:
                        self._send_json(404, {"ok": False, "error": "not approved yet"})
                        return
                    self._send_json(200, decision)
                    return
                self._send_json(404, {"ok": False, "error": "not found"})

            def do_POST(self):
                parsed = urlparse(self.path)
                query = parse_qs(parsed.query)
                if parsed.path.rstrip("/") != "/action":
                    self._send_json(404, {"ok": False, "error": "not found"})
                    return
                length = int(self.headers.get("Content-Length") or 0)
                if length < 0 or length > 1_500_000:
                    self._send_json(413, {"ok": False, "error": "request too large"})
                    return
                raw = self.rfile.read(length) if length else b""
                try:
                    form = {
                        key: values[-1]
                        for key, values in parse_qs(raw.decode("utf-8"), keep_blank_values=True).items()
                        if values
                    }
                except UnicodeDecodeError:
                    form = {}
                if not self._authorized(query, form.get("token", "")):
                    self._send_json(401, {"ok": False, "error": "unauthorized"})
                    return
                sid = str(form.get("session") or outer.session_id)
                action = str(form.get("action") or "")
                variant = str(form.get("variant") or "")
                try:
                    if action == "comment":
                        outer.store.add_comment(sid, variant, form.get("text", ""), author="user")
                    elif action == "edit":
                        outer.store.edit_variant(
                            sid,
                            variant,
                            html=form.get("html"),
                            name=form.get("name"),
                            description=form.get("description"),
                            notes=form.get("notes"),
                            actor="user",
                        )
                    elif action == "approve":
                        outer.store.approve(
                            sid,
                            variant,
                            notes=form.get("notes", ""),
                            approved_by="user",
                        )
                    else:
                        raise DesignReviewError(f"unknown action: {action}")
                except DesignReviewError as exc:
                    session = outer.store.load(sid)
                    if session is None:
                        self._send_html(404, _page_shell("Not found", "<main><p>Review session not found.</p></main>"))
                        return
                    decision = outer.store.decision(sid)
                    if decision is not None:
                        session = dict(session)
                        session["decision"] = decision
                    self._send_html(
                        400,
                        render_review_page(session, outer.token, error=str(exc)),
                    )
                    return
                location = f"/?token={quote(outer.token)}&session={quote(sid)}"
                self.send_response(303)
                self.send_header("Location", location)
                self.send_header("Content-Length", "0")
                self.end_headers()

        return Handler

    def start(self) -> "DesignReviewServer":
        if self._httpd is not None:
            return self
        self._httpd = ThreadingHTTPServer((self.host, self.port), self._make_handler())
        self._httpd.daemon_threads = True
        self._thread = threading.Thread(target=self._httpd.serve_forever, daemon=True)
        self._thread.start()
        return self

    def serve_forever(self) -> None:
        self.start()
        try:
            while True:
                time.sleep(0.25)
        except KeyboardInterrupt:
            pass
        finally:
            self.stop()

    def stop(self) -> None:
        httpd, self._httpd = self._httpd, None
        if httpd is not None:
            try:
                httpd.shutdown()
            except Exception as exc:
                note_swallowed(exc)
            try:
                httpd.server_close()
            except Exception as exc:
                note_swallowed(exc)
        thread, self._thread = self._thread, None
        if thread is not None:
            thread.join(timeout=5)
