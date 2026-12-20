"""SQLite FTS5 full-text index over GRID conversation transcripts.

Indexes past user/assistant turns from the local terminal/TUI transcript
(``memory.md``) and from host API threads so memory recall can reach what was
actually said in earlier sessions. Uses stdlib ``sqlite3`` FTS5 only and lives
under ``refs/transcript_index.db`` beside the refs index; no server or extra
dependency is required.
"""

from __future__ import annotations

import os
import re
import sqlite3
import time
from contextlib import closing
from typing import Any, Dict, Iterable, List, Optional


def _fts_query(query: str) -> str:
    terms = re.findall(r"[A-Za-z0-9_]{2,}", str(query or "").lower())
    return " OR ".join(f'"{term}"' for term in terms[:12])


def _clean_turn_text(text: Any, limit: int = 4000) -> str:
    value = str(text or "").strip()
    if not value:
        return ""
    return value[:limit]


class TranscriptIndex:
    """FTS5 index over conversation turns and per-session summaries."""

    def __init__(self, refs_dir: str = "refs"):
        self.refs_dir = str(refs_dir)
        try:
            os.makedirs(self.refs_dir, exist_ok=True)
        except OSError:
            pass
        self.db_path = os.path.join(self.refs_dir, "transcript_index.db")
        self._fts = False
        self._ensure_schema()

    # -- storage ---------------------------------------------------------
    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path, timeout=10)
        conn.execute("PRAGMA journal_mode=WAL")
        return conn

    def _ensure_schema(self) -> None:
        try:
            with closing(self._connect()) as conn, conn:
                conn.execute(
                    "CREATE TABLE IF NOT EXISTS transcript_sessions ("
                    "session_id TEXT PRIMARY KEY, source TEXT, "
                    "updated_at REAL, turns INTEGER DEFAULT 0, "
                    "summary TEXT DEFAULT '', project TEXT DEFAULT '')"
                )
                try:
                    conn.execute(
                        "ALTER TABLE transcript_sessions "
                        "ADD COLUMN project TEXT DEFAULT ''"
                    )
                except sqlite3.Error:
                    pass
                conn.execute(
                    "CREATE VIRTUAL TABLE IF NOT EXISTS transcript_turns USING fts5("
                    "session_id UNINDEXED, turn_no UNINDEXED, role UNINDEXED, body)"
                )
                self._fts = True
        except sqlite3.Error:
            self._fts = False

    def _touch_session(
        self,
        conn: sqlite3.Connection,
        session_id: str,
        source: str,
        project: str = "",
    ) -> None:
        project = str(project or "").strip()[:80]
        row = conn.execute(
            "SELECT turns FROM transcript_sessions WHERE session_id = ?",
            (session_id,),
        ).fetchone()
        if row is None:
            conn.execute(
                "INSERT INTO transcript_sessions "
                "(session_id, source, updated_at, turns, summary, project) "
                "VALUES (?, ?, ?, 0, '', ?)",
                (session_id, source, time.time(), project),
            )
        else:
            if project:
                conn.execute(
                    "UPDATE transcript_sessions SET source = ?, updated_at = ?, "
                    "project = ? WHERE session_id = ?",
                    (source, time.time(), project, session_id),
                )
            else:
                conn.execute(
                    "UPDATE transcript_sessions SET source = ?, updated_at = ? "
                    "WHERE session_id = ?",
                    (source, time.time(), session_id),
                )

    def _refresh_turn_count(self, conn: sqlite3.Connection, session_id: str) -> int:
        row = conn.execute(
            "SELECT COUNT(*) FROM transcript_turns "
            "WHERE session_id = ? AND role != 'summary'",
            (session_id,),
        ).fetchone()
        count = int(row[0] if row else 0)
        conn.execute(
            "UPDATE transcript_sessions SET turns = ?, updated_at = ? "
            "WHERE session_id = ?",
            (count, time.time(), session_id),
        )
        return count

    # -- indexing --------------------------------------------------------
    def index_turns(
        self,
        session_id: str,
        turns: Iterable[Any],
        source: str = "chat",
        replace: bool = True,
        project: str = "",
    ) -> int:
        """Index an ordered list of turns for one session.

        ``turns`` entries may be dicts with ``role``/``content`` (message dicts)
        or ``(role, text)`` tuples. When ``replace`` is true existing rows for
        the session (except summaries) are replaced; summaries are kept.
        """
        session_id = str(session_id or "local").strip()[:80] or "local"
        rows: List[tuple] = []
        for index, item in enumerate(turns or []):
            role, text = "", ""
            if isinstance(item, dict):
                role = str(item.get("role") or "user")
                text = _clean_turn_text(item.get("content") or item.get("text"))
            elif isinstance(item, (tuple, list)) and len(item) >= 2:
                role = str(item[0] or "user")
                text = _clean_turn_text(item[1])
            if not text:
                continue
            rows.append((session_id, index, role[:24], text))
        if not self._fts:
            return 0
        try:
            with closing(self._connect()) as conn, conn:
                self._touch_session(conn, session_id, source, project=project)
                if replace:
                    conn.execute(
                        "DELETE FROM transcript_turns "
                        "WHERE session_id = ? AND role != 'summary'",
                        (session_id,),
                    )
                    start_no = 0
                else:
                    existing = conn.execute(
                        "SELECT COALESCE(MAX(turn_no), -1) FROM transcript_turns "
                        "WHERE session_id = ? AND role != 'summary'",
                        (session_id,),
                    ).fetchone()
                    start_no = int(existing[0]) + 1 if existing and existing[0] is not None else 0
                if rows:
                    insert_rows = []
                    for offset, row in enumerate(rows):
                        turn_no = row[1] if replace else start_no + offset
                        insert_rows.append((row[0], turn_no, row[2], row[3]))
                    conn.executemany(
                        "INSERT INTO transcript_turns "
                        "(session_id, turn_no, role, body) VALUES (?, ?, ?, ?)",
                        insert_rows,
                    )
                self._refresh_turn_count(conn, session_id)
            return len(rows)
        except sqlite3.Error:
            return 0

    def index_history(
        self,
        history: Iterable[Dict[str, Any]],
        session_id: str = "local",
        source: str = "terminal",
        project: str = "",
    ) -> int:
        """Replace a session with the given message history (e.g. memory.md)."""
        return self.index_turns(
            session_id,
            history or [],
            source=source,
            replace=True,
            project=project,
        )

    def append_pair(
        self,
        session_id: str,
        user_text: str,
        assistant_text: str,
        source: str = "chat",
        project: str = "",
    ) -> int:
        """Append one user/assistant exchange to a session without rewriting it."""
        return self.index_turns(
            session_id,
            [("user", user_text), ("assistant", assistant_text)],
            source=source,
            replace=False,
            project=project,
        )

    def store_summary(
        self,
        session_id: str,
        summary: str,
        source: str = "summary",
        project: str = "",
    ) -> bool:
        """Store an LLM summary row for a session (replacing any previous one)."""
        session_id = str(session_id or "local").strip()[:80] or "local"
        text = _clean_turn_text(summary, 6000)
        if not text or not self._fts:
            return False
        try:
            with closing(self._connect()) as conn, conn:
                self._touch_session(conn, session_id, source, project=project)
                conn.execute(
                    "DELETE FROM transcript_turns "
                    "WHERE session_id = ? AND role = 'summary'",
                    (session_id,),
                )
                conn.execute(
                    "INSERT INTO transcript_turns "
                    "(session_id, turn_no, role, body) VALUES (?, -1, 'summary', ?)",
                    (session_id, text),
                )
                conn.execute(
                    "UPDATE transcript_sessions SET summary = ?, updated_at = ? "
                    "WHERE session_id = ?",
                    (text, time.time(), session_id),
                )
            return True
        except sqlite3.Error:
            return False

    # -- reading ---------------------------------------------------------
    def search(
        self, query: str, limit: int = 5, *, project: str = ""
    ) -> List[Dict[str, Any]]:
        query = str(query or "").strip()
        if not query or not self._fts:
            return []
        project = str(project or "").strip()[:80]
        fts = _fts_query(query)
        if not fts:
            return []
        try:
            with closing(self._connect()) as conn:
                rows = conn.execute(
                    "SELECT session_id, turn_no, role, "
                    "snippet(transcript_turns, 3, '[', ']', '…', 12), "
                    "bm25(transcript_turns) "
                    "FROM transcript_turns WHERE transcript_turns MATCH ? "
                    "ORDER BY bm25(transcript_turns) LIMIT ?",
                    (fts, max(limit * 6, 24)),
                ).fetchall()
        except sqlite3.Error:
            rows = []
        if not rows:
            terms = [
                term
                for term in re.findall(r"[A-Za-z0-9_]{2,}", query.lower())
            ][:8]
            if not terms:
                return []
            try:
                with closing(self._connect()) as conn:
                    where = " OR ".join("body LIKE ?" for _ in terms)
                    rows = conn.execute(
                        "SELECT session_id, turn_no, role, "
                        "substr(body, 1, 280), 0.0 FROM transcript_turns "
                        f"WHERE {where} LIMIT ?",
                        [f"%{term}%" for term in terms] + [max(limit * 4, 12)],
                    ).fetchall()
            except sqlite3.Error:
                rows = []
        session_projects: Dict[str, str] = {}
        if project and rows:
            session_ids = sorted({str(row[0] or "local") for row in rows})
            placeholders = ",".join("?" for _ in session_ids)
            try:
                with closing(self._connect()) as conn:
                    session_projects = {
                        str(session_id): str(session_project or "")
                        for session_id, session_project in conn.execute(
                            "SELECT session_id, project FROM transcript_sessions "
                            f"WHERE session_id IN ({placeholders})",
                            session_ids,
                        ).fetchall()
                    }
            except sqlite3.Error:
                session_projects = {}
        results: List[Dict[str, Any]] = []
        seen_bodies = set()
        for session_id, turn_no, role, snippet, rank in rows:
            sid = str(session_id or "local")
            session_project = session_projects.get(sid, "")
            if project and session_project and session_project != project:
                continue
            key = re.sub(r"\s+", " ", str(snippet or "")).strip().lower()
            if not key or key in seen_bodies:
                continue
            seen_bodies.add(key)
            try:
                turn_value = int(turn_no)
            except (TypeError, ValueError):
                turn_value = -1
            results.append({
                "session_id": sid,
                "turn_no": turn_value,
                "role": str(role or "turn"),
                "snippet": str(snippet or ""),
                "rank": float(rank or 0.0),
            })
            if len(results) >= limit:
                break
        return results

    def session_turns(self, session_id: str) -> List[Dict[str, str]]:
        if not self._fts:
            return []
        try:
            with closing(self._connect()) as conn:
                rows = conn.execute(
                    "SELECT role, body FROM transcript_turns "
                    "WHERE session_id = ? AND role != 'summary' "
                    "ORDER BY turn_no",
                    (str(session_id),),
                ).fetchall()
        except sqlite3.Error:
            return []
        return [{"role": str(role), "content": str(body)} for role, body in rows]

    def last_pair(self, session_id: str) -> tuple:
        """Return the last (user, assistant) bodies for a session, or ('', '')."""
        rows = [
            row for row in self.session_turns(session_id)
            if row.get("role") in ("user", "assistant")
        ]
        if (
            len(rows) >= 2
            and rows[-2].get("role") == "user"
            and rows[-1].get("role") == "assistant"
        ):
            return (
                str(rows[-2].get("content") or "").strip(),
                str(rows[-1].get("content") or "").strip(),
            )
        return ("", "")

    def sessions(self, limit: int = 20, *, project: str = "") -> List[Dict[str, Any]]:
        if not self._fts:
            return []
        project = str(project or "").strip()[:80]
        try:
            with closing(self._connect()) as conn:
                if project:
                    rows = conn.execute(
                        "SELECT session_id, source, updated_at, turns, summary, project "
                        "FROM transcript_sessions "
                        "WHERE project = '' OR project = ? "
                        "ORDER BY updated_at DESC LIMIT ?",
                        (project, int(limit)),
                    ).fetchall()
                else:
                    rows = conn.execute(
                        "SELECT session_id, source, updated_at, turns, summary, project "
                        "FROM transcript_sessions ORDER BY updated_at DESC LIMIT ?",
                        (int(limit),),
                    ).fetchall()
        except sqlite3.Error:
            return []
        out = []
        for session_id, source, updated_at, turns, summary, item_project in rows:
            out.append({
                "session_id": str(session_id),
                "source": str(source or ""),
                "updated_at": float(updated_at or 0.0),
                "turns": int(turns or 0),
                "summary": str(summary or ""),
                "project": str(item_project or ""),
            })
        return out

    def clear(self, session_id: Optional[str] = None) -> None:
        if not self._fts:
            return
        try:
            with closing(self._connect()) as conn, conn:
                if session_id:
                    conn.execute(
                        "DELETE FROM transcript_turns WHERE session_id = ?",
                        (str(session_id),),
                    )
                    conn.execute(
                        "DELETE FROM transcript_sessions WHERE session_id = ?",
                        (str(session_id),),
                    )
                else:
                    conn.execute("DELETE FROM transcript_turns")
                    conn.execute("DELETE FROM transcript_sessions")
        except sqlite3.Error:
            pass

    # -- formatting ------------------------------------------------------
    @staticmethod
    def format_rows(rows: Iterable[Dict[str, Any]]) -> str:
        lines = []
        for row in rows or []:
            role = str(row.get("role") or "turn")
            session = str(row.get("session_id") or "local")[:16]
            turn_no = row.get("turn_no", -1)
            session_part = "summary" if role == "summary" else f"turn {turn_no}"
            lines.append(
                f"- [session {session} · {role} · {session_part}] {row.get('snippet', '')}"
            )
        return "\n".join(lines)

    @staticmethod
    def format_sessions(rows: Iterable[Dict[str, Any]]) -> str:
        lines = []
        for row in rows or []:
            when = ""
            try:
                when = time.strftime(
                    "%Y-%m-%d %H:%M", time.localtime(float(row.get("updated_at") or 0))
                )
            except Exception:
                when = ""
            line = (
                f"- {row.get('session_id', 'local')} "
                f"({row.get('turns', 0)} turns · {row.get('source', 'chat')}"
                + (f" · {when}" if when else "")
                + ")"
            )
            summary = str(row.get("summary") or "").strip()
            if summary:
                line += f"\n    summary: {summary[:300]}"
            lines.append(line)
        return "\n".join(lines)
