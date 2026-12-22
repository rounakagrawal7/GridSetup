"""Approval-first local desktop Pilot Mode for GRID.

Design goals:
  * dry-run first; nothing touches the desktop until a human approves;
  * per-action or per-sequence approval; sensitive actions have a 3-second
    cancel countdown before they can execute;
  * global pause and immediate emergency stop; undo where the driver supports it;
  * credential-like values are refused at plan time and PII/credentials are
    redacted in previews, status, audit logs and screenshot metadata;
  * blocked apps (password managers, credential UIs) are never focused or
    captured;
  * no auto-install, no cloud calls, local-only history with a TTL.

The state machine is driver-agnostic. Tests inject a fake driver; the optional
``LocalDesktopDriver`` is Windows-only and used only when explicitly selected
(``driver_name="local"`` / ``pilot.driver = "local"``). The agent-facing tool
can create dry-run sessions, preview, request approval, run already-approved
actions and stop/pause/cancel. Approval, deny, resume and undo are human
surfaces (CLI / authenticated host API) only.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import sys
import tempfile
import threading
import time
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

from grid_core.audit import redact_text
from grid_core.errors import note_swallowed


DEFAULT_DIR = Path("run") / "pilot"
DEFAULT_TTL_DAYS = 7
DEFAULT_CANCEL_SECONDS = 3
MAX_ACTIONS = 25
MAX_ACTION_TEXT = 2000
MAX_SESSIONS = 200
SESSION_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{2,80}$")
ALLOWED_KINDS = {
    "observe",
    "focus_window",
    "type_text",
    "press_keys",
    "click",
    "wait",
    "screenshot",
}
ALLOWED_KEYS = {
    "enter",
    "tab",
    "escape",
    "backspace",
    "delete",
    "up",
    "down",
    "left",
    "right",
    "ctrl+a",
    "ctrl+c",
    "ctrl+z",
    "ctrl+home",
    "ctrl+end",
    "pageup",
    "pagedown",
}
KEY_ALIASES = {"esc": "escape", "return": "enter", "del": "delete"}
DEFAULT_BLOCKED_APPS = (
    "keepass",
    "keepassxc",
    "1password",
    "bitwarden",
    "lastpass",
    "dashlane",
    "nordpass",
    "roboform",
    "credential manager",
    "windows credentials",
    "keychain access",
    "gnome keyring",
    "kwallet",
    "authenticator",
    "password manager",
    "bank",
    "banking",
)
COUNTDOWN_KEYWORDS_RE = re.compile(
    r"(?i)\b(send|submit|publish|post|delete|remove|pay|payment|purchase|buy|"
    r"transfer|confirm|approve|share|overwrite|sign\s+out|log\s+out|close|"
    r"erase|drop|wire|withdraw|checkout|order|book|cancel\s+subscription)\b"
)
NON_HUMAN_APPROVERS = {"agent", "assistant", "model", "llm", "bot", "ai", "system", "mcp"}
CREDENTIAL_FIELD_RE = re.compile(
    r"(?i)^(?:password|passwd|passcode|pin|cvv|cvc|card[\s_-]?number|credit[\s_-]?card|"
    r"secret|token|api[\s_-]?key|recovery[\s_-]?code|otp|ssn|social[\s_-]?security)\b"
)
EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")
PHONE_RE = re.compile(
    r"(?<!\d)(?:\+\d{1,3}[\s.-]?)?(?:\(\d{3}\)|\d{3})[\s.-]\d{3}[\s.-]\d{4}(?!\d)"
)
PHONE_INTL_RE = re.compile(r"(?<!\d)\+\d{10,15}(?!\d)")
SSN_RE = re.compile(r"\b\d{3}-\d{2}-\d{4}\b")
CARD_RE = re.compile(r"(?<!\d)(?:\d[ -]?){13,19}(?!\d)")
LONG_DIGIT_RE = re.compile(r"(?<!\d)\d{13,19}(?!\d)")


class PilotError(ValueError):
    """Raised for invalid Pilot plans, state transitions or driver failures."""


# -- redaction / time helpers -------------------------------------------

def _redact_pii(text: str) -> str:
    value = SSN_RE.sub("[REDACTED:ssn]", str(text or ""))
    value = CARD_RE.sub("[REDACTED:card]", value)
    value = LONG_DIGIT_RE.sub("[REDACTED:card]", value)
    value = EMAIL_RE.sub("[REDACTED:email]", value)
    value = PHONE_RE.sub("[REDACTED:phone]", value)
    value = PHONE_INTL_RE.sub("[REDACTED:phone]", value)
    return value


def redact_pilot(value: Any, limit: Optional[int] = None) -> str:
    """Redact credentials and common PII before logs/previews/MCP output."""
    text = redact_text(value)
    text = _redact_pii(text)
    return text[:limit] if limit is not None else text


def _redact_obj(value: Any, depth: int = 0) -> Any:
    if depth > 6:
        return "[truncated]"
    if isinstance(value, str):
        return redact_pilot(value)
    if isinstance(value, dict):
        return {str(key): _redact_obj(item, depth + 1) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_redact_obj(item, depth + 1) for item in value]
    if isinstance(value, (int, float, bool)) or value is None:
        return value
    return redact_pilot(value)


def _contains_credential(text: str) -> bool:
    source = str(text or "")
    if redact_text(source) != source:
        return True
    if SSN_RE.search(source) or CARD_RE.search(source) or LONG_DIGIT_RE.search(source):
        return True
    return False


def _iso(ts: float) -> str:
    return datetime.fromtimestamp(ts).replace(microsecond=0).isoformat()


def _parse_iso(value: Any) -> Optional[float]:
    text = str(value or "").strip()
    if not text:
        return None
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
        if parsed.tzinfo is not None:
            parsed = parsed.astimezone(timezone.utc).replace(tzinfo=None)
        return parsed.timestamp()
    except ValueError:
        return None


def _now_iso() -> str:
    return datetime.now().replace(microsecond=0).isoformat()


def _write_atomic(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temp_name = tempfile.mkstemp(prefix=".tmp-", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(text)
        try:
            os.chmod(temp_name, 0o600)
        except OSError:
            pass
        os.replace(temp_name, path)
    except Exception:
        try:
            os.unlink(temp_name)
        except OSError:
            pass
        raise


# -- action planning -----------------------------------------------------

def _normalize_keys(raw: Any) -> str:
    value = str(raw or "").strip().lower()
    if value in KEY_ALIASES:
        value = KEY_ALIASES[value]
    if value not in ALLOWED_KEYS:
        raise PilotError(
            f"unsupported key combo '{raw}'; allowed: {', '.join(sorted(ALLOWED_KEYS))}"
        )
    return value


def _normalize_regions(raw: Any) -> List[List[int]]:
    if raw in (None, "", []):
        return []
    if not isinstance(raw, (list, tuple)) or len(raw) > 50:
        raise PilotError("redact_regions must be a list of up to 50 [x, y, w, h] boxes")
    regions: List[List[int]] = []
    for item in raw:
        if not isinstance(item, (list, tuple)) or len(item) != 4:
            raise PilotError("each redact region must be [x, y, w, h]")
        try:
            x, y, w, h = [int(value) for value in item]
        except (TypeError, ValueError) as exc:
            raise PilotError("redact region values must be integers") from exc
        if min(x, y) < 0 or w <= 0 or h <= 0 or max(x, y, w, h) > 20000:
            raise PilotError("redact region is out of bounds")
        regions.append([x, y, w, h])
    return regions


def _normalize_action(
    raw: Any,
    index: int,
    *,
    blocked_apps: List[str],
    session_title: str = "",
    session_goal: str = "",
) -> Dict[str, Any]:
    if not isinstance(raw, dict):
        raise PilotError(f"action {index} must be an object")
    kind = str(raw.get("kind") or "").strip().lower()
    if kind not in ALLOWED_KINDS:
        raise PilotError(
            f"action {index} has unsupported kind '{kind}'; allowed: {', '.join(sorted(ALLOWED_KINDS))}"
        )
    params = raw.get("params")
    params = dict(params) if isinstance(params, dict) else {}
    metadata_keys = {
        "id", "kind", "params", "description", "risk", "requires_countdown",
        "sensitive", "approval", "execution", "status",
    }
    for key, value in raw.items():
        if key not in metadata_keys and key not in params:
            params[key] = value

    clean: Dict[str, Any] = {}
    if kind == "observe":
        pass
    elif kind == "focus_window":
        target = str(params.get("title") or params.get("target") or "").strip()
        if len(target) < 2 or len(target) > 120:
            raise PilotError("focus_window requires params.title (2-120 characters)")
        lowered = target.lower()
        for blocked in blocked_apps:
            if blocked and blocked in lowered:
                raise PilotError(f"focus_window target is a blocked app/title: {blocked}")
        clean["title"] = target
    elif kind == "type_text":
        text = str(params.get("text") or "")
        if not text.strip():
            raise PilotError("type_text requires non-empty params.text")
        if len(text) > MAX_ACTION_TEXT:
            raise PilotError(f"type_text is too long (max {MAX_ACTION_TEXT} chars)")
        field = str(params.get("field") or "").strip()[:80]
        if field and CREDENTIAL_FIELD_RE.search(field):
            raise PilotError("refusing to type into a credential field; enter secrets manually")
        if _contains_credential(text):
            raise PilotError(
                "refusing credential-like text (password/token/SSN/card); type secrets manually"
            )
        sensitive = bool(params.get("sensitive")) or bool(re.search(
            r"(?i)\b(password|passcode|secret|pin|token|api[_-]?key)\b", text
        ))
        if sensitive and not _contains_credential(text):
            # A sentence mentioning the word "password" without a value is fine,
            # but avoid marking ordinary prose; field checks cover real entries.
            sensitive = False
        clean["text"] = text
        if field:
            clean["field"] = field
        if params.get("clear_first"):
            clean["clear_first"] = True
    elif kind == "press_keys":
        clean["keys"] = _normalize_keys(params.get("keys") or params.get("key"))
    elif kind == "click":
        try:
            x = int(params.get("x"))
            y = int(params.get("y"))
        except (TypeError, ValueError) as exc:
            raise PilotError("click requires integer params.x and params.y") from exc
        if x < 0 or y < 0 or x > 20000 or y > 20000:
            raise PilotError("click coordinates are out of bounds")
        clean["x"] = x
        clean["y"] = y
        button = str(params.get("button") or "left").lower()
        if button not in ("left", "right"):
            raise PilotError("click button must be 'left' or 'right'")
        clean["button"] = button
        if params.get("double"):
            clean["double"] = True
    elif kind == "wait":
        try:
            seconds = float(params.get("seconds", 1.0))
        except (TypeError, ValueError) as exc:
            raise PilotError("wait requires numeric params.seconds") from exc
        if not (0.1 <= seconds <= 30.0):
            raise PilotError("wait seconds must be between 0.1 and 30")
        clean["seconds"] = round(seconds, 2)
    elif kind == "screenshot":
        clean["redact_regions"] = _normalize_regions(params.get("redact_regions"))

    description_raw = str(raw.get("description") or "").strip()
    preview_params = _redact_obj(clean)
    if description_raw:
        description = redact_pilot(description_raw, 300)
    else:
        if kind == "type_text":
            preview_params["text"] = redact_pilot(clean.get("text") or "", 160)
        description = f"{kind} {json.dumps(preview_params, ensure_ascii=False, sort_keys=True)}"
        description = f"{description[:300]}"
    if kind == "type_text" and not description_raw:
        description = f"type_text \"{redact_pilot(clean.get('text') or '', 160)}\""
        if clean.get("field"):
            description += f" into {clean['field']}"
    keyword_haystack = " ".join(
        [
            kind,
            description_raw,
            session_goal,
            " ".join(str(value) for value in clean.values()),
        ]
    )
    keyword_match = bool(COUNTDOWN_KEYWORDS_RE.search(keyword_haystack))
    explicit_countdown = raw.get("requires_countdown")
    requires_countdown = bool(explicit_countdown) or keyword_match
    risk = "sensitive" if requires_countdown else (
        "read" if kind in ("observe", "wait") else (
            "sensitive" if kind == "screenshot" else "input"
        )
    )
    return {
        "id": f"a{index}",
        "kind": kind,
        "params": clean,
        "description": description,
        "risk": risk,
        "requires_countdown": requires_countdown,
        "approval": {
            "status": "none",
            "approval_id": "",
            "requested_at": "",
            "requested_by": "",
            "approved_at": "",
            "approved_by": "",
            "execute_after": 0.0,
            "cancel_seconds": 0,
            "notes": "",
        },
        "execution": {
            "status": "not_run",
            "dry_run": False,
            "at": "",
            "result": {},
            "undo_available": False,
            "undo_at": "",
        },
    }


# -- optional Windows driver --------------------------------------------

class LocalDesktopDriver:
    """Narrow Windows-only desktop driver used only in explicitly live sessions.

    Supported narrow actions: observe, focus_window, type_text, press_keys,
    click, wait, screenshot with local redaction. No network or shell access.
    """

    name = "local"

    def is_available(self) -> bool:
        if not sys.platform.startswith("win"):
            return False
        try:
            import ctypes

            return bool(ctypes.windll.user32)
        except Exception:
            return False

    def _require_windows(self):
        if not self.is_available():
            raise PilotError("local desktop driver is only available on Windows")
        import ctypes

        return ctypes

    def _active_title(self) -> str:
        ctypes = self._require_windows()
        user32 = ctypes.windll.user32
        hwnd = user32.GetForegroundWindow()
        if not hwnd:
            return ""
        length = user32.GetWindowTextLengthW(hwnd)
        buffer = ctypes.create_unicode_buffer(max(1, length + 1))
        user32.GetWindowTextW(hwnd, buffer, max(1, length + 1))
        return str(buffer.value or "")

    def _ensure_not_blocked(self, blocked_apps: List[str]) -> str:
        title = self._active_title()
        lowered = title.lower()
        for blocked in blocked_apps or []:
            if blocked and blocked in lowered:
                raise PilotError(f"active window is blocked from Pilot control: {blocked}")
        return title

    def execute(self, action: Dict[str, Any], context: Dict[str, Any]) -> Dict[str, Any]:
        ctypes = self._require_windows()
        kind = action.get("kind")
        params = action.get("params") or {}
        blocked = list(context.get("blocked_apps") or [])
        if kind == "observe":
            title = self._active_title()
            return {"ok": True, "result": {"active_window": redact_pilot(title, 160)}}
        if kind == "focus_window":
            target = str(params.get("title") or "").lower()
            if any(blocked_name and blocked_name in target for blocked_name in blocked):
                raise PilotError("focus target is blocked")
            user32 = ctypes.windll.user32
            matches = []
            EnumProc = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)

            def callback(hwnd, _lparam):
                if not user32.IsWindowVisible(hwnd):
                    return True
                length = user32.GetWindowTextLengthW(hwnd)
                if length <= 0:
                    return True
                buf = ctypes.create_unicode_buffer(length + 1)
                user32.GetWindowTextW(hwnd, buf, length + 1)
                title = str(buf.value or "")
                lowered = title.lower()
                if target in lowered and not any(
                    blocked_name and blocked_name in lowered for blocked_name in blocked
                ):
                    matches.append((hwnd, title))
                return True

            user32.EnumWindows(EnumProc(callback), 0)
            if not matches:
                raise PilotError(f"no allowed window matching '{params.get('title')}'")
            hwnd, title = matches[0]
            previous = self._active_title()
            user32.ShowWindow(hwnd, 9)  # SW_RESTORE
            focused = bool(user32.SetForegroundWindow(hwnd))
            if not focused:
                raise PilotError("Windows refused to focus the target window")
            return {
                "ok": True,
                "result": {"focused": redact_pilot(title, 160), "previous": redact_pilot(previous, 160)},
            }
        if kind == "type_text":
            self._ensure_not_blocked(blocked)
            text = str(params.get("text") or "")
            if params.get("clear_first"):
                self._press_combo("ctrl+a")
            self._send_unicode(text)
            return {"ok": True, "result": {"typed_chars": len(text)}}
        if kind == "press_keys":
            self._ensure_not_blocked(blocked)
            self._press_combo(str(params.get("keys") or ""))
            return {"ok": True, "result": {"keys": params.get("keys")}}
        if kind == "click":
            self._ensure_not_blocked(blocked)
            user32 = ctypes.windll.user32
            width = int(user32.GetSystemMetrics(0))
            height = int(user32.GetSystemMetrics(1))
            x, y = int(params.get("x", 0)), int(params.get("y", 0))
            if x >= width or y >= height:
                raise PilotError("click coordinates are outside the current screen")
            user32.SetCursorPos(x, y)
            down = 0x0002 if params.get("button") == "left" else 0x0008
            up = 0x0004 if params.get("button") == "left" else 0x0010
            clicks = 2 if params.get("double") else 1
            for _ in range(clicks):
                user32.mouse_event(down, 0, 0, 0, 0)
                user32.mouse_event(up, 0, 0, 0, 0)
                if clicks == 2:
                    time.sleep(0.08)
            return {"ok": True, "result": {"clicked": [x, y], "button": params.get("button", "left")}}
        if kind == "wait":
            time.sleep(float(params.get("seconds", 1.0)))
            return {"ok": True, "result": {"waited": params.get("seconds", 1.0)}}
        if kind == "screenshot":
            self._ensure_not_blocked(blocked)
            return self._screenshot(action, context)
        raise PilotError(f"unsupported action kind for local driver: {kind}")

    def _send_unicode(self, text: str) -> None:
        ctypes = self._require_windows()
        from ctypes import wintypes

        class KEYBDINPUT(ctypes.Structure):
            _fields_ = [
                ("wVk", wintypes.WORD),
                ("wScan", wintypes.WORD),
                ("dwFlags", wintypes.DWORD),
                ("time", wintypes.DWORD),
                ("dwExtraInfo", ctypes.c_void_p),
            ]

        class MOUSEINPUT(ctypes.Structure):
            _fields_ = [
                ("dx", wintypes.LONG),
                ("dy", wintypes.LONG),
                ("mouseData", wintypes.DWORD),
                ("dwFlags", wintypes.DWORD),
                ("time", wintypes.DWORD),
                ("dwExtraInfo", ctypes.c_void_p),
            ]

        class _INPUTUNION(ctypes.Union):
            _fields_ = [("ki", KEYBDINPUT), ("mi", MOUSEINPUT)]

        class INPUT(ctypes.Structure):
            _fields_ = [("type", wintypes.DWORD), ("union", _INPUTUNION)]

        KEYEVENTF_KEYUP = 0x0002
        KEYEVENTF_UNICODE = 0x0004
        user32 = ctypes.windll.user32
        for char in text:
            for flags in (KEYEVENTF_UNICODE, KEYEVENTF_UNICODE | KEYEVENTF_KEYUP):
                entry = INPUT()
                entry.type = 1
                entry.union.ki.wVk = 0
                entry.union.ki.wScan = ord(char) & 0xFFFF
                entry.union.ki.dwFlags = flags
                entry.union.ki.time = 0
                entry.union.ki.dwExtraInfo = None
                user32.SendInput(1, ctypes.byref(entry), ctypes.sizeof(INPUT))
        time.sleep(min(1.0, 0.02 + len(text) * 0.002))

    def _press_combo(self, combo: str) -> None:
        ctypes = self._require_windows()
        user32 = ctypes.windll.user32
        key_map = {
            "enter": 0x0D, "tab": 0x09, "escape": 0x1B, "backspace": 0x08,
            "delete": 0x2E, "up": 0x26, "down": 0x28, "left": 0x25,
            "right": 0x27, "pageup": 0x21, "pagedown": 0x22,
            "home": 0x24, "end": 0x23, "a": 0x41, "c": 0x43, "z": 0x5A,
        }
        parts = combo.split("+")
        ctrl = False
        key = combo
        if len(parts) == 2 and parts[0] == "ctrl":
            ctrl = True
            key = parts[1]
        if key == "ctrl+home":
            vk = key_map["home"]
            ctrl = True
        elif key == "ctrl+end":
            vk = key_map["end"]
            ctrl = True
        else:
            vk = key_map.get(key)
        if not vk:
            raise PilotError(f"unsupported key combo: {combo}")
        if ctrl:
            user32.keybd_event(0x11, 0, 0, 0)
        user32.keybd_event(vk, 0, 0, 0)
        user32.keybd_event(vk, 0, 0x0002, 0)
        if ctrl:
            user32.keybd_event(0x11, 0, 0x0002, 0)

    def _screenshot(self, action: Dict[str, Any], context: Dict[str, Any]) -> Dict[str, Any]:
        try:
            from PIL import Image, ImageGrab
        except ImportError as exc:
            raise PilotError("Pillow is required for Pilot screenshots") from exc
        params = action.get("params") or {}
        regions = params.get("redact_regions") or []
        artifacts = Path(context.get("artifacts_dir") or ".")
        artifacts.mkdir(parents=True, exist_ok=True)
        image = ImageGrab.grab()
        draw_from = Image
        from PIL import ImageDraw

        draw = ImageDraw.Draw(image)
        regions_applied = 0
        for x, y, w, h in regions:
            draw.rectangle([x, y, x + w, y + h], fill=(0, 0, 0))
            regions_applied += 1
        ocr_redacted = 0
        try:
            import pytesseract  # type: ignore
            from pytesseract import Output  # type: ignore

            data = pytesseract.image_to_data(image, output_type=Output.DICT)
            count = len(data.get("text") or [])
            for idx in range(count):
                text = str(data["text"][idx] or "").strip()
                if not text:
                    continue
                if _contains_credential(text) or EMAIL_RE.search(text) or PHONE_RE.search(text) or SSN_RE.search(text):
                    x = int(data["left"][idx])
                    y = int(data["top"][idx])
                    w = int(data["width"][idx])
                    h = int(data["height"][idx])
                    draw.rectangle([x - 2, y - 2, x + w + 2, y + h + 2], fill=(0, 0, 0))
                    ocr_redacted += 1
        except Exception as exc:
            note_swallowed(exc, "pilot.LocalDesktopDriver._screenshot")
        filename = f"screenshot-{int(time.time() * 1000)}.png"
        target = artifacts / filename
        image.save(target, format="PNG")
        return {
            "ok": True,
            "result": {
                "path": str(target),
                "width": int(image.width),
                "height": int(image.height),
                "regions_redacted": regions_applied,
                "ocr_boxes_redacted": ocr_redacted,
            },
            "undo_available": True,
        }

    def undo(self, action: Dict[str, Any], result: Dict[str, Any]) -> Dict[str, Any]:
        ctypes = self._require_windows()
        kind = action.get("kind")
        under = result if isinstance(result, dict) else {}
        payload = under.get("result") if isinstance(under.get("result"), dict) else under
        if kind == "type_text":
            self._press_combo("ctrl+z")
            return {"ok": True, "result": {"undo": "sent ctrl+z"}}
        if kind == "focus_window":
            previous = str(payload.get("previous") or "").strip()
            if not previous:
                return {"ok": False, "error": "no previous window title recorded"}
            helper = {"kind": "focus_window", "params": {"title": previous}}
            return self.execute(helper, {"blocked_apps": [], "artifacts_dir": "."})
        if kind == "screenshot":
            path_text = str(payload.get("path") or "")
            if path_text:
                try:
                    Path(path_text).unlink()
                except OSError:
                    pass
            return {"ok": True, "result": {"undo": "screenshot artifact removed"}}
        return {"ok": False, "error": f"undo is not available for {kind}"}


# -- state machine -------------------------------------------------------

class PilotEngine:
    def __init__(
        self,
        root: Optional[Path | str] = None,
        config: Optional[Dict[str, Any]] = None,
        *,
        driver: Any = None,
        clock: Optional[Callable[[], float]] = None,
    ):
        self.config = config if isinstance(config, dict) else {}
        pilot_cfg = self.config.get("pilot") if isinstance(self.config.get("pilot"), dict) else {}
        configured = str(pilot_cfg.get("dir") or "").strip()
        env_root = str(os.environ.get("GRID_PILOT_ROOT") or "").strip()
        if root is not None:
            base = Path(root)
        elif configured:
            base = Path(os.path.expanduser(configured))
        elif env_root:
            base = Path(os.path.expanduser(env_root))
        else:
            base = DEFAULT_DIR
        if not base.is_absolute():
            base = Path.cwd() / base
        self.root = base.resolve()
        self.driver = driver
        self.clock = clock or time.time
        self.cancel_seconds = max(1, min(30, int(pilot_cfg.get("cancel_seconds", DEFAULT_CANCEL_SECONDS))))
        self.ttl_days = max(1, min(365, int(pilot_cfg.get("retention_days", DEFAULT_TTL_DAYS))))
        extra_blocked = pilot_cfg.get("blocked_apps")
        extra = (
            [str(item).strip().lower() for item in extra_blocked if str(item).strip()]
            if isinstance(extra_blocked, (list, tuple))
            else []
        )
        self.blocked_apps = list(dict.fromkeys([*DEFAULT_BLOCKED_APPS, *extra]))
        self.default_driver = str(pilot_cfg.get("driver") or "none").strip().lower()
        if self.default_driver not in ("none", "local"):
            self.default_driver = "none"
        self._lock = threading.RLock()

    # -- persistence ----------------------------------------------------
    def _session_dir(self, session_id: str) -> Path:
        sid = str(session_id or "").strip()
        if not sid or not SESSION_ID_RE.fullmatch(sid) or ".." in sid:
            raise PilotError(f"invalid pilot session id: {session_id!r}")
        path = (self.root / sid).resolve()
        try:
            path.relative_to(self.root)
        except ValueError as exc:
            raise PilotError("pilot session path escapes storage root") from exc
        return path

    def _session_path(self, session_id: str) -> Path:
        return self._session_dir(session_id) / "session.json"

    def _new_id(self) -> str:
        stamp = datetime.fromtimestamp(self.clock()).strftime("%Y%m%d-%H%M%S")
        candidate = f"pilot-{stamp}-{uuid.uuid4().hex[:4]}"
        guard = 0
        while (self.root / candidate).exists() and guard < 50:
            candidate = f"pilot-{stamp}-{uuid.uuid4().hex[:4]}"
            guard += 1
        return candidate

    def _save(self, session: Dict[str, Any]) -> Dict[str, Any]:
        session["updated_at"] = _iso(self.clock())
        self._refresh_status(session)
        path = self._session_path(session["id"])
        payload = json.dumps(session, indent=2, ensure_ascii=False) + "\n"
        _write_atomic(path, payload)
        return session

    def load(self, session_id: str) -> Optional[Dict[str, Any]]:
        path = self._session_path(session_id)
        if not path.is_file():
            return None
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise PilotError(f"pilot session is not readable: {exc}") from exc
        if not isinstance(data, dict):
            raise PilotError("pilot session is invalid")
        return data

    def require(self, session_id: str) -> Dict[str, Any]:
        session = self.load(session_id)
        if session is None:
            raise PilotError(f"pilot session not found: {session_id}")
        return session

    def audit(
        self,
        session: Dict[str, Any],
        event: str,
        *,
        actor: str = "system",
        action_id: str = "",
        approval_id: str = "",
        detail: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        entry = {
            "ts": _iso(self.clock()),
            "event": str(event)[:80],
            "session_id": session.get("id") or "",
            "action_id": str(action_id or ""),
            "approval_id": str(approval_id or ""),
            "actor": redact_pilot(actor, 80),
            "detail": _redact_obj(detail or {}),
        }
        path = self._session_dir(str(session.get("id") or "unknown")) / "audit.jsonl"
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            with self._lock, path.open("a", encoding="utf-8") as handle:
                handle.write(json.dumps(entry, ensure_ascii=False) + "\n")
        except OSError as exc:
            note_swallowed(exc)
        return entry

    def read_audit(self, session_id: str, limit: int = 100) -> List[Dict[str, Any]]:
        path = self._session_dir(session_id) / "audit.jsonl"
        if not path.is_file():
            return []
        entries: List[Dict[str, Any]] = []
        try:
            for line in path.read_text(encoding="utf-8").splitlines()[-max(1, min(1000, int(limit))):]:
                line = line.strip()
                if not line:
                    continue
                try:
                    item = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if isinstance(item, dict):
                    entries.append(item)
        except OSError:
            return []
        return entries

    # -- status helpers -------------------------------------------------
    def _refresh_status(self, session: Dict[str, Any]) -> None:
        if session.get("stopped"):
            session["status"] = "stopped"
            return
        if session.get("paused"):
            session["status"] = "paused"
            return
        actions = session.get("actions") or []
        states = [str((a.get("execution") or {}).get("status") or "not_run") for a in actions]
        approvals = [str((a.get("approval") or {}).get("status") or "none") for a in actions]
        if actions and all(state in ("executed", "undone") for state in states):
            session["status"] = "completed"
        elif actions and all(state == "dry_run" for state in states):
            session["status"] = "dry_run_complete"
        elif actions and all(state in ("cancelled", "denied") for state in approvals) and all(
            state == "not_run" for state in states
        ):
            session["status"] = "cancelled"
        elif any(state == "countdown" for state in approvals):
            session["status"] = "countdown"
        elif any(state == "approved" for state in approvals):
            session["status"] = "approved_ready"
        elif any(state == "requested" for state in approvals):
            session["status"] = "awaiting_approval"
        elif any(state == "dry_run" for state in states):
            session["status"] = "dry_run_partial"
        else:
            session["status"] = "draft"

    def public_status(self, session: Dict[str, Any]) -> Dict[str, Any]:
        actions = []
        for action in session.get("actions") or []:
            approval = action.get("approval") or {}
            execution = action.get("execution") or {}
            actions.append(
                {
                    "id": action.get("id"),
                    "kind": action.get("kind"),
                    "description": redact_pilot(action.get("description") or "", 400),
                    "risk": action.get("risk") or "input",
                    "requires_countdown": bool(action.get("requires_countdown")),
                    "approval": {
                        "status": approval.get("status") or "none",
                        "approval_id": approval.get("approval_id") or "",
                        "requested_at": approval.get("requested_at") or "",
                        "requested_by": approval.get("requested_by") or "",
                        "approved_at": approval.get("approved_at") or "",
                        "approved_by": approval.get("approved_by") or "",
                        "execute_after": approval.get("execute_after") or 0.0,
                        "cancel_seconds": approval.get("cancel_seconds") or 0,
                        "notes": redact_pilot(approval.get("notes") or "", 500),
                    },
                    "execution": {
                        "status": execution.get("status") or "not_run",
                        "dry_run": bool(execution.get("dry_run")),
                        "at": execution.get("at") or "",
                        "result": _redact_obj(execution.get("result") or {}),
                        "undo_available": bool(execution.get("undo_available")),
                        "undo_at": execution.get("undo_at") or "",
                    },
                }
            )
        approvals = [
            {
                "id": item.get("id"),
                "scope": item.get("scope"),
                "action_ids": list(item.get("action_ids") or []),
                "status": item.get("status"),
                "requested_at": item.get("requested_at") or "",
                "requested_by": item.get("requested_by") or "",
                "approved_at": item.get("approved_at") or "",
                "approved_by": item.get("approved_by") or "",
                "execute_after": item.get("execute_after") or 0.0,
                "cancel_seconds": item.get("cancel_seconds") or 0,
                "countdown_required": bool(item.get("countdown_required")),
                "notes": redact_pilot(item.get("notes") or "", 500),
                "summary": _redact_obj(item.get("summary") or []),
            }
            for item in session.get("approvals") or []
        ]
        return {
            "ok": True,
            "id": session.get("id"),
            "title": redact_pilot(session.get("title") or "", 160),
            "goal": redact_pilot(session.get("goal") or "", 2000),
            "status": session.get("status") or "draft",
            "paused": bool(session.get("paused")),
            "stopped": bool(session.get("stopped")),
            "dry_run": bool(session.get("dry_run")),
            "driver": session.get("driver") or "none",
            "created_at": session.get("created_at") or "",
            "updated_at": session.get("updated_at") or "",
            "expires_at": session.get("expires_at") or "",
            "ttl_days": session.get("ttl_days") or self.ttl_days,
            "blocked_apps": list(session.get("blocked_apps") or []),
            "halted_reason": redact_pilot(session.get("halted_reason") or "", 400),
            "actions": actions,
            "approvals": approvals,
            "counts": {
                "actions": len(actions),
                "executed": sum(1 for a in actions if a["execution"]["status"] == "executed"),
                "dry_run": sum(1 for a in actions if a["execution"]["status"] == "dry_run"),
                "cancelled": sum(1 for a in actions if a["approval"]["status"] == "cancelled"),
                "awaiting_approval": sum(1 for a in actions if a["approval"]["status"] == "requested"),
            },
        }

    def status_text(self, session: Dict[str, Any]) -> str:
        view = self.public_status(session)
        lines = [
            f"Pilot {view['id']} - {view['title'] or 'Untitled'} [{view['status']}]",
            f"  mode: {'dry-run' if view['dry_run'] else 'live'}; driver: {view['driver']}; paused={view['paused']}; stopped={view['stopped']}",
            f"  expires: {view['expires_at']} (TTL {view['ttl_days']} days)",
        ]
        if view.get("halted_reason"):
            lines.append(f"  halted: {view['halted_reason']}")
        for action in view["actions"]:
            approval = action["approval"]["status"]
            execution = action["execution"]["status"]
            countdown = ""
            if approval == "countdown":
                countdown = f" cancel_window={action['approval']['cancel_seconds']}s"
            lines.append(
                f"  {action['id']} [{action['kind']}] {action['description']}"
                f"  approval={approval}{countdown} execution={execution}"
            )
        if view["approvals"]:
            lines.append("  approvals:")
            for item in view["approvals"]:
                lines.append(
                    f"    {item['id']} {item['scope']} {item['action_ids']} -> {item['status']}"
                )
        return "\n".join(lines)

    # -- creation / preview --------------------------------------------
    def create_session(
        self,
        plan: Any,
        *,
        goal: str = "",
        title: str = "",
        dry_run: Optional[bool] = None,
        blocked_apps: Optional[List[str]] = None,
        driver_name: Optional[str] = None,
        ttl_days: Optional[int] = None,
        actor: str = "user",
        session_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        if isinstance(plan, dict):
            raw_actions = plan.get("actions")
            goal = goal or str(plan.get("goal") or "")
            title = title or str(plan.get("title") or "")
            if dry_run is None:
                dry_run = plan.get("dry_run")
            if blocked_apps is None and isinstance(plan.get("blocked_apps"), list):
                blocked_apps = plan.get("blocked_apps")
            if driver_name is None and plan.get("driver"):
                driver_name = str(plan.get("driver"))
        else:
            raw_actions = plan
        if dry_run is None:
            dry_run = True
        if not isinstance(raw_actions, list) or not raw_actions:
            raise PilotError("pilot plan requires a non-empty actions list")
        if len(raw_actions) > MAX_ACTIONS:
            raise PilotError(f"pilot plan supports at most {MAX_ACTIONS} actions")
        extra_blocked = []
        if isinstance(blocked_apps, (list, tuple)):
            extra_blocked = [str(item).strip().lower() for item in blocked_apps if str(item).strip()]
        blocked = list(dict.fromkeys([*self.blocked_apps, *extra_blocked]))
        driver_choice = str(driver_name if driver_name is not None else self.default_driver).strip().lower()
        if driver_choice not in ("none", "local", "custom"):
            driver_choice = "none"
        ttl = int(ttl_days if ttl_days is not None else self.ttl_days)
        ttl = max(1, min(365, ttl))
        clean_goal = redact_pilot(goal, 2000)
        clean_title = redact_pilot(title, 160) or (clean_goal[:60] if clean_goal else "Pilot session")
        actions = [
            _normalize_action(
                item,
                index,
                blocked_apps=blocked,
                session_title=clean_title,
                session_goal=clean_goal,
            )
            for index, item in enumerate(raw_actions, start=1)
        ]
        sid = str(session_id).strip() if session_id else self._new_id()
        if session_id and (not SESSION_ID_RE.fullmatch(sid) or ".." in sid):
            raise PilotError(f"invalid pilot session id: {session_id!r}")
        if (self.root / sid).exists():
            raise PilotError(f"pilot session already exists: {sid}")
        now_ts = self.clock()
        session = {
            "version": 1,
            "id": sid,
            "title": clean_title,
            "goal": clean_goal,
            "status": "draft",
            "dry_run": bool(dry_run),
            "paused": False,
            "stopped": False,
            "halted_reason": "",
            "driver": driver_choice,
            "blocked_apps": blocked,
            "created_at": _iso(now_ts),
            "updated_at": _iso(now_ts),
            "expires_at": _iso(now_ts + ttl * 86400),
            "ttl_days": ttl,
            "actions": actions,
            "approvals": [],
        }
        self._session_dir(sid).mkdir(parents=True, exist_ok=True)
        self._save(session)
        self.audit(
            session,
            "created",
            actor=actor,
            detail={
                "dry_run": bool(dry_run),
                "driver": driver_choice,
                "actions": [f"{a['id']}:{a['kind']}" for a in actions],
                "countdown_actions": [a["id"] for a in actions if a["requires_countdown"]],
            },
        )
        return session

    def preview(self, session_id: str, *, actor: str = "agent") -> Dict[str, Any]:
        with self._lock:
            session = self.require(session_id)
            now_ts = self.clock()
            actions = []
            for action in session.get("actions") or []:
                approval = action.get("approval") or {}
                execute_after = float(approval.get("execute_after") or 0.0)
                wait_seconds = (
                    max(0.0, round(execute_after - now_ts, 2))
                    if approval.get("status") == "countdown"
                    else 0.0
                )
                actions.append(
                    {
                        "id": action.get("id"),
                        "kind": action.get("kind"),
                        "description": redact_pilot(action.get("description") or "", 400),
                        "risk": action.get("risk") or "input",
                        "requires_countdown": bool(action.get("requires_countdown")),
                        "approval_status": approval.get("status") or "none",
                        "execution_status": (action.get("execution") or {}).get("status") or "not_run",
                        "wait_seconds": wait_seconds,
                    }
                )
            warnings = [
                "Dry-run only: executing simulates results and never touches the desktop."
                if session.get("dry_run")
                else "Live mode: every action still requires explicit human approval; sensitive actions have a cancel countdown."
            ]
            if not session.get("dry_run") and str(session.get("driver") or "none") == "none" and self.driver is None:
                warnings.append("Live execution has no driver configured (pilot.driver=none).")
            if any(action["requires_countdown"] for action in actions):
                warnings.append(
                    f"Sensitive actions require a {self.cancel_seconds}s cancel countdown after approval."
                )
            result = {
                "ok": True,
                "session_id": session["id"],
                "title": redact_pilot(session.get("title") or ""),
                "goal": redact_pilot(session.get("goal") or ""),
                "dry_run": bool(session.get("dry_run")),
                "status": session.get("status") or "draft",
                "blocked_apps": list(session.get("blocked_apps") or []),
                "actions": actions,
                "warnings": warnings,
                "no_desktop_access": True,
            }
            self.audit(session, "previewed", actor=actor, detail={"actions": len(actions)})
            return result

    # -- approval workflow ---------------------------------------------
    def _find_action(self, session: Dict[str, Any], action_id: str) -> Dict[str, Any]:
        wanted = str(action_id or "").strip()
        for action in session.get("actions") or []:
            if action.get("id") == wanted:
                return action
        raise PilotError(f"pilot action not found: {action_id}")

    def _find_approval(self, session: Dict[str, Any], approval_id: str) -> Dict[str, Any]:
        wanted = str(approval_id or "").strip()
        for approval in session.get("approvals") or []:
            if approval.get("id") == wanted:
                return approval
        raise PilotError(f"pilot approval not found: {approval_id}")

    def _public_approval(self, approval: Dict[str, Any]) -> Dict[str, Any]:
        return {
            "id": approval.get("id"),
            "scope": approval.get("scope"),
            "action_ids": list(approval.get("action_ids") or []),
            "status": approval.get("status"),
            "requested_at": approval.get("requested_at") or "",
            "requested_by": approval.get("requested_by") or "",
            "approved_at": approval.get("approved_at") or "",
            "approved_by": approval.get("approved_by") or "",
            "execute_after": approval.get("execute_after") or 0.0,
            "cancel_seconds": approval.get("cancel_seconds") or 0,
            "countdown_required": bool(approval.get("countdown_required")),
            "notes": redact_pilot(approval.get("notes") or "", 500),
            "summary": _redact_obj(approval.get("summary") or []),
        }

    def request_approval(
        self,
        session_id: str,
        action_id: Optional[str] = None,
        *,
        sequence: bool = False,
        actor: str = "agent",
        notes: str = "",
    ) -> Dict[str, Any]:
        with self._lock:
            session = self.require(session_id)
            if session.get("stopped"):
                raise PilotError("pilot session is stopped")
            if session.get("paused"):
                raise PilotError("pilot session is paused; resume before requesting approval")
            actions = session.get("actions") or []
            selected: List[Dict[str, Any]] = []
            if sequence or action_id in (None, "", "all", "*"):
                for action in actions:
                    approval_state = str((action.get("approval") or {}).get("status") or "none")
                    execution_state = str((action.get("execution") or {}).get("status") or "not_run")
                    if execution_state in ("executed", "undone", "dry_run"):
                        continue
                    if approval_state in ("requested", "approved", "countdown"):
                        continue
                    selected.append(action)
                if not selected:
                    raise PilotError("no eligible pending actions for a sequence approval")
            else:
                action = self._find_action(session, action_id)
                execution_state = str((action.get("execution") or {}).get("status") or "not_run")
                approval_state = str((action.get("approval") or {}).get("status") or "none")
                if execution_state in ("executed", "undone", "dry_run"):
                    raise PilotError(f"action {action.get('id')} has already run")
                if approval_state in ("requested", "approved", "countdown"):
                    raise PilotError(f"action {action.get('id')} already has an active approval request")
                selected = [action]
            approval_id = f"ap{len(session.get('approvals') or []) + 1}"
            now_ts = self.clock()
            scope = "sequence" if (sequence or len(selected) > 1) else "action"
            summary = [
                {
                    "action_id": item["id"],
                    "kind": item["kind"],
                    "description": redact_pilot(item.get("description") or "", 400),
                    "risk": item.get("risk") or "input",
                    "requires_countdown": bool(item.get("requires_countdown")),
                }
                for item in selected
            ]
            countdown_required = any(item.get("requires_countdown") for item in selected)
            approval = {
                "id": approval_id,
                "scope": scope,
                "action_ids": [item["id"] for item in selected],
                "status": "requested",
                "requested_at": _iso(now_ts),
                "requested_by": redact_pilot(actor, 80),
                "approved_at": "",
                "approved_by": "",
                "execute_after": 0.0,
                "cancel_seconds": 0,
                "countdown_required": countdown_required,
                "notes": redact_pilot(notes, 500),
                "summary": summary,
            }
            session.setdefault("approvals", []).append(approval)
            for item in selected:
                item["approval"] = {
                    "status": "requested",
                    "approval_id": approval_id,
                    "requested_at": approval["requested_at"],
                    "requested_by": approval["requested_by"],
                    "approved_at": "",
                    "approved_by": "",
                    "execute_after": 0.0,
                    "cancel_seconds": 0,
                    "notes": "",
                }
            self._save(session)
            self.audit(
                session,
                "approval_requested",
                actor=actor,
                approval_id=approval_id,
                detail={"action_ids": approval["action_ids"], "scope": scope, "summary": summary},
            )
            return {
                "ok": True,
                **self._public_approval(approval),
                "message": "Awaiting explicit human approval (CLI or authenticated host API).",
            }

    def approve(
        self,
        session_id: str,
        approval_id: str,
        *,
        approver: str = "user",
        notes: str = "",
        now: Optional[float] = None,
    ) -> Dict[str, Any]:
        approver_text = str(approver or "").strip()
        if not approver_text or approver_text.lower() in NON_HUMAN_APPROVERS:
            raise PilotError("only an explicit human approver can approve Pilot actions")
        with self._lock:
            session = self.require(session_id)
            if session.get("stopped"):
                raise PilotError("pilot session is stopped")
            if session.get("paused"):
                raise PilotError("pilot session is paused; resume before approving")
            approval = self._find_approval(session, approval_id)
            if approval.get("status") != "requested":
                raise PilotError(
                    f"approval {approval_id} is not pending (status={approval.get('status')})"
                )
            covered = [self._find_action(session, aid) for aid in approval.get("action_ids") or []]
            for action in covered:
                state = str((action.get("approval") or {}).get("status") or "none")
                if state != "requested":
                    raise PilotError(
                        f"approval contains action {action.get('id')} that is no longer pending ({state})"
                    )
            now_ts = self.clock() if now is None else float(now)
            countdown_required = any(action.get("requires_countdown") for action in covered)
            cancel_seconds = self.cancel_seconds if countdown_required else 0
            execute_after = now_ts + cancel_seconds if countdown_required else 0.0
            approval["approved_at"] = _iso(now_ts)
            approval["approved_by"] = redact_pilot(approver_text, 80)
            approval["notes"] = redact_pilot(notes, 500)
            approval["countdown_required"] = countdown_required
            approval["cancel_seconds"] = cancel_seconds
            approval["execute_after"] = execute_after
            approval["status"] = "countdown" if countdown_required else "approved"
            for action in covered:
                action["approval"].update(
                    {
                        "status": "countdown" if countdown_required else "approved",
                        "approved_at": approval["approved_at"],
                        "approved_by": approval["approved_by"],
                        "execute_after": execute_after,
                        "cancel_seconds": cancel_seconds,
                        "notes": approval["notes"],
                    }
                )
            self._save(session)
            self.audit(
                session,
                "approval_approved",
                actor=approver_text,
                approval_id=approval_id,
                detail={
                    "action_ids": approval["action_ids"],
                    "countdown_seconds": cancel_seconds,
                    "notes": approval["notes"],
                },
            )
            if countdown_required:
                self.audit(
                    session,
                    "countdown_started",
                    actor="system",
                    approval_id=approval_id,
                    detail={"seconds": cancel_seconds, "execute_after": execute_after},
                )
            return {
                "ok": True,
                **self._public_approval(approval),
                "remaining_seconds": (
                    max(0.0, round(execute_after - now_ts, 2)) if countdown_required else 0.0
                ),
                "message": (
                    f"Approved with a {cancel_seconds}s cancel window; run after the countdown or cancel to abort."
                    if countdown_required
                    else "Approved and ready to run."
                ),
            }

    def deny(
        self,
        session_id: str,
        approval_id: str,
        *,
        approver: str = "user",
        notes: str = "",
    ) -> Dict[str, Any]:
        with self._lock:
            session = self.require(session_id)
            approval = self._find_approval(session, approval_id)
            if approval.get("status") not in ("requested",):
                raise PilotError(
                    f"only pending approvals can be denied (status={approval.get('status')})"
                )
            approval["status"] = "denied"
            approval["notes"] = redact_pilot(notes, 500)
            for aid in approval.get("action_ids") or []:
                action = self._find_action(session, aid)
                action["approval"]["status"] = "denied"
                action["approval"]["notes"] = approval["notes"]
            self._save(session)
            self.audit(
                session,
                "approval_denied",
                actor=approver,
                approval_id=approval_id,
                detail={"action_ids": approval["action_ids"], "notes": approval["notes"]},
            )
            return {"ok": True, **self._public_approval(approval)}

    def cancel_approval(
        self, session_id: str, approval_id: str, *, actor: str = "user", reason: str = ""
    ) -> Dict[str, Any]:
        with self._lock:
            session = self.require(session_id)
            approval = self._find_approval(session, approval_id)
            status = str(approval.get("status") or "")
            if status in ("cancelled", "denied"):
                return {"ok": True, **self._public_approval(approval), "already_cancelled": True}
            if status not in ("requested", "approved", "countdown"):
                raise PilotError(f"approval {approval_id} cannot be cancelled (status={status})")
            approval["status"] = "cancelled"
            approval["cancelled_at"] = _iso(self.clock())
            approval["notes"] = redact_pilot(reason or approval.get("notes") or "", 500)
            for aid in approval.get("action_ids") or []:
                action = self._find_action(session, aid)
                exec_status = str((action.get("execution") or {}).get("status") or "not_run")
                if exec_status in ("executed", "undone"):
                    continue
                action["approval"]["status"] = "cancelled"
                action["approval"]["notes"] = approval["notes"]
            self._save(session)
            self.audit(
                session,
                "approval_cancelled",
                actor=actor,
                approval_id=approval_id,
                detail={"action_ids": approval["action_ids"], "reason": reason},
            )
            return {"ok": True, **self._public_approval(approval), "cancelled": True}

    def cancel_action(self, session_id: str, action_id: str, *, actor: str = "user") -> Dict[str, Any]:
        with self._lock:
            session = self.require(session_id)
            action = self._find_action(session, action_id)
            exec_status = str((action.get("execution") or {}).get("status") or "not_run")
            if exec_status in ("executed", "undone"):
                raise PilotError(f"action {action_id} already ran; request undo instead")
            if exec_status == "dry_run":
                raise PilotError(f"dry-run action {action_id} has nothing to cancel")
            action["approval"]["status"] = "cancelled"
            action["approval"]["notes"] = "cancelled"
            approval_id = str(action["approval"].get("approval_id") or "")
            if approval_id:
                try:
                    approval = self._find_approval(session, approval_id)
                except PilotError:
                    approval = None
                if approval:
                    states = [
                        str((self._find_action(session, aid).get("approval") or {}).get("status"))
                        for aid in approval.get("action_ids") or []
                    ]
                    if states and all(state == "cancelled" for state in states):
                        approval["status"] = "cancelled"
                        approval["cancelled_at"] = _iso(self.clock())
            self._save(session)
            self.audit(
                session,
                "action_cancelled",
                actor=actor,
                action_id=action_id,
                approval_id=approval_id,
            )
            return {"ok": True, "action_id": action_id, "status": "cancelled", "session": self.public_status(session)}

    def pause(self, session_id: str, *, actor: str = "user") -> Dict[str, Any]:
        with self._lock:
            session = self.require(session_id)
            if session.get("stopped"):
                raise PilotError("pilot session is stopped")
            session["paused"] = True
            self._save(session)
            self.audit(session, "paused", actor=actor)
            return self.public_status(session)

    def resume(self, session_id: str, *, actor: str = "user") -> Dict[str, Any]:
        with self._lock:
            session = self.require(session_id)
            if session.get("stopped"):
                raise PilotError("pilot session is stopped and cannot be resumed")
            session["paused"] = False
            session["halted_reason"] = ""
            self._save(session)
            self.audit(session, "resumed", actor=actor)
            return self.public_status(session)

    def stop(self, session_id: str, *, actor: str = "user", reason: str = "emergency stop") -> Dict[str, Any]:
        with self._lock:
            session = self.require(session_id)
            session["stopped"] = True
            session["paused"] = False
            session["halted_reason"] = redact_pilot(reason or "emergency stop", 400)
            now_iso = _iso(self.clock())
            for approval in session.get("approvals") or []:
                if approval.get("status") in ("requested", "approved", "countdown"):
                    approval["status"] = "cancelled"
                    approval["cancelled_at"] = now_iso
                    approval["notes"] = "session stopped"
            for action in session.get("actions") or []:
                approval = action.get("approval") or {}
                exec_status = str((action.get("execution") or {}).get("status") or "not_run")
                if approval.get("status") in ("requested", "approved", "countdown") and exec_status not in (
                    "executed",
                    "undone",
                ):
                    approval["status"] = "cancelled"
                    approval["notes"] = "session stopped"
            self._save(session)
            self.audit(session, "stopped", actor=actor, detail={"reason": reason})
            return self.public_status(session)

    # -- execution / undo ----------------------------------------------
    def _driver_for_session(self, session: Dict[str, Any]):
        if self.driver is not None:
            return self.driver
        name = str(session.get("driver") or "none").strip().lower()
        if name == "local":
            driver = LocalDesktopDriver()
            if not driver.is_available():
                raise PilotError("local desktop driver is unavailable on this platform")
            return driver
        return None

    def _simulate(self, action: Dict[str, Any]) -> Dict[str, Any]:
        return {
            "ok": True,
            "dry_run": True,
            "would_do": redact_pilot(action.get("description") or "", 400),
        }

    def _execute_live(self, session: Dict[str, Any], action: Dict[str, Any]) -> Dict[str, Any]:
        driver = self._driver_for_session(session)
        if driver is None:
            raise PilotError(
                "live execution has no driver configured; use dry-run or set pilot.driver=local"
            )
        if hasattr(driver, "is_available") and not driver.is_available():
            raise PilotError("configured desktop driver is not available")
        artifacts_dir = self._session_dir(session["id"]) / "artifacts"
        context = {
            "session_id": session["id"],
            "blocked_apps": list(session.get("blocked_apps") or []),
            "artifacts_dir": str(artifacts_dir),
        }
        result = driver.execute(action, context)
        if not isinstance(result, dict):
            raise PilotError("driver returned an invalid result")
        if not result.get("ok"):
            raise PilotError(str(result.get("error") or "driver action failed"))
        return result

    def run_pending(
        self,
        session_id: str,
        *,
        now: Optional[float] = None,
        actor: str = "agent",
    ) -> Dict[str, Any]:
        with self._lock:
            session = self.require(session_id)
            if session.get("stopped"):
                raise PilotError("pilot session is stopped")
            if session.get("paused"):
                raise PilotError("pilot session is paused; resume before running")
            now_ts = self.clock() if now is None else float(now)
            dry_run_session = bool(session.get("dry_run"))
            results: List[Dict[str, Any]] = []
            waiting: List[Dict[str, Any]] = []
            skipped: List[Dict[str, Any]] = []
            if dry_run_session:
                for action in session.get("actions") or []:
                    approval_status = str((action.get("approval") or {}).get("status") or "none")
                    exec_status = str((action.get("execution") or {}).get("status") or "not_run")
                    if exec_status in ("dry_run", "executed", "undone"):
                        continue
                    if approval_status in ("cancelled", "denied"):
                        skipped.append({"action_id": action["id"], "reason": f"approval {approval_status}"})
                        continue
                    simulated = self._simulate(action)
                    action["execution"].update(
                        {
                            "status": "dry_run",
                            "dry_run": True,
                            "at": _iso(now_ts),
                            "result": simulated,
                            "undo_available": False,
                        }
                    )
                    results.append(
                        {
                            "action_id": action["id"],
                            "kind": action["kind"],
                            "status": "dry_run",
                            "result": simulated,
                        }
                    )
                    self.audit(
                        session,
                        "execution_dry_run",
                        actor=actor,
                        action_id=action["id"],
                        detail={"description": action.get("description")},
                    )
                self._save(session)
                if not results:
                    return {
                        "ok": True,
                        "executed": [],
                        "waiting": waiting,
                        "skipped": skipped,
                        "message": "No dry-run actions left to preview.",
                        "session": self.public_status(session),
                    }
                return {
                    "ok": True,
                    "dry_run": True,
                    "executed": results,
                    "waiting": waiting,
                    "skipped": skipped,
                    "message": f"Dry-run simulated {len(results)} action(s); nothing touched the desktop.",
                    "session": self.public_status(session),
                }
            for action in session.get("actions") or []:
                approval = action.get("approval") or {}
                approval_status = str(approval.get("status") or "none")
                exec_status = str((action.get("execution") or {}).get("status") or "not_run")
                if exec_status in ("executed", "undone"):
                    continue
                if approval_status in ("cancelled", "denied"):
                    skipped.append({"action_id": action["id"], "reason": f"approval {approval_status}"})
                    continue
                if approval_status == "countdown":
                    execute_after = float(approval.get("execute_after") or 0.0)
                    if now_ts < execute_after:
                        waiting.append(
                            {
                                "action_id": action["id"],
                                "reason": "cancel_countdown",
                                "remaining_seconds": round(execute_after - now_ts, 2),
                            }
                        )
                        continue
                    approval_status = "approved"
                    approval["status"] = "approved"
                    if approval.get("approval_id"):
                        for item in session.get("approvals") or []:
                            if item.get("id") == approval.get("approval_id"):
                                covered = [
                                    self._find_action(session, aid)
                                    for aid in item.get("action_ids") or []
                                ]
                                if all(
                                    str((covered_action.get("approval") or {}).get("status"))
                                    in ("approved", "executed", "undone")
                                    for covered_action in covered
                                ):
                                    item["status"] = "approved"
                if approval_status != "approved":
                    waiting.append(
                        {"action_id": action["id"], "reason": f"approval_{approval_status}"}
                    )
                    continue
                try:
                    outcome = self._execute_live(session, action)
                except Exception as exc:
                    action["execution"].update(
                        {
                            "status": "failed",
                            "dry_run": False,
                            "at": _iso(now_ts),
                            "result": {"ok": False, "error": redact_pilot(str(exc), 300)},
                            "undo_available": False,
                        }
                    )
                    session["paused"] = True
                    session["halted_reason"] = redact_pilot(
                        f"action {action['id']} failed: {exc}", 400
                    )
                    self._save(session)
                    self.audit(
                        session,
                        "execution_failed",
                        actor=actor,
                        action_id=action["id"],
                        detail={"error": str(exc)},
                    )
                    results.append(
                        {
                            "action_id": action["id"],
                            "kind": action["kind"],
                            "status": "failed",
                            "error": redact_pilot(str(exc), 300),
                        }
                    )
                    break
                redacted_result = _redact_obj(outcome.get("result") or {})
                undo_available = bool(outcome.get("undo_available"))
                action["execution"].update(
                    {
                        "status": "executed",
                        "dry_run": False,
                        "at": _iso(now_ts),
                        "result": redacted_result,
                        "undo_available": undo_available,
                    }
                )
                approval = action.get("approval") or {}
                if approval.get("approval_id"):
                    self.audit(
                        session,
                        "execution_finished",
                        actor=actor,
                        action_id=action["id"],
                        approval_id=approval.get("approval_id"),
                        detail={"undo_available": undo_available, "result": redacted_result},
                    )
                results.append(
                    {
                        "action_id": action["id"],
                        "kind": action["kind"],
                        "status": "executed",
                        "undo_available": undo_available,
                    }
                )
            self._save(session)
            message = (
                f"Executed {len(results)} action(s)."
                if results
                else "No approved actions are ready to run (approve first and wait for any cancel countdown)."
            )
            return {
                "ok": True,
                "dry_run": False,
                "executed": results,
                "waiting": waiting,
                "skipped": skipped,
                "message": message,
                "session": self.public_status(session),
            }

    def undo_last(
        self,
        session_id: str,
        *,
        action_id: Optional[str] = None,
        actor: str = "user",
        now: Optional[float] = None,
    ) -> Dict[str, Any]:
        with self._lock:
            session = self.require(session_id)
            actions = session.get("actions") or []
            target = None
            if action_id:
                candidate = self._find_action(session, action_id)
                if (candidate.get("execution") or {}).get("status") != "executed":
                    raise PilotError(f"action {action_id} is not in an executed state")
                target = candidate
            else:
                for action in reversed(actions):
                    if (action.get("execution") or {}).get("status") == "executed":
                        target = action
                        break
            if target is None:
                raise PilotError("no executed action available to undo")
            execution = target.get("execution") or {}
            if not execution.get("undo_available"):
                raise PilotError(f"action {target['id']} does not support undo")
            driver = self._driver_for_session(session)
            if driver is None or not hasattr(driver, "undo"):
                raise PilotError("configured driver does not support undo")
            outcome = driver.undo(target, execution.get("result") or {})
            if not isinstance(outcome, dict) or not outcome.get("ok"):
                raise PilotError(
                    redact_pilot(
                        (outcome or {}).get("error") if isinstance(outcome, dict) else "undo failed",
                        300,
                    )
                )
            now_ts = self.clock() if now is None else float(now)
            execution["status"] = "undone"
            execution["undo_at"] = _iso(now_ts)
            self._save(session)
            self.audit(
                session,
                "undo",
                actor=actor,
                action_id=target["id"],
                detail={"result": _redact_obj(outcome.get("result") or {})},
            )
            return {
                "ok": True,
                "action_id": target["id"],
                "result": _redact_obj(outcome.get("result") or {}),
                "session": self.public_status(session),
            }

    # -- listing / retention -------------------------------------------
    def list_sessions(self, limit: int = 50) -> List[Dict[str, Any]]:
        try:
            limit = max(1, min(200, int(limit)))
        except (TypeError, ValueError):
            limit = 50
        if not self.root.is_dir():
            return []
        rows: List[Dict[str, Any]] = []
        for directory in self.root.iterdir():
            if not directory.is_dir():
                continue
            path = directory / "session.json"
            if not path.is_file():
                continue
            try:
                session = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                continue
            if not isinstance(session, dict) or not session.get("id"):
                continue
            rows.append(
                {
                    "id": session["id"],
                    "title": redact_pilot(session.get("title") or "", 160),
                    "status": session.get("status") or "draft",
                    "dry_run": bool(session.get("dry_run")),
                    "created_at": session.get("created_at") or "",
                    "updated_at": session.get("updated_at") or "",
                    "expires_at": session.get("expires_at") or "",
                }
            )
        rows.sort(key=lambda row: row.get("updated_at") or row.get("created_at") or "", reverse=True)
        return rows[:limit]

    def cleanup_expired(self, *, now: Optional[float] = None) -> Dict[str, Any]:
        now_ts = self.clock() if now is None else float(now)
        removed: List[str] = []
        kept = 0
        if not self.root.is_dir():
            return {"ok": True, "removed": removed, "kept": kept}
        for directory in sorted(self.root.iterdir()):
            if not directory.is_dir():
                continue
            path = directory / "session.json"
            if not path.is_file():
                continue
            try:
                session = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                continue
            expires = _parse_iso(session.get("expires_at"))
            if expires is not None and expires <= now_ts:
                try:
                    shutil.rmtree(directory)
                    removed.append(str(session.get("id") or directory.name))
                except OSError:
                    kept += 1
            else:
                kept += 1
        return {"ok": True, "removed": removed, "kept": kept}


# -- agent-facing tool surface (no approve/deny/resume/undo) -------------

PILOT_HELP = """GRID Pilot Mode (approval-first local desktop pilot)

