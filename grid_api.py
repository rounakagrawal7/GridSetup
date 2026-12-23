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

from grid_core.errors import note_swallowed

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
    schedule_update_install,
)

from grid_core.api_data import (
    CANVAS_COLORS,
    CANVAS_TYPES,
    HERE,
    MAX_CANVAS_NODES,
    MAX_STT_AUDIO_BYTES,
    MAX_UPLOAD_RAW_BYTES,
    RUN_DIR,
    DataEndpointsMixin,
)
from grid_core.api_meetings import MeetingsEndpointsMixin
from grid_core.api_pilot import PilotEndpointsMixin
from grid_core.api_reviews import ReviewEndpointsMixin
from grid_core.api_plugins import PluginEndpointsMixin
from grid_core.provider_presets import (
    API_KEY_FIELDS,
    PROVIDERS,
    PROVIDER_KEY_FIELDS,
    PROVIDER_REQUIRED_KEYS,
)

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
MAX_REPORT_BYTES = 2_000_000
APPROVAL_TIMEOUT_SECONDS = 300
ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,79}$")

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


from grid_core.api_stores import (
    DiscoveryResponder,
    PairingManager,
    SSEStream,
    ThreadStore,
    _QuietHTTPServer,
)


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


from grid_core.api_commands import CommandHandlersMixin


from grid_core.api_dna import DnaEndpointsMixin
from grid_core.api_ops import GatewayOpsMixin


