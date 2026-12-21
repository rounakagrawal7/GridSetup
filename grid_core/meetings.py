"""Local-first meeting notes for GRID.

Meetings are stored only under ``refs/meetings/<id>/`` as JSON + Markdown +
plain-text transcript, with a local SQLite FTS5 index for search. No audio or
notes leave the machine. Optional local speech-to-text uses GRID's existing
``grid_core.stt`` engines; there is no cloud fallback. Life commitments and
``.ics`` calendar files are only written by explicit ``apply``/``calendar``
subcommands.

The extraction (summary, decisions, action items, follow-ups, risks, quotes)
is deterministic and offline so it works without an LLM. Speaker labels and
timestamps are preserved when present in the transcript/segments; nothing is
fabricated or auto-diarized.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import sqlite3
import tempfile
import time
import uuid
from contextlib import closing
from datetime import date, datetime, time as dtime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Optional, Tuple

from grid_core.errors import note_swallowed


DEFAULT_DIR = Path("refs") / "meetings"
MAX_TRANSCRIPT_CHARS = 2_000_000
MAX_MEETING_BYTES = 8_000_000
MAX_ACTIONS = 60
MAX_ITEMS = 40
MAX_QUOTES = 30
ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{2,80}$")
TIMESTAMP_CLOCK_RE = re.compile(
    r"^\[?(\d{1,2}:\d{2}(?::\d{2})?)\]?(?:[,.]\d{1,3})?$"
)
LINE_TIMESTAMP_RE = re.compile(
    r"^\[?(\d{1,2}:\d{2}(?::\d{2})?)\]?\s*(?:[-:]\s*)?(.*)$"
)
CUE_TIME_RE = re.compile(
    r"(\d{1,2}:\d{2}(?::\d{2})?)[,.]\d{1,3}\s*-->\s*"
    r"(\d{1,2}:\d{2}(?::\d{2})?)[,.]\d{1,3}"
)
SPEAKER_PREFIX_RE = re.compile(r"^([A-Za-z][A-Za-z0-9 ._'()\-]{0,40}):\s+(.+)$")
NON_SPEAKER_LABELS = {
    "decision",
    "decisions",
    "action",
    "action item",
    "actions",
    "todo",
    "to-do",
    "task",
    "risk",
    "risks",
    "blocker",
    "concern",
    "issue",
    "follow up",
    "follow-up",
    "followup",
    "next step",
    "summary",
    "note",
    "notes",
    "quote",
    "topic",
    "agenda",
    "attendees",
    "participants",
    "owner",
    "due",
    "date",
    "time",
    "location",
    "link",
    "source",
}
STOPWORDS = {
    "about", "above", "after", "again", "against", "also", "among", "because",
    "been", "before", "being", "below", "between", "both", "but", "can", "could",
    "did", "does", "doing", "down", "during", "each", "few", "for", "from",
    "further", "had", "has", "have", "having", "her", "here", "hers", "herself",
    "him", "himself", "his", "how", "into", "its", "itself", "just", "more",
    "most", "myself", "nor", "not", "now", "off", "once", "only", "other", "our",
    "ours", "ourselves", "out", "over", "own", "same", "she", "should", "some",
    "such", "than", "that", "the", "their", "theirs", "them", "themselves",
    "then", "there", "these", "they", "this", "those", "through", "too", "under",
    "until", "very", "was", "we", "were", "what", "when", "where", "which",
    "while", "who", "whom", "why", "will", "with", "would", "you", "your",
    "yours", "yourself", "yourselves", "i", "im", "ive", "well", "were", "yet",
    "aren", "isn", "wasn", "weren", "won", "wouldn", "couldn", "shouldn",
    "don", "doesn", "didn", "let", "lets", "going", "get", "got", "make",
}
DECISION_LABEL_RE = re.compile(
    r"^(?:decision|decided|agreed|agreement|resolution|resolved)\s*[:\-]\s*(.+)$",
    re.IGNORECASE,
)
DECISION_SPEECH_RE = re.compile(
    r"(?i)\b(?:we(?:'ve| have)? (?:decided|agreed)(?: to| on| that)?|"
    r"decided to|final(?:ized)? (?:decision|call)(?: is)?|"
    r"we'll go with|going with)\s+(.+)$"
)
ACTION_LABEL_RE = re.compile(
    r"^(?:action item|action|todo|to-do|task|next step)\s*[:\-]\s*(.+)$",
    re.IGNORECASE,
)
FOLLOWUP_LABEL_RE = re.compile(
    r"^(?:follow[- ]?up|followup)\s*[:\-]\s*(.+)$",
    re.IGNORECASE,
)
RISK_LABEL_RE = re.compile(
    r"^(?:risk|blocker|concern|issue|dependency|watch out)\s*[:\-]\s*(.+)$",
    re.IGNORECASE,
)
QUOTE_LABEL_RE = re.compile(r"^(?:quote|quotes)\s*[:\-]\s*(.+)$", re.IGNORECASE)
OWNER_INLINE_RE = re.compile(r"\bowner\s*[:\-]\s*([A-Za-z][A-Za-z .'\-]{0,40})", re.IGNORECASE)
ASSIGNED_RE = re.compile(r"\bassigned to\s+([A-Za-z][A-Za-z .'\-]{0,40})", re.IGNORECASE)
DUE_ISO_RE = re.compile(r"\b(20\d{2})-(\d{2})-(\d{2})\b")
DUE_SLASH_RE = re.compile(r"\b(\d{1,2})/(\d{1,2})(?:/(\d{2,4}))?\b")
DUE_MONTH_RE = re.compile(
    r"\b(Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|Jun(?:e)?|"
    r"Jul(?:y)?|Aug(?:ust)?|Sep(?:t(?:ember)?)?|Oct(?:ober)?|Nov(?:ember)?|"
    r"Dec(?:ember)?)\.?\s+(\d{1,2})(?:st|nd|rd|th)?(?:,?\s*(20\d{2}))?\b",
    re.IGNORECASE,
)
MONTHS = {
    "jan": 1, "january": 1, "feb": 2, "february": 2, "mar": 3, "march": 3,
    "apr": 4, "april": 4, "may": 5, "jun": 6, "june": 6, "jul": 7, "july": 7,
    "aug": 8, "august": 8, "sep": 9, "sept": 9, "september": 9, "oct": 10,
    "october": 10, "nov": 11, "november": 11, "dec": 12, "december": 12,
}
WEEKDAYS = {
    "monday": 0, "tuesday": 1, "wednesday": 2, "thursday": 3,
    "friday": 4, "saturday": 5, "sunday": 6,
}
QUOTE_RE = re.compile(r"[\u201c\"]([^\u201d\"]{8,400})[\u201d\"]")
INLINE_SPEAKER_SPLIT_RE = re.compile(
    r"(?<=[.!?])\s+(?=[A-Z][A-Za-z][A-Za-z .'\-]{0,30}:\s)"
)


class MeetingError(ValueError):
    """Raised for invalid meeting input or storage operations."""


# -- time/format helpers -------------------------------------------------

def _now(now: Optional[datetime] = None) -> datetime:
    return now if isinstance(now, datetime) else datetime.now()


def _iso(value: Optional[datetime] = None) -> str:
    return (value or datetime.now()).replace(microsecond=0).isoformat()


def _parse_datetime(value: Any) -> Optional[datetime]:
    if isinstance(value, datetime):
        return value.replace(tzinfo=None) if value.tzinfo else value
    text = str(value or "").strip()
    if not text:
        return None
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
        if parsed.tzinfo is not None:
            parsed = parsed.astimezone(timezone.utc).replace(tzinfo=None)
        return parsed
    except ValueError:
        pass
    for fmt in ("%Y-%m-%d %H:%M", "%Y-%m-%d", "%Y/%m/%d", "%d %b %Y", "%b %d %Y"):
        try:
            return datetime.strptime(text, fmt)
        except ValueError:
            continue
    return None


def _normalize_timestamp(raw: Any) -> str:
    text = str(raw or "").strip().strip("[]")
    if not text:
        return ""
    text = text.replace(",", ".")
    if re.fullmatch(r"\d+(?:\.\d+)?", text):
        try:
            seconds = max(0, int(float(text)))
        except ValueError:
            return ""
        hours, rem = divmod(seconds, 3600)
        minutes, secs = divmod(rem, 60)
        return f"{hours:02d}:{minutes:02d}:{secs:02d}" if hours else f"{minutes:02d}:{secs:02d}"
    match = TIMESTAMP_CLOCK_RE.match(text)
    if not match:
        return ""
    return match.group(1)


def _display_timestamp(value: str) -> str:
    text = _normalize_timestamp(value)
    return f"[{text}] " if text else ""


def _clean_text(value: Any, limit: int = 4000) -> str:
    text = re.sub(r"\s+", " ", str(value or "")).strip()
    if len(text) > limit:
        text = text[: max(0, limit - 1)].rstrip() + "\u2026"
    return text


def _clean_item(value: Any, limit: int = 600) -> str:
    text = _clean_text(value, limit)
    text = text.strip(" \t-*#>")
    if text.startswith(("\"", "'")) and text.endswith(("\"", "'")) and len(text) > 2:
        text = text[1:-1].strip()
    return text


def _normalize_text(text: Any) -> str:
    return re.sub(r"\s+", " ", str(text or "").strip()).lower()


def _ensure_id(value: Any) -> str:
    meeting_id = str(value or "").strip()
    if not meeting_id or not ID_RE.fullmatch(meeting_id) or ".." in meeting_id:
        raise MeetingError(f"invalid meeting id: {value!r}")
    return meeting_id


# -- transcript parsing --------------------------------------------------

def _candidate_from_line(
    raw: str, inherited_speaker: str = ""
) -> Tuple[str, str, str, str]:
    """Return (timestamp, speaker, text, next_inherited_speaker)."""
    line = str(raw or "").strip()
    if not line:
        return "", "", "", inherited_speaker
    if line.upper().startswith(("WEBVTT", "NOTE ", "KIND:", "LANGUAGE:")):
        return "", "", "", inherited_speaker
    if line.startswith(">"):
        return "", inherited_speaker, line.lstrip("> ").strip(), inherited_speaker
    timestamp = ""
    match = LINE_TIMESTAMP_RE.match(line)
    if match and not re.match(r"^\d+\s*$", line):
        timestamp = match.group(1)
        line = match.group(2).strip()
        if not line:
            return timestamp, "", "", inherited_speaker
    speaker = ""
    speaker_match = SPEAKER_PREFIX_RE.match(line)
    if speaker_match:
        candidate = speaker_match.group(1).strip()
        rest = speaker_match.group(2).strip()
        if candidate.lower() not in NON_SPEAKER_LABELS and len(candidate) <= 40:
            speaker = candidate
            line = rest
    if not speaker:
        speaker = inherited_speaker
    return timestamp, speaker, line, speaker or inherited_speaker


def _split_inline_turns(
    text: str, speaker: str, timestamp: str
) -> List[Dict[str, str]]:
    parts = INLINE_SPEAKER_SPLIT_RE.split(str(text or ""))
    if len(parts) <= 1:
        return [{"timestamp": timestamp, "speaker": speaker, "text": text}]
    turns: List[Dict[str, str]] = []
    current_speaker = speaker
    for part in parts:
        _, part_speaker, body, _ = _candidate_from_line(part, current_speaker)
        current_speaker = part_speaker or current_speaker
        body = body.strip()
        if body:
            turns.append({
                "timestamp": timestamp,
                "speaker": part_speaker,
                "text": body,
            })
    return turns or [{"timestamp": timestamp, "speaker": speaker, "text": text}]


def parse_transcript(
    transcript: Any,
    segments: Optional[Iterable[Any]] = None,
) -> List[Dict[str, str]]:
    """Parse transcript text or explicit segments into normalized segments."""
    parsed: List[Dict[str, str]] = []
    if isinstance(segments, (list, tuple)) and segments:
        for item in segments:
            if isinstance(item, dict):
                text = _clean_text(item.get("text") or item.get("content") or item.get("body"), 8000)
                if not text:
                    continue
                start = _normalize_timestamp(
                    item.get("start", item.get("timestamp", item.get("time", "")))
                )
                speaker = _clean_text(item.get("speaker") or "", 80)
                parsed.extend(_split_inline_turns(text, speaker, start))
            elif isinstance(item, str) and item.strip():
                parsed.append({"timestamp": "", "speaker": "", "text": _clean_text(item, 8000)})
        return parsed
    text = str(transcript or "").replace("\r\n", "\n").replace("\r", "\n").strip()
    if not text:
        return []
    if "-->" in text and CUE_TIME_RE.search(text):
        blocks = re.split(r"\n\s*\n", text)
        for block in blocks:
            lines = [line.strip() for line in block.splitlines() if line.strip()]
            if not lines:
                continue
            cue_index = next(
                (i for i, line in enumerate(lines) if "-->" in line), None
            )
            if cue_index is None:
                continue
            match = CUE_TIME_RE.search(lines[cue_index])
            if not match:
                continue
            timestamp = match.group(1)
            content_lines = [
                line for line in lines[cue_index + 1 :] if "-->" not in line
            ]
            body = " ".join(content_lines).strip()
            if not body:
                continue
            _, speaker, body_text, _ = _candidate_from_line(body)
            parsed.append({
                "timestamp": timestamp,
                "speaker": speaker,
                "text": body_text,
            })
        if parsed:
            return parsed
    inherited = ""
    for raw_line in text.splitlines():
        timestamp, speaker, line, inherited = _candidate_from_line(raw_line, inherited)
        if not line:
            continue
        if not re.search(r"[A-Za-z0-9]", line):
            continue
        parsed.extend(_split_inline_turns(line, speaker, timestamp))
    return parsed


def _split_sentences(text: str) -> List[str]:
    parts = re.split(r"(?<=[.!?])[\"')\]]*\s+", str(text or "").strip())
    return [part.strip() for part in parts if part.strip()]


def _strip_quotes(text: str) -> str:
    value = str(text or "").strip()
    while len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
        value = value[1:-1].strip()
    return value


def _due_date_from_text(text: str, reference: date) -> str:
    source = str(text or "")
    match = DUE_ISO_RE.search(source)
    if match:
        try:
            return date(int(match.group(1)), int(match.group(2)), int(match.group(3))).isoformat()
        except ValueError:
            pass
    match = DUE_MONTH_RE.search(source)
    if match:
        month = MONTHS.get(match.group(1).lower().rstrip("."))
        day = int(match.group(2))
        year = int(match.group(3) or reference.year)
        try:
            candidate = date(year, month or 1, day)
            if candidate < reference - timedelta(days=180) and not match.group(3):
                candidate = candidate.replace(year=year + 1)
            return candidate.isoformat()
        except ValueError:
            pass
    match = DUE_SLASH_RE.search(source)
    if match:
        month = int(match.group(1))
        day = int(match.group(2))
        year_raw = match.group(3)
        year = reference.year
        if year_raw:
            year = int(year_raw)
            if year < 100:
                year += 2000
        try:
            candidate = date(year, month, day)
            if candidate < reference - timedelta(days=180) and not year_raw:
                candidate = candidate.replace(year=year + 1)
            return candidate.isoformat()
        except ValueError:
            pass
    lowered = source.lower()
    if re.search(r"\b(?:by\s+)?today\b", lowered):
        return reference.isoformat()
    if re.search(r"\b(?:by\s+)?tomorrow\b", lowered):
        return (reference + timedelta(days=1)).isoformat()
    if re.search(r"\bnext week\b", lowered):
        days_ahead = 7 - reference.weekday()
        return (reference + timedelta(days=days_ahead or 7)).isoformat()
    if re.search(r"\bend of (?:the )?week\b", lowered):
        return (reference + timedelta(days=max(0, 4 - reference.weekday()))).isoformat()
    match = re.search(
        r"\b(?:by|on|before|next)\s+(monday|tuesday|wednesday|thursday|friday|saturday|sunday)\b",
        lowered,
    )
    if match:
        target = WEEKDAYS[match.group(1)]
        delta = (target - reference.weekday()) % 7
        if delta == 0 and "next " in match.group(0):
            delta = 7
        return (reference + timedelta(days=delta)).isoformat()
    return ""


def _extract_owner(text: str, speaker: str) -> str:
    source = str(text or "")
    match = OWNER_INLINE_RE.search(source)
    if match:
        return match.group(1).strip(" .,-")
    match = ASSIGNED_RE.search(source)
    if match:
        return match.group(1).strip(" .,-")
    return ""


# -- deterministic extraction -------------------------------------------

def _extract_decisions(segments: List[Dict[str, str]]) -> List[Dict[str, str]]:
    decisions: List[Dict[str, str]] = []
    seen = set()
    for segment in segments:
        for sentence in _split_sentences(segment["text"]):
            candidate = ""
            match = DECISION_LABEL_RE.match(sentence)
            if match:
                candidate = match.group(1)
            else:
                match = DECISION_SPEECH_RE.search(sentence)
                if match:
                    candidate = match.group(1)
            if not candidate:
                continue
            text = _clean_item(candidate, 400)
            key = _normalize_text(text)
            if len(text) < 3 or key in seen:
                continue
            seen.add(key)
            decisions.append({
                "text": text,
                "speaker": segment.get("speaker", ""),
                "timestamp": segment.get("timestamp", ""),
            })
            if len(decisions) >= MAX_ITEMS:
                return decisions
    return decisions


def _action_actor_and_text(source: str, speaker: str) -> Optional[Tuple[str, str]]:
    named = re.match(
        r"^([A-Z][A-Za-z][A-Za-z .'\-]{0,30})\s+"
        r"(?:will|is going to|is gonna|should|needs to|has to)\s+(.+)$",
        source,
    )
    if named:
        return named.group(1).strip(), named.group(2)
    modal = re.match(r"(?i)^(?:i|we)(?:'ll| will)\s+(.+)$", source)
    if modal:
        first = re.match(r"^I(?:'ll| will)\b", source)
        owner = speaker if first else ""
        return owner, modal.group(1)
    need = re.match(r"(?i)^(?:need|needs)\s+to\s+(.+)$", source)
    if need:
        return "", need.group(1)
    should = re.match(r"(?i)^(?:you|we|they)\s+should\s+(.+)$", source)
    if should:
        return "", should.group(1)
    other = re.search(
        r"(?i)\b(?:we|our team|team)\s+(?:need|needs)\s+to\s+(.+)$",
        source,
    )
    if other:
        return "", other.group(1)
    return None


def _extract_action_item(
    sentence: str,
    reference: date,
    speaker: str = "",
) -> Optional[Dict[str, Any]]:
    text_source = sentence.strip()
    if not text_source or text_source.endswith("?"):
        return None
    owner = ""
    candidate = ""
    match = ACTION_LABEL_RE.match(text_source)
    if match:
        candidate = match.group(1)
        parsed = _action_actor_and_text(candidate.strip(), speaker)
        if parsed:
            owner, candidate = parsed
    else:
        if not re.search(
            r"(?i)\b(?:i|we)(?:'ll| will)\b|\b(?:need|needs|has|have) to\b|"
            r"\bshould\b|\bassigned to\b|\bis going to\b|\bis gonna\b",
            text_source,
        ):
            return None
        parsed = _action_actor_and_text(text_source, speaker)
        if not parsed:
            return None
        owner, candidate = parsed
    inline_owner = _extract_owner(text_source, speaker)
    if inline_owner:
        owner = inline_owner
    if re.match(r"^(?:i|me|my|we|us)\b", owner.strip(), re.I):
        owner = speaker if re.match(r"^(?:i|me|my)\b", owner.strip(), re.I) else ""
    candidate = _clean_item(candidate, 500)
    if len(candidate) < 3:
        return None
    due = _due_date_from_text(text_source, reference)
    return {
        "text": candidate,
        "owner": owner.strip()[:80],
        "due": due,
        "speaker": speaker,
        "timestamp": "",
    }


def _extract_action_items(
    segments: List[Dict[str, str]], reference: date
) -> List[Dict[str, Any]]:
    actions: List[Dict[str, Any]] = []
    seen = set()
    for segment in segments:
        for sentence in _split_sentences(segment["text"]):
            item = _extract_action_item(sentence, reference, segment.get("speaker", ""))
            if not item:
                continue
            item["timestamp"] = segment.get("timestamp", "")
            key = _normalize_text(item["text"])
            if key in seen or len(item["text"]) < 4:
                continue
            seen.add(key)
            item["id"] = f"a{len(actions) + 1}"
            item["status"] = "open"
            item["life_commitment_id"] = ""
            actions.append(item)
            if len(actions) >= MAX_ACTIONS:
                return actions
    return actions


def _extract_follow_ups(segments: List[Dict[str, str]]) -> List[Dict[str, str]]:
    items: List[Dict[str, str]] = []
    seen = set()

    def add(text: str, speaker: str, timestamp: str) -> None:
        clean = _clean_item(text, 400)
        key = _normalize_text(clean)
        if len(clean) < 3 or key in seen:
            return
        seen.add(key)
        items.append({"text": clean, "speaker": speaker, "timestamp": timestamp})

    for segment in segments:
        for sentence in _split_sentences(segment["text"]):
            match = FOLLOWUP_LABEL_RE.match(sentence)
            if match:
                add(match.group(1), segment.get("speaker", ""), segment.get("timestamp", ""))
                continue
            if re.search(
                r"(?i)\b(?:follow up|follow-up|followup|revisit|circle back|check back)\b",
                sentence,
            ) and not sentence.endswith("?"):
                add(sentence, segment.get("speaker", ""), segment.get("timestamp", ""))
            if len(items) >= MAX_ITEMS:
                return items
    return items


def _extract_risks(segments: List[Dict[str, str]]) -> List[Dict[str, str]]:
    items: List[Dict[str, str]] = []
    seen = set()
    for segment in segments:
        for sentence in _split_sentences(segment["text"]):
            if sentence.endswith("?"):
                continue
            candidate = ""
            match = RISK_LABEL_RE.match(sentence)
            if match:
                candidate = match.group(1)
            elif re.search(
                r"(?i)\b(?:risk|risks|blocker|blocked by|concern|at risk|"
                r"might slip|may slip|dependency on|depends on|red flag)\b",
                sentence,
            ):
                candidate = sentence
            if not candidate:
                continue
            text = _clean_item(candidate, 400)
            key = _normalize_text(text)
            if len(text) < 3 or key in seen:
                continue
            seen.add(key)
            items.append({
                "text": text,
                "speaker": segment.get("speaker", ""),
                "timestamp": segment.get("timestamp", ""),
            })
            if len(items) >= MAX_ITEMS:
                return items
    return items


def _extract_quotes(segments: List[Dict[str, str]]) -> List[Dict[str, str]]:
    quotes: List[Dict[str, str]] = []
    seen = set()
    for segment in segments:
        text = segment["text"]
        found: List[str] = []
        label = QUOTE_LABEL_RE.match(text)
        if label:
            found.append(label.group(1))
        if text.startswith(">"):
            found.append(text.lstrip("> ").strip())
        for match in QUOTE_RE.finditer(text):
            found.append(match.group(1))
        for raw in found:
            quote = _clean_item(raw, 400)
            key = _normalize_text(quote)
            if len(quote) < 8 or key in seen:
                continue
            seen.add(key)
            quotes.append({
                "text": quote,
                "speaker": segment.get("speaker", ""),
                "timestamp": segment.get("timestamp", ""),
            })
            if len(quotes) >= MAX_QUOTES:
                return quotes
    return quotes


def _keywords(text: str) -> List[str]:
    return [
        token
        for token in re.findall(r"[A-Za-z][A-Za-z0-9'-]{2,}", str(text or "").lower())
        if token not in STOPWORDS and len(token) > 3
    ]


def _summarize(segments: List[Dict[str, str]]) -> Tuple[str, List[str]]:
    sentences: List[Tuple[int, str]] = []
    index = 0
    for segment in segments:
        for sentence in _split_sentences(segment["text"]):
            cleaned = _clean_item(sentence, 500)
            if len(cleaned) < 12:
                continue
            sentences.append((index, cleaned))
            index += 1
    if not sentences:
        fallback = _clean_text(
            " ".join(segment["text"] for segment in segments), 400
        )
        return fallback, ([fallback] if fallback else [])
    frequency: Dict[str, int] = {}
    for _, sentence in sentences:
        for token in _keywords(sentence):
            frequency[token] = frequency.get(token, 0) + 1
    scored: List[Tuple[float, int, str]] = []
    for order, sentence in sentences:
        tokens = _keywords(sentence)
        if not tokens:
            continue
        score = sum(frequency.get(token, 0) for token in tokens) / max(1, len(tokens))
        if re.search(r"\d", sentence):
            score += 0.35
        length = len(sentence.split())
        if 6 <= length <= 40:
            score += 0.4
        scored.append((score, order, sentence))
    top = sorted(scored, key=lambda row: (-row[0], row[1]))[:5]
    chosen = sorted(top, key=lambda row: row[1])
    key_points = [row[2] for row in chosen]
    summary = " ".join(key_points[:3])
    if len(summary) > 600:
        summary = summary[:599].rstrip() + "\u2026"
    return summary, key_points


def _default_title(segments: List[Dict[str, str]], when: datetime) -> str:
    for segment in segments:
        candidate = _clean_item(segment.get("text", ""), 80)
        if len(candidate) >= 8:
            return candidate[:60]
    return f"Meeting {when.strftime('%Y-%m-%d %H:%M')}"


def extract_meeting(
    transcript: Any,
    *,
    title: str = "",
    attendees: Optional[Iterable[str]] = None,
    started_at: Any = None,
    ended_at: Any = None,
    segments: Optional[Iterable[Any]] = None,
    tags: Optional[Iterable[str]] = None,
    source: str = "transcript",
) -> Dict[str, Any]:
    """Deterministically turn a transcript into structured meeting notes."""
    parsed_segments = parse_transcript(transcript, segments)
    if not parsed_segments:
        raise MeetingError("transcript is empty or has no usable text")
    started = _parse_datetime(started_at) or _now()
    ended = _parse_datetime(ended_at)
    reference = started.date()
    transcript_text = "\n".join(
        f"{_display_timestamp(seg['timestamp'])}"
        f"{seg['speaker'] + ': ' if seg['speaker'] else ''}{seg['text']}"
        for seg in parsed_segments
    )[:MAX_TRANSCRIPT_CHARS]
    summary, key_points = _summarize(parsed_segments)
    decisions = _extract_decisions(parsed_segments)
    actions = _extract_action_items(parsed_segments, reference)
    follow_ups = _extract_follow_ups(parsed_segments)
    risks = _extract_risks(parsed_segments)
    quotes = _extract_quotes(parsed_segments)
    participant_list: List[str] = []
    for seg in parsed_segments:
        speaker = str(seg.get("speaker") or "").strip()
        if speaker and speaker not in participant_list:
            participant_list.append(speaker)
    for name in attendees or []:
        clean = _clean_text(name, 80)
        if clean and clean not in participant_list:
            participant_list.append(clean)
    tag_list: List[str] = []
    for tag in tags or []:
        clean = re.sub(r"[^A-Za-z0-9_.-]+", "-", str(tag or "").strip()).strip("-")
        if clean and clean not in tag_list:
            tag_list.append(clean[:40])
    duration = None
    if ended and ended >= started:
        duration = int((ended - started).total_seconds())
    return {
        "version": 1,
        "id": "",
        "title": _clean_text(title, 160) or _default_title(parsed_segments, started),
        "created_at": _iso(started),
        "updated_at": _iso(started),
        "started_at": _iso(started),
        "ended_at": _iso(ended) if ended else "",
        "duration_seconds": duration,
        "source": str(source or "transcript")[:40],
        "participants": participant_list[:100],
        "tags": tag_list,
        "summary": summary,
        "key_points": key_points,
        "decisions": decisions,
        "action_items": actions,
        "follow_ups": follow_ups,
        "risks": risks,
        "quotes": quotes,
        "segments": parsed_segments,
        "transcript": transcript_text,
        "linked": {"life_commitment_ids": [], "life_goal_id": ""},
        "audio_path": "",
        "schema": 1,
    }


# -- markdown / ics rendering -------------------------------------------

def _format_attribution(item: Dict[str, Any]) -> str:
    parts = []
    if item.get("speaker"):
        parts.append(str(item["speaker"]))
    if item.get("timestamp"):
        parts.append(str(item["timestamp"]))
    return f" ({' - '.join(parts)})" if parts else ""


def render_markdown(meeting: Dict[str, Any]) -> str:
    lines: List[str] = [f"# {meeting.get('title') or 'Meeting'}", ""]
    meta = [
        f"- Date: {str(meeting.get('started_at') or '')[:16].replace('T', ' ')}",
    ]
    if meeting.get("ended_at"):
        meta.append(f"- Ended: {str(meeting['ended_at'])[:16].replace('T', ' ')}")
    if meeting.get("duration_seconds") is not None:
        minutes, seconds = divmod(int(meeting.get("duration_seconds") or 0), 60)
        meta.append(f"- Duration: {minutes}m {seconds:02d}s")
    if meeting.get("participants"):
        meta.append("- Participants: " + ", ".join(meeting["participants"]))
    if meeting.get("tags"):
        meta.append("- Tags: " + ", ".join(meeting["tags"]))
    meta.append(f"- Source: {meeting.get('source') or 'transcript'}")
    if meeting.get("linked", {}).get("life_commitment_ids"):
        meta.append(
            "- Life commitments: "
            + ", ".join(meeting["linked"]["life_commitment_ids"])
        )
    if meeting.get("linked", {}).get("life_goal_id"):
        meta.append(f"- Life goal: {meeting['linked']['life_goal_id']}")
    lines.extend(meta)
    lines.extend(["", "## Summary", "", str(meeting.get("summary") or "(none)"), ""])
    if meeting.get("key_points"):
        lines.append("## Key points")
        lines.extend(f"- {point}" for point in meeting["key_points"])
        lines.append("")
    if meeting.get("decisions"):
        lines.append("## Decisions")
        for item in meeting["decisions"]:
            lines.append(f"- {item['text']}{_format_attribution(item)}")
        lines.append("")
    if meeting.get("action_items"):
        lines.append("## Action items")
        for item in meeting["action_items"]:
            marker = "x" if item.get("status") == "done" else " "
            details = []
            if item.get("owner"):
                details.append(f"owner: {item['owner']}")
            if item.get("due"):
                details.append(f"due: {item['due']}")
            if item.get("life_commitment_id"):
                details.append(f"life: {item['life_commitment_id']}")
            suffix = f" ({'; '.join(details)})" if details else ""
            attribution = _format_attribution(item)
            lines.append(f"- [{marker}] {item['text']}{suffix}{attribution}")
        lines.append("")
    if meeting.get("follow_ups"):
        lines.append("## Follow-ups")
        for item in meeting["follow_ups"]:
            lines.append(f"- {item['text']}{_format_attribution(item)}")
        lines.append("")
    if meeting.get("risks"):
        lines.append("## Risks")
        for item in meeting["risks"]:
            lines.append(f"- {item['text']}{_format_attribution(item)}")
        lines.append("")
    if meeting.get("quotes"):
        lines.append("## Quotes")
        for item in meeting["quotes"]:
            attribution = _format_attribution(item).strip()
            attribution = f" - {attribution.strip('()')}" if attribution else ""
            lines.append(f"> \"{item['text']}\"{attribution}")
        lines.append("")
    lines.extend(["## Transcript", "", str(meeting.get("transcript") or ""), ""])
    return "\n".join(lines).rstrip() + "\n"


def _ics_escape(value: Any) -> str:
    text = str(value or "")
    text = text.replace("\\", "\\\\").replace("\r\n", "\\n").replace("\n", "\\n")
    text = text.replace(";", "\\;").replace(",", "\\,")
    return text


def _ics_fold(line: str) -> str:
    raw = line.encode("utf-8")
    if len(raw) <= 75:
        return line
    chunks: List[str] = []
    current = ""
    for char in line:
        if len((current + char).encode("utf-8")) > 74:
            chunks.append(current)
            current = " " + char
        else:
            current += char
    if current:
        chunks.append(current)
    return "\r\n".join(chunks)


def build_ics(meeting: Dict[str, Any], *, now: Optional[datetime] = None) -> str:
    """Build an RFC 5545 calendar for the meeting and due-dated actions."""
    now_utc = (now or datetime.now()).astimezone(timezone.utc) if (now or datetime.now()).tzinfo else (
        (now or datetime.now()).replace(tzinfo=timezone.utc)
    )
    stamp = now_utc.strftime("%Y%m%dT%H%M%SZ")
    meeting_id = str(meeting.get("id") or "meeting")
    lines = [
        "BEGIN:VCALENDAR",
        "VERSION:2.0",
        "PRODID:-//GRID//Meeting Notes//EN",
        "CALSCALE:GREGORIAN",
        "METHOD:PUBLISH",
    ]
    events = 0
    started = _parse_datetime(meeting.get("started_at"))
    if started is not None:
        ended = _parse_datetime(meeting.get("ended_at")) or (started + timedelta(hours=1))
        if ended <= started:
            ended = started + timedelta(hours=1)
        lines.extend([
            "BEGIN:VEVENT",
            f"UID:{_ics_escape(meeting_id)}-meeting@grid.local",
            f"DTSTAMP:{stamp}",
            f"DTSTART:{started.strftime('%Y%m%dT%H%M%S')}",
            f"DTEND:{ended.strftime('%Y%m%dT%H%M%S')}",
            f"SUMMARY:{_ics_escape(meeting.get('title') or 'Meeting')}",
            f"DESCRIPTION:{_ics_escape(meeting.get('summary') or '')}",
            "END:VEVENT",
        ])
        events += 1
    for index, item in enumerate(meeting.get("action_items") or []):
        due = str(item.get("due") or "").strip()
        if not due:
            continue
        try:
            due_date = date.fromisoformat(due)
        except ValueError:
            continue
        end_date = due_date + timedelta(days=1)
        details = [f"Owner: {item.get('owner') or 'unassigned'}", f"Meeting: {meeting.get('title') or ''}"]
        if item.get("timestamp"):
            details.append(f"Timestamp: {item['timestamp']}")
        lines.extend([
            "BEGIN:VEVENT",
            f"UID:{_ics_escape(meeting_id)}-action-{index + 1}@grid.local",
            f"DTSTAMP:{stamp}",
            f"DTSTART;VALUE=DATE:{due_date.strftime('%Y%m%d')}",
            f"DTEND;VALUE=DATE:{end_date.strftime('%Y%m%d')}",
            f"SUMMARY:{_ics_escape('Action: ' + str(item.get('text') or ''))}",
            f"DESCRIPTION:{_ics_escape(' | '.join(details))}",
            "END:VEVENT",
        ])
        events += 1
    lines.append("END:VCALENDAR")
    folded = [_ics_fold(line) for line in lines]
    return "\r\n".join(folded) + "\r\n"


# -- local storage with SQLite FTS5 -------------------------------------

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


def _terms(query: str) -> List[str]:
    return re.findall(r"[A-Za-z0-9_]{2,}", str(query or "").lower())[:12]


class MeetingsStore:
    """Local meeting store under one folder (default ``refs/meetings``)."""

    def __init__(
        self,
        root: Optional[Path | str] = None,
        config: Optional[Dict[str, Any]] = None,
    ):
        cfg = config if isinstance(config, dict) else {}
        meetings_cfg = cfg.get("meetings") if isinstance(cfg.get("meetings"), dict) else {}
        configured = str(meetings_cfg.get("dir") or "").strip()
        if root is not None:
            base = Path(root)
        elif configured:
            base = Path(os.path.expanduser(configured))
        else:
            base = DEFAULT_DIR
        if not base.is_absolute():
            base = Path.cwd() / base
        self.root = base.resolve()
        self.config = cfg
        self.index_path = self.root / "index.db"

    # -- index ----------------------------------------------------------
    def _connect_index(self) -> sqlite3.Connection:
        self.root.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(str(self.index_path), timeout=10)
        conn.execute("PRAGMA journal_mode=WAL")
        return conn

    def _ensure_index(self) -> bool:
        try:
            with closing(self._connect_index()) as conn, conn:
                conn.execute(
                    "CREATE TABLE IF NOT EXISTS meetings_meta ("
                    "id TEXT PRIMARY KEY, title TEXT, created_at TEXT, updated_at TEXT)"
                )
                conn.execute(
                    "CREATE VIRTUAL TABLE IF NOT EXISTS meetings_fts USING fts5("
                    "id UNINDEXED, title, summary, body)"
                )
            return True
        except sqlite3.Error:
            return False

    def _index_meeting(self, meeting: Dict[str, Any]) -> None:
        if not self._ensure_index():
            return
        body_parts = [
            str(meeting.get("summary") or ""),
            " ".join(str(x) for x in meeting.get("key_points") or []),
            " ".join(str(x.get("text") or "") for x in meeting.get("decisions") or []),
            " ".join(str(x.get("text") or "") for x in meeting.get("action_items") or []),
            " ".join(str(x.get("text") or "") for x in meeting.get("follow_ups") or []),
            " ".join(str(x.get("text") or "") for x in meeting.get("risks") or []),
            " ".join(str(x.get("text") or "") for x in meeting.get("quotes") or []),
            str(meeting.get("transcript") or ""),
        ]
        body = "\n".join(part for part in body_parts if part)[:500_000]
        try:
            with closing(self._connect_index()) as conn, conn:
                conn.execute("DELETE FROM meetings_fts WHERE id = ?", (meeting["id"],))
                conn.execute(
                    "INSERT INTO meetings_fts (id, title, summary, body) VALUES (?, ?, ?, ?)",
                    (
                        meeting["id"],
                        str(meeting.get("title") or ""),
                        str(meeting.get("summary") or ""),
                        body,
                    ),
                )
                conn.execute(
                    "INSERT OR REPLACE INTO meetings_meta (id, title, created_at, updated_at) "
                    "VALUES (?, ?, ?, ?)",
                    (
                        meeting["id"],
                        str(meeting.get("title") or ""),
                        str(meeting.get("created_at") or ""),
                        str(meeting.get("updated_at") or ""),
                    ),
                )
        except sqlite3.Error as exc:
            note_swallowed(exc)

    def _unindex_meeting(self, meeting_id: str) -> None:
        if not self.index_path.is_file():
            return
        try:
            with closing(sqlite3.connect(str(self.index_path), timeout=10)) as conn, conn:
                conn.execute("DELETE FROM meetings_fts WHERE id = ?", (meeting_id,))
                conn.execute("DELETE FROM meetings_meta WHERE id = ?", (meeting_id,))
        except sqlite3.Error as exc:
            note_swallowed(exc)

    def _index_transcript(self, meeting: Dict[str, Any]) -> None:
        """Also mirror the meeting into the shared local transcript FTS5 index."""
        try:
            from grid_core.transcript_index import TranscriptIndex

            refs_dir = self.root.parent if self.root.name == "meetings" else self.root.parent
            index = TranscriptIndex(refs_dir=str(refs_dir))
            session_id = f"meeting:{meeting['id']}"
            turns = []
            for segment in meeting.get("segments") or []:
                role = str(segment.get("speaker") or "transcript")[:24] or "transcript"
                text = str(segment.get("text") or "").strip()
                if text:
                    prefix = _display_timestamp(segment.get("timestamp", ""))
                    turns.append({"role": role, "content": prefix + text})
            if meeting.get("decisions"):
                turns.append({
                    "role": "decisions",
                    "content": "\n".join(str(x.get("text") or "") for x in meeting["decisions"]),
                })
            if meeting.get("action_items"):
                turns.append({
                    "role": "actions",
                    "content": "\n".join(str(x.get("text") or "") for x in meeting["action_items"]),
                })
            if turns:
                index.index_turns(session_id, turns, source="meeting", replace=True)
            if meeting.get("summary"):
                index.store_summary(session_id, str(meeting["summary"]), source="meeting")
            index.close() if hasattr(index, "close") else None
        except Exception as exc:
            note_swallowed(exc)

    # -- filesystem -----------------------------------------------------
    def _meeting_dir(self, meeting_id: str) -> Path:
        mid = _ensure_id(meeting_id)
        path = (self.root / mid).resolve()
        try:
            path.relative_to(self.root)
        except ValueError as exc:
            raise MeetingError("meeting path escapes storage root") from exc
        return path

    def _write_meeting(self, meeting: Dict[str, Any], *, previous_id: str = "") -> Dict[str, Any]:
        meeting = dict(meeting)
        meeting["updated_at"] = _iso(_now())
        if not meeting.get("id"):
            meeting["id"] = self._new_id(meeting)
        mid = _ensure_id(meeting["id"])
        directory = self._meeting_dir(mid)
        directory.mkdir(parents=True, exist_ok=True)
        payload = json.dumps(meeting, indent=2, ensure_ascii=False) + "\n"
        if len(payload.encode("utf-8")) > MAX_MEETING_BYTES:
            raise MeetingError("meeting is too large to store")
        _write_atomic(directory / "meeting.json", payload)
        _write_atomic(directory / "notes.md", render_markdown(meeting))
        _write_atomic(directory / "transcript.txt", str(meeting.get("transcript") or "") + "\n")
        _write_atomic(
            directory / "transcript.json",
            json.dumps(
                {"id": mid, "segments": meeting.get("segments") or []},
                indent=2,
                ensure_ascii=False,
            )
            + "\n",
        )
        if previous_id and previous_id != mid:
            self._unindex_meeting(previous_id)
        self._index_meeting(meeting)
        self._index_transcript(meeting)
        return meeting

    def _new_id(self, meeting: Optional[Dict[str, Any]] = None) -> str:
        created = _parse_datetime((meeting or {}).get("started_at")) or _now()
        stamp = created.strftime("%Y%m%d-%H%M%S")
        candidate = f"mtg-{stamp}-{uuid.uuid4().hex[:4]}"
        guard = 0
        while (self.root / candidate).exists() and guard < 50:
            candidate = f"mtg-{stamp}-{uuid.uuid4().hex[:4]}"
            guard += 1
        return candidate

    # -- CRUD -----------------------------------------------------------
    def create_from_transcript(
        self,
        transcript: Any,
        *,
        title: str = "",
        attendees: Optional[Iterable[str]] = None,
        started_at: Any = None,
        ended_at: Any = None,
        segments: Optional[Iterable[Any]] = None,
        tags: Optional[Iterable[str]] = None,
        source: str = "transcript",
        audio_path: str = "",
    ) -> Dict[str, Any]:
        meeting = extract_meeting(
            transcript,
            title=title,
            attendees=attendees,
            started_at=started_at,
            ended_at=ended_at,
            segments=segments,
            tags=tags,
            source=source,
        )
        meeting["id"] = self._new_id(meeting)
        meeting["audio_path"] = str(audio_path or "")
        return self._write_meeting(meeting)

    def create_from_audio(
        self,
        audio_path: Path | str,
        *,
        title: str = "",
        language: str = "",
        attendees: Optional[Iterable[str]] = None,
        tags: Optional[Iterable[str]] = None,
        started_at: Any = None,
        transcribe: Optional[Callable[..., Dict[str, Any]]] = None,
        config: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        path = Path(audio_path).expanduser()
        if not path.is_file():
            raise MeetingError(f"audio file not found: {audio_path}")
        runner = transcribe
        if runner is None:
            from grid_core.stt import SttError, transcribe_audio

            runner = transcribe_audio
        try:
            result = runner(str(path), config if config is not None else self.config, language=language or None)
        except Exception as exc:
            if exc.__class__.__name__ == "SttError":
                raise MeetingError(str(exc)) from exc
            raise MeetingError(f"local transcription failed: {exc}") from exc
        if not isinstance(result, dict) or not str(result.get("text") or "").strip():
            raise MeetingError("local transcription returned no speech text")
        text = str(result.get("text") or "")
        segments = result.get("segments")
        if not segments:
            segments = parse_transcript(text)
        return self.create_from_transcript(
            text,
            title=title or path.stem.replace("_", " ").replace("-", " "),
            attendees=attendees,
            started_at=started_at,
            segments=segments,
            tags=tags,
            source="audio",
            audio_path=str(path.resolve()),
        )

    def load(self, meeting_id: str) -> Optional[Dict[str, Any]]:
        directory = self._meeting_dir(meeting_id)
        path = directory / "meeting.json"
        if not path.is_file():
            return None
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise MeetingError(f"meeting file is not readable: {exc}") from exc
        if not isinstance(data, dict):
            raise MeetingError("meeting file is invalid")
        return data

    def require(self, meeting_id: str) -> Dict[str, Any]:
        meeting = self.load(meeting_id)
        if meeting is None:
            raise MeetingError(f"meeting not found: {meeting_id}")
        return meeting

    def save(self, meeting: Dict[str, Any]) -> Dict[str, Any]:
        previous = str(meeting.get("id") or "")
        return self._write_meeting(meeting, previous_id=previous)

    def list(self, limit: int = 20) -> List[Dict[str, Any]]:
        try:
            limit = max(1, min(200, int(limit)))
        except (TypeError, ValueError):
            limit = 20
        if not self.root.is_dir():
            return []
        rows: List[Dict[str, Any]] = []
        for directory in self.root.iterdir():
            if not directory.is_dir():
                continue
            path = directory / "meeting.json"
            if not path.is_file():
                continue
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                continue
            if not isinstance(data, dict) or not data.get("id"):
                continue
            rows.append({
                "id": str(data.get("id")),
                "title": str(data.get("title") or ""),
                "created_at": str(data.get("started_at") or data.get("created_at") or ""),
                "summary": str(data.get("summary") or ""),
                "participants": list(data.get("participants") or []),
                "decisions": len(data.get("decisions") or []),
                "actions": len(data.get("action_items") or []),
                "open_actions": sum(
                    1 for item in data.get("action_items") or []
                    if str(item.get("status") or "open") != "done"
                ),
            })
        rows.sort(key=lambda row: row.get("created_at") or "", reverse=True)
        return rows[:limit]

    def search(self, query: str, limit: int = 10) -> List[Dict[str, Any]]:
        query = str(query or "").strip()
        if not query:
            return []
        try:
            limit = max(1, min(100, int(limit)))
        except (TypeError, ValueError):
            limit = 10
        terms = _terms(query)
        if not terms:
            return []
        results: List[Dict[str, Any]] = []
        if self.index_path.is_file():
            fts = " OR ".join(f'"{term}"' for term in terms)
            try:
                with closing(sqlite3.connect(str(self.index_path), timeout=10)) as conn:
                    rows = conn.execute(
                        "SELECT id, title, summary, "
                        "snippet(meetings_fts, 3, '[', ']', '...', 12) "
                        "FROM meetings_fts WHERE meetings_fts MATCH ? "
                        "ORDER BY bm25(meetings_fts) LIMIT ?",
                        (fts, limit),
                    ).fetchall()
                for mid, title, summary, snippet in rows:
                    results.append({
                        "id": str(mid),
                        "title": str(title or ""),
                        "summary": str(summary or "")[:200],
                        "snippet": re.sub(r"\s+", " ", str(snippet or "")).strip(),
                    })
            except sqlite3.Error:
                results = []
        if results:
            return results[:limit]
        # Fallback scan for stores without FTS5 support or an unbuilt index.
        scored: List[Tuple[int, str, Dict[str, Any]]] = []
        for row in self.list(limit=500):
            meeting = self.load(row["id"]) or {}
            haystack = " ".join([
                str(meeting.get("title") or ""),
                str(meeting.get("summary") or ""),
                str(meeting.get("transcript") or ""),
                " ".join(str(x.get("text") or "") for x in meeting.get("decisions") or []),
                " ".join(str(x.get("text") or "") for x in meeting.get("action_items") or []),
            ]).lower()
            hits = sum(1 for term in terms if term in haystack)
            if not hits:
                continue
            position = min(
                (haystack.find(term) for term in terms if term in haystack),
                default=0,
            )
            start = max(0, position - 60)
            snippet = re.sub(
                r"\s+", " ", haystack[start : start + 240]
            ).strip()
            scored.append((
                -hits,
                row.get("created_at") or "",
                {
                    "id": row["id"],
                    "title": row.get("title") or "",
                    "summary": str(meeting.get("summary") or "")[:200],
                    "snippet": snippet,
                },
            ))
        scored.sort(key=lambda item: (item[0], item[1]))
        return [item[2] for item in scored[:limit]]

    def delete(self, meeting_id: str) -> bool:
        directory = self._meeting_dir(meeting_id)
        if not directory.is_dir():
            return False
        shutil.rmtree(directory)
        self._unindex_meeting(meeting_id)
        return True

    # -- exports --------------------------------------------------------
    def export_markdown(self, meeting_id: str) -> str:
        return render_markdown(self.require(meeting_id))

    def export_json(self, meeting_id: str) -> str:
        return json.dumps(self.require(meeting_id), indent=2, ensure_ascii=False) + "\n"

    def export_ics(
        self,
        meeting_id: str,
        output_path: Optional[Path | str] = None,
        *,
        now: Optional[datetime] = None,
    ) -> Dict[str, Any]:
        meeting = self.require(meeting_id)
        content = build_ics(meeting, now=now)
        if output_path:
            target = Path(output_path).expanduser()
            if target.suffix.lower() != ".ics":
                target = target.with_suffix(".ics")
        else:
            target = self._meeting_dir(meeting_id) / "meeting.ics"
        _write_atomic(target, content)
        events = content.count("BEGIN:VEVENT")
        return {"path": str(target), "events": events, "bytes": len(content.encode("utf-8"))}

    # -- Life integration ----------------------------------------------
    def apply_to_life(
        self,
        meeting_id: str,
        life: Any,
        *,
        create_goal: bool = False,
        now: Optional[datetime] = None,
    ) -> Dict[str, Any]:
        if life is None:
            raise MeetingError("GRID Life is unavailable (DuckDB needed).")
        meeting = self.require(meeting_id)
        source = f"meeting:{meeting_id}"
        linked = meeting.get("linked") if isinstance(meeting.get("linked"), dict) else {}
        linked.setdefault("life_commitment_ids", [])
        created_commitments: List[str] = []
        skipped = 0
        for item in meeting.get("action_items") or []:
            if item.get("life_commitment_id"):
                skipped += 1
                continue
            due_dt = None
            if item.get("due"):
                try:
                    parsed = date.fromisoformat(str(item["due"]))
                    due_dt = datetime.combine(parsed, dtime(9, 0))
                except ValueError:
                    due_dt = None
            description = str(item.get("text") or "").strip()
            if item.get("owner"):
                description = f"{description} (owner: {item['owner']})"
            description = f"[Meeting: {meeting.get('title') or meeting_id}] {description}"
            result = life.add_commitment(
                description[:1000],
                due_at=due_dt,
                source=source,
                now=now,
            )
            if not str(result).startswith("Commitment added"):
                raise MeetingError(str(result))
            match = re.search(r"\(([^()]+)\)\s*$", str(result))
            commitment_id = match.group(1) if match else ""
            item["life_commitment_id"] = commitment_id
            if commitment_id and commitment_id not in linked["life_commitment_ids"]:
                linked["life_commitment_ids"].append(commitment_id)
            created_commitments.append(commitment_id)
        goal_id = str(linked.get("life_goal_id") or "")
        created_goal = ""
        if create_goal and not goal_id:
            result = life.add_goal(
                f"Follow up: {meeting.get('title') or meeting_id}",
                description=f"Meeting notes {meeting_id}: {meeting.get('summary') or ''}"[:2000],
                now=now,
            )
            if not str(result).startswith("Goal added"):
                raise MeetingError(str(result))
            match = re.search(r"\(([^()]+)\)\s*$", str(result))
            goal_id = match.group(1) if match else ""
            linked["life_goal_id"] = goal_id
            created_goal = goal_id
        meeting["linked"] = linked
        self._write_meeting(meeting, previous_id=meeting_id)
        return {
            "meeting_id": meeting_id,
            "commitments_created": created_commitments,
            "commitments_skipped": skipped,
            "goal_created": created_goal,
            "commitment_ids": list(linked.get("life_commitment_ids") or []),
            "goal_id": goal_id,
        }


# -- command line / tool entrypoint ------------------------------------

HELP_TEXT = """GRID local-first Meeting Notes

