"""Deterministic memory quality helpers: conflicts, scoring, decay, scoping.

Kept dependency-free so the memory store, recaller, evaluation harness and
background summarizer all share exactly the same rules.
"""

from __future__ import annotations

import difflib
import math
import re
import time
from typing import Any, Dict, Iterable, List, Optional, Sequence, Set


STOPWORDS: Set[str] = {
    "the", "and", "for", "are", "but", "not", "you", "your", "with", "this",
    "that", "from", "they", "have", "has", "had", "was", "were", "will",
    "would", "could", "should", "about", "into", "onto", "over", "under",
    "then", "than", "them", "their", "there", "here", "when", "where", "what",
    "which", "who", "why", "how", "all", "any", "can", "may", "might", "must",
    "just", "also", "very", "too", "our", "out", "off", "its", "it's", "i",
    "i'm", "im", "me", "my", "mine", "we", "us", "is", "am", "be", "been",
    "being", "do", "does", "did", "to", "of", "in", "on", "at", "as", "by",
    "or", "if", "so", "up", "down", "more", "most", "now", "actually",
    "instead", "currently", "previously", "still", "please", "really",
}

_UPDATE_CUES = re.compile(
    r"\b(?:actually|instead|no\s+longer|not\s+anymore|switched\s+to|"
    r"changed\s+(?:to|from)|moved\s+(?:to|from)|migrated\s+(?:to|from)|"
    r"updated\s+(?:to|from)|replaced\s+(?:with|by)|now\s+(?:use|uses|is|are|prefer|prefers|live|lives|work|works)|"
    r"prefer\s+.*\s+now|currently\s+use|currently\s+is|new\s+default|"
    r"deprecated|supersedes?)\b",
    re.IGNORECASE,
)

_TOKEN_RE = re.compile(r"[a-z0-9][a-z0-9_'-]*", re.IGNORECASE)
_SUFFIXES = ("ing", "ed", "es", "s")


def _stem(token: str) -> str:
    word = token.lower().strip("'-")
    if len(word) > 4:
        for suffix in _SUFFIXES:
            if word.endswith(suffix) and len(word) - len(suffix) >= 3:
                word = word[: -len(suffix)]
                break
    if word.endswith("e") and len(word) > 4:
        word = word[:-1]
    return word


def raw_tokens(text: Any) -> List[str]:
    return [token.lower() for token in _TOKEN_RE.findall(str(text or ""))]


def content_tokens(text: Any) -> List[str]:
    tokens: List[str] = []
    for token in raw_tokens(text):
        if len(token) < 2 or token in STOPWORDS:
            continue
        stemmed = _stem(token)
        if stemmed and stemmed not in STOPWORDS:
            tokens.append(stemmed)
    return tokens


def token_set(text: Any) -> Set[str]:
    return set(content_tokens(text))


def similarity(left: Any, right: Any) -> float:
    """Token Jaccard blended with normalized character similarity."""
    a = token_set(left)
    b = token_set(right)
    if not a or not b:
        return 0.0
    inter = len(a & b)
    union = len(a | b)
    jaccard = inter / union if union else 0.0
    na = re.sub(r"[^a-z0-9 ]+", " ", str(left or "").lower())
    nb = re.sub(r"[^a-z0-9 ]+", " ", str(right or "").lower())
    na = " ".join(na.split())
    nb = " ".join(nb.split())
    if not na or not nb:
        return jaccard
    ratio = difflib.SequenceMatcher(None, na, nb).ratio()
    return max(jaccard, ratio * 0.9 if inter else jaccard)


def is_update_statement(text: Any) -> bool:
    value = str(text or "").strip()
    if not value:
        return False
    return bool(_UPDATE_CUES.search(value))


def conflict_match(
    old_text: Any,
    new_text: Any,
    *,
    threshold: float = 0.34,
    require_update_cue: bool = True,
) -> bool:
    """True when ``new_text`` appears to replace/contradict ``old_text``."""
    old_clean = " ".join(str(old_text or "").split())
    new_clean = " ".join(str(new_text or "").split())
    if not old_clean or not new_clean or old_clean.lower() == new_clean.lower():
        return False
    if require_update_cue and not is_update_statement(new_clean):
        return False
    old_tokens = token_set(old_clean)
    new_tokens = token_set(new_clean)
    if not old_tokens or not new_tokens:
        return False
    shared = old_tokens & new_tokens
    if not shared:
        return False
    return similarity(old_clean, new_clean) >= threshold


