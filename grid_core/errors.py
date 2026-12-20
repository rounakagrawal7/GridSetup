"""Best-effort diagnostics for intentionally swallowed background errors.

Security-sensitive code often fails closed while continuing a background task.
Instead of silently discarding those exceptions, record one concise line with
caller location to ``run/errors.log`` (configurable via ``GRID_ERROR_LOG``).
Logging itself must never raise into callers.
"""

from __future__ import annotations

import os
import threading
import time
import traceback
from pathlib import Path

_LOCK = threading.Lock()
_ROOT = Path(__file__).resolve().parent.parent


def error_log_path() -> Path:
    override = os.environ.get("GRID_ERROR_LOG", "").strip()
    if override:
        return Path(override)
    return _ROOT / "run" / "errors.log"


def note_swallowed(exc: BaseException, context: str = "") -> None:
    """Record a swallowed exception without letting logging fail the caller."""
    try:
        frames = traceback.extract_tb(exc.__traceback__)
        frame = None
        for item in reversed(frames):
            if Path(item.filename).name != "errors.py":
                frame = item
                break
        if frame is None and frames:
            frame = frames[-1]
        location = (
            f"{Path(frame.filename).name}:{frame.lineno} {frame.name}"
            if frame is not None
            else "unknown"
        )
        detail = " ".join(str(exc).split())[:300]
        label = f" [{context}]" if context else ""
        line = (
            f"{time.strftime('%Y-%m-%d %H:%M:%S')} {location}{label} "
            f"{type(exc).__name__}: {detail}\n"
        )
        target = error_log_path()
        with _LOCK:
            target.parent.mkdir(parents=True, exist_ok=True)
            with target.open("a", encoding="utf-8", errors="replace") as handle:
                handle.write(line)
    except OSError:
        return
    except Exception:
        return