Usage:
  meetings new <title> | <transcript>         Save structured notes from text
  meetings import <file> [--title T]          Import .txt/.md/.vtt/.srt/.json transcript
  meetings transcribe <audio> [--title T]     Local STT only (faster-whisper/whisper CLI)
  meetings list [--limit N] [--json]          List saved meetings
  meetings show <id> [--json]                 Show Markdown notes or raw JSON
  meetings search <query> [--limit N]         Search local notes (SQLite FTS5)
  meetings apply <id> life [--goal]           Link open action items to Life commitments (approval)
  meetings calendar <id> [output.ics]         Export meeting + due actions as local .ics
  meetings delete <id> --yes                  Delete one local meeting
  meetings doctor [--json]                    Storage, STT and optional Anarlog status
  meetings help                               Show this help

Local-first guarantees:
  - Notes never leave this machine; no bot joins calls and no cloud STT/LLM is used.
  - Audio transcription requires a locally installed engine; nothing is auto-installed.
  - Data lives under refs/meetings/ (protected from ops prune); markdown + JSON + transcript.
  - Optional Anarlog: export a transcript and use `meetings import`; the CLI is only detected
    by `meetings doctor` and never auto-run or bundled.
Options:
  --title "Meeting title"  --attendees "Alice,Bob"  --language xx  --tags "a,b"
  Common options: --json, --limit N, --goal, --yes
