"""Dialectic user-model layer for GRID memory.

The durable profile (``grid_persona.md``) stores flat facts. This module adds a
small, evolving model of the user grouped into dimensions — communication
style, projects, context, tools, interests and general — each trait carrying a
confidence score and an evidence count that grows as the same trait is observed
again (in explicit remembers, distillation or backfill). It is stored beside the
persona under ``refs/user_model.json`` and injected into context as a compact
"USER MODEL" block so GRID adapts over time.
"""

from __future__ import annotations

import json
import os
import re
import time
from typing import Any, Dict, Iterable, List, Optional


DIMENSION_ORDER = (
    "communication_style",
    "projects",
    "context",
    "tools",
    "interests",
    "general",
)

DIMENSION_LABELS = {
    "communication_style": "Communication style",
    "projects": "Projects",
    "context": "Context",
    "tools": "Tools",
    "interests": "Interests",
    "general": "General",
}

_RULES = (
    (
        "communication_style",
        r"\b(?:prefer|prefers|like|likes|love|loves|answer|answers|response|"
        r"concise|brief|short|detailed|verbose|tables?|bullets?|markdown|"
        r"tone|style|format|explain|direct|simple|formal|casual|step[- ]by[- ]step)\b",
    ),
    (
        "projects",
        r"\b(?:work(?:s|ing)? on|building|build(?:s|ing)?|project|projects|"
        r"develop(?:s|ing)?|creating|startup|app|game|research(?:ing)?|"
        r"studying|learning|writing)\b",
    ),
    (
        "context",
        r"\b(?:name is|call me|live(?:s)? in|based in|timezone|time zone|"
        r"language|speak(?:s)?|located|country|city|job|role|works? as)\b",
    ),
    (
        "tools",
        r"\b(?:use(?:s|ing)?|tool|tools|editor|vs ?code|python|ollama|linux|"
        r"windows|macos|docker|terminal|cli|neovim|vim|browser|grid|opencode)\b",
    ),
    (
        "interests",
        r"\b(?:interested in|curious about|hobb(?:y|ies)|favou?rite|"
        r"enjoy(?:s)?|fan of|into)\b",
    ),
)

_EMAIL_RE = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")
_PHONE_RE = re.compile(r"\+?\d[\d -]{7,}\d")


def normalize_fact(text: Any) -> str:
    return re.sub(r"[^a-z0-9]+", " ", str(text or "").lower()).strip()


def classify_fact(fact: str) -> str:
    """Classify one durable fact into a user-model dimension."""
    text = str(fact or "")
    for dimension, pattern in _RULES:
        if re.search(pattern, text, re.IGNORECASE):
            return dimension
    return "general"


def _clean(text: Any, limit: int = 300) -> str:
    value = re.sub(r"\s+", " ", str(text or "")).strip()
    return value[:limit]


