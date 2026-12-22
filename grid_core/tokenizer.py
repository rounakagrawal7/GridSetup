"""Token-estimate calibration shared by prompt and compaction helpers.

GRID uses a dependency-free character-ratio estimate by default. It can also
use an optional real tokenizer (``tiktoken`` when installed; GRID never installs
or downloads one automatically), plus observed actual/estimated usage ratios
persisted to a small JSON calibration file. Defaults stay exactly 4
characters/token so every existing budget remains stable.
"""

from __future__ import annotations

from grid_core.errors import note_swallowed

import contextvars
import json
import os
import threading
import time
from contextlib import contextmanager
from typing import Any, Dict, Iterator, Optional

DEFAULT_CHARS_PER_TOKEN = 4.0
MIN_CHARS_PER_TOKEN = 1.5
MAX_CHARS_PER_TOKEN = 8.0
DEFAULT_CALIBRATION_FILE = "refs/tokenizer_calibration.json"
_RATIO: contextvars.ContextVar[float] = contextvars.ContextVar(
    "grid_token_ratio", default=DEFAULT_CHARS_PER_TOKEN
)
_PROFILE: contextvars.ContextVar[Dict[str, Any]] = contextvars.ContextVar(
    "grid_token_profile", default={}
)
_ENCODER: contextvars.ContextVar[Any] = contextvars.ContextVar(
    "grid_token_encoder", default=None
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


def _as_bool(value: Any, default: bool = False) -> bool:
    if isinstance(value, bool):
        return value
    if value is None:
        return default
    text = str(value).strip().lower()
    if text in ("1", "true", "yes", "on", "enabled"):
        return True
    if text in ("0", "false", "no", "off", "disabled"):
        return False
    return default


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


def _tokenizer_raw(config: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    cfg = config if isinstance(config, dict) else {}
    prompt = cfg.get("prompt") if isinstance(cfg.get("prompt"), dict) else {}
    raw = prompt.get("tokenizer")
    return raw if isinstance(raw, dict) else {}


def _resolve_ratio(
    raw: Dict[str, Any], backend_type: str, model: str
) -> tuple:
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
    return ratio, base, source


def _load_encoder(
    mode: str, encoding: str
) -> tuple:
    """Return ``(encoder, actual_mode, reason)`` without installing anything."""
    mode = str(mode or "ratio").strip().lower()
    if mode in ("ratio", "chars", "off", "none", ""):
        return None, "ratio", ""
    encoding = str(encoding or "cl100k_base").strip() or "cl100k_base"
    try:
        import tiktoken  # type: ignore

        encoder = tiktoken.get_encoding(encoding)
        if encoder is None:
            raise RuntimeError("encoding unavailable")
        return encoder, "tiktoken", ""
    except Exception as exc:
        if mode == "auto":
            return None, "ratio", f"tiktoken unavailable: {exc.__class__.__name__}"
        return None, "ratio", f"tiktoken unavailable: {exc.__class__.__name__}"


def _calibration_path(config: Optional[Dict[str, Any]]) -> str:
    raw = _tokenizer_raw(config)
    path = str(
        raw.get("calibration_file") or DEFAULT_CALIBRATION_FILE
    ).strip()
    return os.path.expanduser(path)


def _load_calibration(path: str) -> Dict[str, Any]:
    try:
        with open(path, "r", encoding="utf-8") as handle:
            data = json.load(handle)
        if isinstance(data, dict) and isinstance(data.get("entries"), dict):
            return data
    except (OSError, ValueError, TypeError):
        pass
    return {"version": 1, "entries": {}}


def _save_calibration(path: str, data: Dict[str, Any]) -> None:
    try:
        directory = os.path.dirname(path)
        if directory:
            os.makedirs(directory, exist_ok=True)
        temp = path + ".tmp"
        with open(temp, "w", encoding="utf-8") as handle:
            json.dump(data, handle, indent=2, sort_keys=True)
        os.replace(temp, path)
    except (OSError, TypeError, ValueError):
        pass


def _calibration_multiplier(
    raw: Dict[str, Any], backend_type: str, model: str
) -> tuple:
    if not _as_bool(raw.get("calibrate_from_usage"), False):
        return 1.0, "", 0
    try:
        min_observations = max(1, int(raw.get("min_observations") or 3))
    except (TypeError, ValueError):
        min_observations = 3
    try:
        max_adjustment = max(
            0.0,
            min(1.0, float(raw.get("max_adjustment", 0.5))),
        )
    except (TypeError, ValueError):
        max_adjustment = 0.5
    data = _load_calibration(_calibration_path({"prompt": {"tokenizer": raw}}))
    entries = data.get("entries") or {}
    backend = str(backend_type or "").strip().lower()
    model_name = str(model or "").strip().lower()
    candidates = []
    if backend and model_name:
        candidates.append((f"{backend}:{model_name}", f"exact:{backend}:{model_name}"))
    if backend:
        candidates.append((f"provider:{backend}", f"provider:{backend}"))
    candidates.append(("global", "global"))
    for key, label in candidates:
        entry = entries.get(key)
        if not isinstance(entry, dict):
            continue
        try:
            count = int(entry.get("count") or 0)
            estimated = float(entry.get("estimated") or 0.0)
            actual = float(entry.get("actual") or 0.0)
        except (TypeError, ValueError):
            continue
        if count < min_observations or estimated <= 0 or actual <= 0:
            continue
        multiplier = actual / estimated
        multiplier = max(
            1.0 - max_adjustment, min(1.0 + max_adjustment, multiplier)
        )
        return multiplier, label, count
    return 1.0, "", 0


def record_token_usage(
    provider: str,
    model: str,
    *,
    estimated: int,
    actual: int,
    config: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Persist one actual/estimated prompt-token observation for calibration."""
    raw = _tokenizer_raw(config)
    if not _as_bool(raw.get("calibrate_from_usage"), False):
        return {}
    try:
        est = float(estimated)
        act = float(actual)
    except (TypeError, ValueError):
        return {}
    if est <= 0 or act <= 0:
        return {}
    try:
        max_adjustment = max(
            0.0, min(1.0, float(raw.get("max_adjustment", 0.5)))
        )
    except (TypeError, ValueError):
        max_adjustment = 0.5
    backend = str(provider or "").strip().lower()[:60] or "unknown"
    model_name = str(model or "").strip().lower()[:120] or "unknown"
    keys = [f"{backend}:{model_name}", f"provider:{backend}", "global"]
    path = _calibration_path(config)
    with _LOCK:
        data = _load_calibration(path)
        entries = data.setdefault("entries", {})
        record: Dict[str, Any] = {}
        for key in keys:
            entry = entries.get(key)
            entry = dict(entry) if isinstance(entry, dict) else {
                "estimated": 0.0,
                "actual": 0.0,
                "count": 0,
            }
            entry["estimated"] = float(entry.get("estimated") or 0.0) + est
            entry["actual"] = float(entry.get("actual") or 0.0) + act
            entry["count"] = int(entry.get("count") or 0) + 1
            multiplier = entry["actual"] / entry["estimated"]
            entry["multiplier"] = max(
                1.0 - max_adjustment,
                min(1.0 + max_adjustment, multiplier),
            )
            entry["estimated_avg"] = entry["estimated"] / entry["count"]
            entry["actual_avg"] = entry["actual"] / entry["count"]
            entry["updated_at"] = time.time()
            entries[key] = entry
            record[key] = dict(entry)
        data["version"] = 1
        data["updated_at"] = time.time()
        _save_calibration(path, data)
    return record


def _profile_and_encoder(
    config: Optional[Dict[str, Any]] = None,
    backend_type: str = "",
    model: str = "",
) -> tuple:
    raw = _tokenizer_raw(config)
    resolved_ratio, default_ratio, source = _resolve_ratio(raw, backend_type, model)
    mode_requested = str(
        raw.get("mode") or raw.get("tokenizer_mode") or "ratio"
    ).strip().lower()
    encoding = str(raw.get("encoding") or "cl100k_base").strip() or "cl100k_base"
    encoder, actual_mode, fallback_reason = _load_encoder(mode_requested, encoding)
    multiplier, calibration_source, observations = _calibration_multiplier(
        raw, backend_type, model
    )
    effective_ratio = max(
        MIN_CHARS_PER_TOKEN,
        min(
            MAX_CHARS_PER_TOKEN,
            resolved_ratio / multiplier if multiplier > 0 else resolved_ratio,
        ),
    )
    profile = {
        "mode": actual_mode,
        "mode_requested": mode_requested,
        "encoding": encoding if actual_mode == "tiktoken" else "",
        "chars_per_token": effective_ratio,
        "base_chars_per_token": resolved_ratio,
        "source": source,
        "default_ratio": DEFAULT_CHARS_PER_TOKEN,
        "provider": str(backend_type or "").strip().lower(),
        "model": str(model or ""),
        "calibration_multiplier": multiplier,
        "calibration_source": calibration_source,
        "calibration_observations": observations,
        "calibrated": (
            abs(effective_ratio - DEFAULT_CHARS_PER_TOKEN) > 1e-9
            or source != "default"
            or multiplier != 1.0
            or actual_mode == "tiktoken"
        ),
    }
    if fallback_reason:
        profile["fallback_reason"] = fallback_reason
    return profile, encoder


def tokenizer_profile(
    config: Optional[Dict[str, Any]] = None,
    backend_type: str = "",
    model: str = "",
) -> Dict[str, Any]:
    """Resolve tokenizer mode, ratio, overrides and observed calibration."""
    profile, _encoder = _profile_and_encoder(config, backend_type, model)
    return profile


def _public_profile(profile: Dict[str, Any]) -> Dict[str, Any]:
    return {key: value for key, value in profile.items() if not key.startswith("_")}


def set_tokenizer_calibration(
    config: Optional[Dict[str, Any]] = None,
    backend_type: str = "",
    model: str = "",
) -> Dict[str, Any]:
    """Install the active calibration for the current task context."""
    profile, encoder = _profile_and_encoder(config, backend_type, model)
    _RATIO.set(float(profile["chars_per_token"]))
    _ENCODER.set(encoder)
    _PROFILE.set(dict(profile))
    return _public_profile(profile)


@contextmanager
def calibrated_tokenizer(
    config: Optional[Dict[str, Any]] = None,
    backend_type: str = "",
    model: str = "",
) -> Iterator[Dict[str, Any]]:
    profile, encoder = _profile_and_encoder(config, backend_type, model)
    ratio_token = _RATIO.set(float(profile["chars_per_token"]))
    profile_token = _PROFILE.set(dict(profile))
    encoder_token = _ENCODER.set(encoder)
    try:
        yield _public_profile(profile)
    finally:
        _ENCODER.reset(encoder_token)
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
        return _public_profile(profile)
    return {
        "mode": "ratio",
        "chars_per_token": active_ratio(),
        "source": "default",
        "default_ratio": DEFAULT_CHARS_PER_TOKEN,
        "calibration_multiplier": 1.0,
        "calibrated": abs(active_ratio() - DEFAULT_CHARS_PER_TOKEN) > 1e-9,
    }


def estimate_tokens(
    text: Any,
    *,
    mode: str = "floor",
    chars_per_token: Optional[float] = None,
) -> int:
    """Estimate tokens with the active encoder or calibrated character ratio."""
    value = str(text or "")
    if not value:
        return 0
    if chars_per_token is None:
        encoder = _ENCODER.get()
        if encoder is not None:
            try:
                encoded = encoder.encode(value, disallowed_special=())
                return max(1, len(encoded))
            except Exception as exc:
                note_swallowed(exc, "tokenizer.estimate_tokens")
    ratio = active_ratio() if chars_per_token is None else _clamp_ratio(chars_per_token)
    if abs(ratio - DEFAULT_CHARS_PER_TOKEN) < 1e-9:
        if mode == "ceil":
            return max(1, (len(value) + 3) // 4)
        return len(value) // 4
    return max(1, int(round(len(value) / ratio)))