Agent/tool-safe commands:
  pilot help
  pilot plan <title> | <goal> | <actions JSON>   Create a DRY-RUN plan (never live)
  pilot plan <actions JSON>                      Create a dry-run plan from JSON/object
  pilot preview <session-id>                     Redacted plan preview (no desktop access)
  pilot status <session-id> | pilot list         Session status
  pilot request <session-id> [action-id|all] [--sequence]
                                                 Create an approval request (human approves)
  pilot run <session-id>                         Dry-run: simulate; live: run human-approved actions
  pilot pause <session-id>                       Pause execution
  pilot stop <session-id>                        Emergency stop (cancels countdowns/approvals)
  pilot cancel <session-id> <approval-id>        Cancel an approval/countdown
  pilot cancel-action <session-id> <action-id>   Cancel one action

Human-only actions (use `python grid_pilot.py ...` or the authenticated host API):
  approve, deny, resume, undo. Agents cannot approve their own Pilot actions.

Safety:
  - Live sessions can only be created through the human CLI/API.
  - Credential-like actions are refused; PII/credentials are redacted in previews/status/audit.
  - Sensitive actions (send/submit/delete/pay/...) use a 3-second cancel countdown.
  - Password managers/credential apps are blocked; dry-run never touches the desktop.
  - Local MCP endpoint exposes preview/request/status only.
