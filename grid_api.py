"""Local AG-UI API for GRID desktop and Android clients.

The transport is HTTP + Server-Sent Events. Events follow the AG-UI 1.0
event contract; the client receives a normal run stream with text, tool calls,
activity and custom artifact events.

Security:
  * loopback-only by default;
  * every request needs ``Authorization: Bearer <token>``;
  * the token lives in ``run/api_token`` (gitignored);
  * dangerous tools ask through a per-run approval request.
"""

from __future__ import annotations

import base64
import difflib
import hmac
import hashlib
import inspect
import json
import math
import mimetypes
import os
import queue
import re
import secrets
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import uuid
from collections import deque
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import parse_qs, unquote, urlparse

from grid_permissions import (
    HOST_FALLBACK_RISK,
    PermissionPolicy,
    classify_tool,
    clear_host_fallback,
    effective_risk,
    grant_host_fallback,
    policy_from_config,
)
from grid_dna import DnaBudgetExceeded, DnaError, DnaNotFound, DnaStore
from grid_dna_skills import (
    STAGING_DIR,
    apply_package,
    load_proposal,
    proposal_dir,
    remove_applied,
    save_proposal,
    validate_package,
    verify_applied,
    write_genome,
)
from grid_core.gateway import GatewayError, GatewayHub
from grid_core.main_runs import (
    MainRunError,
    MainRunManager,
    new_run_record,
    validate_run_id,
)
from grid_core.scheduler import (
    ScheduleError,
    ScheduleStore,
    schedule_slash_command,
)
from grid_core.updater import (
    DEFAULT_REPO as DEFAULT_UPDATE_REPO,
    UpdateError,
    check_for_update,
    current_version,
    download_update,
    launch_installer,
)

HERE = Path(__file__).resolve().parent
RUN_DIR = HERE / "run"
REFS_REA = HERE / "refs" / "rea"
DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = int(os.environ.get("GRID_API_PORT", "8771"))
DISCOVERY_PORT = int(os.environ.get("GRID_DISCOVERY_PORT", "8772"))
PAIR_TTL_SECONDS = 900
DNA_WAKE_COOLDOWN_SECONDS = 15
DNA_WAKE_PER_HOUR = 10
DNA_WAKE_TIMEOUT_SECONDS = 120
DNA_PROPOSAL_TIMEOUT_SECONDS = 240
DNA_PROPOSAL_PER_HOUR = 5
OPENCODE_BIN = os.environ.get("OPENCODE_BIN", "opencode")
PAIR_MAX_ATTEMPTS = 5
DEFAULT_TOKEN_FILE = RUN_DIR / "api_token"
DEFAULT_DNA_TOKEN_FILE = RUN_DIR / "dna_token"
DEFAULT_THREAD_FILE = RUN_DIR / "api_threads.json"
WEB_SESSION_COOKIE = "grid_web_session"
DEFAULT_WEB_SESSION_TTL = 12 * 3600
DEFAULT_WEB_DIST = HERE / "web" / "dist"


def default_web_dist() -> Path:
    candidates = [
        DEFAULT_WEB_DIST,
        Path(sys.prefix) / "share" / "grid" / "web" / "dist",
        HERE / "share" / "grid" / "web" / "dist",
    ]
    for candidate in candidates:
        try:
            if candidate.is_dir():
                return candidate
        except OSError:
            continue
    return DEFAULT_WEB_DIST
PROTOCOL_VERSION = "1.0"
MAX_BODY_BYTES = 2_000_000
MAX_UPLOAD_BYTES = 25_000_000
MAX_UPLOAD_RAW_BYTES = 15_000_000
MAX_STT_AUDIO_BYTES = 12_000_000
MAX_CANVAS_NODES = 300
CANVAS_TYPES = {"note", "thread", "artifact", "rea", "dna", "subagent", "ref"}
CANVAS_COLORS = {"green", "cyan", "amber", "violet", "rose"}
MAX_REPORT_BYTES = 2_000_000
APPROVAL_TIMEOUT_SECONDS = 300
ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,79}$")

PROVIDERS = (    {
        "id": "ollama",
        "name": "Ollama",
        "description": "Local models on this machine",
        "default_url": "http://localhost:11434",
        "needs_key": False,
        "package": "ollama",
    },
    {
        "id": "lm_studio",
        "name": "LM Studio",
        "description": "Local OpenAI-compatible server",
        "default_url": "http://localhost:1234/v1",
        "needs_key": False,
        "package": "openai",
    },
    {
        "id": "magnitude",
        "name": "Magnitude",
        "description": "Optional local server (run `magnitude serve`)",
        "default_url": "http://127.0.0.1:10100/inference/v1",
        "needs_key": False,
        "key_optional": True,
        "package": "openai",
    },
    {
        "id": "openrouter",
        "name": "OpenRouter",
        "description": "Cloud models via openrouter.ai",
        "default_url": "https://openrouter.ai/api/v1",
        "needs_key": True,
        "package": "openai",
    },
    {
        "id": "openai",
        "name": "OpenAI",
        "description": "OpenAI or OpenAI-compatible API",
        "default_url": "https://api.openai.com/v1",
        "needs_key": True,
        "package": "openai",
    },
    {
        "id": "gemini",
        "name": "Gemini",
        "description": "Google Gemini via OpenAI-compatible API",
        "default_url": "https://generativelanguage.googleapis.com/v1beta/openai",
        "needs_key": True,
        "package": "openai",
    },
    {
        "id": "groq",
        "name": "Groq",
        "description": "Fast cloud inference via Groq",
        "default_url": "https://api.groq.com/openai/v1",
        "needs_key": True,
        "package": "openai",
    },
    {
        "id": "deepseek",
        "name": "DeepSeek",
        "description": "DeepSeek cloud models",
        "default_url": "https://api.deepseek.com/v1",
        "needs_key": True,
        "package": "openai",
    },
    {
        "id": "xai",
        "name": "xAI",
        "description": "Grok models via xAI",
        "default_url": "https://api.x.ai/v1",
        "needs_key": True,
        "package": "openai",
    },
    {
        "id": "mistral",
        "name": "Mistral",
        "description": "Mistral cloud models",
        "default_url": "https://api.mistral.ai/v1",
        "needs_key": True,
        "package": "openai",
    },
)

PROVIDER_KEY_FIELDS = {
    "openrouter": "openrouter_api_key",
    "openai": "openai_api_key",
    "magnitude": "magnitude_api_key",
    "gemini": "gemini_api_key",
    "groq": "groq_api_key",
    "deepseek": "deepseek_api_key",
    "xai": "xai_api_key",
    "mistral": "mistral_api_key",
}

PROVIDER_REQUIRED_KEYS = {
    "openrouter", "openai", "gemini", "groq", "deepseek", "xai", "mistral",
}


API_KEY_FIELDS = {
    "openrouter_api_key": "OpenRouter cloud models",
    "openai_api_key": "OpenAI cloud models",
    "gemini_api_key": "Google Gemini cloud models",
    "groq_api_key": "Groq cloud models",
    "deepseek_api_key": "DeepSeek cloud models",
    "xai_api_key": "xAI Grok cloud models",
    "mistral_api_key": "Mistral cloud models",
    "magnitude_api_key": "Magnitude remote server (optional; only for network-enabled servers)",
    "youtube_api_key": "YouTube comments and metadata",
    "shodan_api_key": "Shodan device search",
    "virustotal_api_key": "VirusTotal reputation",
    "github_api_key": "GitHub OSINT",
    "twitter_api_key": "Twitter/X API",
    "telegram_bot_token": "Telegram notifications",
    "hunter_api_key": "Hunter.io email discovery",
    "ipinfo_api_key": "IPinfo geolocation",
    "abuseipdb_api_key": "AbuseIPDB reputation",
}


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def _runtime():
    """Resolve the module that owns the live Tools instance.

    ``grid_agent.py`` runs as ``__main__``, while imports of ``grid_agent``
    create a second module with its own context variables. The API must use the
    running module or tool events and policy overrides go nowhere.
    """
    main = sys.modules.get("__main__")
    if main is not None and hasattr(main, "Tools") and hasattr(main, "set_event_sink"):
        return main
    import grid_agent
    return grid_agent


def _path(value: Optional[str], default: Path) -> Path:
    if not value:
        return default
    candidate = Path(str(value)).expanduser()
    if not candidate.is_absolute():
        candidate = HERE / candidate
    return candidate


def ensure_token(path: Optional[Path] = None) -> str:
    override = os.environ.get("GRID_API_TOKEN")
    if override:
        return override
    target = Path(path) if path else DEFAULT_TOKEN_FILE
    return _load_or_create_token(target)


def ensure_dna_token(path: Optional[Path] = None) -> str:
    """A scoped token that can only reach /api/v1/dna/*."""
    override = os.environ.get("GRID_DNA_TOKEN")
    if override:
        return override
    target = Path(path) if path else DEFAULT_DNA_TOKEN_FILE
    return _load_or_create_token(target)


def _load_or_create_token(target: Path) -> str:
    try:
        if target.exists():
            token = target.read_text(encoding="utf-8").strip()
            if token:
                return token
    except OSError:
        pass
    token = secrets.token_urlsafe(32)
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(token + "\n", encoding="utf-8")
        try:
            os.chmod(target, 0o600)
        except OSError:
            pass
    except OSError:
        pass
    return token


class ThreadStore:
    """Small JSON thread store for reconnects; message history is client-owned."""

    def __init__(self, path: Optional[Path] = None):
        self.path = Path(path) if path else DEFAULT_THREAD_FILE
        self._lock = threading.Lock()
        self._threads: Dict[str, Dict[str, Any]] = {}
        self._load()

    def _load(self) -> None:
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            if isinstance(data, dict) and isinstance(data.get("threads"), dict):
                self._threads = data["threads"]
        except (OSError, json.JSONDecodeError):
            self._threads = {}

    def _save(self) -> None:
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            temp = self.path.with_suffix(".tmp")
            temp.write_text(
                json.dumps({"threads": self._threads}, indent=2),
                encoding="utf-8",
            )
            temp.replace(self.path)
        except OSError:
            pass

    def summaries(self) -> List[Dict[str, Any]]:
        with self._lock:
            rows = [
                {
                    "id": thread_id,
                    "title": item.get("title", ""),
                    "updated_at": item.get("updated_at", ""),
                    "message_count": len(
                        [
                            message
                            for message in (item.get("messages") or [])
                            if message.get("role") in {"user", "assistant"}
                        ]
                    ),
                }
                for thread_id, item in self._threads.items()
            ]
        rows.sort(key=lambda row: row.get("updated_at", ""), reverse=True)
        return rows

    def get(self, thread_id: str) -> Optional[Dict[str, Any]]:
        with self._lock:
            item = self._threads.get(thread_id)
            return json.loads(json.dumps(item)) if item else None

    def put(self, thread_id: str, messages: List[Dict[str, Any]]) -> None:
        title = ""
        for message in messages:
            if message.get("role") == "user" and message.get("content"):
                title = str(message["content"]).strip().splitlines()[0][:120]
                break
        with self._lock:
            self._threads[thread_id] = {
                "id": thread_id,
                "created_at": self._threads.get(thread_id, {}).get("created_at") or _now(),
                "updated_at": _now(),
                "title": title,
                "messages": messages,
            }
            self._save()

    def clear(self) -> int:
        """Delete saved threads only; memory and persona live elsewhere."""
        with self._lock:
            count = len(self._threads)
            self._threads = {}
            self._save()
            return count


class SSEStream:
    """Thread-safe SSE writer with a keep-alive comment."""

    def __init__(self, wfile):
        self.wfile = wfile
        self._lock = threading.Lock()
        self._closed = False
        self._stop = threading.Event()
        self._heartbeat = threading.Thread(
            target=self._keepalive, name="grid-api-sse-heartbeat", daemon=True
        )
        self._heartbeat.start()

    def _write(self, text: str) -> bool:
        if self._closed:
            return False
        try:
            with self._lock:
                self.wfile.write(text.encode("utf-8"))
                self.wfile.flush()
            return True
        except (BrokenPipeError, ConnectionResetError, OSError):
            self._closed = True
            return False

    def _keepalive(self) -> None:
        while not self._stop.wait(10):
            if not self._write(": ping\n\n"):
                return

    def send(self, event: Dict[str, Any]) -> bool:
        payload = dict(event)
        payload.setdefault("timestamp", int(time.time() * 1000))
        raw = json.dumps(payload, ensure_ascii=False)
        return self._write(f"data: {raw}\n\n")

    def close(self) -> None:
        self._stop.set()
        self._closed = True


class _QuietHTTPServer(ThreadingHTTPServer):
    """ThreadingHTTPServer that ignores clients disappearing mid-stream."""

    def handle_error(self, request, client_address):
        import sys

        error = sys.exc_info()[1]
        if isinstance(
            error,
            (ConnectionResetError, BrokenPipeError, ConnectionAbortedError),
        ) or getattr(error, "winerror", 0) in (10053, 10054):
            return
        super().handle_error(request, client_address)


class PairingManager:
    """Short-lived, one-time codes for pairing a LAN client."""

    def __init__(
        self,
        ttl: int = PAIR_TTL_SECONDS,
        max_attempts: int = PAIR_MAX_ATTEMPTS,
    ):
        self.ttl = int(ttl)
        self.max_attempts = int(max_attempts)
        self._lock = threading.Lock()
        self._code = self._new_code()
        self._expires_at = time.time() + self.ttl
        self._attempts: Dict[str, int] = {}

    @staticmethod
    def _new_code() -> str:
        return f"{secrets.randbelow(1_000_000):06d}"

    def _rotate_locked(self) -> None:
        self._code = self._new_code()
        self._expires_at = time.time() + self.ttl
        self._attempts = {}

    def _status_locked(self) -> Dict[str, Any]:
        return {
            "code": self._code,
            "expires_in": max(0, int(self._expires_at - time.time())),
            "ttl": self.ttl,
        }

    def status(self) -> Dict[str, Any]:
        with self._lock:
            if time.time() >= self._expires_at:
                self._rotate_locked()
            return self._status_locked()

    def rotate(self) -> Dict[str, Any]:
        with self._lock:
            self._rotate_locked()
            return self._status_locked()

    def validate(self, raw_code: str, client_ip: str) -> Tuple[bool, str, int]:
        code = re.sub(r"\D", "", str(raw_code or ""))[:6]
        ip = client_ip or "unknown"
        with self._lock:
            if time.time() >= self._expires_at:
                self._rotate_locked()
                return False, "pairing code expired; show a new code on the host", 410
            attempts = self._attempts.get(ip, 0)
            if attempts >= self.max_attempts:
                return False, "too many pairing attempts; show a new code on the host", 429
            if len(code) != 6 or not hmac.compare_digest(code, self._code):
                self._attempts[ip] = attempts + 1
                return False, "invalid pairing code", 401
            self._rotate_locked()
            return True, "", 200


class DiscoveryResponder(threading.Thread):
    """Answers GRID_DISCOVER UDP broadcasts so clients can find the host."""

    def __init__(
        self,
        api_port: int,
        port: int = DISCOVERY_PORT,
        device_name: str = "",
    ):
        super().__init__(name="grid-discovery", daemon=True)
        self.api_port = int(api_port)
        self.port = int(port)
        self.device_name = device_name or socket.gethostname()
        self._stop = threading.Event()
        self._sock: Optional[socket.socket] = None

    def run(self) -> None:
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self._sock = sock
        try:
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            sock.bind(("0.0.0.0", self.port))
            sock.settimeout(1.0)
            while not self._stop.is_set():
                try:
                    data, addr = sock.recvfrom(512)
                except socket.timeout:
                    continue
                except OSError:
                    break
                if data.strip().upper() != b"GRID_DISCOVER":
                    continue
                payload = json.dumps(
                    {
                        "grid": 1,
                        "name": self.device_name,
                        "port": self.api_port,
                        "protocol": PROTOCOL_VERSION,
                    }
                ).encode("utf-8")
                try:
                    sock.sendto(payload, addr)
                except OSError:
                    pass
        finally:
            try:
                sock.close()
            except OSError:
                pass

    def stop(self) -> None:
        self._stop.set()
        sock = self._sock
        if sock is not None:
            try:
                sock.close()
            except OSError:
                pass


class LifeFeedConsole:
    """Plain-text feed renderer for the desktop Life activity list."""

    encoding = "utf-8"

    def __init__(self, events, width: int = 120):
        self.events = events

    @staticmethod
    def _plain(value) -> str:
        from rich.panel import Panel
        from rich.text import Text

        if isinstance(value, Panel):
            title = value.title
            body = value.renderable
            title_text = (
                LifeFeedConsole._plain(title) if title is not None else ""
            )
            body_text = LifeFeedConsole._plain(body)
            return (title_text + "\n" if title_text else "") + body_text
        if isinstance(value, Text):
            return value.plain
        try:
            return Text.from_markup(str(value)).plain
        except Exception:
            return str(value)

    def print(self, *args, **kwargs) -> None:
        for arg in args:
            text = self._plain(arg)
            for line in text.splitlines():
                clean = " ".join(line.split()).strip()
                if clean:
                    self.events.append(clean)

    def flush(self) -> None:
        return None

    def isatty(self) -> bool:
        return False