class GridAPIServer(
    CommandHandlersMixin,
    DataEndpointsMixin,
    GatewayOpsMixin,
    DnaEndpointsMixin,
    PluginEndpointsMixin,
    MeetingsEndpointsMixin,
    PilotEndpointsMixin,
    ReviewEndpointsMixin,
):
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
        except Exception as exc:
            note_swallowed(exc)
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
        gateway_cfg = (
            self.config.get("gateway")
            if isinstance(self.config, dict) and isinstance(self.config.get("gateway"), dict)
            else {}
        )
        gateway_state_file = _path(
            gateway_cfg.get("state_file"),
            self.refs_dir / "gateway" / "state.json",
        )
        self.gateway = GatewayHub(
            self.config,
            handler=self._gateway_reply,
            status_provider=self._gateway_status_text,
            schedule_command=self._gateway_schedule_command,
            audio_dir=str(self.refs_dir / "gateway" / "voice"),
            state_file=str(gateway_state_file),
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
            except Exception as exc:
                note_swallowed(exc)
            try:
                add_turn = getattr(memory, "add_turn", None)
                if callable(add_turn):
                    add_turn(str(user_text or ""), reply)
                save = getattr(memory, "save", None)
                if callable(save):
                    save()
            except Exception as exc:
                note_swallowed(exc)
        if recaller is not None:
            try:
                after_turn = getattr(recaller, "after_turn", None)
                if callable(after_turn):
                    after_turn(str(user_text or ""), reply, session_id=session_id)
                else:
                    tick = getattr(recaller, "tick", None)
                    if callable(tick):
                        tick()
            except Exception as exc:
                note_swallowed(exc)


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
        except Exception as exc:
            note_swallowed(exc)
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
        except Exception as exc:
            note_swallowed(exc)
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
            except Exception as exc:
                note_swallowed(exc)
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
                except Exception as exc:
                    note_swallowed(exc)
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
            except Exception as exc:
                note_swallowed(exc)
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
            except Exception as exc:
                note_swallowed(exc)
        recaller = getattr(self.orchestrator, "recaller", None)
        if recaller is not None:
            try:
                recaller.backend = backend
            except Exception as exc:
                note_swallowed(exc)
        updates: Dict[str, Any] = {
            "backend_type": provider,
            "base_url": base_url,
            "model": model,
        }
        updates.update(key_update)
        if callable(save):
            try:
                save(updates)
            except Exception as exc:
                note_swallowed(exc)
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
            except Exception as exc:
                note_swallowed(exc)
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
            except Exception as exc:
                note_swallowed(exc)
        jobs = []
        try:
            from grid_core.subagent_jobs import list_jobs

            jobs = list_jobs(limit=20, workspace=workspace)
        except Exception as exc:
            note_swallowed(exc)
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
        plugin_registry = {}
        if tools is not None and callable(getattr(tools, "plugin_registry", None)):
            try:
                plugin_registry = tools.plugin_registry() or {}
            except Exception:
                plugin_registry = {}
        for name, info in plugin_registry.items():
            if name in registry:
                continue
            rows.append(
                {
                    "name": name,
                    "description": str(info.get("desc") or ""),
                    "input_desc": str(info.get("input_desc") or ""),
                    "enabled": True,
                    "plugin": True,
                    "subcommands": subcommands_for(name),
                }
            )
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
        approved = bool(body.get("approve"))
        risk = effective_risk(name, tool_input, config=self.config)
        policy = policy_from_config(
            self.config or {},
            approval_callback=(lambda *_args: "yes") if approved else None,
        )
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
        if risk != "read" and not approved:
            return 409, {
                "ok": False,
                "approval_required": True,
                "risk": approval_risk,
                "host_fallback": host_fallback,
                "error": f"{name} needs approval ({approval_risk})",
            }
        from grid_core.deps import missing_tool_packages

        missing_packages = missing_tool_packages(name, tool_input)
        if missing_packages and not approved:
            package = missing_packages[0][1]
            package_risk = (
                f"installs Python package '{package}' into GRID's user runtime "
                "(network + code)"
            )
            return 409, {
                "ok": False,
                "approval_required": True,
                "risk": package_risk,
                "host_fallback": False,
                "package": package,
                "packages": [item[1] for item in missing_packages],
                "error": f"{name} needs approval to install {package}",
            }
        self._audit(
            f"tool-run {name} risk={risk} approved={approved} "
            f"packages={[item[1] for item in missing_packages]}"
        )
        try:
            if host_fallback:
                grant_host_fallback(name, tool_input)
            try:
                scope = (
                    tools.policy_scope(policy)
                    if hasattr(tools, "policy_scope")
                    else None
                )
                if scope is not None:
                    with scope:
                        result = tools.execute(name, tool_input)
                else:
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


    def _clear_threads(self) -> Dict[str, Any]:
        cleared = self.threads.clear()
        return {
            "ok": True,
            "cleared": cleared,
            "message": f"Cleared {cleared} saved thread(s). Memory, profile and persona were not changed.",
        }

    def _delete_thread(self, thread_id: str) -> Tuple[int, Dict[str, Any]]:
        if not self.threads.delete(thread_id):
            return 404, {"ok": False, "error": "thread not found"}
        return 200, {
            "ok": True,
            "deleted": thread_id,
            "message": "Deleted chat. Memory, profile and persona were not changed.",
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
                except Exception as exc:
                    note_swallowed(exc)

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
                    except Exception as exc:
                        note_swallowed(exc)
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
                except Exception as exc:
                    note_swallowed(exc)
                if Tools is not None:
                    try:
                        Tools.cancel_token = previous_cancel
                    except Exception as exc:
                        note_swallowed(exc)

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
            except Exception as exc:
                note_swallowed(exc)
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
                except Exception as exc:
                    note_swallowed(exc)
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
                except Exception as exc:
                    note_swallowed(exc)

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
        except Exception as exc:
            note_swallowed(exc)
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
                    try:
                        payload = json.loads(raw)
                    except (ValueError, json.JSONDecodeError):
                        content_type = str(
                            self.headers.get("Content-Type") or ""
                        ).lower()
                        if "application/x-www-form-urlencoded" in content_type:
                            form = parse_qs(
                                raw.decode("utf-8", "replace"),
                                keep_blank_values=True,
                            )
                            payload = {
                                key: (values[-1] if values else "")
                                for key, values in form.items()
                            }
                        else:
                            return {}
                except ValueError:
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
                elif path == "/api/v1/plugins":
                    server._json(self, 200, server._plugins_info())
                elif path == "/api/v1/plugins/catalog":
                    server._json(self, 200, server._plugin_catalog_info())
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
                elif path == "/api/v1/pilot/sessions":
                    query = {
                        key: values[-1]
                        for key, values in parse_qs(
                            urlparse(self.path).query
                        ).items()
                        if values
                    }
                    code, payload = server._pilot_list_endpoint(query)
                    server._json(self, code, payload)
                elif path.startswith("/api/v1/pilot/sessions/"):
                    rest = unquote(path[len("/api/v1/pilot/sessions/"):])
                    if rest.endswith("/audit"):
                        session_id = rest[: -len("/audit")]
                        code, payload = server._pilot_audit_endpoint(session_id)
                    elif not rest or "/" in rest:
                        code, payload = 404, {"ok": False, "error": "not found"}
                    else:
                        code, payload = server._pilot_detail_endpoint(rest)
                    server._json(self, code, payload)
                elif path == "/api/v1/meetings":
                    query = {
                        key: values[-1]
                        for key, values in parse_qs(
                            urlparse(self.path).query
                        ).items()
                        if values
                    }
                    code, payload = server._meetings_list_endpoint(query)
                    server._json(self, code, payload)
                elif path.startswith("/api/v1/meetings/"):
                    meeting_id = unquote(path[len("/api/v1/meetings/"):])
                    if not meeting_id or "/" in meeting_id:
                        server._json(self, 404, {"ok": False, "error": "not found"})
                    else:
                        code, payload = server._meetings_detail_endpoint(meeting_id)
                        server._json(self, code, payload)
                elif path == "/api/v1/design-reviews":
                    query = {
                        key: values[-1]
                        for key, values in parse_qs(
                            urlparse(self.path).query
                        ).items()
                        if values
                    }
                    code, payload = server._design_reviews_list_endpoint(query)
                    server._json(self, code, payload)
                elif path.startswith("/api/v1/design-reviews/"):
                    session_id = unquote(path[len("/api/v1/design-reviews/"):])
                    if not session_id or "/" in session_id:
                        server._json(self, 404, {"ok": False, "error": "not found"})
                    else:
                        code, payload = server._design_reviews_detail_endpoint(session_id)
                        server._json(self, code, payload)
                elif path == "/api/v1/fleet/sessions":
                    query = {
                        key: values[-1]
                        for key, values in parse_qs(
                            urlparse(self.path).query
                        ).items()
                        if values
                    }
                    code, payload = server._fleet_list_endpoint(query)
                    server._json(self, code, payload)
                elif path.startswith("/api/v1/fleet/sessions/"):
                    rest = unquote(path[len("/api/v1/fleet/sessions/"):])
                    if "/screenshots/" in rest:
                        session_id, name = rest.split("/screenshots/", 1)
                        screenshot = server._fleet_screenshot_path(session_id, name)
                        if screenshot is None:
                            server._json(
                                self, 404, {"ok": False, "error": "screenshot not found"}
                            )
                            return
                        raw = screenshot.read_bytes()
                        content_type = {
                            ".png": "image/png",
                            ".jpg": "image/jpeg",
                            ".jpeg": "image/jpeg",
                            ".webp": "image/webp",
                            ".gif": "image/gif",
                            ".bmp": "image/bmp",
                        }.get(screenshot.suffix.lower(), "application/octet-stream")
                        self.send_response(200)
                        self.send_header("Content-Type", content_type)
                        self.send_header("Content-Length", str(len(raw)))
                        self.send_header("Cache-Control", "no-store")
                        self.end_headers()
                        try:
                            self.wfile.write(raw)
                        except OSError:
                            pass
                        return
                    if not rest or "/" in rest:
                        server._json(self, 404, {"ok": False, "error": "not found"})
                    else:
                        code, payload = server._fleet_detail_endpoint(rest)
                        server._json(self, code, payload)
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
                    if code == 200 and payload.get("started"):
                        try:
                            self.wfile.flush()
                        except OSError:
                            pass

                        def _stop_for_update():
                            time.sleep(0.35)
                            server.shutdown_event.set()

                        threading.Thread(
                            target=_stop_for_update,
                            name="grid-update-shutdown",
                            daemon=True,
                        ).start()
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
                if path == "/api/v1/pilot/sessions":
                    code, payload = server._pilot_create_endpoint(
                        self._read_json() or {}
                    )
                    server._json(self, code, payload)
                    return
                if path.startswith("/api/v1/pilot/sessions/"):
                    rest = unquote(path[len("/api/v1/pilot/sessions/"):])
                    if rest.endswith("/action"):
                        session_id = rest[: -len("/action")]
                        code, payload = server._pilot_action_endpoint(
                            session_id, self._read_json() or {}
                        )
                        server._json(self, code, payload)
                        return
                    server._json(self, 404, {"ok": False, "error": "not found"})
                    return
                if path == "/api/v1/meetings":
                    code, payload = server._meetings_create_endpoint(
                        self._read_json(max_bytes=MAX_UPLOAD_BYTES)
                    )
                    server._json(self, code, payload)
                    return
                if path.startswith("/api/v1/meetings/"):
                    rest = unquote(path[len("/api/v1/meetings/"):])
                    if rest.endswith("/life"):
                        meeting_id = rest[: -len("/life")]
                        code, payload = server._meetings_life_endpoint(
                            meeting_id, self._read_json() or {}
                        )
                        server._json(self, code, payload)
                        return
                    if rest.endswith("/calendar"):
                        meeting_id = rest[: -len("/calendar")]
                        self._read_json()
                        code, payload = server._meetings_calendar_endpoint(meeting_id)
                        server._json(self, code, payload)
                        return
                    server._json(self, 404, {"ok": False, "error": "not found"})
                    return
                if path == "/api/v1/design-reviews":
                    code, payload = server._design_reviews_create_endpoint(
                        self._read_json(max_bytes=MAX_UPLOAD_BYTES) or {}
                    )
                    server._json(self, code, payload)
                    return
                if path.startswith("/api/v1/design-reviews/"):
                    rest = unquote(path[len("/api/v1/design-reviews/"):])
                    if rest.endswith("/action"):
                        session_id = rest[: -len("/action")]
                        code, payload = server._design_reviews_action_endpoint(
                            session_id, self._read_json() or {}
                        )
                        server._json(self, code, payload)
                        return
                    server._json(self, 404, {"ok": False, "error": "not found"})
                    return
                if path == "/api/v1/fleet/sessions":
                    code, payload = server._fleet_create_endpoint(
                        self._read_json() or {}
                    )
                    server._json(self, code, payload)
                    return
                if path.startswith("/api/v1/fleet/sessions/"):
                    rest = unquote(path[len("/api/v1/fleet/sessions/"):])
                    if rest.endswith("/action"):
                        session_id = rest[: -len("/action")]
                        code, payload = server._fleet_action_endpoint(
                            session_id, self._read_json() or {}
                        )
                        server._json(self, code, payload)
                        return
                    server._json(self, 404, {"ok": False, "error": "not found"})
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
                if path == "/api/v1/plugins/catalog/import":
                    code, payload = server._plugin_catalog_import(self._read_json() or {})
                    server._json(self, code, payload)
                    return
                if path == "/api/v1/plugins/install":
                    code, payload = server._plugin_install(self._read_json() or {})
                    server._json(self, code, payload)
                    return
                if path == "/api/v1/plugins/action":
                    code, payload = server._plugin_action(self._read_json() or {})
                    server._json(self, code, payload)
                    return
                if path == "/api/v1/plugins/tool/run":
                    code, payload = server._plugin_tool_run(self._read_json() or {})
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

            def do_DELETE(self):
                path = urlparse(self.path).path.rstrip("/")
                if not path.startswith("/api/v1/"):
                    server._json(self, 404, {"ok": False, "error": "not found"})
                    return
                if not self._authorized(allow_dna=path.startswith("/api/v1/dna/")):
                    server._json(self, 401, {"ok": False, "error": "unauthorized"})
                    return
                if not self._bearer_valid() and not self._origin_ok():
                    server._json(self, 403, {"ok": False, "error": "origin not allowed"})
                    return
                if path.startswith("/api/v1/threads/"):
                    thread_id = unquote(path[len("/api/v1/threads/"):])
                    if not thread_id or "/" in thread_id:
                        server._json(
                            self, 404, {"ok": False, "error": "thread not found"}
                        )
                        return
                    code, payload = server._delete_thread(thread_id)
                    server._json(self, code, payload)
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
                    except Exception as exc:
                        note_swallowed(exc)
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
                except Exception as exc:
                    note_swallowed(exc)
        if self.host not in ("127.0.0.1", "localhost", "::1"):
            self._discovery = DiscoveryResponder(self.port)
            self._discovery.start()
        if self.scheduler_enabled:
            try:
                self.schedules.start()
            except Exception as exc:
                note_swallowed(exc)
        try:
            self.gateway.start()
        except Exception as exc:
            note_swallowed(exc)
        try:
            self.main_runs.resume_pending()
        except Exception as exc:
            note_swallowed(exc)
        try:
            self._resume_pending_subagent_jobs()
        except Exception as exc:
            note_swallowed(exc)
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
        except Exception as exc:
            note_swallowed(exc)
        try:
            self.schedules.stop()
        except Exception as exc:
            note_swallowed(exc)
        if self._discovery is not None:
            self._discovery.stop()
            self._discovery = None
        if self._httpd is not None:
            try:
                self._httpd.shutdown()
            except Exception as exc:
                note_swallowed(exc)
            try:
                self._httpd.server_close()
            except Exception as exc:
                note_swallowed(exc)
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
        except Exception as exc:
            note_swallowed(exc)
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
