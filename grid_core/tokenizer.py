"""Token-estimate calibration shared by prompt and compaction helpers.

GRID uses a dependency-free character-ratio estimate instead of shipping a
tokenizer for every provider. The ratio can be calibrated per provider/model in
``prompt.tokenizer``:

    "prompt": {
      "tokenizer": {
        "chars_per_token": 4.0,
        "provider_overrides": {"ollama": 3.8},
        "model_overrides": {"gemma4:12b": 3.6}
      }
    }

Defaults stay exactly 4 characters/token so all existing budgets are stable.
"""

from __future__ import annotations

import contextvars
import threading
from contextlib import contextmanager
from typing import Any, Dict, Iterator, Optional

DEFAULT_CHARS_PER_TOKEN = 4.0
MIN_CHARS_PER_TOKEN = 1.5
MAX_CHARS_PER_TOKEN = 8.0
_RATIO: contextvars.ContextVar[float] = contextvars.ContextVar(
    "grid_token_ratio", default=DEFAULT_CHARS_PER_TOKEN
)
_PROFILE: contextvars.ContextVar[Dict[str, Any]] = contextvars.ContextVar(
    "grid_token_profile", default={}
)
_LOCK = threading.Lock()


def _clamp_ratio(value: Any, default: float = DEFAULT_CHARS_PER_TOKEN) -> float:
    try:
        parsed = float(value)
    except (TypeError, ValueError):
        return default
    if parsed <= 0:
        return default
    return max(MIN_CHARS_PER_TOKEN, min(MAX_CHARS_PER_TOKEN, parsed))


def _override_map(raw: Any) -> Dict[str, float]:
    if not isinstance(raw, dict):
        return {}
    result: Dict[str, float] = {}
    for key, value in raw.items():
        name = str(key or "").strip().lower()
        if not name:
            continue
        try:
            ratio = float(value)
        except (TypeError, ValueError):
            continue
        if ratio > 0:
            result[name] = max(MIN_CHARS_PER_TOKEN, min(MAX_CHARS_PER_TOKEN, ratio))
    return result


def tokenizer_profile(
    config: Optional[Dict[str, Any]] = None,
    backend_type: str = "",
    model: str = "",
) -> Dict[str, Any]:
    """Resolve the calibrated chars-per-token ratio for a provider/model."""
    cfg = config if isinstance(config, dict) else {}
    prompt = cfg.get("prompt") if isinstance(cfg.get("prompt"), dict) else {}
    raw = prompt.get("tokenizer") if isinstance(prompt.get("tokenizer"), dict) else {}
    base = _clamp_ratio(raw.get("chars_per_token"), DEFAULT_CHARS_PER_TOKEN)
    providers = _override_map(
        raw.get("provider_overrides")
        or raw.get("provider_ratios")
        or raw.get("providers")
    )
    models = {
        **_override_map(raw.get("model_overrides") or raw.get("model_ratios")),
        **_override_map(raw.get("models")),
    }
    backend = str(backend_type or "").strip().lower()
    model_name = str(model or "").strip().lower()
    ratio = base
    source = "default"
    if backend and backend in providers:
        ratio = providers[backend]
        source = f"provider:{backend}"
    # Exact model match wins, then longest substring match (e.g. "gemma4:12b").
    if model_name and model_name in models:
        ratio = models[model_name]
        source = f"model:{model_name}"
    elif model_name and models:
        matches = [
            (len(pattern), pattern, value)
            for pattern, value in models.items()
            if pattern and pattern in model_name
        ]
        if matches:
            matches.sort(reverse=True)
            _length, pattern, value = matches[0]
            ratio = value
            source = f"model:{pattern}"
    return {
        "chars_per_token": ratio,
        "source": source,
        "default_ratio": base,
        "provider": backend,
        "model": str(model or ""),
        "calibrated": abs(ratio - DEFAULT_CHARS_PER_TOKEN) > 1e-9 or source != "default",
    }


def set_tokenizer_calibration(
    config: Optional[Dict[str, Any]] = None,
    backend_type: str = "",
    model: str = "",
) -> Dict[str, Any]:
    """Install the active calibration for the current task context."""
    profile = tokenizer_profile(config, backend_type, model)
    _RATIO.set(float(profile["chars_per_token"]))
    _PROFILE.set(dict(profile))
    return profile


@contextmanager
def calibrated_tokenizer(
    config: Optional[Dict[str, Any]] = None,
    backend_type: str = "",
    model: str = "",
) -> Iterator[Dict[str, Any]]:
    profile = tokenizer_profile(config, backend_type, model)
    ratio_token = _RATIO.set(float(profile["chars_per_token"]))
    profile_token = _PROFILE.set(dict(profile))
    try:
        yield profile
    finally:
        _RATIO.reset(ratio_token)
        _PROFILE.reset(profile_token)


def active_ratio() -> float:
    try:
        return float(_RATIO.get())
    except Exception:
        return DEFAULT_CHARS_PER_TOKEN


def active_profile() -> Dict[str, Any]:
    try:
        profile = dict(_PROFILE.get() or {})
    except Exception:
        profile = {}
    if profile:
        profile["chars_per_token"] = active_ratio()
        return profile
    return {
        "chars_per_token": active_ratio(),
        "source": "default",
        "default_ratio": DEFAULT_CHARS_PER_TOKEN,
        "calibrated": abs(active_ratio() - DEFAULT_CHARS_PER_TOKEN) > 1e-9,
    }


def estimate_tokens(
    text: Any,
    *,
    mode: str = "floor",
    chars_per_token: Optional[float] = None,
) -> int:
    """Estimate tokens with the active (or explicit) chars-per-token ratio."""
    value = str(text or "")
    if not value:
        return 0
    ratio = active_ratio() if chars_per_token is None else _clamp_ratio(chars_per_token)
    if abs(ratio - DEFAULT_CHARS_PER_TOKEN) < 1e-9:
        if mode == "ceil":
            return max(1, (len(value) + 3) // 4)
        return len(value) // 4
    return max(1, int(round(len(value) / ratio)))