class GridAPIServer:
    """AG-UI HTTP server bound to loopback by default."""

    def __init__(
        self,
        orchestrator,
        config: Optional[Dict[str, Any]] = None,
        token: Optional[str] = None,
        host: str = DEFAULT_HOST,
        port: int = DEFAULT_PORT,
        thread_store: Optional[ThreadStore] = None,
        dna_store: Optional[DnaStore] = None,
        enable_dna_wake: bool = True,
        refs_dir: Optional[Path] = None,
        run_lock: Optional[threading.Lock] = None,
        config_path: Optional[Path] = None,
    ):
        self.orchestrator = orchestrator
        self.config = config or {}
        self.config_path = Path(config_path) if config_path else None
        self.runtime = _runtime()
        try:
            setter = getattr(
                self.runtime, "set_preserve_pipe_tables", None
            )
            if callable(setter):
                setter(True)
            else:
                self.runtime.PRESERVE_PIPE_TABLES = True
        except Exception:
            pass
        self.token = token or ensure_token()
        self.host = host
        self.port = int(port)
        self.threads = thread_store or ThreadStore()
        self.dna = dna_store or DnaStore()
        self.run_lock = run_lock
        self._main_run_lock = threading.Lock()
        api_run_cfg = (
            (self.config.get("api") or {})
            if isinstance(self.config, dict)
            else {}
        )
        api_run_cfg = api_run_cfg if isinstance(api_run_cfg, dict) else {}
        runs_dir_cfg = str(api_run_cfg.get("runs_dir") or "").strip()
        if runs_dir_cfg:
            runs_dir = _path(runs_dir_cfg, RUN_DIR / "main_runs")
        else:
            thread_path = getattr(self.threads, "path", None)
            runs_dir = (
                Path(thread_path).expanduser().parent / "main_runs"
                if thread_path
                else RUN_DIR / "main_runs"
            )
        try:
            approval_timeout = float(
                api_run_cfg.get("approval_timeout_seconds", 300)
            )
        except (TypeError, ValueError):
            approval_timeout = 300.0
        self.main_runs = MainRunManager(
            runs_dir,
            self._execute_main_run,
            approval_timeout=max(1.0, approval_timeout),
        )
        dna_cfg = self.config.get("dna") if isinstance(self.config, dict) else {}
        dna_cfg = dna_cfg if isinstance(dna_cfg, dict) else {}
        self.dna_wake_enabled = bool(enable_dna_wake) and bool(dna_cfg.get("wake", True))
        self.dna_opencode_model = str(dna_cfg.get("opencode_model") or "").strip()
        self.dna_turn_budget = max(0, int(dna_cfg.get("max_turns_per_room", 40)))
        self.dna_token_budget = max(
            0, int(dna_cfg.get("token_budget_per_room", 200_000))
        )
        dna_token_path = str(dna_cfg.get("token_file") or "").strip()
        if dna_token_path:
            candidate = Path(os.path.expanduser(dna_token_path))
            if not candidate.is_absolute():
                candidate = HERE / candidate
        else:
            candidate = DEFAULT_DNA_TOKEN_FILE
        self.dna_token = ensure_dna_token(candidate)
        self.dna_token_file = str(candidate)
        self.dna.apply_default_budgets(
            self.dna_turn_budget,
            self.dna_token_budget,
        )
        self._dna_stops: Dict[str, threading.Event] = {}
        self._dna_stop_lock = threading.Lock()
        self._dna_wake_rooms: set = set()
        self._dna_wake_lock = threading.Lock()
        self._dna_wake_last: Dict[str, float] = {}
        self._dna_wake_times: Dict[str, List[float]] = {}
        self._dna_proposals: set = set()
        self._dna_proposal_lock = threading.Lock()
        self._dna_proposal_times: Dict[str, List[float]] = {}
        self.dna_auto_gaps = bool(dna_cfg.get("auto_gaps", False))
        self.dna_auto_draft = bool(dna_cfg.get("auto_draft", True))
        try:
            self.dna_draft_threshold = max(
                2, int(dna_cfg.get("draft_threshold", 2))
            )
        except (TypeError, ValueError):
            self.dna_draft_threshold = 2
        self.dna_gap_per_hour = max(1, int(dna_cfg.get("gap_per_hour", 3)))
        self.dna_gap_per_day = max(0, int(dna_cfg.get("gap_per_day", 10)))
        self.dna_gap_cooldown = max(30, int(dna_cfg.get("gap_cooldown_seconds", 300)))
        self._dna_gap_lock = threading.Lock()
        self._dna_gap_last: Dict[str, float] = {}
        self._dna_gap_times: Dict[str, List[float]] = {}
        self._dna_gap_day: Dict[str, List[float]] = {}
        self._dna_gap_keys: Dict[str, float] = {}
        self._dna_notified_drafts: set = set()
        if self.dna_wake_enabled:
            self.dna.add_listener(self._on_dna_message)
        self.refs_dir = Path(refs_dir) if refs_dir else REFS_REA
        self.uploads_dir = (
            self.refs_dir.parent / "uploads"
            if self.refs_dir.name == "rea"
            else self.refs_dir / "uploads"
        )
        self._canvas_lock = threading.Lock()
        self.pairing = PairingManager()
        self._discovery: Optional[DiscoveryResponder] = None
        self._httpd = None
        self._thread = None
        self.tls_enabled = False
        self._approvals_lock = threading.Lock()
        self._approvals: Dict[str, Dict[str, Any]] = {}
        web_cfg = (
            (self.config.get("web") or {})
            if isinstance(self.config, dict)
            else {}
        )
        web_cfg = web_cfg if isinstance(web_cfg, dict) else {}
        web_dist = (
            os.environ.get("GRID_WEB_DIST")
            or web_cfg.get("dist_dir")
            or default_web_dist()
        )
        candidate_web = Path(os.path.expanduser(str(web_dist)))
        if not candidate_web.is_absolute():
            candidate_web = HERE / candidate_web
        self.web_dist = candidate_web.resolve()
        try:
            ttl = int(
                web_cfg.get("session_ttl_seconds", DEFAULT_WEB_SESSION_TTL)
            )
        except (TypeError, ValueError):
            ttl = DEFAULT_WEB_SESSION_TTL
        self.web_session_ttl = max(300, min(7 * 86400, ttl))
        self.web_cookie_secure = bool(web_cfg.get("cookie_secure", False))
        self._web_sessions: Dict[str, Dict[str, Any]] = {}
        self._web_sessions_lock = threading.Lock()
        self._tool_always: set[str] = set()
        self._dna_asks: set = set()
        self._dna_ask_lock = threading.Lock()
        self._dna_chat_lock = threading.Lock()
        self._life_lock = threading.Lock()
        self._life_runner = None
        self._life_thread = None
        self._life_stop_event = None
        self._life_events: deque = deque(maxlen=500)
        self._life_started_at = ""
        self._life_last_error = ""
        self._life_stopping = False
        self._config_lock = threading.Lock()
        self._update_lock = threading.Lock()
        self._update_last_check: Dict[str, Any] = {}
        self._update_downloaded: Optional[Dict[str, Any]] = None
        self._update_checked_at = 0.0
        scheduler_cfg = (
            (self.config.get("scheduler") or {})
            if isinstance(self.config, dict)
            else {}
        )
        scheduler_cfg = scheduler_cfg if isinstance(scheduler_cfg, dict) else {}
        store_file = _path(
            scheduler_cfg.get("store_file"), RUN_DIR / "schedules.json"
        )
        try:
            poll_interval = float(scheduler_cfg.get("poll_interval_seconds", 5))
        except (TypeError, ValueError):
            poll_interval = 5.0
        try:
            retry_delay = float(scheduler_cfg.get("retry_delay_seconds", 30))
        except (TypeError, ValueError):
            retry_delay = 30.0
        try:
            max_retries = int(scheduler_cfg.get("max_retries", 1))
        except (TypeError, ValueError):
            max_retries = 1
        self.scheduler_enabled = bool(scheduler_cfg.get("enabled", True))
        self.schedules = ScheduleStore(
            store_file,
            runner=self._run_scheduled_job,
            poll_interval=max(0.5, min(60.0, poll_interval)),
            retry_delay=max(1.0, min(3600.0, retry_delay)),
            max_retries=max(0, min(3, max_retries)),
        )
        self.gateway = GatewayHub(
            self.config,
            handler=self._gateway_reply,
            status_provider=self._gateway_status_text,
            schedule_command=self._gateway_schedule_command,
            audio_dir=str(self.refs_dir / "gateway" / "voice"),
        )
        self.shutdown_event = threading.Event()

    # ── handlers ─────────────────────────────────────────────

    def _payload(self) -> Dict[str, Any]:
        backend = getattr(self.orchestrator, "backend", None)
        return {
            "ok": True,
            "name": "GRID API",
            "pid": os.getpid(),
            "protocol": PROTOCOL_VERSION,
            "version": current_version(),
            "model": getattr(backend, "model", ""),
            "backend": getattr(backend, "type", ""),
            "threads": len(self.threads.summaries()),
            "rea_reports": len(self._rea_reports()),
            "runtime": getattr(self.runtime, "__name__", ""),
        }

    # -- config persistence ------------------------------------------------

    def _persist_section(self, name: str, value: Any) -> None:
        with self._config_lock:
            if self.config_path is not None:
                try:
                    existing = (
                        json.loads(self.config_path.read_text(encoding="utf-8"))
                        if self.config_path.exists()
                        else {}
                    )
                except (OSError, json.JSONDecodeError):
                    existing = {}
                if not isinstance(existing, dict):
                    existing = {}
                existing[name] = value
                self.config_path.parent.mkdir(parents=True, exist_ok=True)
                self.config_path.write_text(
                    json.dumps(existing, indent=2, ensure_ascii=False) + "\n",
                    encoding="utf-8",
                )
            else:
                loader = getattr(self.runtime, "load_config", None)
                saver = getattr(self.runtime, "save_config", None)
                if not callable(loader) or not callable(saver):
                    raise RuntimeError("config store is unavailable")
                loader()
                saver({name: value})
            if isinstance(self.config, dict):
                self.config[name] = value

    # -- messaging gateway -------------------------------------------------

    def _record_turn(self, user_text: str, assistant_text: str, session_id: str = "host") -> None:
        """Persist a host-served chat turn to memory and advance distillation.

        Classic CLI and local TUI loops did this inline; Desktop/Web/Android,
        gateway messages and host-connected clients all run through this server,
        so recording here keeps transcript memory, nudges and the every-N-turn
        distillation hook working for every client.
        """
        reply = str(assistant_text or "").strip()
        if not reply or reply.startswith("[Conversation error]"):
            return
        orchestrator = self.orchestrator
        memory = getattr(orchestrator, "memory", None)
        recaller = getattr(orchestrator, "recaller", None)
        if memory is not None:
            try:
                ensure = getattr(recaller, "ensure_transcript", None)
                if callable(ensure):
                    ensure()
            except Exception:
                pass
            try:
                add_turn = getattr(memory, "add_turn", None)
                if callable(add_turn):
                    add_turn(str(user_text or ""), reply)
                save = getattr(memory, "save", None)
                if callable(save):
                    save()
            except Exception:
                pass
        if recaller is not None:
            try:
                after_turn = getattr(recaller, "after_turn", None)
                if callable(after_turn):
                    after_turn(str(user_text or ""), reply, session_id=session_id)
                else:
                    tick = getattr(recaller, "tick", None)
                    if callable(tick):
                        tick()
            except Exception:
                pass

    def _gateway_reply(
        self, prompt: str, channel: str = "", sender: str = ""
    ) -> str:
        clean = str(prompt or "").strip()
        if not clean:
            return ""
        session_id = f"gateway:{channel}" if channel else "gateway"
        # Gateway messages and scheduled prompts run outside a chat request,
        # so they must install their own policy (ask by default = no approver,
        # therefore non-read tools are refused unless config allows them).
        policy = policy_from_config(getattr(self, "config", None))
        try:
            from grid_tools import Tools as _LiveTools

            scope = _LiveTools.policy_scope(policy)
        except Exception:
            scope = None
        try:
            if scope is None:
                if self.run_lock is None:
                    reply = self.orchestrator.process(clean, stream=False)
                    self._record_turn(clean, reply, session_id=session_id)
                else:
                    with self.run_lock:
                        reply = self.orchestrator.process(clean, stream=False)
                        self._record_turn(clean, reply, session_id=session_id)
            else:
                with scope:
                    if self.run_lock is None:
                        reply = self.orchestrator.process(clean, stream=False)
                        self._record_turn(clean, reply, session_id=session_id)
                    else:
                        with self.run_lock:
                            reply = self.orchestrator.process(clean, stream=False)
                            self._record_turn(clean, reply, session_id=session_id)
        except Exception as exc:
            raise RuntimeError(str(exc) or exc.__class__.__name__) from exc
        text = "" if reply is None else str(reply)
        cleaner = getattr(self.runtime, "strip_markdown", None)
        if callable(cleaner):
            try:
                text = cleaner(text)
            except Exception:
                pass
        return text.strip() or "GRID finished with no reply."

    def _gateway_status_text(self) -> str:
        info = self._model_info()
        scheduler = self.schedules.status()
        return (
            f"GRID is online. Model: {info.get('model') or '(unknown)'}. "
            f"Scheduled prompts: {scheduler.get('enabled', 0)} active."
        )

    def _gateway_schedule_command(
        self, args: str, channel: str = "", sender: str = ""
    ) -> str:
        return schedule_slash_command(
            self.schedules, args, channel=channel, sender=sender
        )

    def _resume_pending_subagent_jobs(self) -> None:
        from grid_core.subagent_jobs import list_jobs, resume_pending_jobs

        tools = getattr(self.runtime, "Tools", None)
        backend = getattr(self.orchestrator, "backend", None)
        if tools is None or backend is None:
            return
        workspace = str(getattr(tools, "workspace", "") or "")
        jobs = list_jobs(limit=200, workspace=workspace)
        if not any(job.get("status") in ("queued", "running") for job in jobs):
            return
        policy = policy_from_config(getattr(self, "config", None))
        common = dict(
            backend=backend,
            config=self.config,
            registry=getattr(tools, "registry", None),
            enabled=getattr(tools, "enabled", None),
            execute_tool=getattr(tools, "safe_execute", None),
            parse_tool_call=getattr(tools, "parse_tool_call", None),
            workspace=workspace,
            db=getattr(tools, "db", None),
            policy=policy,
        )
        try:
            scope = tools.policy_scope(policy)
        except Exception:
            scope = None
        if scope is None:
            resume_pending_jobs(**common)
        else:
            with scope:
                resume_pending_jobs(**common)

    def _run_scheduled_job(self, job: Dict[str, Any]) -> str:
        channel = str(job.get("channel") or "local").strip().lower()
        sender = f"schedule:{job.get('id')}"
        reply = self._gateway_reply(str(job.get("prompt") or ""), channel, sender)
        if channel in ("", "local", "none"):
            return reply
        recipient = str(job.get("recipient") or "").strip() or None
        delivery = reply
        scheduler_cfg = (
            self.config.get("scheduler") if isinstance(self.config, dict) else None
        )
        announce = bool(
            (scheduler_cfg or {}).get("announce_jobs", True)
            if isinstance(scheduler_cfg, dict)
            else True
        )
        if announce:
            title = " ".join(str(job.get("title") or job.get("prompt") or "").split())[:60]
            delivery = f"[GRID schedule {job.get('id')} | {title}]\n{reply}"
        try:
            self.gateway.send(channel, delivery, recipient)
        except GatewayError as exc:
            raise ScheduleError(f"delivery failed: {exc}") from exc
        return reply

    def _gateway_send(self, body: Dict[str, Any]) -> Tuple[int, Dict[str, Any]]:
        channel = str(body.get("channel") or "").strip().lower()
        text = str(body.get("text") or "").strip()
        recipient = str(body.get("recipient") or "").strip() or None
        if not channel:
            return 400, {"ok": False, "error": "channel is required"}
        if not text:
            return 400, {"ok": False, "error": "text is required"}
        try:
            result = self.gateway.send(channel, text, recipient)
        except GatewayError as exc:
            return 400, {"ok": False, "error": str(exc)}
        return 200, {**result, "message": f"Sent via {channel}."}

    def _gateway_update_channel(
        self, body: Dict[str, Any]
    ) -> Tuple[int, Dict[str, Any]]:
        name = str(body.get("channel") or "").strip().lower()
        if name not in self.gateway.channels:
            return 400, {"ok": False, "error": f"unknown channel: {name or '(empty)'}"}
        fields = {
            "telegram": {
                "token": "str",
                "allowed_chat_ids": "list",
                "default_chat_id": "str",
                "api_base": "str",
                "poll": "bool",
                "enabled": "bool",
            },
            "slack": {
                "webhook_url": "str",
                "inbound_secret": "str",
                "signing_secret": "str",
                "require_signature": "bool",
                "verification_token": "str",
                "allowed_channel_ids": "list",
                "allowed_user_ids": "list",
                "default_channel_id": "str",
                "enabled": "bool",
            },
            "discord": {
                "webhook_url": "str",
                "inbound_secret": "str",
                "public_key": "str",
                "require_signature": "bool",
                "allowed_channel_ids": "list",
                "allowed_user_ids": "list",
                "default_channel_id": "str",
                "enabled": "bool",
            },
            "webhook": {
                "url": "str",
                "inbound_secret": "str",
                "secret": "str",
                "signing_secret": "str",
                "require_signature": "bool",
                "allowed_user_ids": "list",
                "enabled": "bool",
            },
            "whatsapp": {
                "access_token": "str",
                "phone_number_id": "str",
                "api_base": "str",
                "verify_token": "str",
                "inbound_secret": "str",
                "app_secret": "str",
                "require_signature": "bool",
                "allowed_user_ids": "list",
                "default_recipient": "str",
                "enabled": "bool",
            },
            "signal": {
                "api_url": "str",
                "number": "str",
                "api_token": "str",
                "inbound_secret": "str",
                "signing_secret": "str",
                "require_signature": "bool",
                "allowed_user_ids": "list",
                "default_recipient": "str",
                "enabled": "bool",
            },
            "teams": {
                "webhook_url": "str",
                "inbound_secret": "str",
                "signing_secret": "str",
                "require_signature": "bool",
                "verification_token": "str",
                "allowed_user_ids": "list",
                "allowed_conversation_ids": "list",
                "default_conversation_id": "str",
                "enabled": "bool",
            },
            "matrix": {
                "homeserver": "str",
                "access_token": "str",
                "user_id": "str",
                "allowed_room_ids": "list",
                "allowed_user_ids": "list",
                "default_room_id": "str",
                "inbound_secret": "str",
                "signing_secret": "str",
                "require_signature": "bool",
                "poll": "bool",
                "sync_timeout": "int",
                "enabled": "bool",
            },
            "homeassistant": {
                "base_url": "str",
                "access_token": "str",
                "notify_service": "str",
                "default_title": "str",
                "allowed_user_ids": "list",
                "allowed_entity_ids": "list",
                "inbound_secret": "str",
                "signing_secret": "str",
                "require_signature": "bool",
                "enabled": "bool",
            },
            "imessage": {
                "api_url": "str",
                "password": "str",
                "default_recipient": "str",
                "allowed_user_ids": "list",
                "inbound_secret": "str",
                "signing_secret": "str",
                "require_signature": "bool",
                "enabled": "bool",
            },
            "googlechat": {
                "webhook_url": "str",
                "verification_token": "str",
                "allowed_user_ids": "list",
                "allowed_space_ids": "list",
                "default_space_id": "str",
                "inbound_secret": "str",
                "signing_secret": "str",
                "require_signature": "bool",
                "enabled": "bool",
            },
        }[name]
        raw_existing = self.gateway.channels.get(name) or {}
        cfg: Dict[str, Any] = {}
        for field in fields:
            if field == "secret":
                continue
            if field in raw_existing:
                cfg[field] = raw_existing.get(field)
        for key, value in body.items():
            if key == "channel":
                continue
            target = "inbound_secret" if name == "webhook" and key == "secret" else key
            if target not in fields:
                return 400, {"ok": False, "error": f"unsupported field: {key}"}
            kind = fields[target]
            if kind == "bool":
                if isinstance(value, bool):
                    cfg[target] = value
                else:
                    cfg[target] = str(value).strip().lower() in (
                        "1",
                        "true",
                        "yes",
                        "on",
                    )
            elif kind == "list":
                if isinstance(value, (list, tuple)):
                    cfg[target] = [
                        str(item).strip() for item in value if str(item).strip()
                    ]
                else:
                    cfg[target] = [
                        part.strip()
                        for part in str(value or "").split(",")
                        if part.strip()
                    ]
            elif kind == "int":
                try:
                    cfg[target] = int(value)
                except (TypeError, ValueError):
                    return 400, {
                        "ok": False,
                        "error": f"{target} must be an integer",
                    }
            else:
                cfg[target] = str(value or "").strip()
        if name == "webhook":
            cfg.pop("secret", None)
        cred_fields = {
            "telegram": ("token", "allowed_chat_ids"),
            "slack": ("webhook_url", "inbound_secret", "signing_secret"),
            "discord": ("webhook_url", "inbound_secret", "public_key"),
            "webhook": ("url", "inbound_secret", "signing_secret"),
            "whatsapp": (
                "access_token",
                "phone_number_id",
                "verify_token",
                "inbound_secret",
                "app_secret",
            ),
            "signal": ("api_url", "number", "inbound_secret", "signing_secret"),
            "teams": (
                "webhook_url",
                "inbound_secret",
                "signing_secret",
                "verification_token",
            ),
            "matrix": (
                "homeserver",
                "access_token",
                "inbound_secret",
                "signing_secret",
            ),
            "homeassistant": (
                "base_url",
                "access_token",
                "inbound_secret",
                "signing_secret",
            ),
            "imessage": (
                "api_url",
                "password",
                "default_recipient",
                "inbound_secret",
                "signing_secret",
            ),
            "googlechat": (
                "webhook_url",
                "verification_token",
                "inbound_secret",
                "signing_secret",
            ),
        }[name]
        if "enabled" not in body:
            cfg["enabled"] = any(bool(cfg.get(field)) for field in cred_fields)
        if name == "telegram":
            cfg["enabled"] = bool(cfg.get("enabled", True))
        gateway_cfg = self.config.get("gateway") if isinstance(self.config, dict) else {}
        gateway_cfg = (
            json.loads(json.dumps(gateway_cfg))
            if isinstance(gateway_cfg, dict)
            else {}
        )
        channels = gateway_cfg.get("channels")
        channels = dict(channels) if isinstance(channels, dict) else {}
        channels[name] = cfg
        gateway_cfg["channels"] = channels
        try:
            self._persist_section("gateway", gateway_cfg)
        except Exception as exc:
            return 500, {"ok": False, "error": f"could not save gateway config: {exc}"}
        self.gateway.reload(self.config)
        return 200, {
            "ok": True,
            "channel": name,
            "message": f"Saved {name.title()} gateway settings.",
            **self.gateway.status(),
        }

    def _gateway_inbound(
        self,
        channel: str,
        body: Dict[str, Any],
        headers: Any,
        raw_body: Any = b"",
    ) -> Tuple[int, Dict[str, Any]]:
        result = self.gateway.process_inbound(
            channel, body, headers, raw_body=raw_body
        )
        try:
            self._audit(f"gateway inbound {channel} status={result[0]}")
        except Exception:
            pass
        return result

    # -- schedules ---------------------------------------------------------

    def _schedules_list(self) -> Dict[str, Any]:
        return {
            "ok": True,
            "schedules": self.schedules.list(),
            "status": self.schedules.status(),
            "send_channels": self.gateway.status().get("send_channels", []),
        }

    def _schedule_add(self, body: Dict[str, Any]) -> Tuple[int, Dict[str, Any]]:
        prompt = str(body.get("prompt") or "").strip()
        when = str(body.get("when") or "").strip()
        channel = str(body.get("channel") or "").strip().lower() or "local"
        recipient = str(body.get("recipient") or "").strip()
        if channel in ("none", "-"):
            channel = "local"
        if channel != "local":
            info = self.gateway.status()["channels"].get(channel)
            if info is None:
                return 400, {"ok": False, "error": f"unknown channel: {channel}"}
            if not info.get("can_send"):
                return 400, {
                    "ok": False,
                    "error": (
                        f"channel '{channel}' cannot send yet; configure it in "
                        "Settings → Messaging first"
                    ),
                }
        try:
            job = self.schedules.add(
                prompt,
                when,
                channel=channel,
                recipient=recipient,
                source="web",
            )
        except ScheduleError as exc:
            return 400, {"ok": False, "error": str(exc)}
        return 200, {
            "ok": True,
            "schedule": job,
            "message": f"Scheduled {job['id']}.",
            "status": self.schedules.status(),
        }

    def _schedule_action(
        self, job_id: str, action: str, body: Dict[str, Any]
    ) -> Tuple[int, Dict[str, Any]]:
        action = str(action or "").strip().lower()
        try:
            if action in ("pause", "resume"):
                job = self.schedules.update(job_id, action)
                return 200, {
                    "ok": True,
                    "schedule": job,
                    "status": self.schedules.status(),
                }
            if action == "run":
                self.schedules.get_checked(job_id)
                if bool(body.get("wait")):
                    job = self.schedules.execute(job_id)
                    return 200, {
                        "ok": not bool(job.get("last_error")),
                        "schedule": job,
                        "error": job.get("last_error") or "",
                        "status": self.schedules.status(),
                    }
                self.schedules.run_async(job_id)
                return 202, {
                    "ok": True,
                    "queued": True,
                    "id": job_id,
                    "message": f"Running schedule {job_id} now.",
                }
            if action in ("remove", "delete"):
                if not self.schedules.remove(job_id):
                    return 404, {"ok": False, "error": f"schedule not found: {job_id}"}
                return 200, {
                    "ok": True,
                    "removed": job_id,
                    "status": self.schedules.status(),
                }
        except ScheduleError as exc:
            message = str(exc)
            code = 404 if "not found" in message else 400
            return code, {"ok": False, "error": message}
        return 404, {"ok": False, "error": "not found"}

    # -- updates -----------------------------------------------------------

    def _updates_config(self) -> Dict[str, Any]:
        raw = self.config.get("updates") if isinstance(self.config, dict) else None
        raw = raw if isinstance(raw, dict) else {}
        try:
            timeout = max(1.0, min(30.0, float(raw.get("timeout_seconds", 8))))
        except (TypeError, ValueError):
            timeout = 8.0
        return {
            "enabled": bool(raw.get("enabled", True)),
            "repo": str(raw.get("repo") or DEFAULT_UPDATE_REPO),
            "api_url": str(raw.get("api_url") or "").strip(),
            "timeout": timeout,
            "download_dir": _path(raw.get("download_dir"), RUN_DIR / "updates"),
            "check_on_start": bool(raw.get("check_on_start", False)),
        }

    def _downloaded_public(self) -> Optional[Dict[str, Any]]:
        with self._update_lock:
            record = self._update_downloaded
        if not record:
            return None
        return {
            "name": record.get("name", ""),
            "size": int(record.get("size") or 0),
            "sha256": record.get("sha256", ""),
            "digest_verified": bool(record.get("digest_verified")),
            "version": record.get("version", ""),
        }

    def _update_status(self, check: bool = False) -> Tuple[int, Dict[str, Any]]:
        cfg = self._updates_config()
        version = current_version()
        base: Dict[str, Any] = {
            "ok": True,
            "enabled": cfg["enabled"],
            "current": version,
            "repo": cfg["repo"],
        }
        if check:
            if not cfg["enabled"]:
                return 200, {
                    **base,
                    "ok": False,
                    "update_available": False,
                    "latest": "",
                    "error": "updates are disabled",
                    "checked_at": 0,
                    "downloaded": self._downloaded_public(),
                }
            try:
                result = check_for_update(
                    current=version,
                    repo=cfg["repo"],
                    api_url=cfg["api_url"] or None,
                    timeout=cfg["timeout"],
                )
            except Exception as exc:
                result = {
                    "ok": False,
                    "current": version,
                    "latest": "",
                    "update_available": False,
                    "error": str(exc),
                }
            now = time.time()
            with self._update_lock:
                self._update_last_check = dict(result)
                self._update_checked_at = now
        with self._update_lock:
            cached = dict(self._update_last_check)
            checked_at = self._update_checked_at
        payload = dict(base)
        if cached:
            payload.update(cached)
        payload["checked_at"] = checked_at
        payload["downloaded"] = self._downloaded_public()
        return 200, payload

    def _update_download(self) -> Tuple[int, Dict[str, Any]]:
        cfg = self._updates_config()
        if not cfg["enabled"]:
            return 403, {"ok": False, "error": "updates are disabled"}
        version = current_version()
        try:
            result = check_for_update(
                current=version,
                repo=cfg["repo"],
                api_url=cfg["api_url"] or None,
                timeout=cfg["timeout"],
            )
        except Exception as exc:
            return 502, {"ok": False, "error": f"update check failed: {exc}"}
        now = time.time()
        with self._update_lock:
            self._update_last_check = dict(result)
            self._update_checked_at = now
        if not result.get("ok"):
            return 502, {
                "ok": False,
                "error": str(result.get("error") or "update check failed"),
            }
        if not result.get("update_available"):
            return 400, {"ok": False, "error": "GRID is already up to date"}
        asset = result.get("asset")
        if not isinstance(asset, dict) or not asset.get("url"):
            return 404, {
                "ok": False,
                "error": "latest release has no downloadable installer asset",
            }
        try:
            info = download_update(
                asset,
                cfg["download_dir"],
                timeout=max(30.0, cfg["timeout"] * 4),
            )
        except UpdateError as exc:
            return 502, {"ok": False, "error": str(exc)}
        except Exception as exc:
            return 502, {"ok": False, "error": f"update download failed: {exc}"}
        record = {
            "name": info.get("name", ""),
            "size": int(info.get("size") or 0),
            "sha256": info.get("sha256", ""),
            "digest_verified": bool(info.get("digest_verified")),
            "path": info.get("path", ""),
            "version": str(result.get("latest") or ""),
        }
        with self._update_lock:
            self._update_downloaded = record
        return 200, {
            "ok": True,
            "downloaded": self._downloaded_public(),
            "message": f"Downloaded {record['name']}.",
        }

    def _update_install(self) -> Tuple[int, Dict[str, Any]]:
        cfg = self._updates_config()
        if not cfg["enabled"]:
            return 403, {"ok": False, "error": "updates are disabled"}
        with self._update_lock:
            record = dict(self._update_downloaded or {})
        if not record or not record.get("path"):
            return 400, {"ok": False, "error": "download an update first"}
        try:
            target = Path(str(record["path"]))
            if not target.is_file():
                return 400, {"ok": False, "error": "downloaded installer is missing"}
            launch_installer(target)
        except UpdateError as exc:
            return 400, {"ok": False, "error": str(exc)}
        except Exception as exc:
            return 500, {"ok": False, "error": f"could not start installer: {exc}"}
        return 200, {
            "ok": True,
            "started": True,
            "name": record.get("name", ""),
            "message": (
                f"Started {record.get('name') or 'installer'}. Follow the prompts "
                "to finish updating GRID."
            ),
        }

    def _background_update_check(self) -> None:
        try:
            self._update_status(check=True)
        except Exception:
            pass

    def _lan_ip(self) -> str:
        try:
            sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            try:
                sock.connect(("8.8.8.8", 80))
                return sock.getsockname()[0]
            finally:
                sock.close()
        except OSError:
            return "127.0.0.1"

    def _pair_device(
        self,
        body: Dict[str, Any],
        client_ip: str,
    ) -> Tuple[int, Dict[str, Any]]:
        ok, error, status = self.pairing.validate(
            str(body.get("code") or ""),
            client_ip,
        )
        if not ok:
            return status, {"ok": False, "error": error}
        return 200, {
            "ok": True,
            "token": self.token,
            "protocol": PROTOCOL_VERSION,
            "message": "Paired with GRID",
        }

    # -- web client session cookies -------------------------------------

    def _cleanup_web_sessions_locked(self) -> None:
        now = time.time()
        for token, record in list(self._web_sessions.items()):
            if float(record.get("expires_at") or 0) <= now:
                self._web_sessions.pop(token, None)

    def _forwarded_https(self, headers: Any) -> bool:
        """True when the request arrived over HTTPS directly or via a proxy."""
        try:
            proto = str(headers.get("X-Forwarded-Proto") or "").strip().lower()
            if proto.split(",", 1)[0].strip() == "https":
                return True
            forwarded = str(headers.get("Forwarded") or "").lower()
            if "proto=https" in forwarded:
                return True
        except Exception:
            pass
        return False

    def _create_web_session(self, client_ip: str = "") -> Tuple[str, int]:
        token = secrets.token_urlsafe(32)
        expires_in = int(self.web_session_ttl)
        now = time.time()
        with self._web_sessions_lock:
            self._cleanup_web_sessions_locked()
            self._web_sessions[token] = {
                "created_at": now,
                "expires_at": now + expires_in,
                "client": client_ip,
            }
        return token, expires_in

    def _web_session_remaining(self, token: str) -> int:
        token = str(token or "").strip()
        if not token:
            return 0
        with self._web_sessions_lock:
            self._cleanup_web_sessions_locked()
            record = self._web_sessions.get(token)
            if not record:
                return 0
            return max(0, int(float(record["expires_at"]) - time.time()))

    def _web_session_valid(self, token: str) -> bool:
        return self._web_session_remaining(token) > 0

    def _revoke_web_session(self, token: str) -> None:
        token = str(token or "").strip()
        if not token:
            return
        with self._web_sessions_lock:
            self._web_sessions.pop(token, None)

    def _web_login(
        self, body: Dict[str, Any], client_ip: str
    ) -> Tuple[int, Dict[str, Any], str, int]:
        ok, error, status = self.pairing.validate(
            str(body.get("code") or ""),
            client_ip,
        )
        if not ok:
            return status, {"ok": False, "error": error}, "", 0
        token, expires_in = self._create_web_session(client_ip)
        return (
            200,
            {
                "ok": True,
                "protocol": PROTOCOL_VERSION,
                "expires_in": expires_in,
                "message": "Signed in to GRID web",
            },
            token,
            expires_in,
        )

    def _web_cookie(
        self, token: str, max_age: int, secure: bool = False
    ) -> str:
        parts = [
            f"{WEB_SESSION_COOKIE}={token}",
            "Path=/",
            "HttpOnly",
            "SameSite=Strict",
            f"Max-Age={max(0, int(max_age))}",
        ]
        if secure or self.web_cookie_secure:
            parts.append("Secure")
        return "; ".join(parts)

    def _serve_web(self, handler: "BaseHTTPRequestHandler", raw_path: str) -> None:
        if not self.web_dist.is_dir():
            body = (
                "<!doctype html><html><head><title>GRID web</title></head>"
                "<body style='background:#050807;color:#d7ffe8;font-family:sans-serif;"
                "padding:40px'><h1>GRID web client is not built</h1>"
                "<p>Run <code>cd web &amp;&amp; npm install &amp;&amp; npm run build</code> "
                "and reload this page.</p></body></html>"
            ).encode("utf-8")
            handler.send_response(503)
            handler.send_header("Content-Type", "text/html; charset=utf-8")
            handler.send_header("Content-Length", str(len(body)))
            handler.send_header("Cache-Control", "no-store")
            handler.end_headers()
            try:
                handler.wfile.write(body)
            except OSError:
                pass
            return
        parsed = urlparse(raw_path)
        url_path = parsed.path or "/"
        if url_path == "/app":
            url_path = "/"
        elif url_path.startswith("/app/"):
            url_path = url_path[len("/app"):]
        rel = unquote(url_path).lstrip("/")
        base = self.web_dist.resolve()
        target = (base / rel).resolve()
        try:
            target.relative_to(base)
        except ValueError:
            target = base / "index.html"
        if not target.is_file():
            if "." not in Path(rel).name:
                target = base / "index.html"
            else:
                target = None
        if target is None or not target.is_file():
            handler.send_response(404)
            handler.send_header("Content-Type", "text/plain; charset=utf-8")
            handler.send_header("Content-Length", "9")
            handler.end_headers()
            try:
                handler.wfile.write(b"not found")
            except OSError:
                pass
            return
        try:
            data = target.read_bytes()
        except OSError:
            handler.send_response(404)
            handler.end_headers()
            return
        rel_posix = target.relative_to(base).as_posix()
        content_type = mimetypes.guess_type(target.name)[0] or "application/octet-stream"
        if target.suffix == ".js":
            content_type = "text/javascript; charset=utf-8"
        elif target.suffix == ".css":
            content_type = "text/css; charset=utf-8"
        elif target.suffix == ".html":
            content_type = "text/html; charset=utf-8"
        elif target.suffix == ".svg":
            content_type = "image/svg+xml"
        elif target.suffix == ".woff2":
            content_type = "font/woff2"
        elif target.suffix == ".json":
            content_type = "application/json; charset=utf-8"
        elif target.suffix == ".webmanifest":
            content_type = "application/manifest+json; charset=utf-8"
        elif target.suffix == ".glb":
            content_type = "model/gltf-binary"
        handler.send_response(200)
        handler.send_header("Content-Type", content_type)
        handler.send_header("Content-Length", str(len(data)))
        if rel_posix == "sw.js":
            handler.send_header("Cache-Control", "no-cache, no-store, must-revalidate")
            handler.send_header("Service-Worker-Allowed", "/")
        elif rel_posix.startswith("assets/"):
            handler.send_header("Cache-Control", "public, max-age=31536000, immutable")
        else:
            handler.send_header("Cache-Control", "no-cache")
        handler.send_header("X-Content-Type-Options", "nosniff")
        handler.send_header("Referrer-Policy", "no-referrer")
        if target.suffix == ".html":
            handler.send_header(
                "Content-Security-Policy",
                "default-src 'self'; script-src 'self' 'wasm-unsafe-eval'; style-src 'self' 'unsafe-inline'; "
                "img-src 'self' data: blob:; font-src 'self' data:; connect-src 'self'; "
                "media-src 'self' blob:; worker-src 'self' blob:",
            )
        handler.end_headers()
        try:
            handler.wfile.write(data)
        except OSError:
            pass

    def _dna_create(self, body: Dict[str, Any]) -> Tuple[int, Dict[str, Any]]:
        try:
            return 200, {
                "ok": True,
                "room": self.dna.create_room(
                    str(body.get("title") or "DNA room"),
                    turn_budget=self.dna_turn_budget,
                    token_budget=self.dna_token_budget,
                ),
            }
        except DnaError as exc:
            return 400, {"ok": False, "error": str(exc)}

    def _dna_add(
        self,
        room_id: str,
        body: Dict[str, Any],
    ) -> Tuple[int, Dict[str, Any]]:
        try:
            message = self.dna.add_message(
                room_id,
                str(body.get("sender") or "user"),
                str(body.get("kind") or "chat"),
                str(body.get("content") or ""),
                body.get("meta") if isinstance(body.get("meta"), dict) else {},
            )
            return 200, {"ok": True, "message": message}
        except DnaNotFound as exc:
            return 404, {"ok": False, "error": str(exc)}
        except DnaError as exc:
            return 400, {"ok": False, "error": str(exc)}

    def _dna_status(
        self,
        room_id: str,
        body: Dict[str, Any],
    ) -> Tuple[int, Dict[str, Any]]:
        try:
            room = self.dna.set_status(
                room_id,
                str(body.get("status") or ""),
                body.get("generation") if "generation" in body else None,
            )
            return 200, {"ok": True, "room": room}
        except DnaNotFound as exc:
            return 404, {"ok": False, "error": str(exc)}
        except DnaError as exc:
            return 400, {"ok": False, "error": str(exc)}

    def _dna_ask(
        self,
        room_id: str,
        body: Dict[str, Any],
    ) -> Tuple[int, Dict[str, Any]]:
        prompt = str(body.get("prompt") or "").strip()
        if not prompt:
            return 400, {"ok": False, "error": "prompt is required"}
        if len(prompt) > 8_000:
            return 400, {"ok": False, "error": "prompt is too large"}
        try:
            self.dna.get_room(room_id, 0)
        except DnaNotFound as exc:
            return 404, {"ok": False, "error": str(exc)}
        except DnaError as exc:
            return 400, {"ok": False, "error": str(exc)}
        with self._dna_ask_lock:
            if room_id in self._dna_asks:
                return 409, {"ok": False, "error": "GRID is already replying in this room"}
            try:
                self.dna.consume_budget(
                    room_id,
                    turns=1,
                    tokens=self._estimate_tokens(prompt, 2000),
                )
            except DnaBudgetExceeded as exc:
                return 429, {"ok": False, "error": str(exc)}
            try:
                self.dna.add_message(room_id, "user", "chat", prompt)
                self.dna.set_status(room_id, "thinking")
            except (DnaError, DnaNotFound) as exc:
                return 400, {"ok": False, "error": str(exc)}
            stop_event = self._dna_stop_event(room_id, reset=True)
            self._dna_asks.add(room_id)
        threading.Thread(
            target=self._dna_ask_worker,
            args=(room_id, stop_event),
            name=f"grid-dna-{room_id}",
            daemon=True,
        ).start()
        return 202, {"ok": True, "status": "thinking"}

    def _dna_ask_worker(
        self,
        room_id: str,
        stop_event: Optional[threading.Event] = None,
    ) -> None:
        try:
            if stop_event is not None and stop_event.is_set():
                self.dna.add_message(
                    room_id, "system", "status", "Stopped before GRID replied."
                )
                return
            _room, messages = self.dna.get_room(room_id, 0)
            conversation = [
                message
                for message in messages
                if message.get("kind") in ("chat", "question", "answer")
            ][-12:]
            lines = "\n".join(
                f"{str(message.get('sender') or '?').upper()}: "
                f"{message.get('content') or ''}"
                for message in conversation
            )
            system = (
                "You are GRID in a DNA room with OpenCode and the user. "
                "Reply briefly (2-4 sentences), plain text only, no Markdown, "
                "and do not call tools. The room is for supervised evolution; "
                "do not claim you changed files."
            )
            backend = getattr(self.orchestrator, "backend", None)
            if backend is None or not hasattr(backend, "chat"):
                raise RuntimeError("no chat backend is active")
            with self._dna_chat_lock:
                if self.run_lock is None:
                    reply = backend.chat(
                        [
                            {"role": "system", "content": system},
                            {
                                "role": "user",
                                "content": (
                                    f"Room conversation:\n{lines}\n\n"
                                    "Reply as GRID to the latest USER message."
                                ),
                            },
                        ],
                        temperature=0.3,
                    )
                else:
                    with self.run_lock:
                        reply = backend.chat(
                            [
                                {"role": "system", "content": system},
                                {
                                    "role": "user",
                                    "content": (
                                        f"Room conversation:\n{lines}\n\n"
                                        "Reply as GRID to the latest USER message."
                                    ),
                                },
                            ],
                            temperature=0.3,
                        )
            reply = str(reply or "").strip()
            if stop_event is not None and stop_event.is_set():
                self.dna.add_message(
                    room_id,
                    "system",
                    "status",
                    "Stopped; GRID's reply was discarded.",
                )
                return
            cleaner = getattr(self.runtime, "strip_markdown", None)
            if callable(cleaner):
                reply = cleaner(reply)
            if not reply:
                reply = "(GRID returned no text.)"
            self.dna.add_message(room_id, "grid", "answer", reply)
        except Exception as exc:
            try:
                self.dna.add_message(
                    room_id,
                    "system",
                    "status",
                    f"GRID reply failed: {exc}",
                )
            except Exception:
                pass
        finally:
            with self._dna_ask_lock:
                self._dna_asks.discard(room_id)
            self._set_idle_if_free(room_id)

    @staticmethod
    def _should_wake_opencode(message: Dict[str, Any]) -> bool:
        if message.get("sender") != "user":
            return False
        if message.get("kind") not in ("chat", "question"):
            return False
        return bool(
            re.search(
                r"@?opencode\b",
                str(message.get("content") or ""),
                re.IGNORECASE,
            )
        )

    def _on_dna_message(self, room_id: str, message: Dict[str, Any]) -> None:
        if not self.dna_wake_enabled:
            return
        if not self._should_wake_opencode(message):
            return
        meta = message.get("meta") or {}
        if isinstance(meta, dict) and meta.get("proposal_request"):
            return
        text = str(message.get("content") or "")
        if re.search(r"\bpropose\b", text, re.IGNORECASE) and re.search(
            r"\bskill\b", text, re.IGNORECASE
        ):
            code, payload = self._dna_propose(
                room_id,
                {"request": text},
                post_user=False,
            )
            if code not in (200, 202):
                try:
                    self.dna.add_message(
                        room_id,
                        "system",
                        "status",
                        str(payload.get("error") or "could not start proposal"),
                    )
                except Exception:
                    pass
            return
        self._wake_opencode(room_id)

    def _wake_opencode(self, room_id: str, prompt: str = "") -> bool:
        if not prompt:
            try:
                _room, messages = self.dna.get_room(room_id, 0)
            except Exception:
                return False
            latest = next(
                (
                    message
                    for message in reversed(messages)
                    if message.get("sender") in ("user", "grid")
                    and message.get("kind") in ("chat", "question")
                ),
                None,
            )
            prompt = str((latest or {}).get("content") or "").strip()
        prompt = prompt.strip()
        if not prompt:
            return False
        now = time.time()
        with self._dna_wake_lock:
            if room_id in self._dna_wake_rooms:
                return False
            last = self._dna_wake_last.get(room_id, 0)
            if now - last < DNA_WAKE_COOLDOWN_SECONDS:
                return False
            times = [
                value
                for value in self._dna_wake_times.get(room_id, [])
                if now - value < 3600
            ]
            if len(times) >= DNA_WAKE_PER_HOUR:
                self._dna_wake_times[room_id] = times
                try:
                    self.dna.add_message(
                        room_id,
                        "system",
                        "status",
                        "OpenCode wake limit reached for this hour.",
                    )
                except Exception:
                    pass
                return False
            try:
                self.dna.consume_budget(
                    room_id,
                    turns=1,
                    tokens=self._estimate_tokens(prompt, 1200),
                )
            except DnaBudgetExceeded as exc:
                try:
                    self.dna.add_message(
                        room_id,
                        "system",
                        "status",
                        f"OpenCode wake blocked: {exc}",
                    )
                except Exception:
                    pass
                return False
            times.append(now)
            self._dna_wake_times[room_id] = times
            self._dna_wake_last[room_id] = now
            self._dna_wake_rooms.add(room_id)
            stop_event = self._dna_stop_event(room_id, reset=True)
        try:
            self.dna.set_status(room_id, "thinking")
        except Exception:
            pass
        threading.Thread(
            target=self._opencode_wake_worker,
            args=(room_id, prompt, stop_event),
            name=f"grid-dna-opencode-{room_id}",
            daemon=True,
        ).start()
        return True

    def _opencode_command(
        self,
        room_id: str,
        prompt: str,
        builder: bool = False,
    ) -> List[str]:
        binary = shutil.which(OPENCODE_BIN) or OPENCODE_BIN
        args = [
            "run",
            "--agent",
            "dna-builder" if builder else "dna",
            "--archived",
            "--title",
            f"DNA {room_id}",
        ]
        if self.dna_opencode_model:
            args.extend(["--model", self.dna_opencode_model])
        args.extend(["--format", "json", prompt])
        return [binary, *args]

    @staticmethod
    def _parse_opencode_reply(output: str) -> str:
        texts: List[str] = []
        for line in str(output or "").splitlines():
            line = line.strip()
            if not line.startswith("{"):
                continue
            try:
                event = json.loads(line)
            except json.JSONDecodeError:
                continue
            if not isinstance(event, dict) or event.get("type") != "text":
                continue
            part = event.get("part") or {}
            if isinstance(part, dict) and part.get("text"):
                texts.append(str(part["text"]))
        return "".join(texts).strip()

    @staticmethod
    def _opencode_error(output: str) -> str:
        for line in str(output or "").splitlines():
            line = line.strip()
            if not line.startswith("{"):
                continue
            try:
                event = json.loads(line)
            except json.JSONDecodeError:
                continue
            if not isinstance(event, dict) or event.get("type") != "error":
                continue
            error = event.get("error") or {}
            if isinstance(error, dict):
                return str(
                    error.get("message")
                    or error.get("type")
                    or "OpenCode error"
                )
            return str(error)
        return ""

    def _set_idle_if_free(self, room_id: str) -> None:
        with self._dna_ask_lock:
            grid_busy = room_id in self._dna_asks
        with self._dna_wake_lock:
            opencode_busy = room_id in self._dna_wake_rooms
        with self._dna_proposal_lock:
            proposal_busy = room_id in self._dna_proposals
        if not grid_busy and not opencode_busy and not proposal_busy:
            try:
                room, _messages = self.dna.get_room(room_id, 0)
                if room.get("archived"):
                    return
                self.dna.set_status(room_id, "idle")
            except Exception:
                pass
            with self._dna_stop_lock:
                self._dna_stops.pop(room_id, None)

    def _dna_room_busy(self, room_id: str) -> bool:
        with self._dna_ask_lock:
            if room_id in self._dna_asks:
                return True
        with self._dna_wake_lock:
            if room_id in self._dna_wake_rooms:
                return True
        with self._dna_proposal_lock:
            if room_id in self._dna_proposals:
                return True
        return False

    def _dna_stop_event(self, room_id: str, reset: bool = False) -> threading.Event:
        with self._dna_stop_lock:
            event = self._dna_stops.get(room_id)
            if event is None or reset:
                event = threading.Event()
                self._dna_stops[room_id] = event
            return event

    def _dna_stop(self, room_id: str) -> Tuple[int, Dict[str, Any]]:
        try:
            self.dna.get_room(room_id, 0)
        except DnaNotFound as exc:
            return 404, {"ok": False, "error": str(exc)}
        except DnaError as exc:
            return 400, {"ok": False, "error": str(exc)}
        if not self._dna_room_busy(room_id):
            return 200, {"ok": True, "status": "idle"}
        event = self._dna_stop_event(room_id)
        already = event.is_set()
        event.set()
        try:
            self.dna.set_status(room_id, "stopping")
            if not already:
                self.dna.add_message(
                    room_id,
                    "system",
                    "status",
                    "Stop requested; waiting for the current turn to finish.",
                )
        except Exception:
            pass
        return 202, {"ok": True, "status": "stopping"}

    def _dna_archive(
        self,
        room_id: str,
        archived: bool,
    ) -> Tuple[int, Dict[str, Any]]:
        try:
            if self._dna_room_busy(room_id):
                return 409, {
                    "ok": False,
                    "error": "room is busy; stop it first",
                }
            room = self.dna.archive_room(room_id, archived)
            return 200, {"ok": True, "room": room}
        except DnaNotFound as exc:
            return 404, {"ok": False, "error": str(exc)}
        except DnaError as exc:
            return 400, {"ok": False, "error": str(exc)}

    def _dna_delete(self, room_id: str) -> Tuple[int, Dict[str, Any]]:
        try:
            if self._dna_room_busy(room_id):
                return 409, {
                    "ok": False,
                    "error": "room is busy; stop it first",
                }
            self.dna.delete_room(room_id)
            return 200, {"ok": True, "status": "deleted"}
        except DnaNotFound as exc:
            return 404, {"ok": False, "error": str(exc)}
        except DnaError as exc:
            return 400, {"ok": False, "error": str(exc)}

    @staticmethod
    def _estimate_tokens(*texts: Any) -> int:
        size = sum(len(str(text or "")) for text in texts)
        return max(1, size // 4)

    def _dna_drafts_list(self) -> Tuple[int, Dict[str, Any]]:
        from grid_core.dna_drafts import list_drafts

        drafts = list_drafts(dna_root=self.dna.root, config=self.config)
        return 200, {"ok": True, "drafts": drafts}

    def _dna_draft_detail(self, draft_id: str) -> Tuple[int, Dict[str, Any]]:
        from grid_core.dna_drafts import drafts_root, get_draft

        draft = get_draft(draft_id, dna_root=self.dna.root, config=self.config)
        if draft is None:
            return 404, {"ok": False, "error": "draft not found"}
        preview = ""
        try:
            skill_file = Path(drafts_root(self.dna.root, self.config)) / draft_id / draft["name"] / "SKILL.md"
            preview = skill_file.read_text(encoding="utf-8")[:12_000]
        except Exception:
            preview = ""
        return 200, {"ok": True, "draft": draft, "skill_md": preview}

    def _dna_draft_decision(
        self, draft_id: str, decision: str, body: Dict[str, Any]
    ) -> Tuple[int, Dict[str, Any]]:
        from grid_core.dna_drafts import approve_draft, reject_draft

        if decision == "reject":
            result = reject_draft(
                draft_id,
                str(body.get("notes") or "").strip(),
                dna_root=self.dna.root,
                config=self.config,
            )
            return (200 if result.get("ok") else 400), result
        tools = getattr(self.runtime, "Tools", None)
        result = approve_draft(
            draft_id,
            tools,
            approver=str(body.get("approver") or "user"),
            dna_root=self.dna.root,
            config=self.config,
        )
        return (200 if result.get("ok") else 400), result

    def _dna_generations(self) -> List[Dict[str, Any]]:
        rows: List[Dict[str, Any]] = []
        root = HERE / "refs" / "dna" / "generations"
        if not root.exists():
            return rows
        for path in root.glob("*/genome.json"):
            try:
                genome = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                continue
            if not isinstance(genome, dict):
                continue
            skill = genome.get("skill") or {}
            tests = genome.get("tests") or {}
            verification = genome.get("verification") or {}
            rows.append(
                {
                    "generation": genome.get("generation"),
                    "name": skill.get("name"),
                    "kind": skill.get("kind"),
                    "created_at": genome.get("created_at"),
                    "approver": genome.get("approver"),
                    "proposal_id": genome.get("proposal_id"),
                    "room_id": genome.get("room_id"),
                    "verification_ok": bool(verification.get("ok")),
                    "tests_ok": bool(tests.get("ok")),
                    "rolled_back": bool(genome.get("rolled_back")),
                    "parent": genome.get("parent", ""),
                    "path": str(path),
                }
            )
        rows.sort(key=lambda row: int(row.get("generation") or 0), reverse=True)
        return rows

    def _dna_diff(self, proposal_id: str) -> Tuple[int, Dict[str, Any]]:
        try:
            proposal = load_proposal(proposal_id)
        except Exception as exc:
            return 404, {"ok": False, "error": str(exc)}
        report = proposal.get("report") or {}
        if not isinstance(report, dict) or not report.get("ok"):
            return 400, {"ok": False, "error": "proposal has no valid report"}
        name = str(report.get("name") or "")
        package_root = Path(str(report.get("package_root") or ""))
        staging = proposal_dir(proposal_id)
        skills_root = HERE / "skills"
        files = report.get("files") or {}
        entries: List[Dict[str, Any]] = []
        total = 0
        for key in sorted(files):
            key = str(key)
            if key.startswith(f"{name}/"):
                rel = key.split("/", 1)[1]
                staged_path = package_root / rel
                applied_path = skills_root / name / rel
            elif key.startswith("../"):
                rel = key.split("/", 1)[1]
                staged_path = staging / rel
                applied_path = skills_root / rel
            else:
                continue
            try:
                new_text = staged_path.read_text(encoding="utf-8")
            except OSError:
                continue
            try:
                old_text = applied_path.read_text(encoding="utf-8")
            except OSError:
                old_text = ""
            diff = list(
                difflib.unified_diff(
                    old_text.splitlines(),
                    new_text.splitlines(),
                    fromfile=str(applied_path) if old_text else "/dev/null",
                    tofile=str(staged_path),
                    lineterm="",
                )
            )
            text = "\n".join(diff)
            total += len(text)
            if total > 240_000:
                entries.append(
                    {
                        "path": key,
                        "new": not bool(old_text),
                        "diff": "(diff truncated; package is large)",
                    }
                )
                break
            entries.append(
                {
                    "path": key,
                    "new": not bool(old_text),
                    "diff": text or "(no changes)",
                }
            )
        return 200, {
            "ok": True,
            "proposal_id": proposal_id,
            "name": name,
            "files": entries,
        }

    def _dna_events(self, handler, room_id: str, after: int) -> None:
        try:
            room, messages = self.dna.get_room(room_id, after)
        except DnaNotFound as exc:
            self._json(handler, 404, {"ok": False, "error": str(exc)})
            return
        except DnaError as exc:
            self._json(handler, 400, {"ok": False, "error": str(exc)})
            return
        handler.close_connection = True
        handler.send_response(200)
        handler.send_header("Content-Type", "text/event-stream; charset=utf-8")
        handler.send_header("Cache-Control", "no-cache")
        handler.send_header("Connection", "close")
        handler.send_header("X-Accel-Buffering", "no")
        handler.end_headers()
        pending: "queue.Queue" = queue.Queue()

        def on_message(rid: str, message: Dict[str, Any]) -> None:
            if rid == room_id:
                pending.put(("message", message))

        def on_room(rid: str, value: Dict[str, Any]) -> None:
            if rid == room_id:
                pending.put(("room", value))

        self.dna.add_listener(on_message)
        self.dna.add_room_listener(on_room)
        try:
            self._sse_send(handler, "room", json.dumps({"room": room}))
            for message in messages:
                self._sse_send(handler, "message", json.dumps(message))
            last_ping = time.time()
            while not self.shutdown_event.is_set():
                try:
                    kind, payload = pending.get(timeout=5)
                except queue.Empty:
                    if time.time() - last_ping >= 15:
                        handler.wfile.write(b": ping\n\n")
                        handler.wfile.flush()
                        last_ping = time.time()
                    continue
                self._sse_send(
                    handler,
                    kind,
                    json.dumps(payload, ensure_ascii=False),
                )
        except (BrokenPipeError, ConnectionResetError, OSError):
            pass
        finally:
            self.dna.remove_listener(on_message)
            self.dna.remove_room_listener(on_room)

    @staticmethod
    def _sse_send(handler, event: str, data: str) -> None:
        raw = f"event: {event}\ndata: {data}\n\n".encode("utf-8")
        handler.wfile.write(raw)
        handler.wfile.flush()

    @staticmethod
    def _extract_propose(reply: str) -> str:
        match = re.search(r"(?im)\bPROPOSE:\s*([^\n]+)", str(reply or ""))
        return match.group(1).strip()[:1000] if match else ""

    @staticmethod
    def _gap_proposal_request(gap, proposal: str = "") -> str:
        meta = (gap or {}).get("meta") or {}
        fields = (
            ("Task", meta.get("task") or meta.get("trigger") or ""),
            ("Expected", meta.get("expected") or ""),
            ("Actual", meta.get("actual") or meta.get("evidence") or ""),
            ("Tool/command", meta.get("tool") or ""),
            ("Attempts", meta.get("attempts") or ""),
            ("Evidence", meta.get("evidence") or ""),
            (
                "Suggested help",
                meta.get("suggested_help") or meta.get("request") or "",
            ),
        )
        lines = ["Build a small skill to close this capability gap."]
        for label, value in fields:
            if value:
                lines.append(f"{label}: {value}")
        if proposal:
            lines.append(f"OpenCode's proposed skill: {proposal}")
        lines.append(
            "Keep the package small and testable. For a tool, include a "
            "passing test. Do not touch GRID core."
        )
        return "\n".join(lines)[:4000]

    def _run_opencode(
        self,
        command: List[str],
        timeout: int,
        stop_event: Optional[threading.Event] = None,
    ) -> subprocess.CompletedProcess:
        process = subprocess.Popen(
            command,
            cwd=str(HERE),
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        deadline = time.time() + max(1, int(timeout))
        try:
            while process.poll() is None:
                if stop_event is not None and stop_event.is_set():
                    process.terminate()
                    try:
                        process.wait(timeout=3)
                    except subprocess.TimeoutExpired:
                        process.kill()
                    raise DnaError("stopped")
                if time.time() > deadline:
                    process.terminate()
                    try:
                        process.wait(timeout=3)
                    except subprocess.TimeoutExpired:
                        process.kill()
                    raise subprocess.TimeoutExpired(command, timeout)
                time.sleep(0.2)
            stdout, stderr = process.communicate()
            return subprocess.CompletedProcess(
                command,
                process.returncode,
                stdout,
                stderr,
            )
        finally:
            if process.poll() is None:
                try:
                    process.kill()
                except Exception:
                    pass

    def _opencode_wake_worker(
        self,
        room_id: str,
        prompt: str = "",
        stop_event: Optional[threading.Event] = None,
    ) -> None:
        try:
            if stop_event is not None and stop_event.is_set():
                self.dna.add_message(
                    room_id, "system", "status", "Stopped before OpenCode started."
                )
                return
            _room, messages = self.dna.get_room(room_id, 0)
            if not prompt:
                latest = next(
                    (
                        message
                        for message in reversed(messages)
                        if message.get("sender") in ("user", "grid")
                        and message.get("kind") in ("chat", "question")
                    ),
                    None,
                )
                prompt = str((latest or {}).get("content") or "").strip()
            prompt = prompt.strip()
            if not prompt:
                raise RuntimeError("no room message to answer")
            completed = self._run_opencode(
                self._opencode_command(room_id, prompt),
                DNA_WAKE_TIMEOUT_SECONDS,
                stop_event,
            )
            if completed.returncode != 0:
                detail = (completed.stderr or completed.stdout or "").strip()[-600:]
                raise RuntimeError(detail or f"opencode exited {completed.returncode}")
            reply = self._parse_opencode_reply(completed.stdout)
            if not reply:
                error_text = self._opencode_error(completed.stdout)
                raise RuntimeError(error_text or "OpenCode returned no text")
            if stop_event is not None and stop_event.is_set():
                self.dna.add_message(
                    room_id,
                    "system",
                    "status",
                    "Stopped; OpenCode's reply was discarded.",
                )
                return
            cleaner = getattr(self.runtime, "strip_markdown", None)
            if callable(cleaner):
                reply = cleaner(reply)
            self.dna.add_message(room_id, "opencode", "answer", reply)
            proposal_text = self._extract_propose(reply)
            if proposal_text:
                gap = next(
                    (
                        message
                        for message in reversed(messages)
                        if message.get("kind") == "gap"
                    ),
                    None,
                )
                meta = (gap or {}).get("meta") or {}
                if gap and not meta.get("complete", False):
                    self.dna.add_message(
                        room_id,
                        "system",
                        "status",
                        "OpenCode proposed a skill from an incomplete gap; "
                        "ignored. Complete the gap report first.",
                    )
                else:
                    detailed = (
                        self._gap_proposal_request(gap, proposal_text)
                        if gap
                        else proposal_text
                    )
                    if gap:
                        self.dna.add_message(
                            room_id,
                            "grid",
                            "request",
                            "PROPOSAL REQUEST\n" + detailed[:4000],
                            {
                                "correlation": meta.get("correlation", ""),
                                "source": "gap",
                            },
                        )
                    code, payload = self._dna_propose(
                        room_id, {"request": detailed}, post_user=False
                    )
                    if code not in (200, 202):
                        self.dna.add_message(
                            room_id,
                            "system",
                            "status",
                            "OpenCode proposed a skill, but GRID could not "
                            "start it: "
                            + str(payload.get("error") or "unknown error"),
                        )
        except Exception as exc:
            try:
                if stop_event is not None and stop_event.is_set():
                    self.dna.add_message(
                        room_id,
                        "system",
                        "status",
                        "OpenCode wake stopped.",
                    )
                else:
                    self.dna.add_message(
                        room_id,
                        "system",
                        "status",
                        f"OpenCode wake failed: {exc}",
                    )
            except Exception:
                pass
        finally:
            with self._dna_wake_lock:
                self._dna_wake_rooms.discard(room_id)
            self._set_idle_if_free(room_id)

    def _dna_gap(
        self,
        room_id: str,
        body: Dict[str, Any],
    ) -> Tuple[int, Dict[str, Any]]:
        task = str(body.get("task") or body.get("trigger") or "").strip()[:500]
        expected = str(body.get("expected") or "").strip()[:2000]
        actual = str(
            body.get("actual") or body.get("evidence") or ""
        ).strip()[:4000]
        tool = str(body.get("tool") or "").strip()[:300]
        evidence = str(body.get("evidence") or actual).strip()[:4000]
        suggested = str(
            body.get("suggested_help") or body.get("request") or ""
        ).strip()[:2000]
        try:
            attempts = max(0, int(body.get("attempts") or 0))
        except (TypeError, ValueError):
            attempts = 0
        auto = bool(body.get("auto", False))
        wake = bool(body.get("wake", True))
        if not task:
            return 400, {
                "ok": False,
                "error": "task is required",
            }
        if auto and not self.dna_auto_gaps:
            return 200, {"ok": True, "skipped": "dna.auto_gaps is disabled"}
        try:
            self.dna.get_room(room_id, 0)
        except DnaNotFound as exc:
            return 404, {"ok": False, "error": str(exc)}
        except DnaError as exc:
            return 400, {"ok": False, "error": str(exc)}

        missing = [
            label
            for label, value in (
                ("expected", expected),
                ("actual", actual),
                ("suggested help", suggested),
            )
            if not value
        ]
        complete = not missing

        now = time.time()
        key = hashlib.sha256(
            f"{room_id}\n{task}\n{expected}\n{actual}\n{tool}\n"
            f"{attempts}\n{evidence}\n{suggested}".lower().encode("utf-8")
        ).hexdigest()[:16]
        with self._dna_gap_lock:
            last = self._dna_gap_keys.get(key, 0)
            if now - last < self.dna_gap_cooldown:
                return 200, {
                    "ok": True,
                    "skipped": "duplicate gap within cooldown",
                    "correlation": key,
                }
            hourly = [
                value
                for value in self._dna_gap_times.get(room_id, [])
                if now - value < 3600
            ]
            if len(hourly) >= self.dna_gap_per_hour:
                self._dna_gap_times[room_id] = hourly
                return 200, {
                    "ok": True,
                    "skipped": "hourly gap budget reached",
                }
            daily = [
                value
                for value in self._dna_gap_day.get(room_id, [])
                if now - value < 86400
            ]
            if self.dna_gap_per_day and len(daily) >= self.dna_gap_per_day:
                self._dna_gap_day[room_id] = daily
                return 200, {
                    "ok": True,
                    "skipped": "daily gap budget reached",
                }
            hourly.append(now)
            daily.append(now)
            self._dna_gap_times[room_id] = hourly
            self._dna_gap_day[room_id] = daily
            self._dna_gap_keys[key] = now

        content = (
            f"CAPABILITY GAP\n"
            f"Task: {task}\n"
            f"Expected: {expected or '(missing)'}\n"
            f"Actual: {actual or '(missing)'}\n"
            f"Tool/command: {tool or '(not supplied)'}\n"
            f"Attempts: {attempts or '(not supplied)'}\n"
            f"Evidence: {evidence or '(missing)'}\n"
            f"Suggested help: {suggested or '(missing)'}"
        )
        message = self.dna.add_message(
            room_id,
            "grid",
            "gap",
            content,
            {
                "task": task,
                "expected": expected,
                "actual": actual,
                "tool": tool,
                "attempts": attempts,
                "evidence": evidence,
                "suggested_help": suggested,
                "complete": complete,
                "correlation": key,
                "auto": auto,
            },
        )
        draft_info = None
        if self.dna_auto_draft and complete:
            try:
                from grid_core.dna_drafts import maybe_draft_from_gaps

                draft = maybe_draft_from_gaps(
                    self.dna,
                    room_id,
                    message,
                    threshold=self.dna_draft_threshold,
                    config=self.config,
                )
                if draft and draft.get("status") == "pending_review":
                    draft_info = {
                        "id": draft.get("id"),
                        "name": draft.get("name"),
                        "status": draft.get("status"),
                    }
                    if draft.get("id") not in self._dna_notified_drafts:
                        self._dna_notified_drafts.add(draft["id"])
                        self.dna.add_message(
                            room_id,
                            "grid",
                            "status",
                            f"Auto-drafted DNA proposal {draft['id']} ({draft['name']}) "
                            "from repeated gaps — review and approve before adoption.",
                            {"draft_id": draft["id"], "draft_name": draft["name"]},
                        )
            except Exception:
                draft_info = None
        woke = False
        if wake and self.dna_wake_enabled:
            if complete:
                prompt = (
                    "CAPABILITY GAP | "
                    f"Task: {task} | Expected: {expected} | "
                    f"Actual: {actual} | "
                    f"Tool/command: {tool or '(not supplied)'} | "
                    f"Attempts: {attempts or '(not supplied)'} | "
                    f"Evidence: {evidence or '(missing)'} | "
                    f"Suggested help: {suggested} | "
                    "This is the structured gap report. Diagnose it now. "
                    "Do not ask for fields that are present. If an existing "
                    "tool or skill covers it, say which. If a new skill is "
                    "needed, include exactly one line: "
                    "PROPOSE: <short skill request>"
                )
            else:
                prompt = (
                    "CAPABILITY GAP (incomplete) | "
                    f"Task: {task} | "
                    f"Missing fields: {', '.join(missing)} | "
                    "This is an incomplete gap report. Ask for only the "
                    "missing fields. Do not propose a skill until the report "
                    "includes task, expected result, actual result and "
                    "suggested help."
                )
            woke = self._wake_opencode(room_id, prompt)
        if draft_info:
            return 202 if woke else 200, {
                "ok": True,
                "message_id": message.get("id"),
                "correlation": key,
                "complete": complete,
                "woke": woke,
                "draft": draft_info,
            }
        return 202 if woke else 200, {
            "ok": True,
            "message_id": message.get("id"),
            "correlation": key,
            "complete": complete,
            "woke": woke,
        }

    def _dna_propose(
        self,
        room_id: str,
        body: Dict[str, Any],
        post_user: bool = True,
    ) -> Tuple[int, Dict[str, Any]]:
        request = str(body.get("request") or "").strip()
        if not request:
            return 400, {"ok": False, "error": "request is required"}
        if len(request) > 4_000:
            return 400, {"ok": False, "error": "request is too large"}
        try:
            self.dna.get_room(room_id, 0)
        except DnaNotFound as exc:
            return 404, {"ok": False, "error": str(exc)}
        except DnaError as exc:
            return 400, {"ok": False, "error": str(exc)}

        now = time.time()
        with self._dna_proposal_lock:
            if room_id in self._dna_proposals:
                return 409, {"ok": False, "error": "a proposal is already building in this room"}
            times = [
                value
                for value in self._dna_proposal_times.get(room_id, [])
                if now - value < 3600
            ]
            if len(times) >= DNA_PROPOSAL_PER_HOUR:
                return 429, {
                    "ok": False,
                    "error": "Level 2 proposal limit reached for this hour",
                }
            try:
                self.dna.consume_budget(
                    room_id,
                    turns=1,
                    tokens=self._estimate_tokens(request, 3000),
                )
            except DnaBudgetExceeded as exc:
                return 429, {"ok": False, "error": str(exc)}
            proposal_id = "prop-" + uuid.uuid4().hex[:12]
            staging = proposal_dir(proposal_id)
            staging.mkdir(parents=True, exist_ok=True)
            (staging / "REQUEST.md").write_text(
                f"# DNA Level 2 request\n\n{request}\n",
                encoding="utf-8",
            )
            save_proposal(
                {
                    "id": proposal_id,
                    "room_id": room_id,
                    "request": request,
                    "created_at": datetime.now().isoformat(timespec="seconds"),
                    "status": "building",
                    "report": None,
                }
            )
            times.append(now)
            self._dna_proposal_times[room_id] = times
            self._dna_proposals.add(room_id)
            stop_event = self._dna_stop_event(room_id, reset=True)

        if post_user:
            try:
                self.dna.add_message(
                    room_id,
                    "user",
                    "chat",
                    request,
                    {"proposal_request": proposal_id},
                )
            except Exception:
                pass
        try:
            self.dna.set_status(room_id, "proposing")
        except Exception:
            pass
        threading.Thread(
            target=self._dna_propose_worker,
            args=(room_id, proposal_id, request, stop_event),
            name=f"grid-dna-proposal-{proposal_id}",
            daemon=True,
        ).start()
        return 202, {
            "ok": True,
            "proposal_id": proposal_id,
            "status": "proposing",
        }

    def _dna_propose_worker(
        self,
        room_id: str,
        proposal_id: str,
        request: str,
        stop_event: Optional[threading.Event] = None,
    ) -> None:
        try:
            if stop_event is not None and stop_event.is_set():
                raise DnaError("stopped")
            staging = proposal_dir(proposal_id)
            base_prompt = (
                "Build a Level 2 GRID skill package in this staging directory:\n"
                f"{staging}\n\n"
                f"User request:\n{request}\n\n"
                "Create <name>/SKILL.md and <name>/manifest.json. Use "
                "kind=procedure unless executable code is required. For a tool, "
                "also create <name>.py with def run(input: str) -> str and "
                "<name>/tests/test_skill.py with a passing test. Tool names must "
                "use underscores; procedure names may use hyphens. Write only "
                "inside staging, do not touch GRID core, and do not run shell "
                "commands. Reply with the name and kind."
            )
            report = {"ok": False, "errors": ["builder did not run"]}
            attempts = 2
            for attempt in range(attempts):
                prompt = base_prompt
                if attempt:
                    errors = "; ".join(report.get("errors") or [])[:900]
                    tests = report.get("tests") or {}
                    output = str(tests.get("output") or "")[-1800:]
                    prompt = (
                        f"The package in {staging} failed GRID validation.\n"
                        f"Errors:\n{errors}\n\n"
                        f"Test output:\n{output}\n\n"
                        "Fix the existing files in place. Keep the same skill "
                        "name and kind. Make the tests correct and passing; do "
                        "not weaken them. Write only inside staging and do not "
                        "touch GRID core. Reply briefly."
                    )
                command = self._opencode_command(room_id, prompt, builder=True)
                completed = self._run_opencode(
                    command,
                    DNA_PROPOSAL_TIMEOUT_SECONDS,
                    stop_event,
                )
                if stop_event is not None and stop_event.is_set():
                    raise DnaError("stopped")
                if completed.returncode != 0:
                    detail = (
                        completed.stderr or completed.stdout or ""
                    ).strip()[-800:]
                    raise RuntimeError(
                        detail or f"opencode exited {completed.returncode}"
                    )
                error_text = self._opencode_error(completed.stdout)
                if error_text:
                    raise RuntimeError(error_text)
                report = validate_package(staging)
                report["attempts"] = attempt + 1
                if report.get("ok"):
                    break
                if attempt + 1 < attempts:
                    errors = "; ".join(report.get("errors") or [])[:500]
                    self.dna.add_message(
                        room_id,
                        "system",
                        "status",
                        "Level 2 validation failed; asking OpenCode to repair: "
                        + (errors or "unknown error"),
                    )

            proposal = load_proposal(proposal_id)
            proposal["report"] = report
            proposal["validated_at"] = datetime.now().isoformat(timespec="seconds")
            if not report.get("ok"):
                proposal["status"] = "invalid"
                save_proposal(proposal)
                errors = "; ".join(report.get("errors") or [])[:900]
                self.dna.add_message(
                    room_id,
                    "system",
                    "status",
                    f"Level 2 proposal invalid: {errors}",
                )
                self.dna.set_status(room_id, "idle")
                return
            proposal["status"] = "proposed"
            save_proposal(proposal)
            tests = report.get("tests") or {}
            files = report.get("files") or {}
            file_list = sorted(str(path) for path in files)
            preview = ""
            package_root = report.get("package_root")
            if package_root:
                try:
                    preview = (
                        Path(package_root) / "SKILL.md"
                    ).read_text(encoding="utf-8")[:2500]
                except Exception:
                    preview = ""
            tests_label = (
                "pass"
                if tests.get("ok") and tests.get("ran")
                else ("none" if not tests.get("ran") else "fail")
            )
            repaired = int(report.get("attempts") or 1) > 1
            summary = (
                f"Level 2 proposal: {report['name']} ({report['kind']})\n"
                f"{report.get('description') or 'No description'}\n"
                f"Files: {len(files)} · tests: {tests_label}"
                + (" · repaired" if repaired else "")
            )
            self.dna.add_message(
                room_id,
                "opencode",
                "proposal",
                summary,
                {
                    "proposal_id": proposal_id,
                    "name": report.get("name"),
                    "kind": report.get("kind"),
                    "files": len(files),
                    "file_list": file_list,
                    "preview": preview,
                    "tests_ok": bool(tests.get("ok")),
                    "tests_ran": bool(tests.get("ran")),
                    "tests_output": str(tests.get("output") or "")[-4000:],
                    "errors": report.get("errors") or [],
                    "attempts": int(report.get("attempts") or 1),
                },
            )
            self.dna.set_status(room_id, "review")
        except Exception as exc:
            stopped = stop_event is not None and stop_event.is_set()
            try:
                proposal = load_proposal(proposal_id)
                proposal["status"] = "stopped" if stopped else "failed"
                proposal["error"] = str(exc)
                save_proposal(proposal)
            except Exception:
                pass
            try:
                self.dna.add_message(
                    room_id,
                    "system",
                    "status",
                    "Level 2 builder stopped."
                    if stopped
                    else f"Level 2 builder failed: {exc}",
                )
                self.dna.set_status(room_id, "idle")
            except Exception:
                pass
        finally:
            with self._dna_proposal_lock:
                self._dna_proposals.discard(room_id)
            with self._dna_stop_lock:
                self._dna_stops.pop(room_id, None)

    def _dna_decision(
        self,
        proposal_id: str,
        decision: str,
        body: Dict[str, Any],
    ) -> Tuple[int, Dict[str, Any]]:
        decision = str(decision or "").strip().lower()
        if decision not in ("approve", "reject", "changes"):
            return 400, {"ok": False, "error": "invalid decision"}
        try:
            proposal = load_proposal(proposal_id)
        except Exception as exc:
            return 404, {"ok": False, "error": str(exc)}
        room_id = str(proposal.get("room_id") or "")
        if proposal.get("status") != "proposed":
            return 409, {
                "ok": False,
                "error": f"proposal is {proposal.get('status') or 'not ready'}",
            }
        if decision == "changes":
            notes = str(body.get("notes") or "").strip()[:4000]
            proposal["status"] = "changes_requested"
            proposal["decided_at"] = datetime.now().isoformat(timespec="seconds")
            proposal["change_notes"] = notes
            save_proposal(proposal)
            detail = "Changes requested for Level 2 proposal " + proposal_id
            if notes:
                detail += ":\n" + notes
            self.dna.add_message(
                room_id,
                "system",
                "changes",
                detail,
                {
                    "proposal_id": proposal_id,
                    "approved": False,
                    "changes_requested": True,
                    "notes": notes,
                },
            )
            self.dna.set_status(room_id, "changes_requested")
            return 200, {
                "ok": True,
                "status": "changes_requested",
                "proposal_id": proposal_id,
            }
        if decision == "reject":
            proposal["status"] = "rejected"
            proposal["decided_at"] = datetime.now().isoformat(timespec="seconds")
            save_proposal(proposal)
            self.dna.add_message(
                room_id,
                "system",
                "approval",
                f"Rejected Level 2 proposal {proposal_id}.",
                {"proposal_id": proposal_id, "approved": False},
            )
            self.dna.set_status(room_id, "rejected")
            return 200, {"ok": True, "status": "rejected"}

        report = proposal.get("report") or {}
        if not report.get("ok"):
            return 400, {"ok": False, "error": "proposal report is missing or invalid"}
        tools = getattr(self.runtime, "Tools", None)
        try:
            applied = apply_package(report, tools)
        except Exception as exc:
            return 400, {"ok": False, "error": f"apply failed: {exc}"}
        verification = verify_applied(report, tools)
        if not verification.get("ok"):
            remove_applied(report.get("name", ""), tools)
            proposal["status"] = "failed"
            proposal["verification"] = verification
            save_proposal(proposal)
            self.dna.add_message(
                room_id,
                "grid",
                "verification",
                "Verification failed; the skill was rolled back.\n"
                + "\n".join(verification.get("errors") or []),
                {"ok": False, "proposal_id": proposal_id},
            )
            self.dna.set_status(room_id, "failed")
            return 500, {"ok": False, "error": "verification failed"}
        approver = str(body.get("approver") or "user").strip() or "user"
        try:
            genome = write_genome(
                report,
                proposal_id,
                room_id,
                approver,
                applied,
                verification,
                tools=tools,
            )
        except Exception as exc:
            remove_applied(report.get("name", ""), tools)
            return 500, {"ok": False, "error": f"genome record failed: {exc}"}
        proposal["status"] = "adopted"
        proposal["decided_at"] = datetime.now().isoformat(timespec="seconds")
        proposal["approver"] = approver
        proposal["applied"] = applied
        proposal["verification"] = verification
        proposal["genome"] = genome
        save_proposal(proposal)
        self.dna.add_message(
            room_id,
            "system",
            "approval",
            f"Approved Level 2 proposal {proposal_id} ({report.get('name')}).",
            {"proposal_id": proposal_id, "approved": True},
        )
        self.dna.add_message(
            room_id,
            "grid",
            "verification",
            f"Verification passed. Generation {genome['generation']} recorded.",
            {
                "ok": True,
                "proposal_id": proposal_id,
                "generation": genome["generation"],
                "genome": genome.get("path"),
            },
        )
        self.dna.set_status(room_id, "adopted", genome["generation"])
        return 200, {
            "ok": True,
            "status": "adopted",
            "generation": genome["generation"],
            "genome": genome.get("path"),
        }

    def _life_engine(self):
        tools = getattr(self.runtime, "Tools", None)
        life = getattr(tools, "life", None) if tools is not None else None
        return tools, life

    def _life_status(self) -> Tuple[int, Dict[str, Any]]:
        _tools, life = self._life_engine()
        if life is None:
            return 503, {
                "ok": False,
                "error": "GRID Life needs DuckDB and a local host.",
            }
        with self._life_lock:
            running = bool(
                self._life_thread is not None and self._life_thread.is_alive()
            )
            started_at = self._life_started_at
            error = self._life_last_error
            stopping = self._life_stopping
            events = list(self._life_events)[-250:]
        try:
            paused = bool(life.is_paused())
        except Exception:
            paused = False
        status = (
            "stopping"
            if running and stopping
            else ("paused" if paused else ("running" if running else "idle"))
        )
        try:
            status_text = life.status_text()
        except Exception as exc:
            status_text = f"status unavailable: {exc}"
        try:
            goals_text = life.goals_text()
        except Exception:
            goals_text = ""
        try:
            diary_text = life.diary_text(5)
        except Exception:
            diary_text = ""
        goal = ""
        try:
            active = life.list_goals("active")
            if active:
                goal = str(active[0].get("title") or "")
        except Exception:
            pass
        return 200, {
            "ok": True,
            "running": running,
            "paused": paused,
            "status": status,
            "started_at": started_at,
            "goal": goal,
            "events": events,
            "status_text": status_text,
            "goals_text": goals_text,
            "diary_text": diary_text,
            "error": error,
        }

    def _life_start(self, body: Dict[str, Any]) -> Tuple[int, Dict[str, Any]]:
        tools, life = self._life_engine()
        if tools is None or life is None:
            return 503, {
                "ok": False,
                "error": "GRID Life needs DuckDB and a local host.",
            }
        focus = str(body.get("focus") or "").strip()[:1000]
        with self._life_lock:
            if self._life_thread is not None and self._life_thread.is_alive():
                return 409, {"ok": False, "error": "Life is already running."}
            from grid_awake import ResidentAutopilot, life_permissions

            self._life_events.clear()
            stop_event = threading.Event()
            console = LifeFeedConsole(self._life_events)
            permissions = life_permissions(
                (self.config or {}).get("permissions") or {}
            )
            runner = ResidentAutopilot(
                life,
                self.orchestrator,
                console,
                permissions=permissions,
                stop_event=stop_event,
                tools=tools,
                interval=20,
                idle_interval=60,
                quiet_hours=False,
                startup_grace=0,
                checkin_cycles=0,
                deliver_messages=True,
                farewell="Life stopped.",
                input_hint="Use the Life controls to stop.",
            )
            self._life_runner = runner
            self._life_stop_event = stop_event
            self._life_started_at = datetime.now().isoformat(timespec="seconds")
            self._life_last_error = ""
            self._life_stopping = False

            def _run() -> None:
                try:
                    runner.run(focus or None)
                except Exception as exc:
                    self._life_last_error = str(exc)
                    self._life_events.append(f"[life error] {exc}")
                finally:
                    with self._life_lock:
                        self._life_runner = None
                        self._life_thread = None
                        self._life_stop_event = None
                        self._life_stopping = False

            thread = threading.Thread(
                target=_run,
                name="grid-desktop-life",
                daemon=True,
            )
            self._life_thread = thread
            thread.start()
        return 202, {
            "ok": True,
            "status": "running",
            "started_at": self._life_started_at,
        }

    def _life_stop(self) -> Tuple[int, Dict[str, Any]]:
        with self._life_lock:
            stop = self._life_stop_event
            runner = self._life_runner
            already = self._life_stopping
            if stop is not None:
                self._life_stopping = True
        if stop is None:
            return 200, {"ok": True, "status": "idle"}
        if not already:
            self._life_events.append(
                "Stop requested; waiting for the current model call to finish."
            )
        stop.set()
        token = getattr(runner, "token", None)
        if token is not None:
            try:
                token.cancel()
            except Exception:
                pass
        return 202, {"ok": True, "status": "stopping"}

    def _life_pause(self) -> Tuple[int, Dict[str, Any]]:
        _tools, life = self._life_engine()
        if life is None:
            return 503, {"ok": False, "error": "GRID Life is unavailable."}
        try:
            message = life.set_paused(True)
        except Exception as exc:
            return 500, {"ok": False, "error": str(exc)}
        return 200, {"ok": True, "paused": True, "message": message}

    def _life_resume(self) -> Tuple[int, Dict[str, Any]]:
        _tools, life = self._life_engine()
        if life is None:
            return 503, {"ok": False, "error": "GRID Life is unavailable."}
        try:
            message = life.set_paused(False)
        except Exception as exc:
            return 500, {"ok": False, "error": str(exc)}
        return 200, {"ok": True, "paused": False, "message": message}

    def _model_info(self) -> Dict[str, Any]:
        backend = getattr(self.orchestrator, "backend", None)
        model = getattr(backend, "model", "")
        backend_type = getattr(backend, "type", "")
        models: List[str] = []
        try:
            fetcher = getattr(backend, "fetch_models", None)
            if callable(fetcher):
                models = list(
                    fetcher(backend_type, getattr(backend, "base_url", "")) or []
                )
        except Exception:
            models = []
        return {
            "ok": True,
            "model": model,
            "backend": backend_type,
            "models": models,
        }

    def _provider_info(self) -> Dict[str, Any]:
        backend = getattr(self.orchestrator, "backend", None)
        loader = getattr(self.runtime, "load_config", None)
        cfg: Dict[str, Any] = {}
        if callable(loader):
            try:
                cfg = loader()
            except Exception:
                cfg = {}
        rows = []
        for provider in PROVIDERS:
            row = {key: value for key, value in provider.items() if key != "package"}
            package = provider["package"]
            flag = "HAS_OLLAMA" if package == "ollama" else "HAS_OPENAI"
            row["available"] = bool(getattr(self.runtime, flag, False))
            key_name = PROVIDER_KEY_FIELDS.get(provider["id"], "")
            if key_name:
                row["key_set"] = bool(str(cfg.get(key_name) or "").strip())
            else:
                row["key_set"] = True
            rows.append(row)
        return {
            "ok": True,
            "provider": getattr(backend, "type", ""),
            "model": getattr(backend, "model", ""),
            "base_url": getattr(backend, "base_url", ""),
            "providers": rows,
        }

    def _provider_models(self, body: Dict[str, Any]) -> Tuple[int, Dict[str, Any]]:
        provider = str(body.get("provider") or "").strip().lower()
        info = next((row for row in PROVIDERS if row["id"] == provider), None)
        if info is None:
            return 400, {"ok": False, "error": f"unknown provider: {provider}"}
        flag = "HAS_OLLAMA" if info["package"] == "ollama" else "HAS_OPENAI"
        if not bool(getattr(self.runtime, flag, False)):
            return 400, {
                "ok": False,
                "error": f"{info['name']} needs the '{info['package']}' package",
            }
        base_url = str(body.get("base_url") or info["default_url"]).rstrip("/")
        api_key = str(body.get("api_key") or "").strip()
        loader = getattr(self.runtime, "load_config", None)
        cfg = loader() if callable(loader) else {}
        key_name = PROVIDER_KEY_FIELDS.get(provider, "")
        key_required = provider in PROVIDER_REQUIRED_KEYS
        if key_required and not api_key and not str(cfg.get(key_name) or "").strip():
            return 400, {
                "ok": False,
                "error": f"{info['name']} API key is required",
            }
        if key_name and api_key:
            save = getattr(self.runtime, "save_config", None)
            if callable(save):
                try:
                    save({key_name: api_key})
                except Exception:
                    pass
        backend_cls = getattr(self.runtime, "LLMBackend", None)
        if backend_cls is None:
            return 500, {"ok": False, "error": "LLM backend is unavailable"}
        key = (
            api_key
            or (str(cfg.get(key_name) or "") if key_name else "")
            or ("magnitude-local" if provider == "magnitude" else "lm-studio")
        )
        try:
            if provider == "ollama":
                models = list(backend_cls.fetch_models(provider, base_url) or [])
            else:
                openai_cls = getattr(self.runtime, "OpenAI", None)
                if openai_cls is None:
                    return 400, {
                        "ok": False,
                        "error": "the 'openai' package is not installed",
                    }
                client = openai_cls(base_url=base_url, api_key=key)
                models = [model.id for model in client.models.list()]
        except Exception as exc:
            detail = str(exc)
            if key and len(key) > 8:
                detail = detail.replace(key, "***")
            hint = ""
            if provider == "magnitude":
                hint = (
                    " Start Magnitude manually with: magnitude serve "
                    f"(default {info['default_url']}). GRID never auto-starts, "
                    "installs, or updates Magnitude."
                )
            return 502, {
                "ok": False,
                "error": f"{info['name']} model list failed: {detail}{hint}",
            }
        return 200, {
            "ok": True,
            "provider": provider,
            "base_url": base_url,
            "models": models,
        }

    def _set_provider(self, body: Dict[str, Any]) -> Tuple[int, Dict[str, Any]]:
        provider = str(body.get("provider") or "").strip().lower()
        info = next((row for row in PROVIDERS if row["id"] == provider), None)
        if info is None:
            return 400, {"ok": False, "error": f"unknown provider: {provider}"}
        flag = "HAS_OLLAMA" if info["package"] == "ollama" else "HAS_OPENAI"
        if not bool(getattr(self.runtime, flag, False)):
            return 400, {
                "ok": False,
                "error": f"{info['name']} needs the '{info['package']}' package",
            }
        model = str(body.get("model") or "").strip()
        if not model:
            return 400, {"ok": False, "error": "model is required"}
        base_url = str(body.get("base_url") or info["default_url"]).rstrip("/")
        api_key = str(body.get("api_key") or "").strip()
        loader = getattr(self.runtime, "load_config", None)
        cfg = loader() if callable(loader) else {}
        key_name = PROVIDER_KEY_FIELDS.get(provider, "")
        key_required = provider in PROVIDER_REQUIRED_KEYS
        key_update: Dict[str, Any] = {}
        if key_name:
            if api_key:
                key_update[key_name] = api_key
            elif key_required and not str(cfg.get(key_name) or "").strip():
                return 400, {
                    "ok": False,
                    "error": f"{info['name']} API key is required",
                }
        save = getattr(self.runtime, "save_config", None)
        if key_update and callable(save):
            try:
                save(key_update)
            except Exception:
                pass
        backend_cls = getattr(self.runtime, "LLMBackend", None)
        if backend_cls is None:
            return 500, {"ok": False, "error": "LLM backend is unavailable"}
        try:
            backend = backend_cls(provider, model, base_url)
        except SystemExit:
            return 400, {"ok": False, "error": f"could not initialize {info['name']}"}
        except Exception as exc:
            return 500, {"ok": False, "error": f"could not initialize provider: {exc}"}
        self.orchestrator.backend = backend
        runtime_tools = getattr(self.runtime, "Tools", None)
        if runtime_tools is not None:
            try:
                runtime_tools.backend = backend
            except Exception:
                pass
        recaller = getattr(self.orchestrator, "recaller", None)
        if recaller is not None:
            try:
                recaller.backend = backend
            except Exception:
                pass
        updates: Dict[str, Any] = {
            "backend_type": provider,
            "base_url": base_url,
            "model": model,
        }
        updates.update(key_update)
        if callable(save):
            try:
                save(updates)
            except Exception:
                pass
        return 200, {
            "ok": True,
            "provider": provider,
            "model": model,
            "base_url": base_url,
            "message": f"Switched to {info['name']} · {model}",
        }

    def _set_model(self, body: Dict[str, Any]) -> Tuple[int, Dict[str, Any]]:
        model = str(body.get("model") or "").strip()
        if not model:
            return 400, {"ok": False, "error": "model is required"}
        backend = getattr(self.orchestrator, "backend", None)
        if backend is None:
            return 503, {"ok": False, "error": "no backend is active"}
        try:
            backend.model = model
        except Exception as exc:
            return 500, {"ok": False, "error": f"could not switch model: {exc}"}
        save = getattr(self.runtime, "save_config", None)
        if callable(save):
            try:
                save({"model": model})
            except Exception:
                pass
        return 200, {"ok": True, "model": model, "backend": getattr(backend, "type", "")}

    def _security_info(self) -> Dict[str, Any]:
        from grid_core.security import security_status

        loader = getattr(self.runtime, "load_config", None)
        cfg = loader() if callable(loader) else {}
        return {"ok": True, **security_status(cfg)}

    def _apikey_status(self) -> Dict[str, Any]:
        loader = getattr(self.runtime, "load_config", None)
        cfg = loader() if callable(loader) else {}
        cfg = cfg if isinstance(cfg, dict) else {}
        rows = [
            {
                "key": key,
                "description": description,
                "set": bool(str(cfg.get(key) or "").strip()),
            }
            for key, description in API_KEY_FIELDS.items()
        ]
        return {"ok": True, "keys": rows}

    def _subagents_info(self) -> Dict[str, Any]:
        from grid_core.subagents import roles_for, subagent_policy

        loader = getattr(self.runtime, "load_config", None)
        cfg = loader() if callable(loader) else {}
        policy = subagent_policy(cfg)
        tools = getattr(self.runtime, "Tools", None)
        workspace = str(getattr(tools, "workspace", "") or "") if tools is not None else ""
        db = getattr(tools, "db", None) if tools is not None else None
        runs = []
        counts = {"total": 0, "completed": 0, "failed": 0}
        if db is not None:
            try:
                runs = db.list_subagent_runs(20)
                counts = db.subagent_counts()
            except Exception:
                pass
        jobs = []
        try:
            from grid_core.subagent_jobs import list_jobs

            jobs = list_jobs(limit=20, workspace=workspace)
        except Exception:
            pass
        return {
            "ok": True,
            "enabled": policy["enabled"],
            "policy": policy,
            "roles": [
                {
                    "name": role.name,
                    "description": role.description,
                    "tools": list(role.tools),
                    "tool_count": len(role.tools),
                    "max_turns": role.max_turns or policy["max_turns"],
                    "timeout_seconds": role.timeout_seconds
                    or policy["timeout_seconds"],
                    "provider": role.provider,
                    "model": role.model,
                }
                for role in roles_for(policy).values()
            ],
            "runs": runs,
            "counts": counts,
            "jobs": jobs,
        }

    def _browser_info(self) -> Dict[str, Any]:
        from grid_core.browser import browser_status_dict, get_browser_manager

        loader = getattr(self.runtime, "load_config", None)
        cfg = loader() if callable(loader) else {}
        return {
            "ok": True,
            **browser_status_dict(cfg, get_browser_manager()),
        }

    def _voice_info(self) -> Dict[str, Any]:
        from grid_core.voice import get_voice_manager, voice_status_dict

        loader = getattr(self.runtime, "load_config", None)
        cfg = loader() if callable(loader) else {}
        return {
            "ok": True,
            **voice_status_dict(cfg, get_voice_manager()),
        }

    def _memory_add(self, body: Dict[str, Any]):
        text = str(body.get("text") or body.get("fact") or "").strip()
        if not text:
            return 400, {"ok": False, "error": "text is required"}
        if len(text) > 1200:
            return 400, {"ok": False, "error": "fact is too large"}
        tools = getattr(self.runtime, "Tools", None)
        recaller = getattr(tools, "recaller", None) if tools is not None else None
        if recaller is None:
            return 500, {"ok": False, "error": "profile memory is unavailable"}
        try:
            message = recaller.remember(text)
        except Exception as exc:
            return 500, {"ok": False, "error": f"could not save fact: {exc}"}
        return 200, {
            "ok": True,
            "layer": "profile",
            "text": text,
            "message": str(message or "Saved to your profile."),
        }

    # -- workspace canvas ------------------------------------------------

    def _canvas_path(self) -> Path:
        api_cfg = (self.config or {}).get("api") if isinstance(self.config, dict) else {}
        api_cfg = api_cfg if isinstance(api_cfg, dict) else {}
        raw = str(api_cfg.get("canvas_file") or "").strip()
        if not raw:
            return RUN_DIR / "canvas.json"
        candidate = Path(os.path.expanduser(raw))
        if not candidate.is_absolute():
            candidate = HERE / candidate
        return candidate

    @staticmethod
    def _canvas_clamp(value: Any, default: float, low: float, high: float) -> float:
        try:
            number = float(value)
        except (TypeError, ValueError):
            return default
        if not math.isfinite(number):
            return default
        return max(low, min(high, number))

    @classmethod
    def _sanitize_canvas_node(cls, raw: Any, index: int) -> Optional[Dict[str, Any]]:
        if not isinstance(raw, dict):
            return None
        node_type = str(raw.get("type") or "note").strip().lower()
        if node_type not in CANVAS_TYPES:
            return None
        node_id = str(raw.get("id") or "").strip()[:80] or f"node-{uuid.uuid4().hex[:10]}"
        color = str(raw.get("color") or "green").strip().lower()
        if color not in CANVAS_COLORS:
            color = "green"
        meta = raw.get("meta") if isinstance(raw.get("meta"), dict) else {}
        try:
            if len(json.dumps(meta, ensure_ascii=False)) > 4000:
                meta = {}
        except (TypeError, ValueError):
            meta = {}
        created = raw.get("created_at")
        try:
            created = int(created)
        except (TypeError, ValueError):
            created = int(time.time() * 1000)
        return {
            "id": node_id,
            "type": node_type,
            "x": round(cls._canvas_clamp(raw.get("x"), 0.0, -50000.0, 50000.0), 2),
            "y": round(cls._canvas_clamp(raw.get("y"), 0.0, -50000.0, 50000.0), 2),
            "w": round(cls._canvas_clamp(raw.get("w"), 260.0, 160.0, 520.0), 2),
            "h": round(cls._canvas_clamp(raw.get("h"), 160.0, 90.0, 640.0), 2),
            "title": str(raw.get("title") or "")[:200],
            "text": str(raw.get("text") or "")[:8000],
            "color": color,
            "ref": str(raw.get("ref") or "")[:500],
            "meta": meta,
            "created_at": created,
            "order": index,
        }

    def _normalize_canvas(self, raw: Any) -> Dict[str, Any]:
        source = raw if isinstance(raw, dict) else {}
        nodes = []
        raw_nodes = source.get("nodes") if isinstance(source.get("nodes"), list) else []
        for index, item in enumerate(raw_nodes[:MAX_CANVAS_NODES]):
            node = self._sanitize_canvas_node(item, index)
            if node is not None:
                nodes.append(node)
        viewport = source.get("viewport") if isinstance(source.get("viewport"), dict) else {}
        return {
            "version": 1,
            "nodes": nodes,
            "viewport": {
                "x": round(self._canvas_clamp(viewport.get("x"), 40.0, -50000.0, 50000.0), 2),
                "y": round(self._canvas_clamp(viewport.get("y"), 40.0, -50000.0, 50000.0), 2),
                "zoom": round(self._canvas_clamp(viewport.get("zoom"), 1.0, 0.25, 2.5), 3),
            },
            "updated_at": str(source.get("updated_at") or ""),
        }

    def _canvas_load(self) -> Dict[str, Any]:
        path = self._canvas_path()
        with self._canvas_lock:
            try:
                raw = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
            except (OSError, json.JSONDecodeError):
                raw = {}
        return {"ok": True, "canvas": self._normalize_canvas(raw)}

    def _canvas_save(self, body: Dict[str, Any]) -> Tuple[int, Dict[str, Any]]:
        source = body.get("canvas") if isinstance(body.get("canvas"), dict) else body
        if not isinstance(source, dict):
            return 400, {"ok": False, "error": "canvas payload is required"}
        raw_nodes = source.get("nodes", [])
        if not isinstance(raw_nodes, list):
            return 400, {"ok": False, "error": "canvas nodes must be a list"}
        if len(raw_nodes) > MAX_CANVAS_NODES:
            return 400, {
                "ok": False,
                "error": f"canvas supports at most {MAX_CANVAS_NODES} nodes",
            }
        canvas = self._normalize_canvas(source)
        canvas["updated_at"] = datetime.now().isoformat(timespec="seconds")
        path = self._canvas_path()
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            temp = path.with_suffix(path.suffix + ".tmp")
            temp.write_text(
                json.dumps(canvas, indent=2, ensure_ascii=False) + "\n",
                encoding="utf-8",
            )
            temp.replace(path)
        except OSError as exc:
            return 500, {"ok": False, "error": f"could not save canvas: {exc}"}
        return 200, {"ok": True, "canvas": canvas}

    # -- uploads (attachments/media) ------------------------------------

    @staticmethod
    def _upload_kind(name: str, mime: str) -> str:
        mime = (mime or "").lower()
        ext = Path(name).suffix.lower()
        if mime.startswith("image/") or ext in {
            ".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp", ".tif", ".tiff", ".svg",
        }:
            return "image"
        if mime.startswith("video/") or ext in {".mp4", ".mov", ".mkv", ".avi", ".webm", ".m4v"}:
            return "video"
        if mime.startswith("audio/") or ext in {".wav", ".mp3", ".ogg", ".m4a", ".flac", ".opus"}:
            return "audio"
        if ext in {".pdf", ".doc", ".docx", ".xls", ".xlsx", ".ppt", ".pptx", ".odt", ".rtf"}:
            return "document"
        return "file"

    def _save_upload(self, body: Dict[str, Any]) -> Tuple[int, Dict[str, Any]]:
        raw_b64 = str(body.get("data") or body.get("data_base64") or "").strip()
        if raw_b64.startswith("data:") and "," in raw_b64:
            raw_b64 = raw_b64.split(",", 1)[1]
        if not raw_b64:
            return 400, {"ok": False, "error": "upload data is required"}
        try:
            raw = base64.b64decode(raw_b64, validate=True)
        except Exception:
            return 400, {"ok": False, "error": "invalid base64 upload data"}
        if not raw:
            return 400, {"ok": False, "error": "upload is empty"}
        if len(raw) > MAX_UPLOAD_RAW_BYTES:
            return 413, {
                "ok": False,
                "error": f"upload is too large (max {MAX_UPLOAD_RAW_BYTES // 1_000_000} MB)",
            }
        original = os.path.basename(
            str(body.get("name") or "upload.bin").replace(chr(92), "/")
        )[:160]
        safe = re.sub(r"[^A-Za-z0-9._-]+", "_", original).strip("._") or "upload.bin"
        mime = (
            str(body.get("mime") or "").strip().lower()
            or mimetypes.guess_type(safe)[0]
            or "application/octet-stream"
        )
        try:
            self.uploads_dir.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            return 500, {"ok": False, "error": f"could not create uploads dir: {exc}"}
        stored_name = (
            f"{datetime.now().strftime('%Y%m%d-%H%M%S')}-"
            f"{uuid.uuid4().hex[:8]}-{safe}"
        )
        target = (self.uploads_dir / stored_name).resolve()
        if target.parent != self.uploads_dir.resolve():
            return 400, {"ok": False, "error": "invalid upload name"}
        try:
            target.write_bytes(raw)
        except OSError as exc:
            return 500, {"ok": False, "error": f"could not save upload: {exc}"}
        relative = str(target)
        try:
            relative = str(target.relative_to(HERE.resolve()))
        except Exception:
            pass
        return 200, {
            "ok": True,
            "file": {
                "name": original or safe,
                "stored_name": stored_name,
                "path": str(target),
                "relative_path": relative,
                "size": len(raw),
                "mime": mime,
                "kind": self._upload_kind(safe, mime),
            },
        }

    # -- local speech-to-text -------------------------------------------

    def _stt_status(self) -> Dict[str, Any]:
        from grid_core.stt import stt_status

        loader = getattr(self.runtime, "load_config", None)
        cfg = loader() if callable(loader) else {}
        return {"ok": True, **stt_status(cfg)}

    def _stt_transcribe(self, body: Dict[str, Any]) -> Tuple[int, Dict[str, Any]]:
        from grid_core.stt import SttError, transcribe_audio

        raw_b64 = str(
            body.get("audio_base64") or body.get("audio") or body.get("data") or ""
        ).strip()
        if raw_b64.startswith("data:") and "," in raw_b64:
            raw_b64 = raw_b64.split(",", 1)[1]
        if not raw_b64:
            return 400, {"ok": False, "error": "audio data is required"}
        try:
            raw = base64.b64decode(raw_b64, validate=True)
        except Exception:
            return 400, {"ok": False, "error": "invalid base64 audio data"}
        if not raw:
            return 400, {"ok": False, "error": "audio is empty"}
        if len(raw) > MAX_STT_AUDIO_BYTES:
            return 413, {
                "ok": False,
                "error": f"audio is too large (max {MAX_STT_AUDIO_BYTES // 1_000_000} MB)",
            }
        mime = str(body.get("mime") or "audio/webm").strip().lower()
        suffix = mimetypes.guess_extension(mime) or ".webm"
        filename = os.path.basename(str(body.get("filename") or "dictation.webm"))
        ext = Path(filename).suffix.lower()
        if ext and re.fullmatch(r"[.][a-z0-9]{1,8}", ext):
            suffix = ext
        language = str(body.get("language") or "").strip()[:20]
        loader = getattr(self.runtime, "load_config", None)
        cfg = loader() if callable(loader) else {}
        fd, temp_path = tempfile.mkstemp(prefix="grid-stt-", suffix=suffix)
        try:
            with os.fdopen(fd, "wb") as handle:
                handle.write(raw)
            result = transcribe_audio(temp_path, cfg, language=language or None)
        except SttError as exc:
            text = str(exc)
            code = (
                503
                if ("No local speech" in text or "disabled" in text or "not available" in text)
                else 400
            )
            return code, {"ok": False, "error": text}
        except Exception as exc:
            return 500, {"ok": False, "error": f"transcription failed: {exc}"}
        finally:
            try:
                os.unlink(temp_path)
            except OSError:
                pass
        return 200, {"ok": True, **result}

    def _memory_info(self) -> Dict[str, Any]:
        tools = getattr(self.runtime, "Tools", None)
        recaller = getattr(tools, "recaller", None) if tools is not None else None
        db = getattr(tools, "db", None) if tools is not None else None
        items = []
        if recaller is not None and hasattr(recaller, "profile_entries"):
            try:
                items.extend(recaller.profile_entries())
            except Exception:
                pass
        counts = {}
        tombstones = []
        if db is not None:
            try:
                items.extend(db.list_memory_items(limit=200))
                counts = db.memory_counts()
                tombstones = db.list_memory_tombstones(50)
            except Exception:
                pass
        model_entries = []
        nudges = []
        if recaller is not None:
            try:
                entries_fn = getattr(recaller, "user_model_entries", None)
                if callable(entries_fn):
                    value = entries_fn()
                    if isinstance(value, (list, tuple)):
                        model_entries = list(value)
            except Exception:
                model_entries = []
            try:
                pending_fn = getattr(recaller, "pending_nudges", None)
                if callable(pending_fn):
                    value = pending_fn()
                    if isinstance(value, (list, tuple)):
                        nudges = list(value)
            except Exception:
                nudges = []
        return {
            "ok": True,
            "items": items,
            "counts": counts,
            "tombstones": tombstones,
            "user_model": model_entries,
            "nudges": nudges,
        }

    def _memory_search(self, query: str, limit: int = 5) -> Dict[str, Any]:
        from grid_core.memory_search import hybrid_search_memory

        tools = getattr(self.runtime, "Tools", None)
        db = getattr(tools, "db", None) if tools is not None else None
        if db is None:
            return {"ok": False, "error": "memory store is unavailable", "results": []}
        loader = getattr(self.runtime, "load_config", None)
        cfg = loader() if callable(loader) else {}
        results = hybrid_search_memory(db, query, cfg, limit=limit)
        return {"ok": True, "query": query, "results": results}

    def _memory_forget(self, body: Dict[str, Any]):
        layer = str(body.get("layer") or "").strip().lower()
        item_id = str(body.get("item_id") or "").strip()
        fact = str(body.get("fact") or "").strip()
        tools = getattr(self.runtime, "Tools", None)
        recaller = getattr(tools, "recaller", None) if tools is not None else None
        db = getattr(tools, "db", None) if tools is not None else None
        if layer == "profile":
            if recaller is None:
                return 500, {"ok": False, "error": "profile memory is unavailable"}
            if not fact and item_id:
                for entry in recaller.profile_entries():
                    if entry.get("item_id") == item_id:
                        fact = entry.get("text") or ""
                        break
            if not fact:
                return 400, {"ok": False, "error": "fact or item_id is required"}
            message = recaller.forget(fact)
            return 200, {"ok": True, "message": message, "layer": "profile"}
        if db is None:
            return 500, {"ok": False, "error": "memory store is unavailable"}
        removed = db.forget_memory_item(layer, item_id, reason="forgotten by user", text=fact)
        if not removed:
            return 404, {"ok": False, "error": "memory item not found"}
        return 200, {"ok": True, "removed": removed}

    def _memory_update(self, body: Dict[str, Any]):
        layer = str(body.get("layer") or "").strip().lower()
        item_id = str(body.get("item_id") or "").strip()
        text = str(body.get("text") or "").strip()
        tools = getattr(self.runtime, "Tools", None)
        db = getattr(tools, "db", None) if tools is not None else None
        if db is None:
            return 500, {"ok": False, "error": "memory store is unavailable"}
        if layer != "atom":
            return 400, {"ok": False, "error": "only atom memory supports in-place editing"}
        if not item_id.isdigit() or not text:
            return 400, {"ok": False, "error": "item_id and text are required"}
        if not db.update_memory_atom(int(item_id), text):
            return 404, {"ok": False, "error": "atom not found or blocked by a tombstone"}
        return 200, {"ok": True, "layer": "atom", "item_id": item_id, "text": text}

    def _security_network_edit(self, body: Dict[str, Any]):
        from grid_core.security import security_status

        action = str(body.get("action") or "").strip().lower()
        value = str(body.get("value") or body.get("host") or "").strip()
        if action not in ("allow", "deny", "remove"):
            return 400, {"ok": False, "error": "action must be allow, deny or remove"}
        if not value or len(value) > 253:
            return 400, {"ok": False, "error": "host pattern is required"}
        loader = getattr(self.runtime, "load_config", None)
        saver = getattr(self.runtime, "save_config", None)
        if not callable(loader) or not callable(saver):
            return 500, {"ok": False, "error": "config store is unavailable"}
        try:
            cfg = loader() or {}
            security = dict(cfg.get("security") or {})
            network = dict(security.get("network") or {})
            allow = list(network.get("allow") or [])
            deny = list(network.get("deny") or [])
            if action == "allow" and value not in allow:
                allow.append(value)
            elif action == "deny" and value not in deny:
                deny.append(value)
            elif action == "remove":
                allow = [item for item in allow if item != value]
                deny = [item for item in deny if item != value]
            network["allow"] = allow
            network["deny"] = deny
            security["network"] = network
            saver({"security": security})
        except Exception as exc:
            return 500, {"ok": False, "error": f"could not save network policy: {exc}"}
        return 200, {
            "ok": True,
            "action": action,
            "value": value,
            **security_status({"security": security}),
        }

    def _set_security_preset(self, body: Dict[str, Any]):
        from grid_core.security import apply_preset, security_status

        preset = str(body.get("preset") or "").strip().lower()
        if preset not in ("safe", "trusted_local"):
            return 400, {"ok": False, "error": "preset must be safe or trusted_local"}
        loader = getattr(self.runtime, "load_config", None)
        saver = getattr(self.runtime, "save_config", None)
        if not callable(loader) or not callable(saver):
            return 500, {"ok": False, "error": "config store is unavailable"}
        try:
            cfg = loader()
            security = apply_preset(cfg.get("security") or {}, preset)
            saver({"security": security})
        except Exception as exc:
            return 500, {"ok": False, "error": f"could not save security preset: {exc}"}
        return 200, {"ok": True, "preset": preset, **security_status({"security": security})}

    def _tools_info(self) -> Dict[str, Any]:
        from grid_subcommands import subcommands_for

        tools = getattr(self.runtime, "Tools", None)
        registry = getattr(tools, "registry", {}) if tools is not None else {}
        enabled = getattr(tools, "enabled", set()) if tools is not None else set()
        rows = [
            {
                "name": name,
                "description": str(info.get("desc") or ""),
                "input_desc": str(info.get("input_desc") or ""),
                "enabled": name in enabled,
                "subcommands": subcommands_for(name),
            }
            for name, info in registry.items()
        ]
        rows.sort(key=lambda row: row["name"])
        return {"ok": True, "count": len(rows), "tools": rows}

    def _commands_info(self) -> Dict[str, Any]:
        from grid_subcommands import build_command_catalog

        tools = getattr(self.runtime, "Tools", None)
        registry = getattr(tools, "registry", {}) if tools is not None else {}
        entries = [
            {"name": name, "description": str(info.get("desc") or "")}
            for name, info in registry.items()
        ]
        rows = build_command_catalog(entries)
        return {"ok": True, "count": len(rows), "commands": rows}

    def _set_apikey(self, body: Dict[str, Any]) -> Tuple[int, Dict[str, Any]]:
        key = str(body.get("key") or "").strip()
        if key not in API_KEY_FIELDS:
            return 400, {"ok": False, "error": f"unknown API key: {key}"}
        value = str(body.get("value") or "").strip()
        loader = getattr(self.runtime, "load_config", None)
        saver = getattr(self.runtime, "save_config", None)
        if not callable(loader) or not callable(saver):
            return 500, {"ok": False, "error": "config store is unavailable"}
        try:
            cfg = loader()
            cfg[key] = value
            saver({key: value})
        except Exception as exc:
            return 500, {"ok": False, "error": f"could not save key: {exc}"}
        masked = (
            value[:4] + "..." + value[-4:]
            if len(value) > 12
            else ("(set)" if value else "(cleared)")
        )
        return 200, {
            "ok": True,
            "key": key,
            "set": bool(value),
            "masked": masked,
            "description": API_KEY_FIELDS[key],
        }

    def _tool_run(self, body: Dict[str, Any]) -> Tuple[int, Dict[str, Any]]:
        """Run one registry tool, with explicit approval for non-read tools."""
        name = str(body.get("name") or "").strip()
        tool_input = str(body.get("input") or "")
        tools = getattr(self.runtime, "Tools", None)
        registry = getattr(tools, "registry", {}) if tools is not None else {}
        enabled = getattr(tools, "enabled", set()) if tools is not None else set()
        if not name or name not in registry:
            return 404, {"ok": False, "error": f"unknown tool: {name}"}
        if name not in enabled:
            return 400, {"ok": False, "error": f"tool is disabled: {name}"}
        risk = effective_risk(name, tool_input, config=self.config)
        policy = policy_from_config(self.config)
        if name.lower() in policy.deny:
            return 403, {
                "ok": False,
                "error": f"tool is denied by permissions.deny: {name}",
            }
        host_fallback = False
        if name.lower() in ("run_command", "run_code"):
            try:
                from grid_core.sandbox import host_fallback_required
                from grid_core.security import sandbox_policy

                host_fallback = bool(
                    host_fallback_required(sandbox_policy(self.config))
                )
            except Exception:
                host_fallback = False
        approval_risk = HOST_FALLBACK_RISK if host_fallback else risk
        if risk != "read" and not bool(body.get("approve")):
            return 409, {
                "ok": False,
                "approval_required": True,
                "risk": approval_risk,
                "host_fallback": host_fallback,
                "error": f"{name} needs approval ({approval_risk})",
            }
        self._audit(f"tool-run {name} risk={risk} approved={bool(body.get('approve'))}")
        try:
            if host_fallback:
                grant_host_fallback(name, tool_input)
            try:
                result = tools.execute(name, tool_input)
            finally:
                if host_fallback:
                    clear_host_fallback()
        except Exception as exc:
            return 500, {"ok": False, "error": f"{name} failed: {exc}"}
        return 200, {
            "ok": True,
            "name": name,
            "risk": risk,
            "result": str(result),
        }

    # -- terminal-style local commands ---------------------------------
    #
    # The desktop composer exposes the same shortcuts as the terminal. These
    # handlers return plain text so the client can render them as a note
    # without parsing Rich markup.

    def _cmd_memory(self, args: str) -> str:
        tools = getattr(self.runtime, "Tools", None)
        recaller = getattr(tools, "recaller", None) if tools is not None else None
        if recaller is None:
            return "Memory layer not active (needs duckdb). Run: pip install duckdb"
        sub = args.strip()
        low = sub.lower()
        if low in ("", "status", "show"):
            counts = ""
            if getattr(recaller, "db", None) is not None:
                try:
                    data = recaller.db.memory_counts()
                    counts = (
                        f"\natoms={data.get('atoms', 0)} scenarios={data.get('scenarios', 0)} "
                        f"refs={data.get('refs', 0)} tombstones={data.get('tombstones', 0)} "
                        f"embeddings={data.get('embeddings', 0)}"
                    )
                except Exception:
                    pass
            return (
                f"{tools._memory_status()}{counts}\n\n"
                "Tip: /memory list shows provenance; /memory search <q> uses hybrid recall; "
                "/memory history <q> searches past sessions; /memory context shows tokens; "
                "/memory nudges lists suggestions; /memory consolidate merges duplicates."
            )
        if low == "list":
            return recaller.memory_list_text()
        if low.startswith("search "):
            from grid_core.memory_search import hybrid_search_memory, format_memory_rows

            db = getattr(recaller, "db", None)
            if db is None:
                return "Memory store is unavailable."
            loader = getattr(self.runtime, "load_config", None)
            cfg = loader() if callable(loader) else {}
            rows = hybrid_search_memory(db, sub[7:].strip(), cfg, limit=5)
            return format_memory_rows(rows) or "No matching memory."
        if low in ("sessions", "history", "transcripts"):
            return recaller.transcript_sessions_text()
        if low.startswith("history ") or low.startswith("sessions "):
            query = sub.split(maxsplit=1)[1].strip()
            return recaller.transcript_history_text(query, limit=5)
        if low == "summarize-session" or low.startswith("summarize-session "):
            sid = sub.split(maxsplit=1)[1].strip() if " " in sub else ""
            return recaller.summarize_session(sid)
        if low in ("usermodel", "user-model"):
            return recaller.user_model_text()
        if low == "nudges":
            return recaller.memory_nudges_text()
        if low.startswith("nudge "):
            parts = sub.split(maxsplit=2)
            action = parts[1].lower() if len(parts) > 1 else ""
            target_id = parts[2].strip() if len(parts) > 2 else ""
            if action == "accept" and target_id:
                return recaller.accept_nudge(target_id)
            if action == "dismiss" and target_id:
                return recaller.dismiss_nudge(target_id)
            return "Usage: /memory nudge accept <id> | /memory nudge dismiss <id>"
        if low == "consolidate":
            return recaller.consolidate()
        if low == "context":
            from grid_context import format_context_breakdown, merge_compression_info

            breakdown = merge_compression_info(
                getattr(self.orchestrator, "last_context_breakdown", None),
                getattr(
                    getattr(self.orchestrator, "backend", None),
                    "last_compression",
                    None,
                ),
            )
            return format_context_breakdown(breakdown)
        if low == "tombstones":
            db = getattr(recaller, "db", None)
            if db is None:
                return "Memory store is unavailable."
            rows = db.list_memory_tombstones(20)
            if not rows:
                return "No tombstones."
            return "\n".join(
                f"- [{row['layer']}] {row['content_hash'][:8]} {row['preview']} ({row['reason']})"
                for row in rows
            )
        if low.startswith("forget-item "):
            parts = sub.split(maxsplit=2)
            if len(parts) < 3:
                return "Usage: /memory forget-item <atom|scenario|ref|profile> <id> [text]"
            db = getattr(recaller, "db", None)
            if db is None:
                return "Memory store is unavailable."
            layer, item_id = parts[1].lower(), parts[2].split()[0]
            extra = parts[2].split(maxsplit=1)[1] if " " in parts[2] else ""
            if layer == "profile" and not extra:
                for entry in recaller.profile_entries():
                    if entry.get("item_id") == item_id:
                        extra = entry.get("text") or ""
                        break
                if extra:
                    return recaller.forget(extra)
            removed = db.forget_memory_item(layer, item_id, text=extra)
            return f"Forgotten: {removed}" if removed else "No such memory item."
        if low.startswith("edit "):
            parts = sub.split(maxsplit=2)
            if len(parts) < 3 or not parts[1].isdigit():
                return "Usage: /memory edit <atom_id> <new text>"
            db = getattr(recaller, "db", None)
            if db is None:
                return "Memory store is unavailable."
            ok = db.update_memory_atom(int(parts[1]), parts[2])
            return "Memory updated." if ok else "Could not update memory."
        if low in ("profile", "user", "about"):
            return recaller.profile_text()
        if low.startswith("add "):
            return recaller.remember(sub[4:].strip())
        if low.startswith("forget "):
            return recaller.forget(sub[7:].strip())
        if low in ("build-profile", "build profile", "backfill", "learn"):
            added = recaller.backfill_profile()
            return f"Profile updated: {added} new fact(s).\n\n{recaller.profile_text()}"
        if low in ("clear-profile", "reset-profile"):
            return recaller.clear_profile()
        if low in ("clear", "reset"):
            recaller.db.clear_memory()
            return "Layered memory cleared (profile untouched)."
        return f"{tools._memory_status()}\n\n{tools._memory_recall(sub)}"

    def _cmd_life(self, args: str) -> str:
        tools = getattr(self.runtime, "Tools", None)
        life = getattr(tools, "life", None) if tools is not None else None
        if life is None:
            return "GRID Life needs DuckDB. Run: pip install duckdb"
        body = args.strip()
        if not body:
            return (
                f"{life.status_text()}\n\n"
                "Desktop: /life status|help|log|diary|goals|goal|commitments|"
                "commitment|pause|resume|identity. Live autopilot loops "
                "stay in the terminal."
            )
        parts = body.split(maxsplit=2)
        sub = parts[0].lower()
        arg = parts[1].strip() if len(parts) > 1 else ""
        if sub in ("status", "show"):
            return life.status_text()
        if sub == "help":
            return (
                "GRID autopilot\n"
                "  /life              status\n"
                "  /life status       current state\n"
                "  /life log [n]      recent activity\n"
                "  /life diary [n]    GRID's own diary entries\n"
                "  /life goals        active goals\n"
                "  /life goal add <title> | /life goal done <id>\n"
                "  /life commitments  open commitments\n"
                "  /life commitment add <text> | /life commitment done <id>\n"
                "  /life pause|resume stop or resume autonomous work\n"
                "  /life identity     persona and identity\n"
                "Live autopilot loops are interactive and stay in the terminal."
            )
        if sub == "log":
            limit = int(arg) if arg.isdigit() else 20
            return life.log_text(limit)
        if sub == "diary":
            limit = int(arg) if arg.isdigit() else 10
            return life.diary_text(limit)
        if sub == "goals":
            return life.goals_text()
        if sub == "goal":
            action, _, rest = arg.partition(" ")
            if action == "add" and rest.strip():
                title = rest.strip()
                goal_type = "once"
                if title.lower().startswith("ongoing "):
                    goal_type = "ongoing"
                    title = title[8:].strip()
                return life.add_goal(title, goal_type=goal_type)
            if action == "done" and rest.strip():
                return life.complete_goal(rest.strip())
            return "Usage: /life goal add <title> | /life goal done <id>"
        if sub == "commitments":
            return life.commitments_text()
        if sub == "commitment":
            action, _, rest = arg.partition(" ")
            if action == "add" and rest.strip():
                return life.add_commitment(rest.strip())
            if action == "done" and rest.strip():
                return life.complete_commitment(rest.strip())
            return "Usage: /life commitment add <description> | /life commitment done <id>"
        if sub == "pause":
            return life.set_paused(True)
        if sub == "resume":
            return life.set_paused(False)
        if sub == "identity":
            return life.identity_text()
        return (
            "Usage: /life [status|help|log|diary|goals|goal|commitments|"
            "commitment|pause|resume|identity]"
        )

    def _cmd_plan(self, _args: str) -> str:
        current = bool(getattr(self.orchestrator, "plan_mode", False))
        self.orchestrator.plan_mode = not current
        return f"Planner mode {'enabled' if self.orchestrator.plan_mode else 'disabled'}."

    def _cmd_ref(self, args: str) -> str:
        tools = getattr(self.runtime, "Tools", None)
        recaller = getattr(tools, "recaller", None) if tools is not None else None
        ref_id = args.strip()
        if not ref_id:
            return "Usage: /ref <id> — read an offloaded tool output; /ref search <query>."
        if ref_id.lower().startswith("search "):
            search = getattr(tools, "_ref_search", None)
            if not callable(search):
                return "Ref search is unavailable."
            return search(ref_id[7:].strip())
        if recaller is None:
            return "Memory layer not active."
        return recaller.read_ref(ref_id)

    def _cmd_compact(self, _args: str) -> str:
        orchestrator = getattr(self, "orchestrator", None)
        compact = getattr(orchestrator, "compact_history", None)
        if not callable(compact):
            return "Context compaction is not available."
        return str(compact())

    def _cmd_prompt(self, _args: str) -> str:
        orchestrator = getattr(self, "orchestrator", None)
        stats = getattr(orchestrator, "prompt_stats_text", None)
        if not callable(stats):
            return "Prompt stats are not available."
        return str(stats())

    def _cmd_security(self, args: str) -> str:
        from grid_core.security import apply_preset, security_status

        loader = getattr(self.runtime, "load_config", None)
        saver = getattr(self.runtime, "save_config", None)
        if not callable(loader) or not callable(saver):
            return "Security configuration is unavailable."
        cfg = loader() or {}
        security = dict(cfg.get("security") or {})
        parts = str(args or "").strip().split(maxsplit=1)
        sub = parts[0].lower() if parts else "status"
        arg = parts[1].strip() if len(parts) > 1 else ""
        if sub in ("doctor", "audit", "storage", "retention", "prune", "diagnostics"):
            from grid_core.ops import (
                audit_and_fix,
                audit_text,
                diagnostics_bundle,
                prune_report_text,
                prune_storage,
                storage_report_text,
            )

            tools = getattr(self.runtime, "Tools", None)
            base = Path(str(getattr(tools, "workspace", "") or os.getcwd()))
            if sub in ("doctor", "audit"):
                fix = "--fix" in sub.split() or "--fix" in parts
                result = audit_and_fix(cfg, base, apply=fix)
                if fix and result.get("changed"):
                    saver({"security": result["config"].get("security", security)})
                return audit_text(result["findings"], result["fixes"] if fix else None)
            if sub in ("storage", "retention"):
                return storage_report_text(cfg, base)
            if sub == "prune":
                return prune_report_text(prune_storage(cfg, base, apply=True))
            result = diagnostics_bundle(cfg, base, output=arg or None)
            if not result.get("ok"):
                return f"Diagnostics failed: {result.get('error')}"
            return f"Diagnostics bundle written to {result.get('path')} ({result.get('size_bytes')} bytes)"
        if sub in ("safe", "trusted_local"):
            security = apply_preset(security, sub)
            saver({"security": security})
        elif sub in ("allow", "deny", "remove") and arg:
            network = dict(security.get("network") or {})
            allow = list(network.get("allow") or [])
            deny = list(network.get("deny") or [])
            if sub == "allow" and arg not in allow:
                allow.append(arg)
            elif sub == "deny" and arg not in deny:
                deny.append(arg)
            elif sub == "remove":
                allow = [item for item in allow if item != arg]
                deny = [item for item in deny if item != arg]
            network["allow"] = allow
            network["deny"] = deny
            security["network"] = network
            saver({"security": security})
        status = security_status({"security": security})
        network = status["network"]
        sandbox = status["sandbox"]
        lines = [
            f"Network: {network.get('mode')} (allow={len(network.get('allow') or [])}, deny={len(network.get('deny') or [])})",
            f"Sandbox: {sandbox.get('mode')} · effective={status.get('effective_sandbox')} · docker={'yes' if status.get('docker_available') else 'no'}",
            f"Trusted local: {'ON' if status.get('trusted_local') else 'OFF'}",
            "Usage: /security [status|safe|trusted_local|allow <host>|deny <host>|remove <host>]",
        ]
        return "\n".join(lines)

    def _cmd_ops(self, args: str) -> str:
        from grid_ops import ops_main

        return str(ops_main(args.strip() or "help"))

    def _cmd_subagents(self, args: str) -> str:
        from grid_core.subagents import subagents_command

        loader = getattr(self.runtime, "load_config", None)
        cfg = loader() if callable(loader) else {}
        tools = getattr(self.runtime, "Tools", None)
        backend = getattr(self.orchestrator, "backend", None)
        return subagents_command(
            args, tools=tools, config=cfg, backend=backend
        )

    def _cmd_browser(self, args: str) -> str:
        from grid_core.browser import browser_command

        loader = getattr(self.runtime, "load_config", None)
        cfg = loader() if callable(loader) else {}
        tools = getattr(self.runtime, "Tools", None)
        workspace = str(
            getattr(tools, "workspace", "") if tools is not None else ""
        )
        return browser_command(
            args or "status",
            config=cfg,
            workspace=workspace,
        )

    def _cmd_voice(self, args: str) -> str:
        from grid_core.voice import voice_command

        loader = getattr(self.runtime, "load_config", None)
        saver = getattr(self.runtime, "save_config", None)
        cfg = loader() if callable(loader) else {}
        tools = getattr(self.runtime, "Tools", None)
        workspace = str(
            getattr(tools, "workspace", "") if tools is not None else ""
        )
        return voice_command(
            args or "status",
            config=cfg,
            workspace=workspace,
            save=saver if callable(saver) else None,
        )

    def _cmd_rea(self, args: str) -> str:
        from grid_rea import authorize_host, list_allowlist, revoke_host

        loader = getattr(self.runtime, "load_config", None)
        cfg = loader() if callable(loader) else {}
        security = cfg.get("security") or {}
        body = args.strip()
        sub, _, arg = body.partition(" ")
        sub = sub.lower()
        if not body or sub in ("help", "status"):
            return (
                "GRID REA — authorized passive teardown\n"
                "  /rea <url>                 inspect a site (must be authorized)\n"
                "  /rea authorized <url>      one-off explicit authorization\n"
                "  /rea authorize <host>      add a host to the allowlist\n"
                "  /rea revoke <host>         remove a host\n"
                "  /rea list                  show the allowlist\n\n"
                f"{list_allowlist(security)}"
            )
        if sub == "list":
            return list_allowlist(security)
        if sub in ("authorize", "revoke"):
            host = arg.strip()
            if not host:
                return f"Usage: /rea {sub} <host>"
            fn = authorize_host if sub == "authorize" else revoke_host
            security, message = fn(security, host)
            save = getattr(self.runtime, "save_config", None)
            if callable(save):
                try:
                    save({"security": security})
                except Exception:
                    pass
            return message
        if sub == "authorized":
            return "Use /rea authorized <url> from the desktop to run a teardown."
        return "Usage: /rea [authorized <url>|authorize|revoke|list|status|help]"

    def _cmd_jobs(self, args: str) -> str:
        tools = getattr(self.runtime, "Tools", None)
        manager = getattr(tools, "skills", None) if tools is not None else None
        if manager is None:
            return "Skill system not initialized."
        sub = args.strip()
        if not sub or sub == "list":
            skills = manager.list_skills()
            if not skills:
                return "No skills defined yet."
            lines = [f"Skills ({len(skills)}):"]
            for skill in skills:
                status = "enabled" if skill.get("enabled") else "disabled"
                lines.append(
                    f"  {str(skill.get('name', '')).ljust(20)} "
                    f"{status.ljust(8)} {skill.get('description', '')}"
                )
            return "\n".join(lines)
        if sub.startswith("show "):
            name = sub.split(maxsplit=1)[1].strip().lower().replace(" ", "_")
            info = manager.skills.get(name)
            if not info:
                return f"Skill '{name}' not found."
            code = manager.get_code(name) or ""
            lines = [
                f"Skill: {name}",
                f"Description: {info.get('description', '')}",
                f"Input:       {info.get('input_desc', '')}",
                f"Status:      {'enabled' if info.get('enabled', True) else 'disabled'}",
            ]
            if info.get("schema"):
                lines.append(f"Schema:      {json.dumps(info['schema'], indent=2)}")
            if code:
                lines.append("Code:")
                lines.extend(f"  {line}" for line in code.splitlines())
            return "\n".join(lines)
        if sub.startswith("toggle "):
            name = sub.split(maxsplit=1)[1].strip().lower().replace(" ", "_")
            return manager.toggle(name)
        if sub in ("usage", "stats"):
            from grid_core.skill_usage import usage_report_text

            return usage_report_text()
        if sub in ("suggest", "suggestions"):
            from grid_core.skill_usage import suggestions_text

            return suggestions_text()
        return (
            "Desktop supports /jobs list, /jobs show <name>, /jobs toggle <name>, "
            "/jobs usage and /jobs suggest. Create, edit and delete skills in the "
            "terminal client."
        )

    def _cmd_pb(self, args: str) -> str:
        tools = getattr(self.runtime, "Tools", None)
        pb = getattr(tools, "pb", None) if tools is not None else None
        if pb is None:
            try:
                from grid_pb import PocketBaseManager

                pb = PocketBaseManager()
                if tools is not None:
                    tools.pb = pb
            except Exception as exc:
                return f"PocketBase support unavailable: {exc}"
        sub = args.strip().lower()
        if not sub or sub == "status":
            status = pb.status_text()
            if not pb.is_running():
                binary = pb._find_binary()
                status += (
                    f"\n  Binary:   {binary}"
                    if binary
                    else "\n  Binary:   not installed — run /pb install"
                )
            return status
        if sub == "start":
            if not pb._find_binary():
                return "PocketBase binary not found. Run /pb install first."
            return "PocketBase started." if pb.start() else "Failed to start PocketBase."
        if sub == "stop":
            pb.stop()
            return "PocketBase stopped."
        if sub in ("install", "download"):
            if pb.download():
                return "PocketBase downloaded. Run /pb start to launch it."
            return "PocketBase download failed. Try manually from https://pocketbase.io"
        if sub == "sync":
            if not getattr(pb, "token", None):
                return "PocketBase not connected. Start it first with /pb start."
            memory = getattr(tools, "memory_ref", None)
            if memory is None:
                return "Memory not available."
            pb.sync_memory(memory.history, "grid")
            return "Memory synced to PocketBase."
        return "Usage: /pb [status|start|stop|install|sync]"

    def _cmd_persona(self, args: str) -> str:
        from grid_agent_social import moltbook_social

        sub = args.strip()
        result = moltbook_social(f"persona {sub}".strip())
        tools = getattr(self.runtime, "Tools", None)
        life = getattr(tools, "life", None) if tools is not None else None
        if life is not None:
            low = sub.lower()
            if low.startswith("set ") and "error:" not in result.lower():
                life.adopt_persona(sub[4:].strip())
            elif low == "clear":
                life.clear_persona()
        return result

    def _cmd_social(self, args: str) -> str:
        from grid_agent_social import moltbook_social

        return moltbook_social(args.strip() or "help")

    def _cmd_comms(self, args: str) -> str:
        tools = getattr(self.runtime, "Tools", None)
        if tools is None or not hasattr(tools, "_comms"):
            return "Communication tools are unavailable."
        return str(tools._comms(args.strip()))

    def _cmd_ctf(self, args: str) -> str:
        from grid_ctf import ctf_main

        return ctf_main(args.strip() or "help")

    def _cmd_game(self, args: str) -> str:
        from grid_game import game_main

        return str(game_main(args.strip() or "help"))

    def _cmd_video(self, args: str) -> str:
        from grid_video import video_main

        return str(video_main(args.strip() or "help"))

    def _cmd_last30days(self, args: str) -> str:
        from grid_research30 import research30_main

        return str(research30_main(args.strip() or "help"))

    def _cmd_cli_harness(self, args: str) -> str:
        from grid_cli_harness import cli_harness_main

        return str(cli_harness_main(args.strip() or "help"))

    def _cmd_machines(self, args: str) -> str:
        from grid_machines import machines_main

        return str(machines_main(args.strip() or "list"))

    def _cmd_catalog(self, args: str) -> str:
        from grid_plugin_catalog import catalog_main

        return str(catalog_main(args.strip() or "list"))

    def _cmd_gcal(self, args: str) -> str:
        from grid_google import google_calendar

        return google_calendar(args.strip() or "help")

    def _cmd_gsheet(self, args: str) -> str:
        from grid_sheets import google_sheets

        return google_sheets(args.strip() or "help")

    def _cmd_save(self, _args: str) -> str:
        tools = getattr(self.runtime, "Tools", None)
        memory = getattr(tools, "memory_ref", None) if tools is not None else None
        if memory is None:
            return "Conversation memory unavailable."
        memory.save()
        name = getattr(self.runtime, "MEMORY_FILE", "memory.json")
        message = f"Memory saved to '{name}'."
        pb = getattr(tools, "pb", None) if tools is not None else None
        if pb is not None and getattr(pb, "token", None):
            try:
                pb.sync_memory(memory.history, "grid")
                message += " Synced to PocketBase."
            except Exception as exc:
                message += f" PocketBase sync failed: {exc}"
        return message

    def _shutdown_host(self) -> Tuple[int, Dict[str, Any]]:
        try:
            message = self._cmd_save("")
        except Exception as exc:
            message = f"Memory save failed: {exc}"
        setattr(self.runtime, "EXPLICIT_SHUTDOWN", True)
        return 200, {
            "ok": True,
            "message": f"{message} GRID host is shutting down.",
            "saved": not message.startswith("Memory save failed"),
        }

    def _cmd_export(self, args: str) -> str:
        tools = getattr(self.runtime, "Tools", None)
        memory = getattr(tools, "memory_ref", None) if tools is not None else None
        if memory is None:
            return "Conversation memory unavailable."
        export = getattr(self.runtime, "export_history", None)
        if not callable(export):
            return "Export is unavailable in this runtime."
        fmt = (args.strip() or "txt").split()[0].lower()
        return str(export(memory, fmt))

    def _cmd_model(self, _args: str) -> str:
        info = self._model_info()
        return (
            f"Active model: {info.get('model') or '(unknown)'}\n"
            f"Available: {', '.join(info.get('models') or []) or '(none detected)'}\n"
            "Use Change model in the desktop sidebar to switch."
        )

    def _cmd_tools(self, _args: str) -> str:
        info = self._tools_info()
        lines = [f"GRID tools ({info['count']}):"]
        lines.extend(
            f"  {row['name'].ljust(22)} = {row['description']}"
            for row in info["tools"]
        )
        return "\n".join(lines)

    def _cmd_pair(self, _args: str) -> str:
        status = self.pairing.status()
        url = f"http://{self._lan_ip()}:{self.port}"
        return (
            "Pair an Android device:\n"
            f"  Host URL: {url}\n"
            f"  Code: {status['code']}  (valid {status['expires_in']}s)\n"
            "On the phone: Find GRID -> choose this host -> enter the code."
        )

    def _cmd_gateway(self, args: str) -> str:
        body = args.strip()
        sub, _, rest = body.partition(" ")
        sub = sub.lower()
        if sub in ("", "status"):
            status = self.gateway.status()
            lines = ["Messaging gateway channels:"]
            for name, info in status["channels"].items():
                lines.append(
                    f"  {name.ljust(9)} enabled={'yes' if info.get('enabled') else 'no '} "
                    f"send={'yes' if info.get('can_send') else 'no '} "
                    f"receive={'yes' if info.get('can_receive') else 'no '} "
                    f"configured={'yes' if info.get('configured') else 'no'}"
                )
            lines.append(
                "Send channels: "
                + (", ".join(status.get("send_channels") or []) or "(none)")
            )
            lines.append(
                "Configure credentials in Settings -> Messaging or config.json "
                "(gateway.channels)."
            )
            return "\n".join(lines)
        if sub == "send":
            channel, _, text = rest.partition(" ")
            if not channel or not text.strip():
                return "Usage: /gateway send <channel> <text>"
            try:
                result = self.gateway.send(channel, text.strip())
            except GatewayError as exc:
                return f"Gateway send failed: {exc}"
            return (
                f"Sent via {result.get('channel')} "
                f"({result.get('messages')} message(s))."
            )
        return "Usage: /gateway [status|send <channel> <text>]"

    def _cmd_schedule(self, args: str) -> str:
        return schedule_slash_command(self.schedules, args.strip(), "", "web")

    def _cmd_help(self, _args: str) -> str:
        return (
            "Local commands:\n"
            "  /help              = this list\n"
            "  /new, /clear       = client-side thread controls\n"
            "  /model             = active model and available models\n"
            "  /tokens            = session token and timing stats\n"
            "  /tools             = list every GRID tool\n"
            "  /pair              = host URL + code to pair the Android app\n"
            "  /tool <name> <in>  = run a tool through the agent\n"
            "  /rea authorized <url> = authorized passive teardown\n"
            "  /memory ...        = recall, add, profile, backfill\n"
            "  /subagents ...     = status, roles, history, run\n"
            "  /browser ...       = status, open, text, click, fill, screenshot\n"
      "  /voice ...         = status, voices, speak, save, stop, auto, gender, set\n"
            "  /life ...          = status, goals, commitments, tick\n"
            "  /schedule ...      = list/add/remove/pause/resume/run scheduled prompts\n"
            "  /gateway ...       = messaging channel status and test sends\n"
            "  /plan              = toggle planner mode\n"
            "  /compact           = compact stored history into a checkpoint\n"
            "  /prompt            = prompt surface size and budget\n"
            "  /ref <id>          = read an offloaded tool output\n"
            "  /jobs ...          = list/show/toggle dynamic skills\n"
            "  /persona ...       = view or set GRID persona\n"
            "  /social ...        = Moltbook social platform\n"
            "  /pb ...            = PocketBase status/start/stop/sync\n"
            "  /export [fmt]      = export server chat history\n"
            "  /save              = save server conversation memory\n"
            "  /comms ...         = communication tools reference\n"
            "  /ctf ...           = local CTF sandbox\n"
            "  /game ...          = game worlds\n"
            "  /video ...         = local video editor (probe/cut/fit/caption/loudness/export)\n"
            "  /last30days ...    = recent social/web research (last 30 days)\n"
            "  /cli_harness ...   = CLI-Anything app harness catalog and runner\n"
            "  /machines ...      = run commands on named SSH/Docker machines\n"
            "  /catalog ...       = license-vetted skill/plugin catalog and importer\n"
            "  /ops ...           = audit [--fix], storage, prune, diagnostics\n"
            "  /gcal ...          = Google Calendar\n"
            "  /gsheet ...        = Google Sheets + Excel\n"
            "Type / to autocomplete; ↑↓ select, Tab complete."
        )

    def _local_command(self, raw: str) -> Tuple[int, Dict[str, Any]]:
        command = str(raw or "").strip()
        if not command.startswith("/"):
            return 400, {"ok": False, "error": "command must start with /"}
        name, _, args = command.partition(" ")
        name = name.lower()
        handlers = {
            "/help": self._cmd_help,
            "/memory": self._cmd_memory,
            "/security": self._cmd_security,
            "/subagents": self._cmd_subagents,
            "/browser": self._cmd_browser,
            "/voice": self._cmd_voice,
            "/life": self._cmd_life,
            "/schedule": self._cmd_schedule,
            "/gateway": self._cmd_gateway,
            "/rea": self._cmd_rea,
            "/plan": self._cmd_plan,
            "/compact": self._cmd_compact,
            "/prompt": self._cmd_prompt,
            "/ref": self._cmd_ref,
            "/jobs": self._cmd_jobs,
            "/pb": self._cmd_pb,
            "/persona": self._cmd_persona,
            "/social": self._cmd_social,
            "/comms": self._cmd_comms,
            "/ctf": self._cmd_ctf,
            "/game": self._cmd_game,
            "/video": self._cmd_video,
            "/last30days": self._cmd_last30days,
            "/cli_harness": self._cmd_cli_harness,
            "/machines": self._cmd_machines,
            "/catalog": self._cmd_catalog,
            "/ops": self._cmd_ops,
            "/gcal": self._cmd_gcal,
            "/gsheet": self._cmd_gsheet,
            "/save": self._cmd_save,
            "/export": self._cmd_export,
            "/model": self._cmd_model,
            "/tools": self._cmd_tools,
            "/pair": self._cmd_pair,
        }
        handler = handlers.get(name)
        if handler is None:
            return 400, {"ok": False, "error": f"unknown local command: {name}"}
        try:
            output = handler(args)
        except Exception as exc:
            return 500, {"ok": False, "error": f"{name} failed: {exc}"}
        if not isinstance(output, str):
            output = str(output)
        return 200, {"ok": True, "command": name, "output": output}

    def _clear_threads(self) -> Dict[str, Any]:
        cleared = self.threads.clear()
        return {
            "ok": True,
            "cleared": cleared,
            "message": f"Cleared {cleared} saved thread(s). Memory, profile and persona were not changed.",
        }

    def _rea_reports(self) -> List[Dict[str, Any]]:
        rows = []
        if not self.refs_dir.exists():
            return rows
        for manifest_path in sorted(self.refs_dir.glob("*/manifest.json")):
            directory = manifest_path.parent
            try:
                manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                continue
            rows.append(
                {
                    "id": directory.name,
                    "target": manifest.get("target", ""),
                    "host": manifest.get("host", ""),
                    "generated_at": manifest.get("generated_at", ""),
                    "backend": manifest.get("backend", ""),
                    "authorization": manifest.get("authorization", ""),
                    "counts": manifest.get("counts") or {},
                    "report_path": str(directory / "report.md"),
                    "screenshot_path": (
                        str(directory / "screenshot.png")
                        if (directory / "screenshot.png").exists()
                        else ""
                    ),
                }
            )
        rows.sort(key=lambda row: row.get("generated_at", ""), reverse=True)
        return rows

    def _rea_report(self, report_id: str) -> Optional[Dict[str, Any]]:
        if not ID_RE.match(report_id or ""):
            return None
        directory = self.refs_dir / report_id
        if not directory.is_dir():
            return None
        try:
            manifest = json.loads((directory / "manifest.json").read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            manifest = {}
        report_path = directory / "report.md"
        try:
            report = report_path.read_text(encoding="utf-8")[:MAX_REPORT_BYTES]
        except OSError:
            report = ""
        return {
            "id": report_id,
            "manifest": manifest,
            "report": report,
            "report_path": str(report_path),
            "screenshot_path": (
                str(directory / "screenshot.png")
                if (directory / "screenshot.png").exists()
                else ""
            ),
        }

    def _approval_callback(self, stream: SSEStream):
        def ask(tool_name: str, tool_input: str, risk: str) -> str:
            with self._approvals_lock:
                if tool_name.strip().lower() in self._tool_always:
                    return "yes"
            approval_id = f"apr_{uuid.uuid4().hex[:12]}"
            waiter = threading.Event()
            with self._approvals_lock:
                self._approvals[approval_id] = {
                    "event": waiter,
                    "decision": "",
                    "created": time.time(),
                    "tool": tool_name,
                }
            self._audit(f"ask {approval_id} {tool_name} {risk}")
            from grid_core.audit import redact_text

            stream.send(
                {
                    "type": "CUSTOM",
                    "name": "grid.approval_required",
                    "value": {
                        "approvalId": approval_id,
                        "tool": tool_name,
                        "input": redact_text(tool_input, limit=2000),
                        "risk": risk,
                    },
                }
            )
            approved = waiter.wait(timeout=APPROVAL_TIMEOUT_SECONDS)
            with self._approvals_lock:
                record = self._approvals.pop(approval_id, {})
            decision = "yes" if approved and record.get("decision") == "approve" else "no"
            self._audit(f"result {approval_id} {decision} timeout={not approved}")
            return decision

        return ask

    @staticmethod
    def _audit(message: str) -> None:
        try:
            RUN_DIR.mkdir(parents=True, exist_ok=True)
            with open(RUN_DIR / "api_approvals.log", "a", encoding="utf-8") as handle:
                handle.write(f"{_now()} {message}\n")
        except OSError:
            pass

    def _process_accepts_hook(self, name: str) -> bool:
        try:
            return name in inspect.signature(self.orchestrator.process).parameters
        except (TypeError, ValueError):
            return False

    @staticmethod
    def _tool_state_from_events(events: List[Dict[str, Any]]):
        tool_calls: Dict[str, Dict[str, Any]] = {}
        order: List[str] = []
        results: List[str] = []
        for event in events or []:
            if not isinstance(event, dict):
                continue
            kind = event.get("type")
            call_id = str(event.get("toolCallId") or "")
            if kind == "TOOL_CALL_START" and call_id:
                tool_calls[call_id] = {
                    "id": call_id,
                    "role": "tool",
                    "name": str(event.get("toolCallName") or ""),
                    "args": "",
                    "content": "",
                }
                if call_id not in order:
                    order.append(call_id)
            elif kind == "TOOL_CALL_ARGS" and call_id in tool_calls:
                delta = str(event.get("delta") or "")
                try:
                    parsed = json.loads(delta)
                except (TypeError, ValueError, json.JSONDecodeError):
                    parsed = None
                if isinstance(parsed, dict) and "input" in parsed:
                    tool_calls[call_id]["args"] = str(parsed.get("input") or "")
                else:
                    tool_calls[call_id]["args"] += delta
            elif kind == "TOOL_CALL_RESULT":
                content = str(event.get("content") or "")
                results.append(content)
                if call_id in tool_calls:
                    tool_calls[call_id]["content"] = content
            elif kind == "CUSTOM" and event.get("name") == "grid.ui":
                value = event.get("value")
                if isinstance(value, dict):
                    surface_call = str(value.get("toolCallId") or "")
                    if surface_call in tool_calls:
                        tool_calls[surface_call]["ui"] = value.get("root")
                        tool_calls[surface_call]["surfaceId"] = (
                            value.get("surfaceId") or ""
                        )
        return tool_calls, order, results

    def _execute_main_run(
        self,
        run_id: str,
        cancel_event: threading.Event,
        resume: bool,
    ) -> None:
        runtime = self.runtime
        Tools = getattr(runtime, "Tools", None)
        lock = self.run_lock or self._main_run_lock
        backend = getattr(self.orchestrator, "backend", None)
        model_name = str(getattr(backend, "model", "") or "")
        backend_type = str(getattr(backend, "type", "") or "")

        def emit(event: Dict[str, Any]) -> Optional[Dict[str, Any]]:
            return self.main_runs.emit(run_id, event)

        with lock:
            run = self.main_runs.store.get(run_id)
            if run is None:
                return
            thread_id = str(run.get("thread_id") or "")
            prompt = str(run.get("prompt") or "")
            if run.get("cancel_requested") or cancel_event.is_set():
                self.main_runs.finish_run(
                    run_id,
                    status="cancelled",
                    result="[Cancelled by user]",
                    terminal_event={
                        "type": "RUN_FINISHED",
                        "threadId": thread_id,
                        "runId": run_id,
                        "outcome": {"type": "cancelled"},
                    },
                )
                return
            self.main_runs.set_status(
                run_id,
                "running",
                model=model_name,
                backend=backend_type,
                active_approval="",
            )
            checkpoint_state = (
                run.get("checkpoint")
                if resume and isinstance(run.get("checkpoint"), dict)
                else None
            )
            started_at = float(run.get("started_at") or time.time())
            client_header = str(run.get("client") or "").lower()
            if hasattr(backend, "reset_usage"):
                try:
                    backend.reset_usage()
                except Exception:
                    pass

            if not resume:
                emit(
                    {
                        "type": "RUN_STARTED",
                        "threadId": thread_id,
                        "runId": run_id,
                        "protocolVersion": PROTOCOL_VERSION,
                    }
                )
                emit({"type": "STEP_STARTED", "stepName": "agent"})
            else:
                emit(
                    {
                        "type": "CUSTOM",
                        "name": "grid.run_resumed",
                        "value": {
                            "runId": run_id,
                            "threadId": thread_id,
                            "resumeCount": int(run.get("resume_count") or 0),
                        },
                    }
                )

            def sink(event: Dict[str, Any]) -> None:
                emit(event)

            def approval_callback(
                tool_name: str, tool_input: str, risk: str
            ) -> str:
                try:
                    if str(tool_name or "").strip().lower() in self._tool_always:
                        return "yes"
                    return self.main_runs.request_approval(
                        run_id, tool_name, tool_input, risk
                    )
                except Exception:
                    return "no"

            policy = policy_from_config(
                self.config or {},
                approval_callback=approval_callback,
            )

            def steer_provider():
                return self.main_runs.consume_steering(run_id)

            def checkpoint_cb(state: Dict[str, Any]) -> None:
                self.main_runs.save_checkpoint(run_id, state)

            message_started = False
            streamed_text = ""
            stream_buffer = ""
            stream_toolish = False
            stream_decided = False
            message_id = f"msg_{uuid.uuid4().hex[:16]}"
            step_name = "agent"

            def _start_message() -> None:
                nonlocal message_started
                if not message_started:
                    emit(
                        {
                            "type": "TEXT_MESSAGE_START",
                            "messageId": message_id,
                            "role": "assistant",
                        }
                    )
                    message_started = True

            def _send_delta(value: str) -> None:
                nonlocal streamed_text
                if not value:
                    return
                _start_message()
                emit(
                    {
                        "type": "TEXT_MESSAGE_CONTENT",
                        "messageId": message_id,
                        "delta": value,
                    }
                )
                streamed_text += value

            def _stream_cb(chunk: str) -> None:
                nonlocal stream_buffer, stream_decided, stream_toolish
                text = str(chunk or "")
                if not text or stream_toolish:
                    return
                stream_buffer += text
                if not stream_decided:
                    if re.search(
                        r"(?i)(?:TOOL_CALL:|\[Tool:|<\|tool_call\|>|Using tool:)",
                        stream_buffer,
                    ):
                        stream_toolish = True
                        stream_decided = True
                        stream_buffer = ""
                        return
                    if len(stream_buffer) >= 64:
                        stream_decided = True
                        _send_delta(stream_buffer)
                        stream_buffer = ""
                    return
                _send_delta(text)
                stream_buffer = ""

            assistant_text = ""
            previous_cancel = getattr(Tools, "cancel_token", None) if Tools else None
            try:
                if Tools is not None:
                    try:
                        Tools.cancel_token = cancel_event
                    except Exception:
                        pass
                runtime.set_event_sink(sink)
                runtime.set_policy_override(policy)
                process_kwargs: Dict[str, Any] = {
                    "stream": True,
                    "stream_cb": _stream_cb,
                }
                if self._process_accepts_hook("steer_provider"):
                    process_kwargs["steer_provider"] = steer_provider
                if self._process_accepts_hook("checkpoint"):
                    process_kwargs["checkpoint"] = checkpoint_cb
                if checkpoint_state is not None and self._process_accepts_hook(
                    "resume_state"
                ):
                    process_kwargs["resume_state"] = checkpoint_state
                reply = self.orchestrator.process(prompt, **process_kwargs)
                assistant_text = "" if reply is None else str(reply)
            finally:
                try:
                    runtime.set_event_sink(None)
                    runtime.set_policy_override(None)
                except Exception:
                    pass
                if Tools is not None:
                    try:
                        Tools.cancel_token = previous_cancel
                    except Exception:
                        pass

            current_run = self.main_runs.store.get(run_id) or run
            cancelled = bool(
                cancel_event.is_set() or current_run.get("cancel_requested")
            )
            if cancelled and assistant_text.startswith("[Cancelled by user]"):
                assistant_text = assistant_text.split("\n", 1)[1].strip() if "\n" in assistant_text else ""
            display_text = assistant_text
            cleaner = getattr(runtime, "strip_markdown", None)
            if callable(cleaner):
                display_text = cleaner(display_text)
            tool_calls, tool_order, tool_results = self._tool_state_from_events(
                current_run.get("events") or []
            )
            if tool_results:
                cleaned = re.sub(
                    r"^\[Tool:\s*[^\]]+\]\s*\n?", "", assistant_text
                ).strip()
                normalized = [
                    result.strip() for result in tool_results if result.strip()
                ]
                if cleaned and any(cleaned == result for result in normalized):
                    display_text = ""
                elif assistant_text.strip() in normalized:
                    display_text = ""
            usage = getattr(backend, "last_usage", {}) or {}
            input_tokens = int(usage.get("input", 0) or 0)
            output_tokens = int(usage.get("output", 0) or 0)
            estimated = False
            if not input_tokens and not output_tokens:
                input_tokens = max(1, len(prompt) // 4)
                output_tokens = max(0, len(display_text) // 4)
                estimated = True
            try:
                from grid_context import merge_compression_info

                context_payload = merge_compression_info(
                    getattr(self.orchestrator, "last_context_breakdown", None),
                    getattr(backend, "last_compression", None),
                )
            except Exception:
                context_payload = {}
            emit(
                {
                    "type": "CUSTOM",
                    "name": "grid.stats",
                    "value": {
                        "durationMs": max(
                            0, int((time.time() - started_at) * 1000)
                        ),
                        "inputTokens": input_tokens,
                        "outputTokens": output_tokens,
                        "totalTokens": input_tokens + output_tokens,
                        "model": getattr(backend, "model", ""),
                        "toolCalls": len(tool_results),
                        "estimated": estimated,
                        "context": context_payload,
                        "prompt": dict(
                            getattr(self.orchestrator, "last_prompt_stats", {}) or {}
                        ),
                    },
                }
            )
            if not stream_toolish:
                if stream_buffer:
                    _send_delta(stream_buffer)
                    stream_buffer = ""
                if not message_started and display_text:
                    _send_delta(display_text)
                if message_started:
                    emit(
                        {"type": "TEXT_MESSAGE_END", "messageId": message_id}
                    )
            elif display_text:
                _send_delta(display_text)
                if message_started:
                    emit(
                        {"type": "TEXT_MESSAGE_END", "messageId": message_id}
                    )
            try:
                from grid_core.voice import voice_auto_speak

                loader = getattr(runtime, "load_config", None)
                voice_cfg = loader() if callable(loader) else {}
                if voice_cfg and client_header != "web":
                    voice_auto_speak(display_text, voice_cfg)
            except Exception:
                pass
            emit({"type": "STEP_FINISHED", "stepName": step_name})

            current_run = self.main_runs.store.get(run_id) or current_run
            incoming = [
                {
                    "id": str(message.get("id") or f"msg_{uuid.uuid4().hex[:12]}"),
                    "role": str(message.get("role") or "user"),
                    "content": message.get("content") or "",
                }
                for message in (current_run.get("incoming") or [])
                if isinstance(message, dict)
                and message.get("role") in {"user", "assistant"}
            ]
            turn_messages = list(incoming)
            for index, item in enumerate(
                current_run.get("steering_applied") or []
            ):
                if not isinstance(item, dict):
                    continue
                text = str(item.get("text") or "").strip()
                if not text:
                    continue
                turn_messages.append(
                    {
                        "id": str(item.get("id") or f"steer_{index}"),
                        "role": "user",
                        "content": text,
                    }
                )
            turn_messages.extend(
                tool_calls[call_id]
                for call_id in tool_order
                if call_id in tool_calls
            )
            turn_messages.append(
                {
                    "id": message_id,
                    "role": "assistant",
                    "content": display_text,
                }
            )
            existing = self.threads.get(thread_id) or {}
            prior = existing.get("messages") if isinstance(existing, dict) else None
            if isinstance(prior, list) and len(incoming) <= 1:
                stored = list(prior) + turn_messages
            else:
                stored = turn_messages
            if assistant_text or tool_calls or cancelled:
                self.threads.put(thread_id, stored)
            if assistant_text and not cancelled:
                try:
                    self._record_turn(
                        prompt, assistant_text, session_id=thread_id
                    )
                except Exception:
                    pass
            status = "cancelled" if cancelled else "completed"
            outcome_type = "cancelled" if cancelled else "success"
            self.main_runs.finish_run(
                run_id,
                status=status,
                result=assistant_text,
                display_text=display_text,
                terminal_event={
                    "type": "RUN_FINISHED",
                    "threadId": thread_id,
                    "runId": run_id,
                    "outcome": {"type": outcome_type},
                },
            )

    def _write_sse_headers(self, handler: "BaseHTTPRequestHandler") -> None:
        handler.close_connection = True
        handler.send_response(200)
        handler.send_header("Content-Type", "text/event-stream; charset=utf-8")
        handler.send_header("Cache-Control", "no-cache")
        handler.send_header("Connection", "close")
        handler.send_header("X-Accel-Buffering", "no")
        handler.end_headers()

    def _serve_run_stream(
        self,
        run_id: str,
        handler: "BaseHTTPRequestHandler",
        after_seq: int = 0,
        ensure_started: bool = False,
    ) -> None:
        try:
            clean_run_id = validate_run_id(run_id)
        except MainRunError as exc:
            self._json(handler, 400, {"ok": False, "error": str(exc)})
            return
        run_record = self.main_runs.store.get(clean_run_id)
        if run_record is None:
            self._json(handler, 404, {"ok": False, "error": "run not found"})
            return
        stream = None
        subscriber = None
        try:
            self._write_sse_headers(handler)
            stream = SSEStream(handler.wfile)
            if ensure_started:
                has_start = any(
                    isinstance(event, dict)
                    and event.get("type") == "RUN_STARTED"
                    and int(event.get("seq") or 0) > int(after_seq or 0)
                    for event in (run_record.get("events") or [])
                )
                if not has_start:
                    stream.send(
                        {
                            "type": "RUN_STARTED",
                            "threadId": str(run_record.get("thread_id") or ""),
                            "runId": clean_run_id,
                            "protocolVersion": PROTOCOL_VERSION,
                        }
                    )
            subscriber, _info, error = self.main_runs.subscribe(
                clean_run_id, after_seq
            )
            if subscriber is None:
                stream.send(
                    {
                        "type": "RUN_ERROR",
                        "message": error or "run not found",
                        "code": "grid_run_not_found",
                    }
                )
                return
            while True:
                try:
                    event = subscriber.get(timeout=0.25)
                except queue.Empty:
                    run = self.main_runs.store.get(clean_run_id) or {}
                    status = str(run.get("status") or "")
                    if status not in (
                        "completed",
                        "error",
                        "failed",
                        "cancelled",
                        "timeout",
                    ):
                        continue
                    terminal_sent = False
                    while True:
                        try:
                            pending = subscriber.get_nowait()
                        except queue.Empty:
                            break
                        if not isinstance(pending, dict) or pending.get("internal"):
                            continue
                        if not stream.send(pending):
                            terminal_sent = True
                            break
                        if pending.get("type") in ("RUN_FINISHED", "RUN_ERROR"):
                            terminal_sent = True
                            break
                    if not terminal_sent:
                        if status in ("error", "failed", "timeout"):
                            stream.send(
                                {
                                    "type": "RUN_ERROR",
                                    "message": str(
                                        run.get("error") or "Run failed"
                                    ),
                                    "code": "grid_run_failed",
                                    "threadId": str(run.get("thread_id") or ""),
                                    "runId": clean_run_id,
                                }
                            )
                        else:
                            outcome = (
                                "cancelled"
                                if status == "cancelled"
                                else "success"
                            )
                            stream.send(
                                {
                                    "type": "RUN_FINISHED",
                                    "threadId": str(run.get("thread_id") or ""),
                                    "runId": clean_run_id,
                                    "outcome": {"type": outcome},
                                }
                            )
                    break
                if not isinstance(event, dict) or event.get("internal"):
                    continue
                if not stream.send(event):
                    break
                if event.get("type") in ("RUN_FINISHED", "RUN_ERROR"):
                    break
        except (BrokenPipeError, ConnectionResetError, OSError):
            pass
        finally:
            if subscriber is not None:
                self.main_runs.unsubscribe(clean_run_id, subscriber)
            if stream is not None:
                try:
                    stream.close()
                except Exception:
                    pass

    def _agent_side(self, body: Dict[str, Any]) -> Tuple[int, Dict[str, Any]]:
        """One-shot side chat about the current thread without touching tools/runs."""
        question = str(body.get("question") or body.get("prompt") or "").strip()
        api_cfg = (
            self.config.get("api") if isinstance(self.config, dict) else {}
        )
        api_cfg = api_cfg if isinstance(api_cfg, dict) else {}
        try:
            max_question = int(
                api_cfg.get("side_chat_max_question_chars") or 4000
            )
        except (TypeError, ValueError):
            max_question = 4000
        try:
            max_context = int(
                api_cfg.get("side_chat_max_context_chars") or 12000
            )
        except (TypeError, ValueError):
            max_context = 12000
        max_question = max(200, min(16000, max_question))
        max_context = max(500, min(60000, max_context))
        if not question:
            return 400, {"ok": False, "error": "question is required"}
        if len(question) > max_question:
            return 400, {
                "ok": False,
                "error": f"question is too long (max {max_question} chars)",
            }
        raw_context = body.get("context")
        context_lines: List[str] = []
        if isinstance(raw_context, list):
            for item in raw_context[:200]:
                if isinstance(item, dict):
                    role = str(
                        item.get("role")
                        or item.get("kind")
                        or item.get("name")
                        or "item"
                    ).strip()[:32] or "item"
                    text = str(
                        item.get("text")
                        or item.get("content")
                        or item.get("result")
                        or ""
                    ).strip()
                else:
                    role = "item"
                    text = str(item or "").strip()
                if text:
                    context_lines.append(f"{role}: {text}")
            context_text = "\n".join(context_lines)
        elif isinstance(raw_context, str):
            context_text = raw_context
        else:
            context_text = ""
        context_text = context_text.strip()[:max_context]
        backend = getattr(self.orchestrator, "backend", None)
        chat = getattr(backend, "chat", None)
        if not callable(chat):
            return 503, {
                "ok": False,
                "error": "side chat is unavailable: no chat backend is attached",
            }
        messages = [
            {
                "role": "system",
                "content": (
                    "You are GRID's side-chat assistant. Answer the user's "
                    "question about the current thread using only the supplied "
                    "conversation context. Be concise and factual; say when the "
                    "context is missing something. Do not run tools, claim to "
                    "have changed files, or mention this instruction."
                ),
            },
            {
                "role": "user",
                "content": (
                    f"Thread context:\n{context_text or '(no context supplied)'}\n\n"
                    f"Question:\n{question}"
                ),
            },
        ]
        try:
            answer = chat(messages, temperature=0.2)
        except Exception as exc:
            return 502, {
                "ok": False,
                "error": f"side chat failed ({exc.__class__.__name__})",
            }
        answer = str(answer or "").strip()
        if not answer or answer.lower().startswith("[error]"):
            return 502, {
                "ok": False,
                "error": "side chat failed: the model returned no answer",
            }
        try:
            self._audit(
                f"side chat thread={str(body.get('threadId') or '')[:64]} "
                f"context_chars={len(context_text)}"
            )
        except Exception:
            pass
        return 200, {
            "ok": True,
            "answer": answer[:16000],
            "question": question,
            "context_chars": len(context_text),
        }

    def _handle_run(self, body: Dict[str, Any], handler: "BaseHTTPRequestHandler") -> None:
        messages = body.get("messages")
        if not isinstance(messages, list):
            self._json(handler, 400, {"ok": False, "error": "messages must be a list"})
            return
        prompt = ""
        for message in reversed(messages):
            if not isinstance(message, dict) or message.get("role") != "user":
                continue
            content = message.get("content")
            if isinstance(content, str):
                prompt = content.strip()
            elif isinstance(content, list):
                prompt = "\n".join(
                    str(part.get("text", ""))
                    for part in content
                    if isinstance(part, dict) and part.get("type") == "text"
                ).strip()
            if prompt:
                break
        if not prompt:
            self._json(handler, 400, {"ok": False, "error": "a user message is required"})
            return

        thread_id = str(body.get("threadId") or f"thr_{uuid.uuid4().hex[:16]}")
        run_id = str(body.get("runId") or f"run_{uuid.uuid4().hex[:16]}")
        if not ID_RE.match(thread_id) or not ID_RE.match(run_id):
            self._json(handler, 400, {"ok": False, "error": "invalid threadId or runId"})
            return
        try:
            validate_run_id(run_id)
        except MainRunError as exc:
            self._json(handler, 400, {"ok": False, "error": str(exc)})
            return
        existing = self.main_runs.store.get(run_id)
        if existing is not None:
            after = 0
            try:
                after = max(0, int(body.get("after") or 0))
            except (TypeError, ValueError):
                after = 0
            self._serve_run_stream(run_id, handler, after_seq=after)
            return
        incoming = [
            {
                "id": str(message.get("id") or f"msg_{uuid.uuid4().hex[:12]}"),
                "role": str(message.get("role") or "user"),
                "content": message.get("content") or "",
            }
            for message in messages
            if isinstance(message, dict)
            and message.get("role") in {"user", "assistant"}
        ]
        client_header = ""
        try:
            client_header = str(handler.headers.get("X-Grid-Client", "") or "")
        except Exception:
            client_header = ""
        backend = getattr(self.orchestrator, "backend", None)
        display_prompt = str(
            body.get("displayPrompt")
            or body.get("display_prompt")
            or prompt
        )
        record = new_run_record(
            run_id=run_id,
            thread_id=thread_id,
            prompt=prompt,
            display_prompt=display_prompt,
            incoming=incoming,
            client=client_header,
            model=str(getattr(backend, "model", "") or ""),
            backend=str(getattr(backend, "type", "") or ""),
        )
        try:
            self.main_runs.create_run(record)
        except MainRunError as exc:
            self._json(handler, 409, {"ok": False, "error": str(exc)})
            return
        ok, error, _summary = self.main_runs.start_run(run_id, resume=False)
        if not ok:
            self._json(handler, 409, {"ok": False, "error": error})
            return
        self._serve_run_stream(run_id, handler, after_seq=0)

    def _resolve_run_id_from_body(
        self,
        body: Dict[str, Any],
        *,
        active_only: bool = False,
    ) -> str:
        run_id = str(body.get("runId") or body.get("run_id") or "").strip()
        if run_id:
            return run_id
        thread_id = str(
            body.get("threadId") or body.get("thread_id") or ""
        ).strip()
        if thread_id and ID_RE.match(thread_id):
            found = self.main_runs.latest_run_id(
                thread_id=thread_id, active_only=active_only
            )
            if found:
                return found
        return self.main_runs.latest_run_id(active_only=active_only)

    def _handle_resume(
        self, body: Dict[str, Any], handler: "BaseHTTPRequestHandler"
    ) -> None:
        run_id = self._resolve_run_id_from_body(body, active_only=False)
        if not run_id:
            self._json(handler, 404, {"ok": False, "error": "no run to resume"})
            return
        run = self.main_runs.store.get(run_id)
        if run is None:
            self._json(handler, 404, {"ok": False, "error": "run not found"})
            return
        try:
            after = int(
                body.get("after")
                if body.get("after") is not None
                else body.get("afterSeq") or 0
            )
        except (TypeError, ValueError):
            after = 0
        after = max(0, after)
        status = str(run.get("status") or "")
        if (
            status not in ("completed", "error", "failed", "cancelled", "timeout")
            and not self.main_runs.is_active(run_id)
            and status in ("queued", "running", "resuming")
        ):
            self.main_runs.start_run(run_id, resume=True)
        is_agui_client = isinstance(body.get("messages"), list)
        self._serve_run_stream(
            run_id,
            handler,
            after_seq=after,
            ensure_started=is_agui_client,
        )

    def _handle_steer(self, body: Dict[str, Any]) -> Tuple[int, Dict[str, Any]]:
        run_id = self._resolve_run_id_from_body(body, active_only=True)
        if not run_id:
            return 404, {"ok": False, "error": "no active run to steer"}
        text = str(body.get("text") or body.get("message") or body.get("input") or "")
        return self.main_runs.steer(run_id, text)

    def _handle_cancel(self, body: Dict[str, Any]) -> Tuple[int, Dict[str, Any]]:
        run_id = self._resolve_run_id_from_body(body, active_only=True)
        if not run_id:
            return 404, {"ok": False, "error": "no active run to cancel"}
        return self.main_runs.cancel_run(run_id)

    def _agent_runs_payload(
        self,
        *,
        active_only: bool = False,
        thread_id: str = "",
        limit: int = 50,
    ) -> Dict[str, Any]:
        return {
            "ok": True,
            "runs": self.main_runs.list_runs(
                active_only=active_only,
                thread_id=thread_id,
                limit=max(1, min(200, int(limit))),
            ),
        }

    def _agent_run_detail(self, run_id: str) -> Tuple[int, Dict[str, Any]]:
        run = self.main_runs.store.get(run_id)
        if run is None:
            return 404, {"ok": False, "error": "run not found"}
        summary = self.main_runs.summary(run)
        return 200, {"ok": True, "run": summary}

    def _handle_approval(self, approval_id: str, body: Dict[str, Any]) -> Tuple[int, Dict[str, Any]]:
        decision = str(body.get("decision") or "").strip().lower()
        if decision not in {"approve", "deny", "always"}:
            return 400, {"ok": False, "error": "decision must be approve, deny or always"}
        with self._approvals_lock:
            record = self._approvals.get(approval_id)
        if record is not None:
            with self._approvals_lock:
                if decision == "always":
                    tool = str(record.get("tool") or "").strip().lower()
                    if tool:
                        self._tool_always.add(tool)
                    record["decision"] = "approve"
                else:
                    record["decision"] = decision
                record["event"].set()
            self._audit(f"decision {approval_id} {decision}")
            return 200, {"ok": True, "approvalId": approval_id, "decision": decision}
        resolved = self.main_runs.resolve_approval(approval_id, decision)
        if resolved is None:
            return 404, {"ok": False, "error": "approval not found"}
        if decision == "always":
            tool = str(resolved.get("tool") or "").strip().lower()
            if tool:
                self._tool_always.add(tool)
        self._audit(f"decision {approval_id} {decision}")
        return 200, {
            "ok": True,
            "approvalId": approval_id,
            "decision": decision,
            "runId": str(resolved.get("runId") or ""),
            "duplicate": bool(resolved.get("duplicate")),
        }

    # ── HTTP plumbing ────────────────────────────────────────

    @staticmethod
    def _json(handler: "BaseHTTPRequestHandler", code: int, payload: Dict[str, Any]) -> None:
        raw = json.dumps(payload).encode("utf-8")
        handler.send_response(code)
        handler.send_header("Content-Type", "application/json; charset=utf-8")
        handler.send_header("Content-Length", str(len(raw)))
        handler.send_header("Cache-Control", "no-store")
        handler.end_headers()
        try:
            handler.wfile.write(raw)
        except OSError:
            pass

    @staticmethod
    def _json_with_cookie(
        handler: "BaseHTTPRequestHandler",
        code: int,
        payload: Dict[str, Any],
        set_cookie: str,
    ) -> None:
        raw = json.dumps(payload).encode("utf-8")
        handler.send_response(code)
        handler.send_header("Content-Type", "application/json; charset=utf-8")
        handler.send_header("Content-Length", str(len(raw)))
        handler.send_header("Cache-Control", "no-store")
        if set_cookie:
            handler.send_header("Set-Cookie", set_cookie)
        handler.end_headers()
        try:
            handler.wfile.write(raw)
        except OSError:
            pass

    def _handler(self):
        server = self

        class Handler(BaseHTTPRequestHandler):
            server_version = "GRIDAPI/1.0"
            protocol_version = "HTTP/1.1"

            def log_message(self, *_args):
                return

            def _cookie_value(self, name: str) -> str:
                header = self.headers.get("Cookie", "") or ""
                for part in header.split(";"):
                    key, sep, value = part.strip().partition("=")
                    if sep and key.strip() == name:
                        return value.strip()
                return ""

            def _web_session_token(self) -> str:
                return self._cookie_value(WEB_SESSION_COOKIE)

            def _bearer_valid(self, allow_dna: bool = False) -> bool:
                header = self.headers.get("Authorization", "")
                if not header.startswith("Bearer "):
                    return False
                token = header[7:].strip()
                if hmac.compare_digest(token, server.token):
                    return True
                return bool(
                    allow_dna
                    and server.dna_token
                    and hmac.compare_digest(token, server.dna_token)
                )

            def _authorized(self, allow_dna: bool = False) -> bool:
                if self._bearer_valid(allow_dna=allow_dna):
                    return True
                return server._web_session_valid(self._web_session_token())

            def _origin_ok(self) -> bool:
                origin = self.headers.get("Origin", "") or ""
                if not origin:
                    return True
                try:
                    parsed = urlparse(origin)
                except Exception:
                    return False
                if parsed.scheme not in ("http", "https"):
                    return False
                host = (self.headers.get("Host", "") or "").strip().lower()
                if parsed.netloc.lower() == host:
                    return True
                loopback = {"localhost", "127.0.0.1", "::1", "[::1]"}
                origin_host = (parsed.hostname or "").lower()
                host_name = host.split(":", 1)[0]
                return origin_host in loopback and host_name in loopback

            def _read_json(self, max_bytes: int = MAX_BODY_BYTES) -> Dict[str, Any]:
                self._last_raw_body = b""
                try:
                    length = int(self.headers.get("Content-Length") or 0)
                except ValueError:
                    return {}
                if length <= 0 or length > max_bytes:
                    return {}
                try:
                    raw = self.rfile.read(length) or b"{}"
                    self._last_raw_body = raw
                    payload = json.loads(raw)
                except (ValueError, json.JSONDecodeError):
                    return {}
                return payload if isinstance(payload, dict) else {}

            def do_GET(self):
                raw_path = urlparse(self.path).path
                if not raw_path.startswith("/api/"):
                    server._serve_web(self, raw_path)
                    return
                path = raw_path.rstrip("/")
                if raw_path.startswith("/api/v1/gateway/inbound/"):
                    channel = unquote(
                        raw_path[len("/api/v1/gateway/inbound/"):].rstrip("/")
                    )
                    if channel and "/" not in channel:
                        query = {
                            key: values[-1]
                            for key, values in parse_qs(
                                urlparse(self.path).query
                            ).items()
                            if values
                        }
                        code, text = server.gateway.verify_inbound(channel, query)
                        if code == 200:
                            raw = text.encode("utf-8")
                            self.send_response(200)
                            self.send_header(
                                "Content-Type", "text/plain; charset=utf-8"
                            )
                            self.send_header("Content-Length", str(len(raw)))
                            self.end_headers()
                            try:
                                self.wfile.write(raw)
                            except OSError:
                                pass
                            return
                        server._json(self, code, {"ok": False, "error": text})
                        return
                allow_dna = path == "/api/v1/dna" or path.startswith("/api/v1/dna/")
                if not self._authorized(allow_dna=allow_dna):
                    server._json(self, 401, {"ok": False, "error": "unauthorized"})
                    return
                if path == "/api/v1/health":
                    server._json(self, 200, server._payload())
                elif path == "/api/v1/model":
                    server._json(self, 200, server._model_info())
                elif path == "/api/v1/provider":
                    server._json(self, 200, server._provider_info())
                elif path == "/api/v1/life/status":
                    code, payload = server._life_status()
                    server._json(self, code, payload)
                elif path == "/api/v1/gateway":
                    server._json(self, 200, server.gateway.status())
                elif path == "/api/v1/schedules":
                    server._json(self, 200, server._schedules_list())
                elif path in ("/api/v1/update", "/api/v1/update/status"):
                    query = parse_qs(urlparse(self.path).query)
                    check = str(
                        (query.get("check") or ["0"])[0]
                    ).strip().lower() in ("1", "true", "yes")
                    code, payload = server._update_status(check=check)
                    server._json(self, code, payload)
                elif path == "/api/v1/pair/code":
                    server._json(
                        self,
                        200,
                        {
                            "ok": True,
                            "url": f"http://{server._lan_ip()}:{server.port}",
                            **server.pairing.status(),
                        },
                    )
                elif path == "/api/v1/dna/rooms":
                    query = parse_qs(urlparse(self.path).query)
                    include_archived = str(
                        query.get("include_archived", ["0"])[0]
                    ).lower() in ("1", "true", "yes")
                    server._json(
                        self,
                        200,
                        {
                            "ok": True,
                            "rooms": server.dna.list_rooms(
                                include_archived=include_archived
                            ),
                        },
                    )
                elif path == "/api/v1/dna/generations":
                    server._json(
                        self,
                        200,
                        {"ok": True, "generations": server._dna_generations()},
                    )
                elif path == "/api/v1/dna/drafts":
                    code, payload = server._dna_drafts_list()
                    server._json(self, code, payload)
                elif path.startswith("/api/v1/dna/drafts/"):
                    draft_id = unquote(path[len("/api/v1/dna/drafts/"):])
                    code, payload = server._dna_draft_detail(draft_id)
                    server._json(self, code, payload)
                elif path.startswith("/api/v1/dna/proposals/"):
                    rest = unquote(path[len("/api/v1/dna/proposals/"):])
                    if rest.endswith("/diff"):
                        proposal_id = rest[: -len("/diff")]
                        code, payload = server._dna_diff(proposal_id)
                        server._json(self, code, payload)
                    else:
                        server._json(self, 404, {"ok": False, "error": "not found"})
                elif path.startswith("/api/v1/dna/rooms/"):
                    rest = unquote(path[len("/api/v1/dna/rooms/"):])
                    if rest.endswith("/events"):
                        room_id = rest[: -len("/events")]
                        try:
                            after = int(
                                parse_qs(urlparse(self.path).query)
                                .get("after", ["0"])[0]
                            )
                        except (TypeError, ValueError):
                            after = 0
                        server._dna_events(self, room_id, after)
                        return
                    if "/" in rest:
                        server._json(self, 404, {"ok": False, "error": "not found"})
                        return
                    try:
                        after = int(
                            parse_qs(urlparse(self.path).query)
                            .get("after", ["0"])[0]
                        )
                    except (TypeError, ValueError):
                        after = 0
                    try:
                        room, messages = server.dna.get_room(rest, after)
                        server._json(
                            self,
                            200,
                            {"ok": True, "room": room, "messages": messages},
                        )
                    except DnaNotFound as exc:
                        server._json(self, 404, {"ok": False, "error": str(exc)})
                    except DnaError as exc:
                        server._json(self, 400, {"ok": False, "error": str(exc)})
                elif path == "/api/v1/ui/catalog":
                    from grid_ui import catalog

                    server._json(
                        self,
                        200,
                        {"ok": True, "catalog": catalog()},
                    )
                elif path == "/api/v1/tools":
                    server._json(self, 200, server._tools_info())
                elif path == "/api/v1/commands":
                    server._json(self, 200, server._commands_info())
                elif path == "/api/v1/security":
                    server._json(self, 200, server._security_info())
                elif path == "/api/v1/apikeys":
                    server._json(self, 200, server._apikey_status())
                elif path == "/api/v1/subagents":
                    server._json(self, 200, server._subagents_info())
                elif path == "/api/v1/browser":
                    server._json(self, 200, server._browser_info())
                elif path == "/api/v1/voice":
                    server._json(self, 200, server._voice_info())
                elif path == "/api/v1/stt/status":
                    server._json(self, 200, server._stt_status())
                elif path == "/api/v1/canvas":
                    server._json(self, 200, server._canvas_load())
                elif path == "/api/v1/memory":
                    server._json(self, 200, server._memory_info())
                elif path == "/api/v1/memory/search":
                    query = parse_qs(urlparse(self.path).query)
                    q = str((query.get("q") or [""])[0]).strip()
                    try:
                        limit = int((query.get("limit") or ["5"])[0])
                    except ValueError:
                        limit = 5
                    server._json(self, 200, server._memory_search(q, limit=max(1, min(limit, 20))))
                elif path == "/api/v1/agent/runs":
                    query = parse_qs(urlparse(self.path).query)
                    active_flag = str(
                        (query.get("active") or ["0"])[0]
                    ).strip().lower() in ("1", "true", "yes", "on")
                    thread_filter = str(
                        (
                            query.get("threadId")
                            or query.get("thread_id")
                            or [""]
                        )[0]
                    ).strip()
                    try:
                        limit_value = int((query.get("limit") or ["50"])[0])
                    except (TypeError, ValueError):
                        limit_value = 50
                    server._json(
                        self,
                        200,
                        server._agent_runs_payload(
                            active_only=active_flag,
                            thread_id=thread_filter,
                            limit=limit_value,
                        ),
                    )
                elif path.startswith("/api/v1/agent/runs/"):
                    run_id = unquote(path[len("/api/v1/agent/runs/") :])
                    code, payload = server._agent_run_detail(run_id)
                    server._json(self, code, payload)
                elif path == "/api/v1/threads":
                    server._json(self, 200, {"ok": True, "threads": server.threads.summaries()})
                elif path.startswith("/api/v1/threads/"):
                    thread_id = unquote(path[len("/api/v1/threads/"):])
                    thread = server.threads.get(thread_id)
                    if thread is None:
                        server._json(self, 404, {"ok": False, "error": "thread not found"})
                    else:
                        server._json(self, 200, {"ok": True, "thread": thread})
                elif path == "/api/v1/rea/reports":
                    server._json(self, 200, {"ok": True, "reports": server._rea_reports()})
                elif path.startswith("/api/v1/rea/reports/"):
                    rest = unquote(path[len("/api/v1/rea/reports/"):])
                    if rest.endswith("/screenshot"):
                        report_id = rest[: -len("/screenshot")]
                        report = server._rea_report(report_id)
                        screenshot = (
                            server.refs_dir / report_id / "screenshot.png"
                            if report
                            else None
                        )
                        if not screenshot or not screenshot.exists():
                            server._json(self, 404, {"ok": False, "error": "screenshot not found"})
                            return
                        raw = screenshot.read_bytes()
                        self.send_response(200)
                        self.send_header("Content-Type", "image/png")
                        self.send_header("Content-Length", str(len(raw)))
                        self.send_header("Cache-Control", "no-store")
                        self.end_headers()
                        try:
                            self.wfile.write(raw)
                        except OSError:
                            pass
                        return
                    report = server._rea_report(rest)
                    if report is None:
                        server._json(self, 404, {"ok": False, "error": "report not found"})
                    else:
                        server._json(self, 200, {"ok": True, "report": report})
                else:
                    server._json(self, 404, {"ok": False, "error": "not found"})

            def do_POST(self):
                path = urlparse(self.path).path.rstrip("/")
                if path == "/api/v1/pair":
                    body = self._read_json()
                    code, payload = server._pair_device(body, self.client_address[0])
                    server._json(self, code, payload)
                    return
                if path == "/api/v1/web/session":
                    body = self._read_json()
                    if not str(body.get("code") or "").strip() and self._bearer_valid():
                        token, expires_in = server._create_web_session(
                            self.client_address[0]
                        )
                        server._json_with_cookie(
                            self,
                            200,
                            {
                                "ok": True,
                                "protocol": PROTOCOL_VERSION,
                                "expires_in": expires_in,
                                "message": "Signed in to GRID web",
                            },
                            server._web_cookie(
                                token,
                                expires_in,
                                secure=server._forwarded_https(self.headers),
                            ),
                        )
                        return
                    code, payload, token, expires_in = server._web_login(
                        body, self.client_address[0]
                    )
                    cookie = (
                        server._web_cookie(
                            token,
                            expires_in,
                            secure=server._forwarded_https(self.headers),
                        )
                        if token
                        else ""
                    )
                    server._json_with_cookie(self, code, payload, cookie)
                    return
                if path == "/api/v1/web/logout":
                    self._read_json()
                    token = self._web_session_token()
                    if token:
                        server._revoke_web_session(token)
                    server._json_with_cookie(
                        self,
                        200,
                        {"ok": True, "message": "Signed out of GRID web"},
                        server._web_cookie(
                            "",
                            0,
                            secure=server._forwarded_https(self.headers),
                        ),
                    )
                    return
                if path.startswith("/api/v1/gateway/inbound/"):
                    channel = unquote(path[len("/api/v1/gateway/inbound/"):])
                    if not channel or "/" in channel:
                        server._json(self, 404, {"ok": False, "error": "not found"})
                        return
                    body = self._read_json()
                    code, payload = server._gateway_inbound(
                        channel,
                        body,
                        self.headers,
                        raw_body=getattr(self, "_last_raw_body", b""),
                    )
                    server._json(self, code, payload)
                    return
                if not self._authorized(allow_dna=path.startswith("/api/v1/dna/")):
                    self._read_json()
                    server._json(self, 401, {"ok": False, "error": "unauthorized"})
                    return
                if not self._bearer_valid() and not self._origin_ok():
                    self._read_json()
                    server._json(self, 403, {"ok": False, "error": "origin not allowed"})
                    return
                if path == "/api/v1/dna/rooms":
                    code, payload = server._dna_create(self._read_json())
                    server._json(self, code, payload)
                    return
                if path == "/api/v1/life/start":
                    code, payload = server._life_start(self._read_json())
                    server._json(self, code, payload)
                    return
                if path == "/api/v1/life/pause":
                    self._read_json()
                    code, payload = server._life_pause()
                    server._json(self, code, payload)
                    return
                if path == "/api/v1/life/resume":
                    self._read_json()
                    code, payload = server._life_resume()
                    server._json(self, code, payload)
                    return
                if path == "/api/v1/life/stop":
                    self._read_json()
                    code, payload = server._life_stop()
                    server._json(self, code, payload)
                    return
                if path.startswith("/api/v1/dna/drafts/"):
                    rest = unquote(path[len("/api/v1/dna/drafts/"):])
                    if rest.endswith("/approve") or rest.endswith("/reject"):
                        decision = "approve" if rest.endswith("/approve") else "reject"
                        draft_id = rest[: -(len(decision) + 1)]
                        code, payload = server._dna_draft_decision(
                            draft_id, decision, self._read_json()
                        )
                        server._json(self, code, payload)
                        return
                if path.startswith("/api/v1/dna/proposals/"):
                    rest = unquote(path[len("/api/v1/dna/proposals/"):])
                    if rest.endswith("/approve"):
                        proposal_id = rest[: -len("/approve")]
                        code, payload = server._dna_decision(
                            proposal_id, "approve", self._read_json()
                        )
                        server._json(self, code, payload)
                        return
                    if rest.endswith("/reject"):
                        proposal_id = rest[: -len("/reject")]
                        code, payload = server._dna_decision(
                            proposal_id, "reject", self._read_json()
                        )
                        server._json(self, code, payload)
                        return
                    if rest.endswith("/request-changes"):
                        proposal_id = rest[: -len("/request-changes")]
                        code, payload = server._dna_decision(
                            proposal_id, "changes", self._read_json()
                        )
                        server._json(self, code, payload)
                        return
                    server._json(self, 404, {"ok": False, "error": "not found"})
                    return
                if path.startswith("/api/v1/dna/rooms/"):
                    rest = unquote(path[len("/api/v1/dna/rooms/"):])
                    if rest.endswith("/gap"):
                        room_id = rest[: -len("/gap")]
                        code, payload = server._dna_gap(
                            room_id, self._read_json()
                        )
                        server._json(self, code, payload)
                        return
                    if rest.endswith("/propose"):
                        room_id = rest[: -len("/propose")]
                        code, payload = server._dna_propose(
                            room_id, self._read_json()
                        )
                        server._json(self, code, payload)
                        return
                    if rest.endswith("/ask"):
                        room_id = rest[: -len("/ask")]
                        code, payload = server._dna_ask(
                            room_id, self._read_json()
                        )
                        server._json(self, code, payload)
                        return
                    if rest.endswith("/messages"):
                        room_id = rest[: -len("/messages")]
                        code, payload = server._dna_add(
                            room_id, self._read_json()
                        )
                        server._json(self, code, payload)
                        return
                    if rest.endswith("/status"):
                        room_id = rest[: -len("/status")]
                        code, payload = server._dna_status(
                            room_id, self._read_json()
                        )
                        server._json(self, code, payload)
                        return
                    if rest.endswith("/stop"):
                        room_id = rest[: -len("/stop")]
                        self._read_json()
                        code, payload = server._dna_stop(room_id)
                        server._json(self, code, payload)
                        return
                    if rest.endswith("/archive"):
                        room_id = rest[: -len("/archive")]
                        self._read_json()
                        code, payload = server._dna_archive(room_id, True)
                        server._json(self, code, payload)
                        return
                    if rest.endswith("/unarchive"):
                        room_id = rest[: -len("/unarchive")]
                        self._read_json()
                        code, payload = server._dna_archive(room_id, False)
                        server._json(self, code, payload)
                        return
                    if rest.endswith("/delete"):
                        room_id = rest[: -len("/delete")]
                        self._read_json()
                        code, payload = server._dna_delete(room_id)
                        server._json(self, code, payload)
                        return
                    server._json(self, 404, {"ok": False, "error": "not found"})
                    return
                if path == "/api/v1/apikey":
                    code, payload = server._set_apikey(self._read_json())
                    server._json(self, code, payload)
                    return
                if path == "/api/v1/gateway/send":
                    code, payload = server._gateway_send(self._read_json())
                    server._json(self, code, payload)
                    return
                if path == "/api/v1/gateway/channel":
                    code, payload = server._gateway_update_channel(self._read_json())
                    server._json(self, code, payload)
                    return
                if path == "/api/v1/schedules":
                    code, payload = server._schedule_add(self._read_json())
                    server._json(self, code, payload)
                    return
                if path.startswith("/api/v1/schedules/"):
                    rest = unquote(path[len("/api/v1/schedules/"):])
                    if "/" in rest:
                        job_id, action = rest.rsplit("/", 1)
                        code, payload = server._schedule_action(
                            job_id, action, self._read_json()
                        )
                        server._json(self, code, payload)
                    else:
                        server._json(self, 404, {"ok": False, "error": "not found"})
                    return
                if path == "/api/v1/update/check":
                    self._read_json()
                    code, payload = server._update_status(check=True)
                    server._json(self, code, payload)
                    return
                if path == "/api/v1/update/download":
                    self._read_json()
                    code, payload = server._update_download()
                    server._json(self, code, payload)
                    return
                if path == "/api/v1/update/install":
                    self._read_json()
                    code, payload = server._update_install()
                    server._json(self, code, payload)
                    return
                if path == "/api/v1/canvas":
                    code, payload = server._canvas_save(self._read_json())
                    server._json(self, code, payload)
                    return
                if path == "/api/v1/uploads":
                    code, payload = server._save_upload(
                        self._read_json(max_bytes=MAX_UPLOAD_BYTES)
                    )
                    server._json(self, code, payload)
                    return
                if path == "/api/v1/stt/transcribe":
                    code, payload = server._stt_transcribe(
                        self._read_json(max_bytes=MAX_UPLOAD_BYTES)
                    )
                    server._json(self, code, payload)
                    return
                if path == "/api/v1/security/preset":
                    code, payload = server._set_security_preset(self._read_json())
                    server._json(self, code, payload)
                    return
                if path == "/api/v1/security/network":
                    code, payload = server._security_network_edit(self._read_json())
                    server._json(self, code, payload)
                    return
                if path == "/api/v1/memory/add":
                    code, payload = server._memory_add(self._read_json())
                    server._json(self, code, payload)
                    return
                if path == "/api/v1/memory/forget":
                    code, payload = server._memory_forget(self._read_json())
                    server._json(self, code, payload)
                    return
                if path == "/api/v1/memory/update":
                    code, payload = server._memory_update(self._read_json())
                    server._json(self, code, payload)
                    return
                if path == "/api/v1/tools/run":
                    code, payload = server._tool_run(self._read_json())
                    server._json(self, code, payload)
                    return
                if path == "/api/v1/agent/side":
                    code, payload = server._agent_side(self._read_json() or {})
                    server._json(self, code, payload)
                    return
                if path == "/api/v1/agent":
                    body = self._read_json()
                    if not body:
                        server._json(self, 400, {"ok": False, "error": "invalid JSON body"})
                        return
                    server._handle_run(body, self)
                    return
                if path == "/api/v1/model":
                    code, payload = server._set_model(self._read_json())
                    server._json(self, code, payload)
                    return
                if path == "/api/v1/provider":
                    code, payload = server._set_provider(self._read_json())
                    server._json(self, code, payload)
                    return
                if path == "/api/v1/provider/models":
                    code, payload = server._provider_models(self._read_json())
                    server._json(self, code, payload)
                    return
                if path == "/api/v1/threads/clear":
                    self._read_json()
                    server._json(self, 200, server._clear_threads())
                    return
                if path == "/api/v1/pair/rotate":
                    self._read_json()
                    server._json(
                        self,
                        200,
                        {"ok": True, **server.pairing.rotate()},
                    )
                    return
                if path == "/api/v1/ui/action":
                    body = self._read_json()
                    from grid_ui import handle_action

                    result = handle_action(
                        str(body.get("action") or ""),
                        body.get("payload") if isinstance(body.get("payload"), dict) else {},
                    )
                    server._json(self, 200 if result.get("ok") else 400, result)
                    return
                if path == "/api/v1/command":
                    body = self._read_json()
                    code, payload = server._local_command(body.get("command", ""))
                    server._json(self, code, payload)
                    return
                if path == "/api/v1/shutdown":
                    self._read_json()
                    code, payload = server._shutdown_host()
                    server._json(self, code, payload)
                    if code == 200:
                        try:
                            self.wfile.flush()
                        except OSError:
                            pass
                        server.shutdown_event.set()
                    return
                if path.startswith("/api/v1/approvals/"):
                    approval_id = unquote(path[len("/api/v1/approvals/"):])
                    code, payload = server._handle_approval(approval_id, self._read_json())
                    server._json(self, code, payload)
                    return
                if path == "/api/v1/agent/steer":
                    code, payload = server._handle_steer(self._read_json())
                    server._json(self, code, payload)
                    return
                if path == "/api/v1/agent/cancel":
                    code, payload = server._handle_cancel(self._read_json())
                    server._json(self, code, payload)
                    return
                if path == "/api/v1/agent/resume":
                    body = self._read_json()
                    query = parse_qs(urlparse(self.path).query)
                    if "after" not in body and (query.get("after") or []):
                        body["after"] = (query.get("after") or ["0"])[0]
                    server._handle_resume(body, self)
                    return
                if path.startswith("/api/v1/agent/runs/"):
                    rest = unquote(path[len("/api/v1/agent/runs/") :])
                    if rest.endswith("/steer"):
                        body = self._read_json()
                        body["runId"] = rest[: -len("/steer")]
                        code, payload = server._handle_steer(body)
                        server._json(self, code, payload)
                        return
                    if rest.endswith("/cancel"):
                        body = self._read_json()
                        body["runId"] = rest[: -len("/cancel")]
                        code, payload = server._handle_cancel(body)
                        server._json(self, code, payload)
                        return
                    if rest.endswith("/resume"):
                        body = self._read_json()
                        body["runId"] = rest[: -len("/resume")]
                        query = parse_qs(urlparse(self.path).query)
                        if "after" not in body and (query.get("after") or []):
                            body["after"] = (query.get("after") or ["0"])[0]
                        server._handle_resume(body, self)
                        return
                server._json(self, 404, {"ok": False, "error": "not found"})

        return Handler

    def start(self) -> bool:
        if self._httpd is not None:
            return True
        try:
            self._httpd = _QuietHTTPServer((self.host, self.port), self._handler())
        except OSError:
            self._httpd = None
            return False
        self._httpd.daemon_threads = True
        api_cfg = (
            self.config.get("api") if isinstance(self.config, dict) else {}
        )
        api_cfg = api_cfg if isinstance(api_cfg, dict) else {}
        cert_file = str(api_cfg.get("tls_cert") or "").strip()
        key_file = str(api_cfg.get("tls_key") or "").strip()
        if cert_file and key_file:
            cert_path = Path(os.path.expanduser(cert_file))
            key_path = Path(os.path.expanduser(key_file))
            if cert_path.is_file() and key_path.is_file():
                try:
                    import ssl

                    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
                    try:
                        context.minimum_version = ssl.TLSVersion.TLSv1_2
                    except Exception:
                        pass
                    context.load_cert_chain(
                        certfile=str(cert_path), keyfile=str(key_path)
                    )
                    self._httpd.socket = context.wrap_socket(
                        self._httpd.socket, server_side=True
                    )
                    self.tls_enabled = True
                except Exception:
                    self.tls_enabled = False
        self.port = self._httpd.server_address[1]
        self._thread = threading.Thread(
            target=self._httpd.serve_forever, name="grid-api-http", daemon=True
        )
        self._thread.start()
        for room in self.dna.list_rooms():
            if room.get("status") == "thinking":
                try:
                    self.dna.set_status(room["id"], "idle")
                except Exception:
                    pass
        if self.host not in ("127.0.0.1", "localhost", "::1"):
            self._discovery = DiscoveryResponder(self.port)
            self._discovery.start()
        if self.scheduler_enabled:
            try:
                self.schedules.start()
            except Exception:
                pass
        try:
            self.gateway.start()
        except Exception:
            pass
        try:
            self.main_runs.resume_pending()
        except Exception:
            pass
        try:
            self._resume_pending_subagent_jobs()
        except Exception:
            pass
        updates_cfg = (
            self.config.get("updates") if isinstance(self.config, dict) else None
        )
        if isinstance(updates_cfg, dict) and updates_cfg.get("check_on_start", False):
            threading.Thread(
                target=self._background_update_check,
                name="grid-update-check",
                daemon=True,
            ).start()
        return True

    def stop(self) -> None:
        try:
            self.gateway.stop()
        except Exception:
            pass
        try:
            self.schedules.stop()
        except Exception:
            pass
        if self._discovery is not None:
            self._discovery.stop()
            self._discovery = None
        if self._httpd is not None:
            try:
                self._httpd.shutdown()
            except Exception:
                pass
            try:
                self._httpd.server_close()
            except Exception:
                pass
            self._httpd = None
        if self._thread is not None:
            self._thread.join(timeout=2)
            self._thread = None


def run_api(orchestrator, console, config: Optional[Dict[str, Any]] = None, tools=None) -> int:
    if tools is not None and getattr(tools, "pb", None) is None:
        try:
            import atexit

            from grid_pb import PocketBaseManager

            manager = PocketBaseManager()
            tools.pb = manager
            atexit.register(manager.stop)
        except Exception:
            pass
    cfg = (config or {}).get("api") or {}
    host = str(cfg.get("host") or DEFAULT_HOST)
    try:
        port = int(cfg.get("port") or DEFAULT_PORT)
    except (TypeError, ValueError):
        port = DEFAULT_PORT
    token_file = _path(cfg.get("token_file"), DEFAULT_TOKEN_FILE)
    thread_file = _path(cfg.get("threads_file"), DEFAULT_THREAD_FILE)
    token = ensure_token(token_file)
    server = GridAPIServer(
        orchestrator,
        config=config or {},
        token=token,
        host=host,
        port=port,
        thread_store=ThreadStore(thread_file),
    )
    if not server.start():
        console.print(f"  [red]Could not bind GRID API to {host}:{port}.[/]")
        return 1
    console.print(
        f"  GRID API listening on [bold]http://{host}:{server.port}/api/v1[/]\n"
        f"  AG-UI protocol {PROTOCOL_VERSION}; token file: [dim]{token_file}[/]"
    )
    if host not in ("127.0.0.1", "localhost", "::1"):
        pair = server.pairing.status()
        console.print(
            f"  Pair phone: [bold]http://{server._lan_ip()}:{server.port}[/] "
            f"code [bold]{pair['code']}[/] (valid {pair['ttl']}s)"
        )
    try:
        while not server.shutdown_event.wait(1.0):
            pass
    except KeyboardInterrupt:
        pass
    finally:
        server.stop()
    return 0
