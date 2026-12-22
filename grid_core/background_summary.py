"""Background session summaries with deterministic fallback.

Optional, local-first summaries for long conversations. Model calls happen on a
daemon worker; if the backend is unavailable, returns an error or produces no
text, a deterministic summary is saved instead. No automatic model downloads or
retries are performed.
"""

from __future__ import annotations

from grid_core.errors import note_swallowed

import threading
import time
from typing import Any, Callable, Dict, List, Optional

from grid_core.compaction import build_checkpoint_with_info


def deterministic_summary(turns: List[Dict[str, Any]], max_chars: int = 700) -> str:
    """Build a compact deterministic summary from conversation turns."""
    messages = [
        {
            "role": str(turn.get("role") or "user"),
            "content": str(turn.get("content") or ""),
        }
        for turn in (turns or [])
        if isinstance(turn, dict) and str(turn.get("content") or "").strip()
    ]
    if not messages:
        return "No conversation content to summarize."
    text, structure = build_checkpoint_with_info(messages, max_chars=max_chars)
    parts: List[str] = []
    goal = str(structure.get("goal") or "").strip()
    if goal:
        parts.append(f"Goal: {goal}")
    requests = [
        item for item in (structure.get("requests") or [])[-3:] if item != goal
    ]
    if requests:
        parts.append("Requests: " + " | ".join(requests))
    decisions = structure.get("decisions") or []
    if decisions:
        parts.append("Decisions: " + " | ".join(decisions[:3]))
    open_items = structure.get("open_items") or []
    if open_items:
        parts.append("Open items: " + " | ".join(open_items[:4]))
    files = structure.get("files") or []
    if files:
        parts.append("Files: " + ", ".join(files[:6]))
    summary = ". ".join(part.strip(" .") for part in parts if part.strip(" ."))
    if not summary:
        summary = " ".join(str(m.get("content") or "") for m in messages)[:400]
    return (summary or text[:max_chars])[:max_chars]


class BackgroundSummarizer:
    """Schedule local model summaries without blocking conversation turns."""

    def __init__(
        self,
        backend: Any = None,
        save_summary: Optional[Callable[[str, str, str], bool]] = None,
        *,
        config: Optional[Dict[str, Any]] = None,
        max_wait_seconds: float = 15.0,
        on_done: Optional[Callable[[str, Dict[str, Any]], None]] = None,
    ):
        self.backend = backend
        self.save_summary = save_summary
        self.config = config if isinstance(config, dict) else {}
        try:
            self.max_wait_seconds = max(
                0.5, min(120.0, float(max_wait_seconds or 15.0))
            )
        except (TypeError, ValueError):
            self.max_wait_seconds = 15.0
        self.on_done = on_done
        self._threads: Dict[str, threading.Thread] = {}
        self._lock = threading.Lock()
        self._results: Dict[str, Dict[str, Any]] = {}

    def _model_summary(
        self, session_id: str, turns: List[Dict[str, Any]], deterministic: str
    ) -> str:
        chat = getattr(self.backend, "chat", None)
        if not callable(chat):
            return ""
        lines: List[str] = []
        budget = 4500
        for turn in turns[-40:]:
            role = "USER" if str(turn.get("role")) == "user" else "GRID"
            content = str(turn.get("content") or "").strip().replace("\n", " ")
            if not content:
                continue
            entry = f"{role}: {content[:500]}"
            if len(entry) > budget:
                break
            lines.append(entry)
            budget -= len(entry)
        if not lines:
            return ""
        prompt = (
            "Summarize this conversation for long-term memory search in 2-4 "
            "sentences. Keep the user's goal, decisions, concrete facts, files "
            "and open tasks. Never invent details. Do not mention this instruction."
        )
        try:
            reply = chat(
                [
                    {"role": "system", "content": prompt},
                    {
                        "role": "user",
                        "content": (
                            f"Deterministic notes:\n{deterministic[:600]}\n\n"
                            f"Turns:\n" + "\n".join(lines)
                        ),
                    },
                ],
                temperature=0.2,
            )
        except Exception:
            return ""
        text = str(reply or "").strip()
        if (
            not text
            or text.lower().startswith("[error]")
            or text.strip(" .()[]").lower() in ("none", "n/a", "no summary")
        ):
            return ""
        return text[:1200]

    def summarize_now(
        self, session_id: str, turns: List[Dict[str, Any]]
    ) -> Dict[str, Any]:
        sid = str(session_id or "local").strip()[:80] or "local"
        clean_turns = [dict(turn) for turn in (turns or []) if isinstance(turn, dict)]
        deterministic = deterministic_summary(clean_turns)
        model_text = self._model_summary(sid, clean_turns, deterministic)
        source = "model" if model_text else "deterministic"
        fallback = not bool(model_text)
        summary = model_text or deterministic
        saved = False
        if callable(self.save_summary):
            try:
                saved = bool(self.save_summary(sid, summary, source))
            except Exception:
                saved = False
        result = {
            "ok": True,
            "session_id": sid,
            "summary": summary,
            "source": source,
            "fallback": fallback,
            "saved": saved,
            "turns": len(clean_turns),
        }
        with self._lock:
            self._results[sid] = result
            self._threads.pop(sid, None)
        if callable(self.on_done):
            try:
                self.on_done(sid, result)
            except Exception as exc:
                note_swallowed(exc, "background_summary.BackgroundSummarizer.summarize_now")
        return result

    def schedule(self, session_id: str, turns: List[Dict[str, Any]]) -> bool:
        sid = str(session_id or "local").strip()[:80] or "local"
        with self._lock:
            existing = self._threads.get(sid)
            if existing is not None and existing.is_alive():
                return False
            thread = threading.Thread(
                target=self._run_scheduled,
                args=(sid, [dict(turn) for turn in (turns or []) if isinstance(turn, dict)]),
                name=f"grid-summary-{sid[:12]}",
                daemon=True,
            )
            self._threads[sid] = thread
            thread.start()
            return True

    def _run_scheduled(self, session_id: str, turns: List[Dict[str, Any]]) -> None:
        try:
            self.summarize_now(session_id, turns)
        except Exception as exc:
            with self._lock:
                self._results[session_id] = {
                    "ok": False,
                    "session_id": session_id,
                    "error": f"{exc.__class__.__name__}: {exc}",
                }
                self._threads.pop(session_id, None)

    def wait(self, timeout: Optional[float] = None) -> Dict[str, Dict[str, Any]]:
        deadline = time.monotonic() + (
            float(timeout) if timeout is not None else self.max_wait_seconds + 1.0
        )
        while True:
            with self._lock:
                threads = [t for t in self._threads.values() if t.is_alive()]
            if not threads:
                break
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                break
            for thread in threads:
                thread.join(min(0.1, max(0.0, remaining)))
        with self._lock:
            return {key: dict(value) for key, value in self._results.items()}

    flush = wait
