"""Local full-text search over offloaded GRID tool outputs.

The index lives entirely under ``refs/`` and uses SQLite FTS5 from the Python
standard library. No server, API key or extra dependency is required.
"""

from __future__ import annotations

import os
import re
import sqlite3
import time
from contextlib import closing
from pathlib import Path
from typing import Iterable


REF_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")


def _chunks(text: str, size: int = 3000) -> Iterable[str]:
    text = str(text or "")
    pos = 0
    while pos < len(text):
        end = min(pos + size, len(text))
        if end < len(text):
            newline = text.rfind("\n", pos + size // 2, end)
            if newline > pos:
                end = newline + 1
        chunk = text[pos:end].strip()
        if chunk:
            yield chunk
        pos = end


def _fts_query(query: str) -> str:
    terms = re.findall(r"[A-Za-z0-9_]{2,}", str(query or "").lower())
    return " OR ".join(f'"{term}"' for term in terms[:12])


class RefIndex:
    def __init__(self, refs_dir: str = "refs"):
        self.refs_dir = Path(refs_dir)
        self.db_path = self.refs_dir / "ref_index.db"
        self.refs_dir.mkdir(parents=True, exist_ok=True)
        self._dir_indexed = False
        self._ensure_schema()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path), timeout=10)
        conn.execute("PRAGMA journal_mode=WAL")
        return conn

    def _ensure_schema(self) -> None:
        try:
            with closing(self._connect()) as conn, conn:
                conn.execute(
                    "CREATE TABLE IF NOT EXISTS refs_meta ("
                    "ref_id TEXT PRIMARY KEY, source TEXT, target TEXT, "
                    "path TEXT, indexed_at REAL)"
                )
                conn.execute(
                    "CREATE VIRTUAL TABLE IF NOT EXISTS ref_chunks USING fts5("
                    "ref_id UNINDEXED, chunk_no UNINDEXED, source UNINDEXED, "
                    "target UNINDEXED, body)"
                )
        except sqlite3.Error:
            # FTS5 can be absent in minimal Python builds. Search falls back to
            # a direct scan of the ref files.
            self._dir_indexed = True

    def index_file(
        self,
        ref_id: str,
        text: str,
        source: str = "",
        target: str = "",
    ) -> None:
        ref_id = str(ref_id or "").strip()
        if not REF_ID_RE.fullmatch(ref_id):
            return
        path = self.refs_dir / f"{ref_id}.md"
        try:
            with closing(self._connect()) as conn, conn:
                conn.execute(
                    "DELETE FROM ref_chunks WHERE ref_id = ?", (ref_id,)
                )
                chunks = list(_chunks(text))
                if not chunks and text:
                    chunks = [str(text)[:3000]]
                conn.executemany(
                    "INSERT INTO ref_chunks"
                    "(ref_id, chunk_no, source, target, body) "
                    "VALUES (?, ?, ?, ?, ?)",
                    [
                        (ref_id, number, source, target, chunk)
                        for number, chunk in enumerate(chunks)
                    ],
                )
                conn.execute(
                    "INSERT OR REPLACE INTO refs_meta"
                    "(ref_id, source, target, path, indexed_at) "
                    "VALUES (?, ?, ?, ?, ?)",
                    (ref_id, source, target, str(path), time.time()),
                )
        except sqlite3.Error:
            pass

    def index_dir(self) -> int:
        if self._dir_indexed:
            return 0
        self._dir_indexed = True
        try:
            with closing(self._connect()) as conn:
                known = {
                    row[0]
                    for row in conn.execute(
                        "SELECT ref_id FROM refs_meta"
                    ).fetchall()
                }
        except sqlite3.Error:
            known = set()
        added = 0
        try:
            files = sorted(self.refs_dir.glob("*.md"))
        except OSError:
            return 0
        for path in files:
            ref_id = path.stem
            if ref_id in known or not REF_ID_RE.fullmatch(ref_id):
                continue
            try:
                text = path.read_text(encoding="utf-8", errors="replace")
            except OSError:
                continue
            self.index_file(ref_id, text)
            added += 1
        return added

    def search(self, query: str, limit: int = 5) -> list[dict]:
        query = str(query or "").strip()
        if not query:
            return []
        self.index_dir()
        fts = _fts_query(query)
        if fts:
            try:
                with closing(self._connect()) as conn:
                    rows = conn.execute(
                        "SELECT ref_id, source, target, "
                        "snippet(ref_chunks, 4, '[', ']', '…', 14), "
                        "bm25(ref_chunks) "
                        "FROM ref_chunks WHERE ref_chunks MATCH ? "
                        "ORDER BY bm25(ref_chunks) LIMIT ?",
                        (fts, max(limit * 4, 12)),
                    ).fetchall()
                results = []
                seen = set()
                for ref_id, source, target, snippet, rank in rows:
                    if ref_id in seen:
                        continue
                    seen.add(ref_id)
                    results.append(
                        {
                            "ref_id": ref_id,
                            "source": source or "",
                            "target": target or "",
                            "snippet": snippet or "",
                            "rank": rank,
                        }
                    )
                    if len(results) >= limit:
                        break
                if results:
                    return results
            except sqlite3.Error:
                pass
        return self._fallback_search(query, limit)

    def _fallback_search(self, query: str, limit: int) -> list[dict]:
        terms = [
            term
            for term in re.findall(r"[A-Za-z0-9_]{2,}", query.lower())
        ][:12]
        if not terms:
            return []
        results = []
        try:
            files = sorted(self.refs_dir.glob("*.md"))
        except OSError:
            return []
        for path in files:
            if not REF_ID_RE.fullmatch(path.stem):
                continue
            try:
                text = path.read_text(encoding="utf-8", errors="replace")
            except OSError:
                continue
            low = text.lower()
            matches = [term for term in terms if term in low]
            if not matches:
                continue
            first = low.find(matches[0])
            start = max(0, first - 180)
            snippet = text[start : start + 700].replace("\n", " ").strip()
            results.append(
                {
                    "ref_id": path.stem,
                    "source": "",
                    "target": "",
                    "snippet": snippet,
                    "rank": -len(matches),
                }
            )
            if len(results) >= limit:
                break
        return results
