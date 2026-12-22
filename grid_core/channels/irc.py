"""IRC channel adapter: live TCP/TLS client with channel + nick allowlists."""

from __future__ import annotations

from grid_core.errors import note_swallowed

import socket
import ssl
import threading
import time
from typing import Any, Dict, List, Optional, Tuple

from grid_core.channels.base import (
    ChannelAdapter,
    ChannelField,
    adapter_bool,
    adapter_list,
    adapter_text,
)
from grid_core.channels.registry import register_channel

MAX_IRC_LINE = 400


def _irc_chunks(text: str, limit: int = MAX_IRC_LINE) -> List[str]:
    body = str(text or "").replace("\r", " ").replace("\n", " ").strip()
    if not body:
        return []
    return [body[index:index + limit] for index in range(0, len(body), limit)]


@register_channel
class IrcAdapter(ChannelAdapter):
    name = "irc"
    label = "IRC"
    description = (
        "Connect to an IRC network over TCP/TLS, join configured channels, "
        "and reply to allowlisted nicknames."
    )
    fields = (
        ChannelField("host", "IRC server", "str", "irc.libera.chat"),
        ChannelField("port", "Port", "int", "6697"),
        ChannelField("tls", "Use TLS", "bool", ""),
        ChannelField("nick", "Nickname", "str", "grid"),
        ChannelField("username", "Username", "str", "grid"),
        ChannelField("password", "Server password", "secret", "Optional PASS"),
        ChannelField(
            "channels",
            "Channels to join",
            "list",
            "#grid, #ops",
        ),
        ChannelField(
            "allowed_user_ids",
            "Allowed nicknames",
            "list",
            "alice, bob",
        ),
        ChannelField(
            "default_channel",
            "Default channel",
            "str",
            "#grid",
        ),
    )
    credential_fields = ("host", "nick", "channels", "password")
    supports_voice = False
    supports_polling = True

    @classmethod
    def config_defaults(
        cls, raw: Dict[str, Any], config: Dict[str, Any]
    ) -> Dict[str, Any]:
        channels = adapter_list(raw.get("channels") or raw.get("allowed_channels"))
        return {
            "host": adapter_text(raw.get("host") or raw.get("server"))
            or "irc.libera.chat",
            "port": int(raw.get("port") or 6697),
            "tls": adapter_bool(raw.get("tls"), True),
            "nick": adapter_text(raw.get("nick")) or "grid",
            "username": adapter_text(raw.get("username") or raw.get("user"))
            or "grid",
            "channels": channels,
            "allowed_user_ids": adapter_list(
                raw.get("allowed_user_ids") or raw.get("allowed_nicks")
            ),
            "default_channel": adapter_text(raw.get("default_channel"))
            or (channels[0] if channels else ""),
        }

    @classmethod
    def is_configured_config(
        cls, cfg: Dict[str, Any], config: Dict[str, Any]
    ) -> bool:
        return bool(
            cfg.get("host") and cfg.get("nick") and cfg.get("channels")
        )

    def __init__(self, hub: Any, config: Dict[str, Any]):
        super().__init__(hub, config)
        self._sock: Optional[socket.socket] = None
        self._reader: Any = None
        self._thread: Optional[threading.Thread] = None
        self._connect_lock = threading.Lock()
        self._write_lock = threading.Lock()
        self._stop = threading.Event()
        self._connected = False
        self._last_error = ""

    def status(self) -> Dict[str, Any]:
        enabled = bool(self.cfg.get("enabled"))
        configured = bool(
            self.cfg.get("host")
            and self.cfg.get("nick")
            and self.cfg.get("channels")
        )
        can_send = bool(enabled and configured)
        can_receive = bool(
            enabled
            and configured
            and self.cfg.get("allowed_user_ids")
            and self.cfg.get("channels")
        )
        details = {
            "host": bool(self.cfg.get("host")),
            "port": int(self.cfg.get("port") or 0),
            "tls": bool(self.cfg.get("tls")),
            "nick": bool(self.cfg.get("nick")),
            "password": bool(self.cfg.get("password")),
            "connected": bool(self._connected),
            "listening": bool(self._thread and self._thread.is_alive()),
            "last_error": bool(self._last_error),
            "channels": len(self.cfg.get("channels") or []),
            "allowed_user_ids": len(self.cfg.get("allowed_user_ids") or []),
            "default_channel": bool(self.cfg.get("default_channel")),
        }
        return self.status_payload(
            configured=configured,
            can_send=can_send,
            can_receive=can_receive,
            details=details,
        )

    # -- connection lifecycle ------------------------------------------

    def _create_connection(self) -> socket.socket:
        host = str(self.cfg.get("host") or "")
        port = int(self.cfg.get("port") or 6697)
        return socket.create_connection((host, port), timeout=15.0)

    def _write_raw(self, line: str) -> None:
        with self._write_lock:
            sock = self._sock
            if sock is None:
                raise_hub_error("irc is not connected")
            try:
                sock.sendall((line + "\r\n").encode("utf-8"))
            except OSError as exc:
                raise_hub_error(f"irc write failed ({exc.__class__.__name__})")

    def _close_socket(self) -> None:
        self._connected = False
        reader = self._reader
        self._reader = None
        if reader is not None:
            try:
                reader.close()
            except Exception as exc:
                note_swallowed(exc, "irc.IrcAdapter._close_socket")
        sock = self._sock
        self._sock = None
        if sock is not None:
            try:
                sock.close()
            except Exception as exc:
                note_swallowed(exc, "irc.IrcAdapter._close_socket")

    def _ensure_connected(self) -> None:
        if self._connected and self._sock is not None:
            return
        with self._connect_lock:
            if self._connected and self._sock is not None:
                return
            self._open_and_register()

    def _open_and_register(self) -> None:
        host = str(self.cfg.get("host") or "")
        if not host:
            raise_hub_error("irc host is required")
        try:
            sock = self._create_connection()
            if self.cfg.get("tls"):
                context = ssl.create_default_context()
                sock = context.wrap_socket(sock, server_hostname=host)
            sock.settimeout(10.0)
            self._sock = sock
            self._reader = sock.makefile(
                "r", encoding="utf-8", errors="replace", newline="\n"
            )
            password = str(self.cfg.get("password") or "")
            nick = str(self.cfg.get("nick") or "grid")
            username = str(self.cfg.get("username") or nick)
            if password:
                self._write_raw(f"PASS {password}")
            self._write_raw(f"NICK {nick}")
            self._write_raw(f"USER {username} 0 * :GRID")
            registered = False
            for _ in range(60):
                line = self._read_raw()
                if not line:
                    break
                if line.upper().startswith("PING "):
                    self._write_raw("PONG " + line[5:])
                    continue
                if " 001 " in line or line.split(" ", 2)[1:2] == ["001"]:
                    registered = True
                    break
                if " 433 " in line or " 464 " in line:
                    break
            if not registered:
                raise_hub_error("irc registration failed")
            sock.settimeout(1.0)
            for channel in self.cfg.get("channels") or []:
                self._write_raw(f"JOIN {channel}")
            self._connected = True
            self._last_error = ""
        except Exception as exc:
            from grid_core.gateway import GatewayError

            self._last_error = str(exc)
            self._close_socket()
            if isinstance(exc, GatewayError):
                raise
            raise_hub_error(f"irc connect failed ({exc.__class__.__name__})")

    def _read_raw(self) -> str:
        reader = self._reader
        if reader is None:
            return ""
        return str(reader.readline() or "").rstrip("\r\n")

    def start(self) -> None:
        if not self.cfg.get("enabled"):
            return
        if not (
            self.cfg.get("host")
            and self.cfg.get("nick")
            and self.cfg.get("channels")
        ):
            return
        if self._thread is not None and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(
            target=self._loop,
            name="grid-gateway-irc",
            daemon=True,
        )
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        self._close_socket()
        thread = self._thread
        if thread is not None and thread.is_alive():
            thread.join(timeout=3)
        self._thread = None

    def _loop(self) -> None:
        backoff = 1.0
        while not self._stop.is_set():
            try:
                self._ensure_connected()
                backoff = 1.0
                while not self._stop.is_set():
                    try:
                        line = self._read_raw()
                    except socket.timeout:
                        continue
                    if not line:
                        raise RuntimeError("irc connection closed")
                    self._handle_line(line)
            except Exception as exc:
                self._last_error = str(exc)
                self._close_socket()
                if self._stop.is_set():
                    break
                self._stop.wait(backoff)
                backoff = min(30.0, backoff * 2.0)

    # -- inbound / outbound --------------------------------------------

    @staticmethod
    def _parse_line(line: str) -> Tuple[Dict[str, str], str, List[str]]:
        tags: Dict[str, str] = {}
        rest = line
        if rest.startswith("@"):
            raw_tags, _, rest = rest.partition(" ")
            for item in raw_tags[1:].split(";"):
                key, _, value = item.partition("=")
                if key:
                    tags[key] = value
        prefix = ""
        if rest.startswith(":"):
            prefix, _, rest = rest.partition(" ")
        trailing = ""
        if " :" in rest:
            rest, _, trailing = rest.partition(" :")
        parts = rest.split()
        if trailing:
            parts.append(trailing)
        return tags, prefix, parts

    def _handle_line(self, line: str) -> None:
        tags, prefix, parts = self._parse_line(line)
        if not parts:
            return
        command = parts[0].upper()
        if command == "PING":
            self._write_raw("PONG :" + (parts[1] if len(parts) > 1 else ""))
            return
        if command != "PRIVMSG" or len(parts) < 3:
            return
        target = parts[1]
        text = parts[2].strip()
        if not text:
            return
        sender = prefix.split("!")[0].lstrip(":") if prefix else ""
        own_nick = str(self.cfg.get("nick") or "grid").lower()
        if not sender or sender.lower() == own_nick:
            return
        allowed = {
            str(item).strip().lower()
            for item in (self.cfg.get("allowed_user_ids") or [])
            if str(item).strip()
        }
        if not allowed or sender.lower() not in allowed:
            return
        channels = {
            str(item).strip().lower()
            for item in (self.cfg.get("channels") or [])
            if str(item).strip()
        }
        is_dm = target.lower() == own_nick
        if not is_dm and target.lower() not in channels:
            return
        message_id = str(tags.get("msgid") or "").strip()
        if message_id and self.hub.claim_inbound(self.name, message_id):
            return
        reply = self.hub.handle_text(self.name, sender, text)
        if not reply:
            return
        reply_target = sender if is_dm else target
        for chunk in _irc_chunks(reply):
            self._write_raw(f"PRIVMSG {reply_target} :{chunk}")

    def send(self, parts: List[str], recipient: str = "") -> Dict[str, Any]:
        channels = list(self.cfg.get("channels") or [])
        allowed_users = list(self.cfg.get("allowed_user_ids") or [])
        target = str(
            recipient
            or self.cfg.get("default_channel")
            or (channels[0] if channels else "")
        ).strip()
        if not target:
            raise_hub_error("irc recipient or default_channel is required")
        if target not in channels and target not in allowed_users:
            raise_hub_error("irc target is not in channels or allowed_user_ids")
        self._ensure_connected()
        sent = 0
        for part in parts:
            for chunk in _irc_chunks(part):
                self._write_raw(f"PRIVMSG {target} :{chunk}")
                sent += 1
        return {
            "ok": True,
            "channel": self.name,
            "recipient": target,
            "messages": sent,
        }


def raise_hub_error(message: str) -> None:
    from grid_core.gateway import GatewayError

    raise GatewayError(message)