"""


def _extract_plan_from_text(rest: str) -> Tuple[str, str, Any]:
    text = str(rest or "").strip()
    if not text:
        raise PilotError("plan requires actions JSON")
    if " | " in text:
        parts = [part.strip() for part in text.split(" | ", 2)]
        if len(parts) == 2:
            title, payload = parts
            goal = ""
        else:
            title, goal, payload = parts
    else:
        title, goal, payload = "", "", text
    use_file = False
    if not payload.lstrip().startswith(("{", "[")):
        candidate = payload.strip().strip('"')
        if len(candidate) <= 240:
            try:
                use_file = Path(candidate).is_file()
            except OSError:
                use_file = False
    if use_file:
        raw = Path(payload.strip().strip('"')).read_text(encoding="utf-8")
    else:
        raw = payload
    try:
        data = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise PilotError(f"plan actions must be valid JSON: {exc}") from exc
    return title, goal, data


def pilot_main(
    input_str: str = "",
    *,
    engine: Optional[PilotEngine] = None,
    config: Optional[Dict[str, Any]] = None,
) -> str:
    """Tool-safe Pilot command handler. Never approves, executes live unapproved work or resumes."""
    raw = str(input_str or "").strip()
    if not raw or raw.lower() in ("help", "--help", "-h", "?"):
        return PILOT_HELP
    if config is None:
        try:
            from grid_core.config import load_config

            config = load_config() or {}
        except Exception:
            config = {}
    active = engine or PilotEngine(config=config)
    try:
        head, _, rest = raw.partition(" ")
        command = head.lower()
        rest = rest.strip()
        tokens = [tok for tok in rest.split() if tok]
        as_json = "--json" in tokens
        tokens = [tok for tok in tokens if tok != "--json"]
        if command in ("approve", "deny", "resume", "undo", "cleanup"):
            return (
                f"Refused: '{command}' is a human-only Pilot action. "
                "Use `python grid_pilot.py` or the authenticated host API."
            )
        if command == "plan":
            title, goal, payload = _extract_plan_from_text(rest)
            session = active.create_session(
                payload,
                goal=goal,
                title=title,
                dry_run=True,
                driver_name="none",
                actor="agent",
            )
            view = active.public_status(session)
            if as_json:
                return json.dumps(view, indent=2, ensure_ascii=False)
            return (
                f"Created dry-run Pilot session {view['id']} - {view['title']}\n"
                + active.status_text(session)
                + f"\nNext: pilot preview {view['id']} then pilot request {view['id']} all"
            )
        if command == "list":
            rows = active.list_sessions()
            if as_json:
                return json.dumps({"ok": True, "sessions": rows}, indent=2, ensure_ascii=False)
            if not rows:
                return "No Pilot sessions."
            lines = ["Pilot sessions:"]
            for row in rows:
                lines.append(
                    f"- {row['id']}  [{'dry-run' if row['dry_run'] else 'live'}] "
                    f"{row['status']}  {row['title']}"
                )
            return "\n".join(lines)
        if command == "status":
            if not tokens:
                return "Usage: pilot status <session-id>"
            session = active.require(tokens[0])
            view = active.public_status(session)
            return json.dumps(view, indent=2, ensure_ascii=False) if as_json else active.status_text(session)
        if command == "preview":
            if not tokens:
                return "Usage: pilot preview <session-id>"
            result = active.preview(tokens[0], actor="agent")
            if as_json:
                return json.dumps(result, indent=2, ensure_ascii=False)
            lines = [f"Pilot preview {result['session_id']} - {result['title']} ({'dry-run' if result['dry_run'] else 'live'})"]
            for action in result["actions"]:
                countdown = " [3s cancel after approval]" if action["requires_countdown"] else ""
                lines.append(f"  {action['id']} [{action['risk']}] {action['description']}{countdown}")
            for warning in result["warnings"]:
                lines.append(f"  warning: {warning}")
            return "\n".join(lines)
        if command == "request":
            if not tokens:
                return "Usage: pilot request <session-id> [action-id|all] [--sequence]"
            session_id = tokens[0]
            sequence = "--sequence" in tokens
            others = [tok for tok in tokens[1:] if tok != "--sequence"]
            action_id = others[0] if others else ("all" if sequence else "all")
            result = active.request_approval(
                session_id, action_id, sequence=sequence, actor="agent"
            )
            return json.dumps(result, indent=2, ensure_ascii=False) if as_json else (
                f"Approval request {result['id']} created for {result['action_ids']} "
                f"({result['scope']}). {result['message']}"
            )
        if command == "run":
            if not tokens:
                return "Usage: pilot run <session-id>"
            result = active.run_pending(tokens[0], actor="agent")
            if as_json:
                return json.dumps(result, indent=2, ensure_ascii=False)
            lines = [result["message"]]
            for item in result.get("executed") or []:
                lines.append(f"  {item['action_id']}: {item['status']}")
            for item in result.get("waiting") or []:
                lines.append(
                    f"  waiting {item['action_id']}: {item['reason']}"
                    + (f" ({item['remaining_seconds']}s)" if "remaining_seconds" in item else "")
                )
            for item in result.get("skipped") or []:
                lines.append(f"  skipped {item['action_id']}: {item['reason']}")
            return "\n".join(lines)
        if command == "pause":
            if not tokens:
                return "Usage: pilot pause <session-id>"
            active.pause(tokens[0], actor="agent")
            session = active.require(tokens[0])
            return json.dumps(active.public_status(session), indent=2, ensure_ascii=False) if as_json else active.status_text(session)
        if command == "stop":
            if not tokens:
                return "Usage: pilot stop <session-id>"
            view = active.stop(tokens[0], actor="agent", reason="tool stop")
            return json.dumps(view, indent=2, ensure_ascii=False) if as_json else (
                f"Pilot session {view['id']} stopped; active approvals/countdowns cancelled."
            )
        if command == "cancel":
            if len(tokens) < 2:
                return "Usage: pilot cancel <session-id> <approval-id>"
            result = active.cancel_approval(tokens[0], tokens[1], actor="agent", reason="cancelled via tool")
            return json.dumps(result, indent=2, ensure_ascii=False) if as_json else (
                f"Approval {result['id']} cancelled."
            )
        if command == "cancel-action":
            if len(tokens) < 2:
                return "Usage: pilot cancel-action <session-id> <action-id>"
            result = active.cancel_action(tokens[0], tokens[1], actor="agent")
            return json.dumps(result, indent=2, ensure_ascii=False) if as_json else (
                f"Action {result['action_id']} cancelled."
            )
        return f"Unknown pilot command '{command}'. Use `pilot help`."
    except PilotError as exc:
        return f"Pilot error: {exc}"