class UserModel:
    """Persistent trait model with confidence and evidence counts."""

    def __init__(self, path: str):
        self.path = str(path)
        self.data: Dict[str, Any] = {"traits": [], "updated_at": 0.0}
        self._load()

    # -- persistence -----------------------------------------------------
    def _load(self) -> None:
        try:
            with open(self.path, "r", encoding="utf-8") as handle:
                raw = json.load(handle)
            traits = raw.get("traits") if isinstance(raw, dict) else []
            clean = []
            for trait in traits or []:
                if not isinstance(trait, dict):
                    continue
                text = _clean(trait.get("text"))
                if not text:
                    continue
                dimension = str(trait.get("dimension") or "general")
                if dimension not in DIMENSION_LABELS:
                    dimension = "general"
                clean.append({
                    "dimension": dimension,
                    "text": text,
                    "confidence": max(0.0, min(0.99, float(trait.get("confidence", 0.55) or 0.55))),
                    "evidence": max(1, int(trait.get("evidence", 1) or 1)),
                    "updated_at": float(trait.get("updated_at", 0.0) or 0.0),
                })
            self.data = {
                "traits": clean,
                "updated_at": float(raw.get("updated_at", 0.0) or 0.0) if isinstance(raw, dict) else 0.0,
            }
        except (OSError, ValueError, TypeError):
            self.data = {"traits": [], "updated_at": 0.0}

    def _save(self) -> None:
        try:
            directory = os.path.dirname(self.path)
            if directory:
                os.makedirs(directory, exist_ok=True)
            with open(self.path, "w", encoding="utf-8") as handle:
                json.dump(self.data, handle, indent=2)
        except (OSError, TypeError, ValueError):
            pass

    # -- mutation --------------------------------------------------------
    def observe(self, fact: str, source: str = "profile") -> Optional[Dict[str, Any]]:
        """Record one observed trait; repeats raise confidence and evidence."""
        text = _clean(fact)
        if not text or _EMAIL_RE.search(text) or _PHONE_RE.search(text):
            return None
        key = normalize_fact(text)
        if not key:
            return None
        traits = self.data.setdefault("traits", [])
        for trait in traits:
            if normalize_fact(trait.get("text")) == key:
                trait["evidence"] = int(trait.get("evidence", 1) or 1) + 1
                trait["confidence"] = min(0.99, float(trait.get("confidence", 0.55) or 0.55) + 0.06)
                trait["updated_at"] = time.time()
                self.data["updated_at"] = time.time()
                self._save()
                return dict(trait)
        base = 0.65 if str(source or "").lower() in ("user", "explicit") else 0.55
        trait = {
            "dimension": classify_fact(text),
            "text": text,
            "confidence": base,
            "evidence": 1,
            "updated_at": time.time(),
        }
        traits.append(trait)
        self.data["updated_at"] = time.time()
        self._save()
        return dict(trait)

    def sync_facts(self, facts: Iterable[str], source: str = "profile") -> int:
        """Ensure every profile fact has a trait without double-counting repeats."""
        added = 0
        existing = {normalize_fact(t.get("text")) for t in self.data.get("traits", [])}
        for fact in facts or []:
            key = normalize_fact(fact)
            if not key or key in existing:
                continue
            if self.observe(fact, source=source) is not None:
                existing.add(key)
                added += 1
        return added

    def forget(self, text: str) -> int:
        key = normalize_fact(text)
        if not key:
            return 0
        traits = self.data.get("traits", [])
        kept = []
        removed = 0
        for trait in traits:
            trait_key = normalize_fact(trait.get("text"))
            if trait_key and (key in trait_key or trait_key in key):
                removed += 1
                continue
            kept.append(trait)
        if removed:
            self.data["traits"] = kept
            self.data["updated_at"] = time.time()
            self._save()
        return removed

    def clear(self) -> None:
        self.data = {"traits": [], "updated_at": time.time()}
        self._save()

    # -- reading ---------------------------------------------------------
    def entries(self, limit_per_dimension: int = 4) -> List[Dict[str, Any]]:
        grouped: Dict[str, List[Dict[str, Any]]] = {key: [] for key in DIMENSION_ORDER}
        for trait in self.data.get("traits", []):
            dimension = trait.get("dimension", "general")
            if dimension not in grouped:
                dimension = "general"
            grouped[dimension].append(trait)
        out: List[Dict[str, Any]] = []
        for dimension in DIMENSION_ORDER:
            rows = sorted(
                grouped[dimension],
                key=lambda item: (
                    -float(item.get("confidence", 0.0) or 0.0),
                    -int(item.get("evidence", 1) or 1),
                ),
            )
            for trait in rows[: max(1, int(limit_per_dimension))]:
                out.append({
                    "dimension": dimension,
                    "label": DIMENSION_LABELS[dimension],
                    "text": trait.get("text", ""),
                    "confidence": float(trait.get("confidence", 0.0) or 0.0),
                    "evidence": int(trait.get("evidence", 1) or 1),
                })
        return out

    def describe(self, limit_per_dimension: int = 4) -> str:
        entries = self.entries(limit_per_dimension=limit_per_dimension)
        if not entries:
            return ""
        grouped: Dict[str, List[str]] = {}
        for entry in entries:
            label = entry["label"]
            grouped.setdefault(label, []).append(
                f"{entry['text']} (conf {entry['confidence']:.2f}, {entry['evidence']}x)"
            )
        lines = []
        for dimension in DIMENSION_ORDER:
            label = DIMENSION_LABELS[dimension]
            if label in grouped:
                lines.append(f"- {label}: " + "; ".join(grouped[label]))
        return "\n".join(lines)
