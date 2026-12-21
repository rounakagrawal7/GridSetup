"""Layered memory recaller extracted from grid_agent.py.

Runtime paths/config/tools are read lazily from grid_agent so test patches and
CLI launch settings continue to apply.
"""

from __future__ import annotations

import json
import os
import re
import time
import uuid
from typing import Any, Dict, List, Optional

from grid_core.errors import note_swallowed
from grid_core.memory_search import hybrid_recall
from grid_core.refs import RefIndex
from grid_core.transcript_index import TranscriptIndex
from grid_core.user_model import UserModel


def _agent():
    import grid_agent

    return grid_agent


def _load_config():
    return _agent().load_config()


def _refs_dir():
    return _agent().REFS_DIR


def _persona_file():
    return _agent().PERSONA_FILE


def _distill_every():
    return _agent().DISTILL_EVERY


def _tools():
    return _agent().Tools


class Recaller:
    """L3 persona + L1/L2 facts + offloaded tool refs, distilled from history.

    Persists as: grid_persona.md, DuckDB memory_atoms/memory_scenarios/
    memory_refs, and refs/<id>.md. Zero external deps (keyword recall only).
    """

    def __init__(self, backend, db, memory):
        self.backend = backend
        self.db = db
        self.memory = memory
        os.makedirs(_refs_dir(), exist_ok=True)
        self.turn = 0
        self._persona = self._load_persona()
        self._transcript_path = ""
        self._transcript_obj = None
        self._model_path = ""
        self._model_obj = None
        self._summary_bg_worker = None

    def current_project(self) -> str:
        """Active project scope for memory/transcript tagging (empty = global)."""
        try:
            cfg = _load_config() or {}
        except Exception:
            cfg = {}
        try:
            from grid_core.memory_quality import resolve_project

            return resolve_project(cfg)
        except Exception:
            return ""

    # -- transcript index, user model & nudges (lazy, refs-relative) -----
    def _transcript(self) -> TranscriptIndex:
        path = os.path.join(_refs_dir(), "transcript_index.db")
        if getattr(self, "_transcript_obj", None) is None or self._transcript_path != path:
            self._transcript_path = path
            self._transcript_obj = TranscriptIndex(_refs_dir())
            history = getattr(self.memory, "history", None) or []
            if history:
                try:
                    self._transcript_obj.index_history(
                        history, session_id="local", source="terminal",
                        project=self.current_project(),
                    )
                except Exception as exc:
                    note_swallowed(exc)
        return self._transcript_obj

    def ensure_transcript(self) -> None:
        """Initialize the transcript index now (before adding a new turn)."""
        try:
            self._transcript()
        except Exception as exc:
            note_swallowed(exc)

    def _user_model(self) -> UserModel:
        path = os.path.join(_refs_dir(), "user_model.json")
        if getattr(self, "_model_obj", None) is None or self._model_path != path:
            self._model_path = path
            self._model_obj = UserModel(path)
        return self._model_obj

    def _fact_lines(self) -> List[str]:
        facts = []
        skip = False
        for line in (self._persona or "").splitlines():
            if line.startswith("## "):
                skip = line.strip().lower() == "## boundaries & notes"
            stripped = line.strip()
            if skip or not stripped.startswith("-"):
                continue
            fact = stripped.lstrip("- ").strip()
            if fact:
                facts.append(fact)
        return facts

    def _sync_user_model_from_profile(self) -> None:
        try:
            facts = self._fact_lines()
            model = self._user_model()
            if facts:
                model.sync_facts(facts, source="profile")
        except Exception as exc:
            note_swallowed(exc)

    def _record_user_model_fact(self, fact: str, source: str = "profile") -> None:
        try:
            self._user_model().observe(fact, source=source)
            self._sync_user_model_from_profile()
        except Exception as exc:
            note_swallowed(exc)

    # -- memory nudges (candidate durable facts awaiting confirmation) ---
    CANDIDATE_FACT_RE = re.compile(
        r"\b(?:i\s+(?:prefer|like|love|use|work\s+on|live\s+in|am\s+based\s+in|"
        r"am\s+learning|am\s+building|am\s+working\s+on)|"
        r"i(?:'m|\s+am)\s+(?:based\s+in|living\s+in|building|working\s+on|learning|"
        r"from|a\s+fan\s+of)|my\s+name\s+is|call\s+me)\b",
        re.IGNORECASE,
    )
    _NUDGE_PII_RE = re.compile(r"@|\+?\d[\d -]{7,}\d")
    MAX_PENDING_NUDGES = 8

    def _nudges_file(self) -> str:
        return os.path.join(_refs_dir(), "memory_nudges.json")

    def _load_nudges(self) -> List[Dict[str, Any]]:
        try:
            with open(self._nudges_file(), "r", encoding="utf-8") as handle:
                data = json.load(handle)
            items = data.get("nudges") if isinstance(data, dict) else []
            return [item for item in (items or []) if isinstance(item, dict)]
        except (OSError, ValueError, TypeError):
            return []

    def _save_nudges(self, items: List[Dict[str, Any]]) -> None:
        try:
            os.makedirs(_refs_dir(), exist_ok=True)
            with open(self._nudges_file(), "w", encoding="utf-8") as handle:
                json.dump({"nudges": list(items)[-20:]}, handle, indent=2)
        except (OSError, TypeError, ValueError):
            pass

    def pending_nudges(self) -> List[Dict[str, Any]]:
        return [
            item for item in self._load_nudges()
            if str(item.get("status") or "pending").lower() == "pending"
        ]

    def observe_turn(self, user_text: str) -> List[Dict[str, Any]]:
        """Detect candidate durable facts in a user turn and queue memory nudges."""
        text = str(user_text or "").strip()
        if len(text) < 6:
            return []
        profile_keys = {
            self._fact_key(fact.lstrip("- ")) for fact in self._fact_lines()
        }
        pending = self.pending_nudges()
        pending_keys = {
            self._fact_key(str(item.get("text") or "")) for item in pending
        }
        items = self._load_nudges()
        added: List[Dict[str, Any]] = []
        for sentence in re.split(r"(?<=[.!?])\s+|\n+", text):
            sentence = sentence.strip()
            if not sentence or not self.CANDIDATE_FACT_RE.search(sentence):
                continue
            if sentence.endswith("?"):
                continue
            candidate = self._clean_fact(sentence)
            if not candidate or len(candidate) < 6 or len(candidate) > 200:
                continue
            if self.SECRET_RE.search(candidate) or self._NUDGE_PII_RE.search(candidate):
                continue
            key = self._fact_key(candidate)
            if not key:
                continue
            if any(key == pk or key in pk or pk in key for pk in profile_keys if pk):
                continue
            if any(key == pk or key in pk or pk in key for pk in pending_keys if pk):
                continue
            if self.db is not None:
                try:
                    if self.db._is_tombstoned("profile", candidate):
                        continue
                except Exception as exc:
                    note_swallowed(exc)
            if len(pending) >= self.MAX_PENDING_NUDGES:
                for old in pending:
                    old["status"] = "dismissed"
                    old["resolved_at"] = time.time()
                pending = []
                pending_keys = set()
            item = {
                "id": "nud_" + uuid.uuid4().hex[:8],
                "text": candidate,
                "created_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
                "status": "pending",
            }
            items.append(item)
            pending.append(item)
            pending_keys.add(key)
            profile_keys.add(key)
            added.append(item)
        if added:
            self._save_nudges(items)
        return added

    def accept_nudge(self, nudge_id: str) -> str:
        wanted = str(nudge_id or "").strip()
        items = self._load_nudges()
        target = None
        for item in items:
            if str(item.get("id") or "") == wanted and str(item.get("status") or "pending") == "pending":
                target = item
                break
        if target is None:
            return f"No pending memory nudge with id: {wanted}"
        message = self.remember(str(target.get("text") or ""))
        target["status"] = "accepted"
        target["resolved_at"] = time.time()
        self._save_nudges(items)
        return message

    def dismiss_nudge(self, nudge_id: str) -> str:
        wanted = str(nudge_id or "").strip()
        items = self._load_nudges()
        for item in items:
            if str(item.get("id") or "") == wanted and str(item.get("status") or "pending") == "pending":
                item["status"] = "dismissed"
                item["resolved_at"] = time.time()
                self._save_nudges(items)
                return f"Dismissed memory nudge {wanted}."
        return f"No pending memory nudge with id: {wanted}"

    def memory_nudges_text(self) -> str:
        pending = self.pending_nudges()
        if not pending:
            return "No pending memory nudges."
        lines = ["Pending memory nudges (candidate durable facts not yet saved):"]
        for item in pending:
            when = str(item.get("created_at") or "")[:16].replace("T", " ")
            lines.append(
                f"- [{item.get('id')}] {item.get('text')}"
                + (f" ({when})" if when else "")
            )
        lines.append("Use /memory nudge accept <id> or /memory nudge dismiss <id>.")
        return "\n".join(lines)

    # -- transcript search / summaries / consolidation -------------------
    def search_transcripts(self, query: str, limit: int = 5) -> List[Dict[str, Any]]:
        query = str(query or "").strip()
        if len(query) < 3:
            return []
        try:
            return self._transcript().search(
                query, limit=limit, project=self.current_project()
            )
        except TypeError:
            try:
                return self._transcript().search(query, limit=limit)
            except Exception:
                return []
        except Exception:
            return []

    def transcript_history_text(self, query: str, limit: int = 5) -> str:
        rows = self.search_transcripts(query, limit=limit)
        return TranscriptIndex.format_rows(rows) if rows else "No matching transcript turns."

    def transcript_sessions_text(self) -> str:
        try:
            rows = self._transcript().sessions(
                limit=20, project=self.current_project()
            )
        except TypeError:
            try:
                rows = self._transcript().sessions(limit=20)
            except Exception:
                rows = []
        except Exception:
            rows = []
        return (
            TranscriptIndex.format_sessions(rows)
            if rows
            else "No indexed conversation sessions yet."
        )

    def summarize_session(self, session_id: str = "") -> str:
        sid = str(session_id or "").strip()
        turns: List[Dict[str, str]] = []
        project = self.current_project()
        try:
            transcript = self._transcript()
            if sid:
                turns = transcript.session_turns(sid)
            else:
                sessions = transcript.sessions(limit=1, project=project)
                if sessions:
                    sid = str(sessions[0].get("session_id") or "local")
                    turns = transcript.session_turns(sid)
        except Exception:
            turns = []
        if not turns:
            history = getattr(self.memory, "history", None) or []
            turns = [dict(turn) for turn in history if isinstance(turn, dict)]
            sid = sid or "local"
        if not turns:
            return "No conversation transcript to summarize yet."
        lines = []
        for turn in turns[-60:]:
            role = "USER" if str(turn.get("role")) == "user" else "GRID"
            content = str(turn.get("content") or "").strip().replace("\n", " ")
            if content:
                lines.append(f"{role}: {content[:500]}")
        if not lines:
            return "No conversation transcript to summarize yet."
        prompt = (
            "Summarize this conversation in 2-4 sentences for long-term memory search. "
            "Focus on the user's goals, decisions, facts learned, open tasks and outcomes. "
            "Be specific and do not invent details."
        )
        try:
            summary = self.backend.chat(
                [
                    {"role": "system", "content": prompt},
                    {"role": "user", "content": "\n".join(lines)[:7000]},
                ],
                temperature=0.2,
            )
        except Exception as exc:
            return f"Could not summarize session: {exc}"
        summary = str(summary or "").strip()
        if not summary:
            return "Could not summarize session (empty reply)."
        stored = False
        try:
            stored = self._transcript().store_summary(
                sid, summary, project=project
            )
        except TypeError:
            try:
                stored = self._transcript().store_summary(sid, summary)
            except Exception:
                stored = False
        except Exception:
            stored = False
        suffix = "" if stored else " (not indexed)"
        return f"Session summary saved for {sid}{suffix}:\n{summary}"

    def consolidate(self) -> str:
        db = getattr(self, "db", None)
        if db is None:
            return "Memory store is unavailable."
        try:
            counts = db.consolidate_memory()
        except Exception as exc:
            return f"Consolidation failed: {exc}"
        atoms = int(counts.get("atoms", 0) or 0)
        scenarios = int(counts.get("scenarios", 0) or 0)
        if not atoms and not scenarios:
            return "Memory already consolidated - no duplicate atoms or scenarios found."
        return (
            f"Consolidated memory: merged {atoms} duplicate atom(s) and "
            f"{scenarios} duplicate scenario(s)."
        )

    def user_model_text(self) -> str:
        self._sync_user_model_from_profile()
        described = self._user_model().describe()
        return ("User model (inferred):\n" + described) if described else "No user model traits yet."

    def user_model_entries(self) -> List[Dict[str, Any]]:
        self._sync_user_model_from_profile()
        return self._user_model().entries()

    def after_turn(self, user_text: str, assistant_text: str, session_id: str = "local") -> None:
        """Post-turn hook: index transcript, detect nudges, sync model, advance distill."""
        text = str(user_text or "").strip()
        reply = str(assistant_text or "").strip()
        if not text or not reply or reply.startswith("[Conversation error]"):
            return
        project = self.current_project()
        try:
            transcript = self._transcript()
            expected = (text[:4000].strip(), reply[:4000].strip())
            if transcript.last_pair(session_id) != expected:
                try:
                    transcript.append_pair(
                        session_id, text, reply, project=project
                    )
                except TypeError:
                    transcript.append_pair(session_id, text, reply)
        except Exception as exc:
            note_swallowed(exc)
        try:
            self.observe_turn(text)
        except Exception as exc:
            note_swallowed(exc)
        try:
            self._sync_user_model_from_profile()
        except Exception as exc:
            note_swallowed(exc)
        try:
            self.tick()
        except Exception as exc:
            note_swallowed(exc)
        try:
            self._maybe_background_summary(session_id)
        except Exception as exc:
            note_swallowed(exc)

    def _load_persona(self) -> str:
        try:
            with open(_persona_file(), "r", encoding="utf-8") as f:
                return f.read().strip()
        except FileNotFoundError:
            return ""

    def _save_persona(self):
        try:
            with open(_persona_file(), "w", encoding="utf-8") as f:
                f.write(self._persona.strip() + "\n")
        except (OSError, PermissionError):
            pass

    PROFILE_HEADER = (
        "# User Profile\n\n"
        "_Durable facts the user shared. Edit this file or use "
        "/memory add <fact>._\n\n"
        "## Remembered facts"
    )
    REMEMBERED_SECTION = "## Remembered facts"
    SECRET_RE = re.compile(
        r"(?i)\b(?:api[_-]?key|password|passwd|secret|token|private[_-]?key|"
        r"seed phrase|recovery code)\b|"
        r"\b(?:sk-[A-Za-z0-9]{8,}|ghp_[A-Za-z0-9]{8,}|AKIA[0-9A-Z]{12,}|"
        r"xox[baprs]-[A-Za-z0-9-]{8,})"
    )
    ASSISTANT_FACT_RE = re.compile(
        r"(?i)\b(?:tinagrid|grid platform|4-tier memory|osint and field-ops|"
        r"the user identifies themselves|the user is built on|"
        r"the user functions as|assistant identity)\b"
    )

    def _reload(self) -> None:
        current = self._load_persona()
        if current != self._persona:
            self._persona = current

    def _ensure_profile_header(self) -> None:
        if not self._persona.strip():
            self._persona = self.PROFILE_HEADER

    def _add_fact(self, fact: str) -> None:
        """Insert a fact under the remembered-facts section, before Boundaries."""
        entry = f"- {fact}"
        lines = (self._persona or "").splitlines()
        section = next(
            (
                index
                for index, line in enumerate(lines)
                if line.strip().lower() == self.REMEMBERED_SECTION.lower()
            ),
            None,
        )
        if section is not None:
            end = len(lines)
            for index in range(section + 1, len(lines)):
                if lines[index].startswith("## "):
                    end = index
                    break
            insert_at = end
            while insert_at > section + 1 and not lines[insert_at - 1].strip():
                insert_at -= 1
            lines.insert(insert_at, entry)
        else:
            boundary = next(
                (
                    index
                    for index, line in enumerate(lines)
                    if line.strip().lower() == "## boundaries & notes"
                ),
                None,
            )
            if boundary is None:
                if lines and lines[-1].strip():
                    lines.append("")
                lines.extend([self.REMEMBERED_SECTION, entry])
            else:
                lines[boundary:boundary] = [self.REMEMBERED_SECTION, entry, ""]
        self._persona = "\n".join(lines).rstrip() + "\n"

    def _profile_lines(self) -> List[str]:
        return [
            line.strip()
            for line in (self._persona or "").splitlines()
            if line.strip().startswith("-")
        ]

    @staticmethod
    def _fact_key(text: str) -> str:
        return re.sub(r"[^a-z0-9 ]+", " ", (text or "").lower()).strip()

    @staticmethod
    def _clean_fact(fact: str) -> str:
        fact = re.sub(r"^\s*[-*]\s*", "", (fact or "").strip())
        fact = fact.replace("**", "").replace("*", "")
        fact = re.sub(r"^(?:user|fact)\s*[:\-]\s*", "", fact, flags=re.I)
        fact = re.sub(r"^[\s#>]+", "", fact)
        fact = re.sub(r"\s+", " ", fact).strip().rstrip(".")
        return fact[:500].strip()

    def _profile_fact_hash(self, fact: str) -> str:
        from grid_db import memory_content_hash

        return memory_content_hash("profile", fact)

    def _record_profile_provenance(self, fact: str, source_kind: str = "user") -> None:
        if self.db is None:
            return
        try:
            digest = self._profile_fact_hash(fact)
            self.db.set_memory_provenance(
                "profile",
                digest,
                text=fact,
                source_kind=source_kind,
                turn_start=self.turn,
                turn_end=self.turn,
            )
        except Exception as exc:
            note_swallowed(exc)

    def _profile_tombstoned(self, fact: str) -> bool:
        if self.db is None:
            return False
        try:
            return bool(self.db._is_tombstoned("profile", fact))
        except Exception:
            return False

    def _find_profile_conflict(self, fact: str) -> str:
        """Return an existing profile fact explicitly superseded by ``fact``."""
        try:
            from grid_core.memory_quality import conflict_match, quality_settings

            cfg = _load_config() or {}
            threshold = float(
                quality_settings(cfg).get("conflict_threshold", 0.34)
            )
        except Exception:
            from grid_core.memory_quality import conflict_match

            threshold = 0.34
        for line in self._profile_lines():
            existing = self._clean_fact(line.lstrip("- "))
            if existing and conflict_match(existing, fact, threshold=threshold):
                return existing
        return ""

    def _replace_profile_fact(self, old_fact: str, new_fact: str) -> int:
        old_key = self._fact_key(old_fact)
        kept = []
        removed = 0
        for line in (self._persona or "").splitlines():
            if line.strip().startswith("-") and old_key and self._fact_key(
                line.lstrip("- ")
            ) == old_key:
                removed += 1
                continue
            kept.append(line)
        self._persona = "\n".join(kept).strip()
        self._add_fact(new_fact)
        self._save_persona()
        if self.db is not None and old_fact:
            try:
                self.db.set_memory_provenance(
                    "profile",
                    self._profile_fact_hash(old_fact),
                    text=old_fact,
                    source_kind="superseded",
                    status="superseded",
                    turn_start=self.turn,
                    turn_end=self.turn,
                )
            except Exception as exc:
                note_swallowed(exc)
        try:
            self._user_model().forget(old_fact)
        except Exception as exc:
            note_swallowed(exc)
        self._record_profile_provenance(new_fact, source_kind="user")
        self._record_user_model_fact(new_fact, source="user")
        return removed

    def remember(self, fact: str) -> str:
        """Append one durable user fact to grid_persona.md."""
        fact = self._clean_fact(fact)
        if not fact:
            return "Nothing to remember."
        if self.SECRET_RE.search(fact):
            return "I won't store credentials or secrets in the user profile."
        if self._profile_tombstoned(fact):
            return f"Not re-adding a forgotten fact: {fact}"
        self._reload()
        existing = {self._fact_key(line.lstrip("- ")) for line in self._profile_lines()}
        if self._fact_key(fact) in existing:
            return f"Already in your profile: {fact}"
        conflict = self._find_profile_conflict(fact)
        if conflict:
            self._replace_profile_fact(conflict, fact)
            return f"Updated in your profile: {fact}"
        self._ensure_profile_header()
        self._add_fact(fact)
        self._save_persona()
        self._record_profile_provenance(fact, source_kind="user")
        self._record_user_model_fact(fact, source="user")
        return f"Saved to your profile: {fact}"

    def forget(self, fact: str) -> str:
        """Remove profile facts containing the given text."""
        key = self._fact_key(fact)
        if not key:
            return "Nothing to forget."
        self._reload()
        kept = []
        removed_facts = []
        for line in (self._persona or "").splitlines():
            if line.strip().startswith("-") and key in self._fact_key(line):
                removed_facts.append(line.strip().lstrip("- ").strip())
                continue
            kept.append(line)
        removed = len(removed_facts)
        if not removed:
            return f"No profile fact matched: {fact}"
        self._persona = "\n".join(kept).strip()
        self._save_persona()
        if self.db is not None:
            for removed_fact in removed_facts:
                try:
                    digest = self._profile_fact_hash(removed_fact)
                    self.db.add_memory_tombstone(
                        "profile", removed_fact, "forgotten by user"
                    )
                    self.db.set_memory_provenance(
                        "profile",
                        digest,
                        text=removed_fact,
                        source_kind="profile",
                        status="forgotten",
                    )
                except Exception as exc:
                    note_swallowed(exc)
        for removed_fact in removed_facts:
            try:
                self._user_model().forget(removed_fact)
            except Exception as exc:
                note_swallowed(exc)
        return f"Removed {removed} profile fact(s) matching: {fact}"

    def profile_text(self) -> str:
        self._reload()
        if not self._profile_lines():
            return (
                "Your user profile is empty. Add facts with "
                "/memory add <fact> or say 'remember that ...'."
            )
        return self._persona.strip()

    def profile_facts(self) -> str:
        """Profile sections except the Boundaries/notes instructions."""
        self._reload()
        lines = []
        skip = False
        for line in (self._persona or "").splitlines():
            if line.startswith("## "):
                skip = line.strip().lower() == "## boundaries & notes"
            if not skip:
                lines.append(line)
        return "\n".join(lines).strip()

    def clear_profile(self) -> str:
        self._persona = ""
        self._save_persona()
        try:
            self._user_model().clear()
        except Exception as exc:
            note_swallowed(exc)
        return "User profile cleared."

    def _merge_facts(self, facts: List[str], source_kind: str = "distilled") -> int:
        """Merge facts with dedupe, tombstone and secret filtering. Returns added count."""
        self._reload()
        self._ensure_profile_header()
        existing = {self._fact_key(line.lstrip("- ")) for line in self._profile_lines()}
        added = 0
        for raw in facts:
            fact = self._clean_fact(raw)
            if not fact or self.SECRET_RE.search(fact):
                continue
            if self._profile_tombstoned(fact):
                continue
            key = self._fact_key(fact)
            if not key or key in existing:
                continue
            self._add_fact(fact)
            existing.add(key)
            self._record_profile_provenance(fact, source_kind=source_kind)
            self._record_user_model_fact(fact, source=source_kind)
            added += 1
        if added:
            self._save_persona()
        return added

    def backfill_profile(self, batch_size: int = 20, progress=None) -> int:
        """Extract durable user facts from previous user turns.

        This only writes grid_persona.md; it does not touch DuckDB, so it can
        run while the resident owns the database.
        """
        if self.memory is None or not self.memory.history:
            return 0
        select_re = re.compile(
            r"\b(?:i|i'm|i am|my|me|we|our|mine|myself)\b", re.IGNORECASE
        )
        skip_re = re.compile(
            r"^\s*(?:/|remember\b|forget\b|ping\b|dns\b|weather\b|"
            r"show me my system|what is my (?:local ip|system)|"
            r"list (?:files|directory)|who are you|what model|"
            r"summarize this session|recall something|"
            r"what have you been doing|what is the iss|"
            r"what (?:radio|osint) tools)\b",
            re.IGNORECASE,
        )
        seen = set()
        user_messages = []
        for turn in self.memory.history:
            if turn.get("role") != "user":
                continue
            message = (turn.get("content") or "").strip().replace("\n", " ")
            if len(message) < 8 or skip_re.search(message):
                continue
            if not select_re.search(message):
                continue
            key = message.lower()
            if key in seen:
                continue
            seen.add(key)
            user_messages.append(message[:1200])
        if not user_messages:
            return 0

        prompt = (
            "You are extracting a durable user profile for a local AI assistant.\n"
            "From the USER messages below, extract only stable facts about the user: "
            "name, location/timezone, language, preferences, answer style, projects, "
            "tools they use, boundaries, and recurring needs.\n"
            "Exclude system specs, IPs, CPU/GPU, weather, tool outputs, one-off tasks, "
            "test commands, greetings, generic questions, the assistant's identity, "
            "and all credentials, API keys, passwords, email addresses and phone numbers.\n"
            "Only include facts the user explicitly stated or clearly demonstrated. "
            "If unsure, omit it. Do not describe the assistant, GRID, or TinaGrid. "
            "The USER messages may contain pasted social posts written as TinaGrid; "
            "ignore those for the profile.\n"
            "Output one bullet per fact, max 8, or NONE."
        )
        total_batches = (len(user_messages) + batch_size - 1) // batch_size
        added = 0
        for batch_no, start in enumerate(range(0, len(user_messages), batch_size), 1):
            batch = user_messages[start : start + batch_size]
            if progress:
                try:
                    progress(
                        f"profile batch {batch_no}/{total_batches} "
                        f"({len(batch)} user messages)"
                    )
                except Exception as exc:
                    note_swallowed(exc)
            try:
                response = self.backend.chat(
                    [
                        {"role": "system", "content": prompt},
                        {"role": "user", "content": "\n".join(f"- {m}" for m in batch)},
                    ],
                    temperature=0.2,
                )
            except Exception:
                continue
            facts = []
            for line in (response or "").splitlines():
                line = line.strip()
                if not line or line.upper() == "NONE":
                    continue
                fact = self._clean_fact(line)
                if len(fact) < 4:
                    continue
                if self.ASSISTANT_FACT_RE.search(fact):
                    continue
                if "@" in fact or re.search(r"\+?\d[\d -]{7,}\d", fact):
                    continue
                facts.append(fact)
            added += self._merge_facts(facts, source_kind="backfill")
        return added

    def offload(self, tool_name: str, result: str, target: str = "") -> str:
        """Write full verbatim tool output to a ref file, return its id."""
        rid = uuid.uuid4().hex[:10]
        path = os.path.join(_refs_dir(), f"{rid}.md")
        try:
            with open(path, "w", encoding="utf-8") as f:
                f.write(result)
        except (OSError, PermissionError):
            pass
        try:
            if _tools().ref_index is None:
                _tools().ref_index = RefIndex(_refs_dir())
            _tools().ref_index.index_file(rid, result, tool_name, target)
        except Exception as exc:
            note_swallowed(exc)
        if self.db is not None:
            try:
                self.db.store_memory_ref(rid, tool_name, target, result[:500], path)
            except Exception as exc:
                note_swallowed(exc)
        return rid

    def read_ref(self, ref_id: str) -> str:
        ref_id = str(ref_id or "").strip()
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", ref_id):
            return "(invalid ref id)"
        path = os.path.join(_refs_dir(), f"{ref_id}.md")
        try:
            with open(path, "r", encoding="utf-8") as f:
                return f.read()
        except FileNotFoundError:
            return f"(ref {ref_id} not found)"

    def build_context(self, user_input: str) -> str:
        """Profile, inferred user model, recalled facts, past sessions and nudges."""
        blocks = []
        self._reload()
        if self._profile_lines():
            blocks.append(
                "=== USER PROFILE (durable facts the user shared) ===\n"
                "Use these facts about the user; do not ask them to repeat them.\n"
                + self._persona.strip()
            )
        try:
            self._sync_user_model_from_profile()
            described = self._user_model().describe()
            if described:
                blocks.append(
                    "=== USER MODEL (inferred preferences; use gently) ===\n"
                    + described
                )
        except Exception as exc:
            note_swallowed(exc)
        project = self.current_project()
        cfg = None
        try:
            cfg = _load_config() or {}
        except Exception:
            cfg = {}
        if self.db is not None:
            try:
                recalled = hybrid_recall(
                    self.db,
                    user_input,
                    cfg,
                    limit=5,
                    project=project or None,
                )
                if recalled:
                    blocks.append("=== RECALLED MEMORY (relevant context) ===\n" + recalled)
            except Exception:
                try:
                    recalled = self.db.search_memory(user_input, 5)
                    if recalled:
                        blocks.append("=== RECALLED MEMORY (relevant context) ===\n" + recalled)
                except Exception as exc:
                    note_swallowed(exc)
        try:
            matches = self.search_transcripts(user_input, limit=3)
            if matches:
                blocks.append(
                    "=== PAST SESSION MATCHES (transcript search) ===\n"
                    + TranscriptIndex.format_rows(matches)
                )
        except Exception as exc:
            note_swallowed(exc)
        try:
            pending = self.pending_nudges()[:3]
            if pending:
                lines = [
                    "=== MEMORY NUDGES (candidate durable facts from recent turns) ===",
                ]
                for item in pending:
                    lines.append(f"- [{item.get('id')}] {item.get('text')}")
                lines.append(
                    "Save with /memory nudge accept <id> or dismiss with /memory nudge dismiss <id>."
                )
                blocks.append("\n".join(lines))
        except Exception as exc:
            note_swallowed(exc)
        return "\n\n".join(blocks)

    def profile_entries(self) -> List[Dict[str, Any]]:
        """Profile facts with their provenance, for the memory API/UI."""
        self._reload()
        entries = []
        for line in self._profile_lines():
            fact = line.lstrip("- ").strip()
            if not fact:
                continue
            prov = {}
            if self.db is not None:
                try:
                    prov = self.db.get_memory_provenance(
                        "profile", self._profile_fact_hash(fact)
                    )
                except Exception:
                    prov = {}
            entries.append({
                "layer": "profile",
                "item_id": self._profile_fact_hash(fact),
                "text": fact,
                "provenance": prov,
            })
        return entries

    def memory_list_text(self, limit: int = 50) -> str:
        entries = self.profile_entries()
        lines = []
        if entries:
            lines.append("PROFILE")
            for entry in entries:
                lines.append(f"- [profile · {entry['item_id'][:8]}] {entry['text']}")
        if self.db is not None:
            rows = self.db.list_memory_items(limit=limit)
            if rows:
                lines.append("")
                lines.append("STORED MEMORY")
                for row in rows:
                    prov = row.get("provenance") or {}
                    meta = [row.get("layer", "memory")]
                    if prov.get("source_kind"):
                        meta.append(str(prov["source_kind"]))
                    if prov.get("source_session"):
                        meta.append("session " + str(prov["source_session"])[:8])
                    if prov.get("turn_start") or prov.get("turn_end"):
                        meta.append(f"turns {prov.get('turn_start', 0)}-{prov.get('turn_end', 0)}")
                    lines.append(
                        f"- [{' · '.join(meta)}] {row.get('item_id')}: {row.get('text')}"
                    )
        return "\n".join(lines).strip() or "No stored memory yet."

    def distill(self, pairs: List[Dict[str, str]]):
        """One LLM call to turn recent turns into persona + atoms + scenario."""
        if not pairs:
            return
        conv = []
        for m in pairs:
            role = "USER" if m.get("role") == "user" else "GRID"
            conv.append(f"{role}: {str(m.get('content', ''))[:600]}")
        conv_text = "\n".join(conv[:18])
        prompt = (
            "Distill the conversation below into GRID's long-term memory fields.\n"
            "Output ONLY these three sections, using a plain value per line after each header:\n"
            "PERSONA: durable facts/preferences about the USER (or NONE). Only facts the "
            "user stated or clearly demonstrated. Never put system specs, IPs, CPU, weather, "
            "tool results, one-off tasks, or the assistant's identity here. One bullet per fact.\n"
            "ATOMS: each useful standalone fact on its own line starting with '- ' (or NONE)\n"
            "SCENARIO: one line '<short title>: <one sentence summary of any completed task>' (or NONE)\n"
        )
        try:
            resp = self.backend.chat(
                [
                    {"role": "system", "content": prompt},
                    {"role": "user", "content": conv_text},
                ],
                temperature=0.2,
            )
        except Exception:
            return
        self._ingest(resp)

    def _ingest(self, resp: str):
        text = (resp or "").strip()
        sec = None
        new_persona = []
        atoms = []
        scenario = None
        for line in text.splitlines():
            line = line.strip()
            if not line:
                continue
            up = line.upper()
            if up.startswith("PERSONA"):
                sec = "persona"
            elif up.startswith("ATOMS"):
                sec = "atoms"
            elif up.startswith("SCENARIO"):
                sec = "scenario"
                continue
            else:
                if sec == "persona":
                    if line.upper() == "NONE":
                        pass
                    elif any(k in line.upper() for k in ("(NONE)", "FACTS/PREFERENCES", "DURABLE FACTS")):
                        pass
                    else:
                        new_persona.append(line.lstrip("-").strip().rstrip("."))
                elif sec == "atoms":
                    if line.upper() != "NONE":
                        atoms.append(line.lstrip("-").strip().rstrip("."))
                elif sec == "scenario":
                    if line.upper() != "NONE" and scenario is None:
                        if ":" in line:
                            title, body = line.split(":", 1)
                            scenario = (title.strip(), body.strip())
                        else:
                            scenario = (line, "")

        if new_persona:
            self._merge_facts(new_persona, source_kind="distill")

        if (atoms or scenario) and self.db is not None:
            project = self.current_project()
            try:
                for a in atoms:
                    kw = " ".join(re.findall(r"[A-Za-z0-9]{3,}", a.lower()))[:300]
                    self.db.add_memory_atom(
                        a, kw, self.turn,
                        source_kind="distill",
                        turn_start=max(0, self.turn - _distill_every()),
                        turn_end=self.turn,
                        project=project,
                    )
                if scenario:
                    title, body = scenario
                    self.db.add_memory_scenario(
                        title, body,
                        max(0, self.turn - _distill_every()), self.turn,
                        source_kind="distill",
                        project=project,
                    )
            except Exception as exc:
                note_swallowed(exc)

    def tick(self):
        self.turn += 1
        if self.turn % _distill_every() == 0:
            pairs = self.memory.history[-(_distill_every() * 2):]
            self.distill(pairs)

    # -- optional background session summaries ---------------------------
    def _summary_settings(self) -> Dict[str, Any]:
        try:
            cfg = _load_config() or {}
        except Exception:
            cfg = {}
        memory = cfg.get("memory") if isinstance(cfg, dict) else {}
        memory = memory if isinstance(memory, dict) else {}
        raw = memory.get("summaries")
        if not isinstance(raw, dict):
            raw = memory.get("background_summaries")
        raw = raw if isinstance(raw, dict) else {}
        enabled = bool(raw.get("enabled", False))
        if isinstance(raw.get("enabled"), str):
            enabled = raw["enabled"].strip().lower() in (
                "1", "true", "yes", "on", "enabled",
            )
        try:
            every = max(2, min(100, int(raw.get("every_turns") or 8)))
        except (TypeError, ValueError):
            every = 8
        try:
            max_wait = max(1.0, min(120.0, float(raw.get("max_wait_seconds") or 15)))
        except (TypeError, ValueError):
            max_wait = 15.0
        background = raw.get("background", True)
        if isinstance(background, str):
            background = background.strip().lower() not in (
                "0", "false", "no", "off", "disabled",
            )
        state_file = str(raw.get("state_file") or "").strip()
        if not state_file:
            state_file = os.path.join(_refs_dir(), "summary_state.json")
        return {
            "enabled": enabled,
            "every_turns": every,
            "background": bool(background),
            "max_wait_seconds": max_wait,
            "state_file": state_file,
        }

    def _load_summary_state(self, path: str) -> Dict[str, Any]:
        try:
            with open(path, "r", encoding="utf-8") as handle:
                data = json.load(handle)
            return data if isinstance(data, dict) else {}
        except Exception:
            return {}

    def _save_summary_state(self, path: str, data: Dict[str, Any]) -> None:
        try:
            directory = os.path.dirname(path)
            if directory:
                os.makedirs(directory, exist_ok=True)
            temp = path + ".tmp"
            with open(temp, "w", encoding="utf-8") as handle:
                json.dump(data, handle, indent=2)
            os.replace(temp, path)
        except Exception as exc:
            note_swallowed(exc)

    def _summary_saved(
        self, session_id: str, summary: str, source: str = "summary"
    ) -> bool:
        try:
            try:
                return bool(
                    self._transcript().store_summary(
                        session_id,
                        summary,
                        source=source,
                        project=self.current_project(),
                    )
                )
            except TypeError:
                return bool(self._transcript().store_summary(session_id, summary, source=source))
        except Exception:
            return False

    def _get_summary_worker(self, settings: Dict[str, Any]):
        worker = getattr(self, "_summary_bg_worker", None)
        if worker is not None:
            return worker
        from grid_core.background_summary import BackgroundSummarizer

        state_file = str(settings.get("state_file") or "")

        def on_done(session_id: str, result: Dict[str, Any]) -> None:
            if not state_file:
                return
            state = self._load_summary_state(state_file)
            state[session_id] = {
                "turns": int(result.get("turns") or 0),
                "source": str(result.get("source") or ""),
                "fallback": bool(result.get("fallback")),
                "updated_at": time.time(),
            }
            self._save_summary_state(state_file, state)

        worker = BackgroundSummarizer(
            backend=self.backend,
            save_summary=self._summary_saved,
            max_wait_seconds=float(settings.get("max_wait_seconds") or 15),
            on_done=on_done,
        )
        self._summary_bg_worker = worker
        return worker

    def _maybe_background_summary(self, session_id: str = "local") -> bool:
        settings = self._summary_settings()
        if not settings.get("enabled"):
            return False
        try:
            turns = self._transcript().session_turns(session_id)
        except Exception:
            return False
        turns = [
            turn
            for turn in turns
            if str(turn.get("role") or "") in ("user", "assistant")
        ]
        count = len(turns)
        if count < int(settings["every_turns"]):
            return False
        state = self._load_summary_state(str(settings["state_file"]))
        last = int((state.get(session_id) or {}).get("turns") or 0)
        if count - last < int(settings["every_turns"]):
            return False
        worker = self._get_summary_worker(settings)
        if settings.get("background", True):
            scheduled = worker.schedule(session_id, turns)
            if scheduled:
                # Avoid duplicate scheduling before the worker finishes.
                state[session_id] = {
                    **(state.get(session_id) or {}),
                    "turns": count,
                    "pending": True,
                    "updated_at": time.time(),
                }
                self._save_summary_state(str(settings["state_file"]), state)
            return scheduled
        state[session_id] = {
            "turns": count,
            "updated_at": time.time(),
        }
        self._save_summary_state(str(settings["state_file"]), state)
        worker.summarize_now(session_id, turns)
        return True

    def flush_background_summaries(self, timeout: float = 20.0) -> Dict[str, Any]:
        worker = getattr(self, "_summary_bg_worker", None)
        if worker is None:
            return {}
        return worker.wait(timeout=timeout)
