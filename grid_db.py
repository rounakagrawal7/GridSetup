from grid_core.errors import note_swallowed
import hashlib
import json
import re
import threading
import time
import uuid
from datetime import datetime, timezone
from typing import Any, Dict

import duckdb


def memory_content_hash(layer: str, text: str) -> str:
    normalized = re.sub(r"\s+", " ", str(text or "").strip().lower())
    return hashlib.sha256(f"{layer}:{normalized}".encode("utf-8")).hexdigest()[:32]


class GridDB:
    def __init__(self, path: str = "grid_data.duckdb"):
        self.path = path
        self._master = duckdb.connect(path)
        self._harden_connection()
        self._local = threading.local()
        self._connections = []
        self._connections_lock = threading.Lock()
        self.session_id = str(uuid.uuid4())
        self._init_schema()
        self._init_session()

    @property
    def conn(self):
        """A separate DuckDB connection per thread.

        DuckDB connections refuse concurrent calls on the same connection.
        Cursors are lightweight connections to the same database, so the Life
        worker, TUI timer and tool threads can read/write without colliding.
        """
        if self._master is None:
            raise RuntimeError("database is closed")
        connection = getattr(self._local, "conn", None)
        if connection is None:
            connection = self._master.cursor()
            self._local.conn = connection
            with self._connections_lock:
                self._connections.append(connection)
        return connection

    def _harden_connection(self) -> None:
        """Block DuckDB file-system functions and lock the config.

        Without this, a SELECT using read_csv_auto()/read_blob() can read any
        local file through the read-only db_query tool. Locking the config also
        prevents a PRAGMA/SET from turning external access back on.
        """
        for statement in (
            "SET enable_external_access=false",
            "SET lock_configuration=true",
        ):
            try:
                self._master.execute(statement)
            except Exception as exc:
                note_swallowed(exc)

    def _init_schema(self):
        self.conn.execute("DROP TABLE IF EXISTS web_cache CASCADE")
        self.conn.execute("""
            CREATE TABLE IF NOT EXISTS tool_logs (
                id INTEGER PRIMARY KEY,
                session_id VARCHAR,
                tool_name VARCHAR,
                tool_input VARCHAR,
                tool_output VARCHAR,
                duration_ms INTEGER,
                status VARCHAR,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)
        self.conn.execute("""
            CREATE SEQUENCE IF NOT EXISTS seq_tool_logs START 1
        """)
        self.conn.execute("""
            CREATE TABLE IF NOT EXISTS web_cache (
                url_hash VARCHAR PRIMARY KEY,
                url VARCHAR,
                content VARCHAR,
                fetched_at_ms BIGINT DEFAULT (epoch_ms(CURRENT_TIMESTAMP)),
                ttl_seconds INTEGER DEFAULT 3600
            )
        """)
        self.conn.execute("""
            CREATE TABLE IF NOT EXISTS scan_results (
                id INTEGER PRIMARY KEY,
                session_id VARCHAR,
                target VARCHAR,
                scan_type VARCHAR,
                raw_output VARCHAR,
                open_ports JSON,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)
        self.conn.execute("""
            CREATE SEQUENCE IF NOT EXISTS seq_scan_results START 1
        """)
        self.conn.execute("""
            CREATE TABLE IF NOT EXISTS sessions (
                id VARCHAR PRIMARY KEY,
                started_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                ended_at TIMESTAMP,
                turn_count INTEGER DEFAULT 0
            )
        """)
        self.conn.execute("""
            CREATE TABLE IF NOT EXISTS memory_atoms (
                id INTEGER PRIMARY KEY,
                session_id VARCHAR,
                fact VARCHAR,
                keywords VARCHAR,
                turn INTEGER,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)
        self.conn.execute("""
            CREATE SEQUENCE IF NOT EXISTS seq_memory_atoms START 1
        """)
        self.conn.execute("""
            CREATE TABLE IF NOT EXISTS memory_scenarios (
                id INTEGER PRIMARY KEY,
                session_id VARCHAR,
                title VARCHAR,
                body VARCHAR,
                turn_start INTEGER,
                turn_end INTEGER,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)
        self.conn.execute("""
            CREATE SEQUENCE IF NOT EXISTS seq_memory_scenarios START 1
        """)
        self.conn.execute("""
            CREATE TABLE IF NOT EXISTS memory_refs (
                id VARCHAR PRIMARY KEY,
                session_id VARCHAR,
                tool_name VARCHAR,
                target VARCHAR,
                preview VARCHAR,
                ref_path VARCHAR,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)
        self.conn.execute("""
            CREATE TABLE IF NOT EXISTS memory_provenance (
                layer VARCHAR NOT NULL,
                item_id VARCHAR NOT NULL,
                source_kind VARCHAR DEFAULT 'distilled',
                source_session VARCHAR,
                turn_start INTEGER,
                turn_end INTEGER,
                source_message_id VARCHAR,
                evidence_ref VARCHAR,
                origin VARCHAR,
                confidence DOUBLE DEFAULT 1.0,
                status VARCHAR DEFAULT 'active',
                content_hash VARCHAR,
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                PRIMARY KEY (layer, item_id)
            )
        """)
        self.conn.execute("""
            CREATE TABLE IF NOT EXISTS memory_tombstones (
                id VARCHAR PRIMARY KEY,
                layer VARCHAR,
                content_hash VARCHAR,
                preview VARCHAR,
                reason VARCHAR,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)
        self.conn.execute("""
            CREATE TABLE IF NOT EXISTS memory_embeddings (
                id VARCHAR PRIMARY KEY,
                layer VARCHAR,
                item_id VARCHAR,
                model VARCHAR,
                dimensions INTEGER,
                vector_json VARCHAR,
                content_hash VARCHAR,
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)
        self.conn.execute("""
            CREATE TABLE IF NOT EXISTS memory_meta (
                layer VARCHAR NOT NULL,
                item_id VARCHAR NOT NULL,
                project VARCHAR DEFAULT '',
                importance DOUBLE DEFAULT 0.5,
                created_ts DOUBLE DEFAULT 0,
                last_accessed DOUBLE DEFAULT 0,
                access_count INTEGER DEFAULT 0,
                superseded_by VARCHAR DEFAULT '',
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                PRIMARY KEY (layer, item_id)
            )
        """)
        self.conn.execute("""
            CREATE TABLE IF NOT EXISTS subagent_runs (
                id VARCHAR PRIMARY KEY,
                session_id VARCHAR,
                role VARCHAR,
                task VARCHAR,
                status VARCHAR,
                tool_calls JSON,
                result VARCHAR,
                duration_ms INTEGER,
                depth INTEGER DEFAULT 0,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)

    def _init_session(self):
        self.conn.execute(
            "INSERT INTO sessions (id) VALUES (?)",
            [self.session_id],
        )

    def log_tool_call(
        self,
        tool_name: str,
        tool_input: str,
        tool_output: str,
        duration_ms: int,
        status: str,
    ):
        self.conn.execute(
            """
            INSERT INTO tool_logs (id, session_id, tool_name, tool_input, tool_output, duration_ms, status)
            VALUES (nextval('seq_tool_logs'), ?, ?, ?, ?, ?, ?)
            """,
            [self.session_id, tool_name, tool_input[:500], tool_output[:3000], duration_ms, status],
        )

    def get_web_cache(self, url: str, ttl_seconds: int = 3600) -> str | None:
        url_hash = hashlib.md5(url.encode()).hexdigest()
        row = self.conn.execute(
            """
            SELECT content
            FROM web_cache
            WHERE url_hash = ? AND (fetched_at_ms + ttl_seconds * 1000) > epoch_ms(CURRENT_TIMESTAMP)
            """,
            [url_hash],
        ).fetchone()
        if row:
            return row[0]
        return None

    def set_web_cache(self, url: str, content: str, ttl_seconds: int = 3600):
        url_hash = hashlib.md5(url.encode()).hexdigest()
        self.conn.execute("DELETE FROM web_cache WHERE url_hash = ?", [url_hash])
        self.conn.execute(
            """
            INSERT INTO web_cache (url_hash, url, content, fetched_at_ms, ttl_seconds)
            VALUES (?, ?, ?, epoch_ms(CURRENT_TIMESTAMP), ?)
            """,
            [url_hash, url, content[:8000], ttl_seconds],
        )

    def store_scan_result(
        self,
        target: str,
        scan_type: str,
        raw_output: str,
        open_ports: list | None = None,
    ):
        self.conn.execute(
            """
            INSERT INTO scan_results (id, session_id, target, scan_type, raw_output, open_ports)
            VALUES (nextval('seq_scan_results'), ?, ?, ?, ?, ?)
            """,
            [self.session_id, target, scan_type, raw_output[:5000],
             json.dumps(open_ports or [])],
        )

    @staticmethod
    def _parse_nmap_ports(raw: str) -> list[dict]:
        ports = []
        for m in re.finditer(r"(\d+)/(tcp|udp)\s+open\s+(\S+)", raw):
            ports.append({"port": int(m.group(1)), "protocol": m.group(2), "service": m.group(3)})
        return ports

    @staticmethod
    def _parse_ncscan_ports(raw: str) -> list[dict]:
        ports = []
        for line in raw.splitlines():
            m = re.match(r"\s*(\d+)/(tcp|udp)", line.strip())
            if m:
                ports.append({"port": int(m.group(1)), "protocol": m.group(2)})
        return ports

    def query(self, sql: str) -> str:
        sql = sql.strip().rstrip(";").strip()
        if not sql:
            return "Error: empty query."
        allowed = ("SELECT", "WITH", "EXPLAIN", "DESCRIBE", "SHOW", "PRAGMA")
        if not sql.upper().startswith(allowed):
            return "Error: Only read-only queries allowed (SELECT, WITH ... SELECT, EXPLAIN, DESCRIBE, SHOW, PRAGMA)."
        try:
            conn = self.conn
            extractor = getattr(conn, "extract_statements", None)
            if callable(extractor):
                statements = extractor(sql)
                if len(statements) != 1:
                    return "Error: Only one read-only SQL statement is allowed."
                stmt_type = str(getattr(statements[0], "type", "")).split(".")[-1].upper()
                if stmt_type not in ("SELECT", "EXPLAIN", "DESCRIBE", "SHOW", "PRAGMA"):
                    return (
                        "Error: Only read-only queries allowed "
                        f"(statement type: {stmt_type or 'unknown'})."
                    )
            result = conn.execute(sql)
            desc = [d[0] for d in result.description]
            rows = result.fetchall()
            if not rows:
                return "(no results)"
            header = " | ".join(str(c) for c in desc)
            sep = "---".join("---" for _ in desc)
            lines = [header, sep]
            for r in rows[:50]:
                lines.append(" | ".join(str(v) if v is not None else "NULL" for v in r))
            if len(rows) > 50:
                lines.append(f"... ({len(rows)} total rows)")
            txt = f"{len(rows)} row(s):\n" + "\n".join(lines)
            return txt
        except Exception as e:
            return f"Query error: {e}"

    def analytics(self) -> str:
        lines = ["-- Analytics --"]

        row = self.conn.execute(
            "SELECT count(*), avg(duration_ms) FROM tool_logs WHERE session_id = ?",
            [self.session_id],
        ).fetchone()
        total, avg_dur = row or (0, 0)
        lines.append(f"Calls this session: {total}  (avg {avg_dur:.0f}ms)" if total else "Calls this session: 0")

        if total:
            top = self.conn.execute(
                """
                SELECT tool_name, count(*) as cnt
                FROM tool_logs WHERE session_id = ?
                GROUP BY tool_name ORDER BY cnt DESC LIMIT 5
                """,
                [self.session_id],
            ).fetchall()
            lines.append("Top tools:")
            for name, cnt in top:
                lines.append(f"  {name}: {cnt}")

            errs = self.conn.execute(
                """
                SELECT tool_name, count(*) as errs
                FROM tool_logs WHERE session_id = ? AND status = 'error'
                GROUP BY tool_name ORDER BY errs DESC LIMIT 5
                """,
                [self.session_id],
            ).fetchall()
            if errs:
                lines.append("Errors:")
                for name, cnt in errs:
                    lines.append(f"  {name}: {cnt}")

            slow = self.conn.execute(
                """
                SELECT tool_name, max(duration_ms) as slowest
                FROM tool_logs WHERE session_id = ?
                GROUP BY tool_name ORDER BY slowest DESC LIMIT 5
                """,
                [self.session_id],
            ).fetchall()
            lines.append("Slowest calls:")
            for name, dur in slow:
                lines.append(f"  {name}: {dur}ms")

        return "\n".join(lines)

    # Layered memory (L1 atoms, L2 scenarios, offloaded refs) with provenance.
    def _is_tombstoned(self, layer: str, text: str) -> bool:
        digest = memory_content_hash(layer, text)
        try:
            row = self.conn.execute(
                "SELECT 1 FROM memory_tombstones WHERE layer = ? AND content_hash = ? LIMIT 1",
                [layer, digest],
            ).fetchone()
            return row is not None
        except Exception:
            return False

    def add_memory_tombstone(self, layer: str, text: str, reason: str = "forgotten by user"):
        digest = memory_content_hash(layer, text)
        try:
            self.conn.execute(
                "INSERT OR REPLACE INTO memory_tombstones (id, layer, content_hash, preview, reason) VALUES (?, ?, ?, ?, ?)",
                [digest, layer, digest, str(text or "")[:240], str(reason or "")[:240]],
            )
        except Exception as exc:
            note_swallowed(exc)
        return digest

    def set_memory_provenance(
        self,
        layer: str,
        item_id: str,
        text: str = "",
        source_kind: str = "distilled",
        session_id: str = "",
        turn_start: int = 0,
        turn_end: int = 0,
        source_message_id: str = "",
        evidence_ref: str = "",
        origin: str = "",
        confidence: float = 1.0,
        status: str = "active",
    ) -> str:
        digest = memory_content_hash(layer, text) if text else ""
        try:
            self.conn.execute(
                """INSERT OR REPLACE INTO memory_provenance
                   (layer, item_id, source_kind, source_session, turn_start, turn_end,
                    source_message_id, evidence_ref, origin, confidence, status,
                    content_hash, updated_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, CURRENT_TIMESTAMP)""",
                [
                    layer, str(item_id), source_kind or "distilled",
                    session_id or self.session_id, int(turn_start or 0),
                    int(turn_end or 0), source_message_id or "",
                    evidence_ref or "", origin or "",
                    float(confidence if confidence is not None else 1.0),
                    status or "active", digest,
                ],
            )
        except Exception as exc:
            note_swallowed(exc)
        return digest

    def get_memory_provenance(self, layer: str, item_id: str):
        try:
            row = self.conn.execute(
                """SELECT source_kind, source_session, turn_start, turn_end,
                          source_message_id, evidence_ref, origin, confidence,
                          status, content_hash, updated_at
                   FROM memory_provenance WHERE layer = ? AND item_id = ?""",
                [layer, str(item_id)],
            ).fetchone()
        except Exception:
            row = None
        if not row:
            return {}
        return {
            "source_kind": row[0] or "distilled",
            "source_session": row[1] or "",
            "turn_start": row[2] or 0,
            "turn_end": row[3] or 0,
            "source_message_id": row[4] or "",
            "evidence_ref": row[5] or "",
            "origin": row[6] or "",
            "confidence": float(row[7] if row[7] is not None else 1.0),
            "status": row[8] or "active",
            "content_hash": row[9] or "",
            "updated_at": str(row[10] or ""),
        }

    # -- memory metadata: project scope, importance, decay, supersession ----
    def get_memory_meta(self, layer: str, item_id: str) -> dict:
        try:
            row = self.conn.execute(
                "SELECT project, importance, created_ts, last_accessed, "
                "access_count, superseded_by FROM memory_meta "
                "WHERE layer = ? AND item_id = ?",
                [str(layer), str(item_id)],
            ).fetchone()
        except Exception:
            row = None
        if not row:
            return {
                "project": "",
                "importance": 0.5,
                "created_ts": 0.0,
                "last_accessed": 0.0,
                "access_count": 0,
                "superseded_by": "",
            }
        return {
            "project": str(row[0] or ""),
            "importance": float(row[1] if row[1] is not None else 0.5),
            "created_ts": float(row[2] or 0.0),
            "last_accessed": float(row[3] or 0.0),
            "access_count": int(row[4] or 0),
            "superseded_by": str(row[5] or ""),
        }

    def _memory_meta_map(self, layer: str) -> dict:
        result = {}
        try:
            rows = self.conn.execute(
                "SELECT item_id, project, importance, created_ts, last_accessed, "
                "access_count, superseded_by FROM memory_meta WHERE layer = ?",
                [str(layer)],
            ).fetchall()
        except Exception:
            rows = []
        for row in rows:
            result[str(row[0])] = {
                "project": str(row[1] or ""),
                "importance": float(row[2] if row[2] is not None else 0.5),
                "created_ts": float(row[3] or 0.0),
                "last_accessed": float(row[4] or 0.0),
                "access_count": int(row[5] or 0),
                "superseded_by": str(row[6] or ""),
            }
        return result

    def set_memory_meta(
        self,
        layer: str,
        item_id: str,
        *,
        project: Any = None,
        importance: Any = None,
        created_ts: Any = None,
        superseded_by: Any = None,
    ) -> dict:
        current = self.get_memory_meta(layer, item_id)
        if project is not None:
            current["project"] = str(project or "").strip()[:80]
        if importance is not None:
            try:
                current["importance"] = max(0.0, min(1.0, float(importance)))
            except (TypeError, ValueError):
                pass
        if created_ts is not None:
            try:
                current["created_ts"] = float(created_ts)
            except (TypeError, ValueError):
                pass
        elif not current.get("created_ts"):
            current["created_ts"] = time.time()
        if superseded_by is not None:
            current["superseded_by"] = str(superseded_by or "")
        try:
            self.conn.execute(
                "INSERT OR REPLACE INTO memory_meta "
                "(layer, item_id, project, importance, created_ts, last_accessed, "
                "access_count, superseded_by, updated_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, CURRENT_TIMESTAMP)",
                [
                    str(layer),
                    str(item_id),
                    str(current.get("project") or ""),
                    float(current.get("importance", 0.5)),
                    float(current.get("created_ts") or time.time()),
                    float(current.get("last_accessed") or 0.0),
                    int(current.get("access_count") or 0),
                    str(current.get("superseded_by") or ""),
                ],
            )
        except Exception as exc:
            note_swallowed(exc)
        return current

    def mark_memory_superseded(
        self, layer: str, item_id: str, by_item_id: str = "", reason: str = "superseded"
    ) -> bool:
        if not item_id:
            return False
        self.set_memory_meta(layer, item_id, superseded_by=by_item_id or "superseded")
        return True

    def _supersede_conflicting_memory(
        self,
        layer: str,
        new_id: str,
        text: str,
        *,
        project: str = "",
        threshold: float = 0.34,
    ) -> int:
        """Mark older same-project facts replaced by an explicit update."""
        from grid_core.memory_quality import conflict_match, is_update_statement

        if not is_update_statement(text):
            return 0
        marked = 0
        meta_map = self._memory_meta_map(layer)
        if layer == "atom":
            try:
                rows = self.conn.execute(
                    "SELECT id, fact FROM memory_atoms ORDER BY id"
                ).fetchall()
            except Exception:
                rows = []
            candidates = [(str(row[0]), str(row[1])) for row in rows]
        else:
            try:
                rows = self.conn.execute(
                    "SELECT id, title, body FROM memory_scenarios ORDER BY id"
                ).fetchall()
            except Exception:
                rows = []
            candidates = [
                (str(row[0]), f"{row[1]}: {row[2]}") for row in rows
            ]
        for item_id, old_text in candidates:
            if item_id == str(new_id):
                continue
            meta = meta_map.get(item_id, {})
            if meta.get("superseded_by"):
                continue
            if str(meta.get("project") or "") != str(project or ""):
                continue
            if conflict_match(
                old_text, text, threshold=threshold, require_update_cue=False
            ):
                self.mark_memory_superseded(layer, item_id, str(new_id))
                marked += 1
        return marked

    def add_memory_atom(
        self,
        fact: str,
        keywords: str,
        turn: int,
        source_kind: str = "distilled",
        session_id: str = "",
        turn_start: int = None,
        turn_end: int = None,
        source_message_id: str = "",
        evidence_ref: str = "",
        origin: str = "",
        confidence: float = 1.0,
        project: str = "",
        importance: float = 0.5,
        created_ts: float = None,
    ):
        from grid_core.memory_quality import extract_project_tag

        tagged_project, fact = extract_project_tag(fact)
        project = str(project or tagged_project or "").strip()[:80]
        fact = str(fact or "").strip()
        if not fact or self._is_tombstoned("atom", fact):
            return None
        row = self.conn.execute(
            """INSERT INTO memory_atoms (id, session_id, fact, keywords, turn)
               VALUES (nextval('seq_memory_atoms'), ?, ?, ?, ?) RETURNING id""",
            [session_id or self.session_id, fact[:800], str(keywords or "")[:300], int(turn or 0)],
        ).fetchone()
        item_id = str(row[0])
        self.set_memory_provenance(
            "atom", item_id, text=fact, source_kind=source_kind,
            session_id=session_id or self.session_id,
            turn_start=turn if turn_start is None else turn_start,
            turn_end=turn if turn_end is None else turn_end,
            source_message_id=source_message_id, evidence_ref=evidence_ref,
            origin=origin, confidence=confidence,
        )
        self.set_memory_meta(
            "atom",
            item_id,
            project=project,
            importance=importance,
            created_ts=created_ts,
        )
        try:
            from grid_core.memory_quality import quality_settings
            threshold = float(quality_settings({}).get("conflict_threshold", 0.34))
            self._supersede_conflicting_memory(
                "atom", item_id, fact, project=project, threshold=threshold
            )
        except Exception as exc:
            note_swallowed(exc)
        return item_id

    def add_memory_scenario(
        self,
        title: str,
        body: str,
        turn_start: int,
        turn_end: int,
        source_kind: str = "distilled",
        session_id: str = "",
        source_message_id: str = "",
        evidence_ref: str = "",
        origin: str = "",
        confidence: float = 1.0,
        project: str = "",
        importance: float = 0.5,
        created_ts: float = None,
    ):
        title = str(title or "").strip()
        body = str(body or "").strip()
        combined = f"{title}: {body}"
        if not title and not body:
            return None
        if self._is_tombstoned("scenario", combined) or self._is_tombstoned("scenario", body):
            return None
        row = self.conn.execute(
            """INSERT INTO memory_scenarios (id, session_id, title, body, turn_start, turn_end)
               VALUES (nextval('seq_memory_scenarios'), ?, ?, ?, ?, ?) RETURNING id""",
            [session_id or self.session_id, title[:200], body[:1500], int(turn_start or 0), int(turn_end or 0)],
        ).fetchone()
        item_id = str(row[0])
        self.set_memory_provenance(
            "scenario", item_id, text=combined, source_kind=source_kind,
            session_id=session_id or self.session_id, turn_start=turn_start,
            turn_end=turn_end, source_message_id=source_message_id,
            evidence_ref=evidence_ref, origin=origin, confidence=confidence,
        )
        self.set_memory_meta(
            "scenario",
            item_id,
            project=str(project or "").strip()[:80],
            importance=importance,
            created_ts=created_ts,
        )
        return item_id

    def store_memory_ref(
        self,
        ref_id: str,
        tool_name: str,
        target: str,
        preview: str,
        ref_path: str,
        source_kind: str = "tool",
        session_id: str = "",
        evidence_ref: str = "",
    ):
        combined = f"{tool_name} {target} {preview}"
        if self._is_tombstoned("ref", combined):
            return None
        self.conn.execute(
            "INSERT OR REPLACE INTO memory_refs (id, session_id, tool_name, target, preview, ref_path) VALUES (?, ?, ?, ?, ?, ?)",
            [ref_id, session_id or self.session_id, tool_name, target[:300], preview[:400], ref_path],
        )
        self.set_memory_provenance(
            "ref", ref_id, text=combined, source_kind=source_kind,
            session_id=session_id or self.session_id,
            evidence_ref=evidence_ref or ref_path, origin="tool",
        )
        return ref_id

    def set_memory_embedding(self, layer: str, item_id: str, model: str, vector, content_hash: str):
        import json as _json
        self.conn.execute(
            """INSERT OR REPLACE INTO memory_embeddings
               (id, layer, item_id, model, dimensions, vector_json, content_hash, updated_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, CURRENT_TIMESTAMP)""",
            [f"{layer}:{item_id}", layer, str(item_id), str(model or ""),
             len(vector), _json.dumps([float(value) for value in vector]), content_hash or ""],
        )

    def get_memory_embedding(self, layer: str, item_id: str):
        import json as _json
        row = self.conn.execute(
            "SELECT model, dimensions, vector_json, content_hash FROM memory_embeddings WHERE id = ?",
            [f"{layer}:{item_id}"],
        ).fetchone()
        if not row:
            return {}
        try:
            vector = _json.loads(row[2] or "[]")
        except Exception:
            vector = []
        return {"model": row[0] or "", "dimensions": int(row[1] or 0),
                "vector": vector, "content_hash": row[3] or ""}

    def list_memory_embeddings(self, layers=None):
        import json as _json
        try:
            if layers:
                placeholders = ",".join("?" for _ in layers)
                rows = self.conn.execute(
                    f"SELECT layer, item_id, model, dimensions, vector_json, content_hash FROM memory_embeddings WHERE layer IN ({placeholders})",
                    list(layers),
                ).fetchall()
            else:
                rows = self.conn.execute(
                    "SELECT layer, item_id, model, dimensions, vector_json, content_hash FROM memory_embeddings"
                ).fetchall()
        except Exception:
            return []
        out = []
        for layer, item_id, model, dimensions, vector_json, content_hash in rows:
            try:
                vector = _json.loads(vector_json or "[]")
            except Exception:
                vector = []
            out.append({"layer": layer, "item_id": str(item_id), "model": model or "",
                        "dimensions": int(dimensions or 0), "vector": vector,
                        "content_hash": content_hash or ""})
        return out

    def delete_memory_embedding(self, layer: str, item_id: str):
        try:
            self.conn.execute("DELETE FROM memory_embeddings WHERE id = ?", [f"{layer}:{item_id}"])
        except Exception as exc:
            note_swallowed(exc)

    def memory_items_for_embedding(self, limit: int = 500):
        rows = []
        try:
            meta_maps = {
                layer: self._memory_meta_map(layer)
                for layer in ("atom", "scenario", "ref")
            }
            for item_id, fact in self.conn.execute(
                "SELECT id, fact FROM memory_atoms ORDER BY created_at DESC LIMIT ?", [int(limit)]
            ).fetchall():
                meta = meta_maps["atom"].get(str(item_id), {})
                if meta.get("superseded_by"):
                    continue
                if not self._is_tombstoned("atom", fact):
                    rows.append({"layer": "atom", "item_id": str(item_id), "text": fact,
                                 "content_hash": memory_content_hash("atom", fact)})
            for item_id, title, body in self.conn.execute(
                "SELECT id, title, body FROM memory_scenarios ORDER BY created_at DESC LIMIT ?", [int(limit)]
            ).fetchall():
                meta = meta_maps["scenario"].get(str(item_id), {})
                if meta.get("superseded_by"):
                    continue
                combined = f"{title}: {body}"
                if not self._is_tombstoned("scenario", combined):
                    rows.append({"layer": "scenario", "item_id": str(item_id), "text": combined,
                                 "content_hash": memory_content_hash("scenario", combined)})
            for ref_id, tool_name, target, preview in self.conn.execute(
                "SELECT id, tool_name, target, preview FROM memory_refs ORDER BY created_at DESC LIMIT ?", [int(limit)]
            ).fetchall():
                combined = f"{tool_name} {target} {preview}"
                if not self._is_tombstoned("ref", combined):
                    rows.append({"layer": "ref", "item_id": str(ref_id), "text": combined,
                                 "content_hash": memory_content_hash("ref", combined)})
        except Exception as exc:
            note_swallowed(exc)
        return rows

    def list_memory_items(
        self,
        limit: int = 200,
        *,
        project: str = None,
        include_superseded: bool = False,
    ):
        from grid_core.memory_quality import project_visible, resolve_project

        items = []
        scope = resolve_project(None, project) if project is not None else ""
        meta_maps = {
            layer: self._memory_meta_map(layer)
            for layer in ("atom", "scenario", "ref")
        }

        def visible(meta: dict) -> bool:
            if not include_superseded and meta.get("superseded_by"):
                return False
            if project is not None and not project_visible(meta.get("project", ""), scope):
                return False
            return True

        try:
            for atom_id, session_id, fact, keywords, turn, created in self.conn.execute(
                "SELECT id, session_id, fact, keywords, turn, created_at FROM memory_atoms ORDER BY created_at DESC LIMIT ?",
                [int(limit)],
            ).fetchall():
                meta = meta_maps["atom"].get(str(atom_id), {})
                prov = self.get_memory_provenance("atom", str(atom_id))
                if prov.get("status") == "forgotten" or not visible(meta):
                    continue
                items.append({"layer": "atom", "item_id": str(atom_id), "text": fact,
                              "title": "", "keywords": keywords or "", "session_id": session_id or "",
                              "turn": int(turn or 0), "created_at": str(created or ""),
                              "provenance": prov, "meta": meta, "project": meta.get("project", "")})
            for scenario_id, session_id, title, body, turn_start, turn_end, created in self.conn.execute(
                "SELECT id, session_id, title, body, turn_start, turn_end, created_at FROM memory_scenarios ORDER BY created_at DESC LIMIT ?",
                [int(limit)],
            ).fetchall():
                meta = meta_maps["scenario"].get(str(scenario_id), {})
                prov = self.get_memory_provenance("scenario", str(scenario_id))
                if prov.get("status") == "forgotten" or not visible(meta):
                    continue
                items.append({"layer": "scenario", "item_id": str(scenario_id),
                              "text": f"{title}: {body}", "title": title or "", "body": body or "",
                              "session_id": session_id or "", "turn_start": int(turn_start or 0),
                              "turn_end": int(turn_end or 0), "created_at": str(created or ""),
                              "provenance": prov, "meta": meta, "project": meta.get("project", "")})
            for ref_id, session_id, tool_name, target, preview, ref_path, created in self.conn.execute(
                "SELECT id, session_id, tool_name, target, preview, ref_path, created_at FROM memory_refs ORDER BY created_at DESC LIMIT ?",
                [int(limit)],
            ).fetchall():
                meta = meta_maps["ref"].get(str(ref_id), {})
                prov = self.get_memory_provenance("ref", str(ref_id))
                if prov.get("status") == "forgotten" or not visible(meta):
                    continue
                items.append({"layer": "ref", "item_id": str(ref_id), "text": preview or "",
                              "title": f"{tool_name}: {target}", "tool_name": tool_name or "",
                              "target": target or "", "ref_path": ref_path or "",
                              "session_id": session_id or "", "created_at": str(created or ""),
                              "provenance": prov, "meta": meta, "project": meta.get("project", "")})
        except Exception as exc:
            note_swallowed(exc)
        items.sort(key=lambda item: item.get("created_at") or "", reverse=True)
        return items[: int(limit)]

    def forget_memory_item(self, layer: str, item_id: str, reason: str = "forgotten by user", text: str = ""):
        layer = str(layer or "").strip().lower()
        item_id = str(item_id or "").strip()
        if layer == "profile":
            if not text:
                return None
            self.add_memory_tombstone("profile", text, reason)
            digest = memory_content_hash("profile", text)
            self.set_memory_provenance("profile", digest, text=text, source_kind="profile", status="forgotten")
            self.delete_memory_embedding("profile", digest)
            return {"layer": "profile", "item_id": digest, "text": text}
        if layer == "atom":
            row = self.conn.execute("SELECT fact, session_id FROM memory_atoms WHERE id = ?", [int(item_id)]).fetchone() if item_id.isdigit() else None
            if not row:
                return None
            fact, session_id = row
            self.add_memory_tombstone("atom", fact, reason)
            self.set_memory_provenance("atom", item_id, text=fact, source_kind="forgotten", session_id=session_id or self.session_id, status="forgotten")
            self.conn.execute("DELETE FROM memory_atoms WHERE id = ?", [int(item_id)])
            self.delete_memory_embedding("atom", item_id)
            return {"layer": "atom", "item_id": item_id, "text": fact}
        if layer == "scenario":
            row = self.conn.execute("SELECT title, body, session_id FROM memory_scenarios WHERE id = ?", [int(item_id)]).fetchone() if item_id.isdigit() else None
            if not row:
                return None
            title, body, session_id = row
            combined = f"{title}: {body}"
            self.add_memory_tombstone("scenario", combined, reason)
            self.add_memory_tombstone("scenario", body, reason)
            self.set_memory_provenance("scenario", item_id, text=combined, source_kind="forgotten", session_id=session_id or self.session_id, status="forgotten")
            self.conn.execute("DELETE FROM memory_scenarios WHERE id = ?", [int(item_id)])
            self.delete_memory_embedding("scenario", item_id)
            return {"layer": "scenario", "item_id": item_id, "text": combined}
        if layer == "ref":
            row = self.conn.execute("SELECT tool_name, target, preview, ref_path FROM memory_refs WHERE id = ?", [item_id]).fetchone()
            if not row:
                return None
            tool_name, target, preview, ref_path = row
            combined = f"{tool_name} {target} {preview}"
            self.add_memory_tombstone("ref", combined, reason)
            self.set_memory_provenance("ref", item_id, text=combined, source_kind="forgotten", evidence_ref=ref_path or "", status="forgotten")
            self.conn.execute("DELETE FROM memory_refs WHERE id = ?", [item_id])
            self.delete_memory_embedding("ref", item_id)
            return {"layer": "ref", "item_id": item_id, "text": combined}
        return None

    def update_memory_atom(self, atom_id: int, fact: str) -> bool:
        fact = str(fact or "").strip()
        if not fact:
            return False
        row = self.conn.execute("SELECT fact, session_id, turn FROM memory_atoms WHERE id = ?", [int(atom_id)]).fetchone()
        if not row:
            return False
        _old, session_id, turn = row
        if self._is_tombstoned("atom", fact):
            return False
        self.conn.execute(
            "UPDATE memory_atoms SET fact = ?, keywords = ? WHERE id = ?",
            [fact[:800], " ".join(re.findall(r"[A-Za-z0-9]{3,}", fact.lower()))[:300], int(atom_id)],
        )
        self.set_memory_provenance("atom", str(atom_id), text=fact, source_kind="edited", session_id=session_id or self.session_id, turn_start=turn, turn_end=turn)
        self.delete_memory_embedding("atom", str(atom_id))
        return True

    def log_subagent_run(
        self,
        run_id: str,
        role: str,
        task: str,
        status: str,
        tool_calls: list,
        result: str,
        duration_ms: int,
        depth: int = 0,
    ):
        self.conn.execute(
            """
            INSERT OR REPLACE INTO subagent_runs
            (id, session_id, role, task, status, tool_calls, result, duration_ms, depth)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            [
                str(run_id),
                self.session_id,
                str(role or "")[:80],
                str(task or "")[:4000],
                str(status or "")[:40],
                json.dumps(tool_calls or [], ensure_ascii=False),
                str(result or "")[:6000],
                int(duration_ms or 0),
                int(depth or 0),
            ],
        )

    def list_subagent_runs(self, limit: int = 20):
        try:
            rows = self.conn.execute(
                """
                SELECT id, role, task, status, tool_calls, result,
                       duration_ms, depth, created_at
                FROM subagent_runs
                ORDER BY created_at DESC
                LIMIT ?
                """,
                [int(limit)],
            ).fetchall()
        except Exception:
            return []
        output = []
        for row in rows:
            try:
                calls = json.loads(row[4] or "[]")
            except Exception:
                calls = []
            output.append(
                {
                    "id": str(row[0] or ""),
                    "role": str(row[1] or ""),
                    "task": str(row[2] or ""),
                    "status": str(row[3] or ""),
                    "tool_calls": calls if isinstance(calls, list) else [],
                    "result": str(row[5] or ""),
                    "duration_ms": int(row[6] or 0),
                    "depth": int(row[7] or 0),
                    "created_at": str(row[8] or ""),
                }
            )
        return output

    def subagent_counts(self):
        counts = {"total": 0, "completed": 0, "failed": 0}
        try:
            rows = self.conn.execute(
                "SELECT status, COUNT(*) FROM subagent_runs GROUP BY status"
            ).fetchall()
        except Exception:
            return counts
        for status, count in rows:
            number = int(count or 0)
            counts["total"] += number
            if str(status) == "completed":
                counts["completed"] += number
            else:
                counts["failed"] += number
        return counts

    def clear_memory(self):
        for tbl in ("memory_atoms", "memory_scenarios", "memory_refs", "memory_provenance", "memory_embeddings", "memory_meta"):
            self.conn.execute(f"DELETE FROM {tbl}")

    def consolidate_memory(self) -> dict:
        """Merge duplicate/near-duplicate atoms and scenarios into the canonical row.

        Exact normalized duplicates and near-duplicates (SequenceMatcher ratio >=
        0.94 for texts of 12+ characters) are removed; their embeddings are
        deleted and provenance is marked ``merged``. Returns merge counts.
        """
        import difflib

        def norm(text):
            return re.sub(r"[^a-z0-9 ]+", " ", str(text or "").lower()).strip()

        def similar(left, right):
            a, b = norm(left), norm(right)
            if not a or not b:
                return False
            if a == b:
                return True
            if min(len(a), len(b)) < 12:
                return False
            return difflib.SequenceMatcher(None, a, b).ratio() >= 0.94

        merged = {"atoms": 0, "scenarios": 0}
        try:
            atoms = self.conn.execute(
                "SELECT id, fact FROM memory_atoms ORDER BY id"
            ).fetchall()
        except Exception:
            atoms = []
        kept_atoms = []
        for atom_id, fact in atoms:
            if any(similar(fact, kept_fact) for _kid, kept_fact in kept_atoms):
                try:
                    self.conn.execute(
                        "DELETE FROM memory_atoms WHERE id = ?", [int(atom_id)]
                    )
                    self.delete_memory_embedding("atom", str(atom_id))
                    self.set_memory_provenance(
                        "atom", str(atom_id), text=fact,
                        source_kind="merged", status="merged",
                    )
                    merged["atoms"] += 1
                except Exception as exc:
                    note_swallowed(exc)
            else:
                kept_atoms.append((atom_id, fact))
        try:
            scenarios = self.conn.execute(
                "SELECT id, title, body FROM memory_scenarios ORDER BY id"
            ).fetchall()
        except Exception:
            scenarios = []
        kept_scenarios = []
        for scenario_id, title, body in scenarios:
            combined = f"{title}: {body}"
            if any(similar(combined, kept_combined) for _kid, kept_combined in kept_scenarios):
                try:
                    self.conn.execute(
                        "DELETE FROM memory_scenarios WHERE id = ?", [int(scenario_id)]
                    )
                    self.delete_memory_embedding("scenario", str(scenario_id))
                    self.set_memory_provenance(
                        "scenario", str(scenario_id), text=combined,
                        source_kind="merged", status="merged",
                    )
                    merged["scenarios"] += 1
                except Exception as exc:
                    note_swallowed(exc)
            else:
                kept_scenarios.append((scenario_id, combined))
        return merged

    def memory_status(self) -> int:
        if self.conn is None:
            return 0
        try:
            row = self.conn.execute("SELECT COUNT(*) FROM memory_atoms").fetchone()
            return row[0] if row else 0
        except Exception:
            return 0

    def memory_counts(self):
        counts = {"atoms": 0, "scenarios": 0, "refs": 0, "tombstones": 0, "embeddings": 0}
        for key, table in (("atoms", "memory_atoms"), ("scenarios", "memory_scenarios"),
                           ("refs", "memory_refs"), ("tombstones", "memory_tombstones"),
                           ("embeddings", "memory_embeddings")):
            try:
                row = self.conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()
                counts[key] = int(row[0] if row else 0)
            except Exception as exc:
                note_swallowed(exc)
        return counts

    def list_memory_tombstones(self, limit: int = 100):
        try:
            rows = self.conn.execute(
                "SELECT layer, content_hash, preview, reason, created_at FROM memory_tombstones ORDER BY created_at DESC LIMIT ?",
                [int(limit)],
            ).fetchall()
        except Exception:
            return []
        return [{"layer": row[0] or "", "content_hash": row[1] or "", "preview": row[2] or "",
                 "reason": row[3] or "", "created_at": str(row[4] or "")} for row in rows]

    def search_memory_rows(
        self, query: str, limit: int = 10, *, project: str = None
    ):
        from grid_core.memory_quality import content_tokens, project_visible, resolve_project

        try:
            tokens = content_tokens(query)
        except Exception:
            tokens = []
        if not tokens:
            try:
                tokens = [t for t in re.split(r"[^\w]+", str(query or "").lower()) if len(t) > 2]
            except Exception:
                tokens = []
        if not tokens:
            return []
        scope = resolve_project(None, project) if project is not None else ""
        fetch_limit = min(240, max(int(limit) * 6, 24))
        meta_maps = {
            layer: self._memory_meta_map(layer)
            for layer in ("atom", "scenario", "ref")
        }

        def allowed(layer: str, item_id: str) -> tuple:
            meta = meta_maps[layer].get(str(item_id), {})
            if meta.get("superseded_by"):
                return False, meta
            if project is not None and not project_visible(
                meta.get("project", ""), scope
            ):
                return False, meta
            return True, meta

        rows = []
        try:
            patterns = [f"%{token}%" for token in tokens]
            atom_where = " OR ".join("LOWER(fact) LIKE ? OR LOWER(keywords) LIKE ?" for _ in tokens)
            atom_args = []
            for pattern in patterns:
                atom_args.extend([pattern, pattern])
            for atom_id, fact in self.conn.execute(
                f"SELECT id, fact FROM memory_atoms WHERE {atom_where} ORDER BY created_at DESC LIMIT ?",
                atom_args + [fetch_limit],
            ).fetchall():
                if self._is_tombstoned("atom", fact):
                    continue
                ok, meta = allowed("atom", atom_id)
                if not ok:
                    continue
                prov = self.get_memory_provenance("atom", str(atom_id))
                if prov.get("status") == "forgotten":
                    continue
                hits = sum(1 for token in tokens if token in fact.lower())
                phrase_bonus = 0.4 if " ".join(tokens) in fact.lower() else 0.0
                rows.append({"layer": "atom", "item_id": str(atom_id), "text": fact,
                             "title": "", "score": 1.0 + 0.15 * hits + phrase_bonus,
                             "provenance": prov, "meta": meta, "project": meta.get("project", "")})
            scen_where = " OR ".join("LOWER(title) LIKE ? OR LOWER(body) LIKE ?" for _ in tokens)
            scen_args = []
            for pattern in patterns:
                scen_args.extend([pattern, pattern])
            for scenario_id, title, body in self.conn.execute(
                f"SELECT id, title, body FROM memory_scenarios WHERE {scen_where} ORDER BY created_at DESC LIMIT ?",
                scen_args + [fetch_limit],
            ).fetchall():
                combined = f"{title}: {body}"
                if self._is_tombstoned("scenario", combined):
                    continue
                ok, meta = allowed("scenario", scenario_id)
                if not ok:
                    continue
                prov = self.get_memory_provenance("scenario", str(scenario_id))
                if prov.get("status") == "forgotten":
                    continue
                hits = sum(1 for token in tokens if token in combined.lower())
                rows.append({"layer": "scenario", "item_id": str(scenario_id), "text": combined,
                             "title": title or "", "score": 0.9 + 0.12 * hits,
                             "provenance": prov, "meta": meta, "project": meta.get("project", "")})
            ref_where = " OR ".join("LOWER(target) LIKE ? OR LOWER(preview) LIKE ?" for _ in tokens)
            ref_args = []
            for pattern in patterns:
                ref_args.extend([pattern, pattern])
            for ref_id, tool_name, target, preview in self.conn.execute(
                f"SELECT id, tool_name, target, preview FROM memory_refs WHERE {ref_where} ORDER BY created_at DESC LIMIT ?",
                ref_args + [fetch_limit],
            ).fetchall():
                combined = f"{tool_name} {target} {preview}"
                if self._is_tombstoned("ref", combined):
                    continue
                ok, meta = allowed("ref", ref_id)
                if not ok:
                    continue
                prov = self.get_memory_provenance("ref", str(ref_id))
                if prov.get("status") == "forgotten":
                    continue
                hits = sum(1 for token in tokens if token in combined.lower())
                rows.append({"layer": "ref", "item_id": str(ref_id), "text": preview or combined,
                             "title": f"{tool_name}: {target}", "score": 0.7 + 0.1 * hits,
                             "provenance": prov, "meta": meta, "project": meta.get("project", "")})
        except Exception:
            return []
        rows.sort(key=lambda item: item.get("score", 0), reverse=True)
        return rows[: int(limit)]

    def search_memory(
        self,
        query: str,
        limit: int = 5,
        *,
        project: str = None,
        config: Dict = None,
    ) -> str:
        from grid_core.memory_quality import rank_memory_rows

        rows = self.search_memory_rows(query, limit, project=project)
        if not rows:
            return ""
        rows = rank_memory_rows(rows, config, project=project)[: int(limit)]
        lines = []
        for row in rows:
            prov = row.get("provenance") or {}
            meta = []
            if prov.get("source_kind"):
                meta.append(str(prov["source_kind"]))
            if prov.get("source_session"):
                meta.append("session " + str(prov["source_session"])[:8])
            if prov.get("turn_start") or prov.get("turn_end"):
                meta.append(f"turns {prov.get('turn_start', 0)}-{prov.get('turn_end', 0)}")
            label = f"[{row.get('layer', 'memory')}" + ((" ? " + " ? ".join(meta)) if meta else "") + "]"
            lines.append(f"- {label} {row.get('text', '')}")
        return "\n".join(lines)

    def end_session(self):
        self.conn.execute(
            "UPDATE sessions SET ended_at = CURRENT_TIMESTAMP, turn_count = (SELECT COUNT(*) FROM tool_logs WHERE session_id = ?) WHERE id = ?",
            [self.session_id, self.session_id],
        )

    def close(self):
        try:
            self.end_session()
        except Exception as exc:
            note_swallowed(exc)
        with self._connections_lock:
            connections = list(self._connections)
            self._connections.clear()
        for connection in connections:
            try:
                connection.close()
            except Exception as exc:
                note_swallowed(exc)
        master, self._master = self._master, None
        try:
            if master is not None:
                master.close()
        except Exception as exc:
            note_swallowed(exc)