def resolve_project(
    config: Optional[Dict[str, Any]] = None, explicit: Optional[str] = None
) -> str:
    if explicit is not None:
        return str(explicit or "").strip()[:80]
    cfg = config if isinstance(config, dict) else {}
    memory = cfg.get("memory") if isinstance(cfg.get("memory"), dict) else {}
    project = cfg.get("project") if isinstance(cfg.get("project"), dict) else {}
    value = (
        memory.get("project")
        or cfg.get("project_name")
        or project.get("name")
        or ""
    )
    return str(value or "").strip()[:80]


def quality_settings(config: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    cfg = config if isinstance(config, dict) else {}
    memory = cfg.get("memory") if isinstance(cfg.get("memory"), dict) else {}
    raw = memory.get("quality") if isinstance(memory.get("quality"), dict) else {}
    defaults = {
        "half_life_days": 90.0,
        "recency_weight": 0.22,
        "importance_weight": 0.18,
        "conflict_threshold": 0.34,
        "project_filter": True,
    }
    out = dict(defaults)
    if raw:
        out.update(raw)
    try:
        out["half_life_days"] = max(0.5, min(3650.0, float(out["half_life_days"])))
        out["recency_weight"] = max(0.0, min(1.0, float(out["recency_weight"])))
        out["importance_weight"] = max(
            0.0, min(1.0, float(out["importance_weight"]))
        )
        out["conflict_threshold"] = max(
            0.15, min(0.95, float(out["conflict_threshold"]))
        )
    except (TypeError, ValueError):
        out = defaults
    out["project_filter"] = bool(out.get("project_filter", True))
    return out


def project_visible(item_project: Any, current_project: str) -> bool:
    item = str(item_project or "").strip()
    current = str(current_project or "").strip()
    if not current:
        return True
    return not item or item == current


def decay_multiplier(
    meta: Optional[Dict[str, Any]],
    *,
    now: Optional[float] = None,
    settings: Optional[Dict[str, Any]] = None,
) -> float:
    meta = meta if isinstance(meta, dict) else {}
    cfg = settings or quality_settings(None)
    current = float(now if now is not None else time.time())
    created = meta.get("created_ts")
    try:
        created_float = float(created) if created not in (None, "") else current
    except (TypeError, ValueError):
        created_float = current
    age_days = max(0.0, (current - created_float) / 86400.0)
    half_life = float(cfg.get("half_life_days") or 90.0)
    recency = math.pow(0.5, age_days / half_life) if half_life > 0 else 1.0
    try:
        importance = float(meta.get("importance", 0.5))
    except (TypeError, ValueError):
        importance = 0.5
    importance = max(0.0, min(1.0, importance))
    recency_weight = float(cfg.get("recency_weight") or 0.0)
    importance_weight = float(cfg.get("importance_weight") or 0.0)
    multiplier = (
        1.0
        + recency_weight * (recency - 0.5)
        + importance_weight * (importance - 0.5)
    )
    return max(0.25, min(1.75, multiplier))


def rank_memory_rows(
    rows: Sequence[Dict[str, Any]],
    config: Optional[Dict[str, Any]] = None,
    *,
    project: Optional[str] = None,
    now: Optional[float] = None,
) -> List[Dict[str, Any]]:
    """Filter superseded/out-of-project rows and apply recency/importance decay."""
    settings = quality_settings(config)
    current_project = resolve_project(config, project)
    ranked: List[Dict[str, Any]] = []
    current_time = float(now if now is not None else time.time())
    for row in rows or []:
        if not isinstance(row, dict):
            continue
        meta = row.get("meta") if isinstance(row.get("meta"), dict) else {}
        if meta.get("superseded_by") or row.get("superseded_by"):
            continue
        if settings.get("project_filter") and not project_visible(
            meta.get("project", row.get("project", "")), current_project
        ):
            continue
        updated = dict(row)
        updated["meta"] = dict(meta)
        base_score = float(updated.get("score", 0.0) or 0.0)
        multiplier = decay_multiplier(meta, now=current_time, settings=settings)
        updated["relevance"] = multiplier
        updated["score"] = base_score * multiplier
        ranked.append(updated)
    ranked.sort(key=lambda item: float(item.get("score", 0.0) or 0.0), reverse=True)
    return ranked


def extract_project_tag(text: Any) -> tuple:
    """Optional inline ``[project:name]`` prefix -> (project, cleaned text)."""
    value = str(text or "").strip()
    match = re.match(r"^\s*\[project:([A-Za-z0-9_-]{1,60})\]\s*(.+)$", value, re.I)
    if not match:
        return "", value
    return match.group(1).strip(), match.group(2).strip()
