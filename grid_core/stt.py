"""Optional local speech-to-text for GRID.

Host-side STT is opt-in: install ``faster-whisper`` (Python package) or the
``whisper`` CLI. Audio stays on this machine; there is no cloud fallback.
Browser dictation through the Web Speech API is handled by the web client and
does not require this module.
"""

from __future__ import annotations

import importlib.util
import os
import shutil
import subprocess
import tempfile
import threading
from pathlib import Path
from typing import Any, Dict, Optional

DEFAULT_STT_POLICY: Dict[str, Any] = {
    "enabled": True,
    "engine": "auto",
    "model": "base",
    "language": "",
    "timeout_seconds": 300,
}

_MODEL_CACHE: Dict[str, Any] = {}
_MODEL_LOCK = threading.Lock()


class SttError(RuntimeError):
    """Raised when local speech-to-text is unavailable or fails."""


def stt_policy(config: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    raw = (config or {}).get("stt") if isinstance(config, dict) else {}
    policy = dict(DEFAULT_STT_POLICY)
    if isinstance(raw, dict):
        policy.update(raw)
    policy["enabled"] = bool(policy.get("enabled", True))
    policy["engine"] = str(policy.get("engine") or "auto").strip().lower()
    policy["model"] = str(policy.get("model") or "base").strip() or "base"
    policy["language"] = str(policy.get("language") or "").strip()
    try:
        timeout = int(policy.get("timeout_seconds", 300))
    except (TypeError, ValueError):
        timeout = 300
    policy["timeout_seconds"] = max(10, min(1800, timeout))
    return policy


def _faster_whisper_available() -> bool:
    try:
        return importlib.util.find_spec("faster_whisper") is not None
    except Exception:
        return False


def _whisper_cli_path() -> str:
    return shutil.which("whisper") or ""


def detect_backend(policy: Dict[str, Any]) -> str:
    engine = str(policy.get("engine") or "auto").strip().lower()
    if not policy.get("enabled") or engine in ("off", "none", "disabled", "false"):
        return ""
    if engine in ("faster_whisper", "faster-whisper", "fasterwhisper"):
        return "faster_whisper" if _faster_whisper_available() else ""
    if engine in ("whisper_cli", "whisper", "cli"):
        return "whisper_cli" if _whisper_cli_path() else ""
    if _faster_whisper_available():
        return "faster_whisper"
    if _whisper_cli_path():
        return "whisper_cli"
    return ""


def stt_status(config: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    policy = stt_policy(config)
    backend = detect_backend(policy)
    hint = ""
    if not backend:
        hint = (
            "Install faster-whisper with GRID's install_package faster-whisper "
            "(or --install-missing), or use the whisper CLI, or use browser "
            "dictation in a supported browser."
        )
    return {
        "enabled": bool(policy["enabled"]),
        "engine": policy["engine"],
        "available": bool(backend),
        "backend": backend,
        "model": policy["model"],
        "language": policy["language"],
        "install_hint": hint,
    }


def _faster_whisper_model(model_name: str):
    with _MODEL_LOCK:
        cached = _MODEL_CACHE.get(model_name)
        if cached is not None:
            return cached
        from faster_whisper import WhisperModel  # type: ignore

        device = os.environ.get("GRID_STT_DEVICE", "cpu")
        compute_type = os.environ.get("GRID_STT_COMPUTE_TYPE", "int8")
        model = WhisperModel(model_name, device=device, compute_type=compute_type)
        _MODEL_CACHE[model_name] = model
        return model


def transcribe_audio(
    audio_path: str,
    config: Optional[Dict[str, Any]] = None,
    language: Optional[str] = None,
) -> Dict[str, Any]:
    policy = stt_policy(config)
    if not policy["enabled"]:
        raise SttError("Host speech-to-text is disabled (stt.enabled is false).")
    backend = detect_backend(policy)
    if not backend:
        raise SttError(
            "No local speech-to-text engine is installed. Install "
            "faster-whisper with GRID's install_package faster-whisper (or "
            "--install-missing) or use the whisper CLI, or use browser "
            "dictation."
        )
    lang = str(language or policy["language"] or "").strip() or None
    path = Path(audio_path)
    if not path.is_file():
        raise SttError("audio file not found")
    try:
        if backend == "faster_whisper":
            model = _faster_whisper_model(str(policy["model"]))
            segments, info = model.transcribe(str(path), language=lang)
            segment_rows = []
            for segment in segments:
                segment_text = str(getattr(segment, "text", "") or "").strip()
                if not segment_text:
                    continue
                segment_rows.append({
                    "text": segment_text,
                    "start": float(getattr(segment, "start", 0.0) or 0.0),
                    "end": float(getattr(segment, "end", 0.0) or 0.0),
                })
            text = " ".join(row["text"] for row in segment_rows).strip()
            if not text:
                raise SttError("No speech was detected in the audio.")
            return {
                "text": text,
                "backend": backend,
                "model": policy["model"],
                "language": str(getattr(info, "language", "") or lang or ""),
                "segments": segment_rows,
            }
        cli = _whisper_cli_path()
        if not cli:
            raise SttError("The whisper CLI is not available.")
        with tempfile.TemporaryDirectory(prefix="grid-stt-") as tmp:
            command = [
                cli,
                str(path),
                "--model",
                str(policy["model"]),
                "--output_format",
                "txt",
                "--output_dir",
                tmp,
                "--fp16",
                "False",
            ]
            if lang:
                command += ["--language", lang]
            completed = subprocess.run(
                command,
                capture_output=True,
                text=True,
                timeout=int(policy["timeout_seconds"]),
            )
            if completed.returncode != 0:
                detail = (completed.stderr or completed.stdout or "").strip()[-400:]
                raise SttError(f"whisper CLI failed: {detail or 'unknown error'}")
            output = Path(tmp) / f"{path.stem}.txt"
            text = output.read_text(encoding="utf-8").strip() if output.exists() else ""
            if not text:
                raise SttError("No speech was detected in the audio.")
            return {
                "text": text,
                "backend": backend,
                "model": policy["model"],
                "language": lang or "",
            }
    except SttError:
        raise
    except Exception as exc:
        raise SttError(f"transcription failed: {exc}") from exc
