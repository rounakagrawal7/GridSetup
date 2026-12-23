"""Thread-safe local API primitives extracted from grid_api.

ThreadStore, SSEStream, _QuietHTTPServer, PairingManager and
DiscoveryResponder have no dependency on GridAPIServer internals, so they live
in their own module and are re-exported by grid_api for compatibility.
"""

from __future__ import annotations

import hmac
import json
import re
import secrets
import socket
import threading
import time
from datetime import datetime
from http.server import ThreadingHTTPServer
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

PROTOCOL_VERSION = "1.0"
DISCOVERY_PORT = 8772
PAIR_TTL_SECONDS = 900
PAIR_MAX_ATTEMPTS = 5
DEFAULT_THREAD_FILE = Path(__file__).resolve().parent.parent / "run" / "api_threads.json"


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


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

    def delete(self, thread_id: str) -> bool:
        """Delete one saved thread only; memory and persona live elsewhere."""
        with self._lock:
            if thread_id not in self._threads:
                return False
            self._threads.pop(thread_id, None)
            self._save()
            return True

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