"""


def _tokenize_args(text: str) -> List[str]:
    tokens: List[str] = []
    current = ""
    quote = ""
    escaped = False
    for char in str(text or ""):
        if escaped:
            current += char
            escaped = False
            continue
        if char == "\\" and quote:
            escaped = True
            current += char
            continue
        if quote:
            if char == quote:
                quote = ""
            else:
                current += char
            continue
        if char in ("'", '"'):
            quote = char
            continue
        if char.isspace():
            if current:
                tokens.append(current)
                current = ""
            continue
        current += char
    if current:
        tokens.append(current)
    return tokens


def _parse_flags(
    tokens: List[str],
    *,
    value_flags: Iterable[str] = ("--title", "--attendees", "--language", "--tags", "--limit"),
    bool_flags: Iterable[str] = ("--json", "--goal", "--yes"),
) -> Tuple[List[str], Dict[str, Any]]:
    values = {flag: "" for flag in value_flags}
    bools = {flag: False for flag in bool_flags}
    positional: List[str] = []
    index = 0
    while index < len(tokens):
        token = tokens[index]
        if token in bools:
            bools[token] = True
            index += 1
            continue
        matched = False
        for flag in values:
            if token == flag and index + 1 < len(tokens):
                values[flag] = tokens[index + 1]
                index += 2
                matched = True
                break
            if token.startswith(flag + "="):
                values[flag] = token[len(flag) + 1 :]
                index += 1
                matched = True
                break
        if matched:
            continue
        if token.startswith("--"):
            raise MeetingError(f"unknown option: {token}")
        positional.append(token)
        index += 1
    result: Dict[str, Any] = dict(values)
    result.update(bools)
    return positional, result


def _split_csv(value: Any) -> List[str]:
    return [item.strip() for item in str(value or "").split(",") if item.strip()]


def _load_life_for_cli(config: Dict[str, Any]) -> Tuple[Any, Any]:
    try:
        from grid_db import GridDB
        from grid_life import LifeEngine

        db = GridDB()
        life = LifeEngine(db, config.get("life") or {})
        return db, life
    except Exception as exc:
        raise MeetingError(f"GRID Life is unavailable: {exc}") from exc


def _read_import_file(path: Path) -> Tuple[str, Optional[List[Dict[str, Any]]]]:
    if not path.is_file():
        raise MeetingError(f"transcript file not found: {path}")
    raw = path.read_text(encoding="utf-8", errors="replace")
    if path.suffix.lower() == ".json":
        try:
            data = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise MeetingError(f"invalid JSON transcript: {exc}") from exc
        if isinstance(data, list):
            return raw[:MAX_TRANSCRIPT_CHARS], data
        if isinstance(data, dict):
            segments = data.get("segments") if isinstance(data.get("segments"), list) else None
            text = str(
                data.get("transcript")
                or data.get("text")
                or data.get("content")
                or ""
            )
            if not text and segments:
                text = "\n".join(
                    str(item.get("text") or item.get("content") or "")
                    if isinstance(item, dict)
                    else str(item)
                    for item in segments
                )
            return text[:MAX_TRANSCRIPT_CHARS], segments
        raise MeetingError("JSON transcript must be an object or segment list")
    return raw[:MAX_TRANSCRIPT_CHARS], None


def meetings_main(
    input_str: str = "",
    *,
    root: Optional[Path | str] = None,
    config: Optional[Dict[str, Any]] = None,
    life: Any = None,
    transcribe: Optional[Callable[..., Dict[str, Any]]] = None,
) -> str:
    """Tool/CLI entry point for Meeting Notes."""
    raw = str(input_str or "").strip()
    if not raw or raw.lower() in ("help", "--help", "-h", "?"):
        return HELP_TEXT
    if config is None:
        try:
            from grid_core.config import load_config

            config = load_config() or {}
        except Exception:
            config = {}
    store = MeetingsStore(root=root, config=config)
    try:
        head, _, tail = raw.partition(" ")
        command = head.lower()
        rest = tail.strip()
        if command == "new":
            if "|" not in rest:
                return "Usage: meetings new <title> | <transcript>"
            title_part, _, transcript = rest.partition("|")
            title = title_part.strip()
            transcript = transcript.strip()
            if not transcript:
                return "Usage: meetings new <title> | <transcript> (transcript is empty)"
            meeting = store.create_from_transcript(transcript, title=title)
            return _created_text(meeting)
        tokens = _tokenize_args(rest)
        positional, flags = _parse_flags(tokens)
        if command == "create":
            if not positional:
                return "Usage: meetings create <transcript-file> [--title T] ..."
            # fall through to import for convenience
            command = "import"
        if command == "import":
            if not positional:
                return "Usage: meetings import <file> [--title T] [--attendees A,B] [--tags a,b]"
            path = Path(positional[0]).expanduser()
            text, segments = _read_import_file(path)
            meeting = store.create_from_transcript(
                text,
                title=str(flags.get("--title") or path.stem),
                attendees=_split_csv(flags.get("--attendees")),
                tags=_split_csv(flags.get("--tags")),
                segments=segments,
                source="import",
            )
            return _created_text(meeting)
        if command == "transcribe":
            if not positional:
                return "Usage: meetings transcribe <audio-path> [--title T] [--language xx]"
            try:
                meeting = store.create_from_audio(
                    Path(positional[0]).expanduser(),
                    title=str(flags.get("--title") or ""),
                    language=str(flags.get("--language") or ""),
                    attendees=_split_csv(flags.get("--attendees")),
                    tags=_split_csv(flags.get("--tags")),
                    transcribe=transcribe,
                    config=config,
                )
            except MeetingError as exc:
                return f"Transcription failed: {exc}"
            return _created_text(meeting)
        if command == "list":
            limit = int(flags.get("--limit") or 20)
            rows = store.list(limit=limit)
            if flags.get("--json"):
                return json.dumps({"ok": True, "meetings": rows}, indent=2, ensure_ascii=False)
            if not rows:
                return "No meetings saved yet. Use `meetings new <title> | <transcript>`."
            lines = [f"Saved meetings ({len(rows)}):"]
            for row in rows:
                stamp = str(row.get("created_at") or "")[:16].replace("T", " ")
                lines.append(
                    f"- {row['id']}  {stamp}  {row['title']}  "
                    f"(decisions: {row['decisions']}, open actions: {row['open_actions']})"
                )
            lines.append("Use `meetings show <id>` for notes or `meetings search <query>`.")
            return "\n".join(lines)
        if command == "show":
            if not positional:
                return "Usage: meetings show <id> [--json]"
            meeting = store.require(positional[0])
            if flags.get("--json"):
                return json.dumps(meeting, indent=2, ensure_ascii=False)
            return render_markdown(meeting)
        if command == "search":
            query = " ".join(positional).strip()
            if not query:
                return "Usage: meetings search <query> [--limit N]"
            limit = int(flags.get("--limit") or 10)
            rows = store.search(query, limit=limit)
            if flags.get("--json"):
                return json.dumps(
                    {"ok": True, "query": query, "results": rows},
                    indent=2,
                    ensure_ascii=False,
                )
            if not rows:
                return f"No meeting notes matched '{query}'."
            lines = [f"Meeting search results for '{query}' ({len(rows)}):"]
            for row in rows:
                lines.append(f"- {row['id']}  {row['title']}")
                if row.get("snippet"):
                    lines.append(f"    {row['snippet'][:240]}")
            return "\n".join(lines)
        if command == "apply":
            if len(positional) < 2 or positional[1].lower() != "life":
                return "Usage: meetings apply <id> life [--goal]"
            if life is None:
                db, life = _load_life_for_cli(config)
                try:
                    result = store.apply_to_life(
                        positional[0], life, create_goal=bool(flags.get("--goal"))
                    )
                finally:
                    try:
                        db.close()
                    except Exception as exc:
                        note_swallowed(exc)
            else:
                result = store.apply_to_life(
                    positional[0], life, create_goal=bool(flags.get("--goal"))
                )
            if flags.get("--json"):
                return json.dumps({"ok": True, **result}, indent=2, ensure_ascii=False)
            parts = [
                f"Linked meeting {result['meeting_id']} to GRID Life:",
                f"  commitments created: {len(result['commitments_created'])}"
                + (f" ({', '.join(result['commitments_created'])})" if result["commitments_created"] else ""),
                f"  already linked/skipped: {result['commitments_skipped']}",
            ]
            if result.get("goal_created"):
                parts.append(f"  goal created: {result['goal_created']}")
            return "\n".join(parts)
        if command == "calendar":
            if not positional:
                return "Usage: meetings calendar <id> [output.ics]"
            output = positional[1] if len(positional) > 1 else None
            result = store.export_ics(positional[0], output)
            return (
                f"Wrote {result['events']} calendar event(s) to {result['path']} "
                f"({result['bytes']} bytes). Local .ics only; import into your calendar app."
            )
        if command == "delete":
            if not positional:
                return "Usage: meetings delete <id> --yes"
            if not flags.get("--yes"):
                return "Refusing to delete without --yes."
            removed = store.delete(positional[0])
            return f"Deleted meeting {positional[0]}." if removed else f"Meeting not found: {positional[0]}"
        if command == "doctor":
            from grid_core.stt import stt_status

            stt = stt_status(config)
            anarlog_path = shutil.which("anarlog") or ""
            info = {
                "ok": True,
                "storage_dir": str(store.root),
                "meetings": len(store.list(limit=200)),
                "stt": stt,
                "optional_anarlog": {
                    "detected": bool(anarlog_path),
                    "path": anarlog_path,
                    "note": "Optional external CLI; GRID never installs, runs or bundles it. Use `meetings import` with an exported transcript.",
                },
                "local_only": True,
                "cloud_fallback": False,
            }
            if flags.get("--json"):
                return json.dumps(info, indent=2, ensure_ascii=False)
            lines = [
                "GRID Meeting Notes - doctor",
                f"  Storage:     {info['storage_dir']}",
                f"  Meetings:    {info['meetings']}",
                f"  Local STT:   {'available (' + stt['backend'] + ')' if stt['available'] else 'unavailable'}",
                f"  STT engine:  {stt['engine']} / model {stt['model']}",
                f"  Optional Anarlog CLI: {'detected (not used automatically)' if anarlog_path else 'not installed (optional)'}",
                "  Privacy:     local-only; no bot, no cloud STT/LLM fallback, no auto-install.",
            ]
            if stt.get("install_hint"):
                lines.append("  STT hint:    " + str(stt["install_hint"]))
            return "\n".join(lines)
        return f"Unknown meetings command '{command}'. Use `meetings help`."
    except MeetingError as exc:
        return f"Meeting error: {exc}"
    except ValueError as exc:
        return f"Meeting error: {exc}"


def _created_text(meeting: Dict[str, Any]) -> str:
    lines = [
        f"Saved meeting {meeting['id']} - {meeting['title']}",
        f"  decisions: {len(meeting.get('decisions') or [])}, "
        f"actions: {len(meeting.get('action_items') or [])}, "
        f"risks: {len(meeting.get('risks') or [])}, "
        f"quotes: {len(meeting.get('quotes') or [])}",
        f"  files: refs/meetings/{meeting['id']}/ (meeting.json, notes.md, transcript.txt)",
        f"  Show notes: meetings show {meeting['id']}",
    ]
    for item in (meeting.get("action_items") or [])[:6]:
        owner = f" (owner: {item['owner']})" if item.get("owner") else ""
        due = f" due {item['due']}" if item.get("due") else ""
        lines.append(f"  - [ ] {item['text']}{owner}{due}")
    return "\n".join(lines)
