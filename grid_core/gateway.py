"""Multi-channel messaging gateway for GRID.

Channels are configured in ``config.json`` under ``gateway``. Sending supports
Telegram Bot API, Slack incoming webhooks, Discord webhooks and a generic JSON
webhook. Receiving supports Telegram long polling (existing ``TelegramBot``)
and Slack-style event callbacks / Discord / generic webhook posts through the
host's ``POST /api/v1/gateway/inbound/<channel>`` endpoint.

Security defaults:

* tokens and webhook URLs never appear in status or log output;
* inbound callbacks require a configured shared secret or Slack verification
  token (compared in constant time) before any handler runs;
* configured sender/channel allowlists are enforced before any handler runs;
* Telegram only accepts configured ``allowed_chat_ids``.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

from grid_telegram import TelegramBot, TelegramError
from grid_core.channels import (
    ChannelAdapter,
    channel_adapter_classes,
    channel_schema,
)
from grid_core.errors import note_swallowed

MAX_MESSAGE = 3800
MAX_VOICE_BYTES = 25 * 1024 * 1024
MAX_PROCESSED_INBOUND = 2000
PROCESSED_INBOUND_TTL = 7 * 24 * 3600

DEFAULT_CHANNEL_NAMES = (
    "telegram",
    "slack",
    "discord",
    "webhook",
    "whatsapp",
    "signal",
    "teams",
    "matrix",
    "homeassistant",
    "imessage",
    "googlechat",
    "feishu",
    "line",
    "sms",
    "irc",
)


class GatewayError(RuntimeError):
    """Raised when a channel is unavailable or a message is rejected."""


def _as_list(value: Any) -> List[str]:
    if value is None:
        return []
    if isinstance(value, (list, tuple, set)):
        return [str(item).strip() for item in value if str(item).strip()]
    text = str(value).strip()
    if not text:
        return []
    return [part.strip() for part in text.split(",") if part.strip()]


def _header(headers: Any, name: str) -> str:
    if not headers:
        return ""
    if hasattr(headers, "get"):
        for key in (name, name.lower(), name.title()):
            value = headers.get(key)
            if value is not None:
                return str(value)
        if hasattr(headers, "items"):
            try:
                for key, value in headers.items():
                    if str(key).lower() == name.lower():
                        return str(value)
            except Exception as exc:
                note_swallowed(exc, "gateway._header")
    try:
        for key, value in dict(headers).items():
            if str(key).lower() == name.lower():
                return str(value)
    except Exception as exc:
        note_swallowed(exc, "gateway._header")
    return ""


def _http_request_json(
    method: str,
    url: str,
    headers: Optional[Dict[str, str]] = None,
    payload: Optional[Dict[str, Any]] = None,
    timeout: float = 15.0,
) -> Dict[str, Any]:
    data = (
        json.dumps(payload).encode("utf-8") if payload is not None else None
    )
    request_headers = {
        "User-Agent": "GRID-Gateway",
        "Accept": "application/json",
    }
    if data is not None:
        request_headers["Content-Type"] = "application/json"
    for key, value in (headers or {}).items():
        if value:
            request_headers[str(key)] = str(value)
    if data is not None and "application/x-www-form-urlencoded" in str(
        request_headers.get("Content-Type") or ""
    ).lower():
        data = urllib.parse.urlencode(
            payload or {}, doseq=True
        ).encode("utf-8")
    request = urllib.request.Request(
        url,
        data=data,
        method=str(method or "POST").upper(),
        headers=request_headers,
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            body = response.read().decode("utf-8", errors="replace")
    except urllib.error.HTTPError as exc:
        raise GatewayError(f"channel returned HTTP {exc.code}") from exc
    except Exception as exc:
        # Do not echo the exception text: webhook/API URLs can contain secrets.
        raise GatewayError(
            f"channel request failed ({exc.__class__.__name__})"
        ) from exc
    if not body.strip():
        return {"ok": True}
    try:
        parsed = json.loads(body)
        return parsed if isinstance(parsed, dict) else {"ok": True, "response": parsed}
    except Exception:
        return {"ok": True, "response": body[:500]}


def _http_post_json(
    url: str, payload: Dict[str, Any], timeout: float = 15.0
) -> Dict[str, Any]:
    return _http_request_json("POST", url, payload=payload, timeout=timeout)


def _chunks(text: str, limit: int = MAX_MESSAGE) -> List[str]:
    body = str(text or "").strip()
    if not body:
        return []
    return [body[i : i + limit] for i in range(0, len(body), limit)]


def parse_channels(config: Dict[str, Any]) -> Dict[str, Dict[str, Any]]:
    """Extract normalized channel configs without mutating the source dict."""
    config = config if isinstance(config, dict) else {}
    gateway = config.get("gateway")
    gateway = gateway if isinstance(gateway, dict) else {}
    nested = gateway.get("channels")
    nested = nested if isinstance(nested, dict) else {}

    def raw_for(name: str) -> Dict[str, Any]:
        value = nested.get(name)
        if not isinstance(value, dict):
            value = gateway.get(name)
        return dict(value) if isinstance(value, dict) else {}

    telegram = raw_for("telegram")
    legacy_tg = config.get("telegram") if isinstance(config.get("telegram"), dict) else {}
    token = str(
        telegram.get("token")
        or config.get("telegram_bot_token")
        or legacy_tg.get("token")
        or ""
    ).strip()
    allowed = _as_list(telegram.get("allowed_chat_ids"))
    if not allowed:
        allowed = _as_list(telegram.get("chat_ids"))
    if not allowed:
        for fallback in (
            telegram.get("default_chat_id"),
            config.get("telegram_chat_id"),
            legacy_tg.get("chat_id"),
        ):
            allowed = _as_list(fallback)
            if allowed:
                break
    default_chat = str(
        telegram.get("default_chat_id")
        or (allowed[0] if allowed else "")
        or ""
    ).strip()
    telegram_cfg = {
        "name": "telegram",
        "enabled": bool(telegram.get("enabled", bool(token and allowed))),
        "token": token,
        "allowed_chat_ids": allowed,
        "default_chat_id": default_chat,
        "api_base": str(telegram.get("api_base") or "https://api.telegram.org"),
        "poll": bool(telegram.get("poll", True)),
    }

    slack = raw_for("slack")
    slack_configured = bool(
        slack.get("webhook_url")
        or slack.get("inbound_secret")
        or slack.get("signing_secret")
    )
    slack_cfg = {
        "name": "slack",
        "enabled": bool(slack.get("enabled", slack_configured)),
        "webhook_url": str(slack.get("webhook_url") or "").strip(),
        "inbound_secret": str(slack.get("inbound_secret") or "").strip(),
        "signing_secret": str(slack.get("signing_secret") or "").strip(),
        "require_signature": bool(slack.get("require_signature", False)),
        "verification_token": str(slack.get("verification_token") or "").strip(),
        "allowed_channel_ids": _as_list(slack.get("allowed_channel_ids")),
        "allowed_user_ids": _as_list(slack.get("allowed_user_ids")),
        "default_channel_id": str(slack.get("default_channel_id") or "").strip(),
    }

    discord = raw_for("discord")
    discord_configured = bool(
        discord.get("webhook_url")
        or discord.get("inbound_secret")
        or discord.get("public_key")
    )
    discord_cfg = {
        "name": "discord",
        "enabled": bool(discord.get("enabled", discord_configured)),
        "webhook_url": str(discord.get("webhook_url") or "").strip(),
        "inbound_secret": str(discord.get("inbound_secret") or "").strip(),
        "public_key": str(discord.get("public_key") or "").strip(),
        "require_signature": bool(discord.get("require_signature", False)),
        "allowed_channel_ids": _as_list(discord.get("allowed_channel_ids")),
        "allowed_user_ids": _as_list(discord.get("allowed_user_ids")),
        "default_channel_id": str(discord.get("default_channel_id") or "").strip(),
    }

    webhook = raw_for("webhook")
    webhook_configured = bool(
        webhook.get("url")
        or webhook.get("inbound_secret")
        or webhook.get("signing_secret")
    )
    webhook_cfg = {
        "name": "webhook",
        "enabled": bool(webhook.get("enabled", webhook_configured)),
        "url": str(webhook.get("url") or "").strip(),
        "inbound_secret": str(
            webhook.get("inbound_secret") or webhook.get("secret") or ""
        ).strip(),
        "signing_secret": str(
            webhook.get("signing_secret") or webhook.get("inbound_secret") or ""
        ).strip(),
        "require_signature": bool(webhook.get("require_signature", False)),
        "allowed_user_ids": _as_list(webhook.get("allowed_user_ids")),
    }

    whatsapp = raw_for("whatsapp")
    wa_creds = bool(
        whatsapp.get("access_token") and whatsapp.get("phone_number_id")
    )
    wa_inbound = bool(
        whatsapp.get("inbound_secret")
        or whatsapp.get("verify_token")
        or whatsapp.get("app_secret")
    )
    whatsapp_cfg = {
        "name": "whatsapp",
        "enabled": bool(whatsapp.get("enabled", bool(wa_creds or wa_inbound))),
        "access_token": str(whatsapp.get("access_token") or "").strip(),
        "phone_number_id": str(whatsapp.get("phone_number_id") or "").strip(),
        "api_base": str(
            whatsapp.get("api_base") or "https://graph.facebook.com/v21.0"
        ).strip(),
        "verify_token": str(whatsapp.get("verify_token") or "").strip(),
        "inbound_secret": str(whatsapp.get("inbound_secret") or "").strip(),
        "app_secret": str(whatsapp.get("app_secret") or "").strip(),
        "require_signature": bool(whatsapp.get("require_signature", False)),
        "allowed_user_ids": _as_list(whatsapp.get("allowed_user_ids")),
        "default_recipient": str(whatsapp.get("default_recipient") or "").strip(),
    }

    signal = raw_for("signal")
    signal_configured = bool(
        signal.get("number")
        or signal.get("inbound_secret")
        or signal.get("signing_secret")
        or signal.get("api_url")
    )
    signal_cfg = {
        "name": "signal",
        "enabled": bool(signal.get("enabled", signal_configured)),
        "api_url": str(signal.get("api_url") or "http://127.0.0.1:8080").strip(),
        "number": str(signal.get("number") or "").strip(),
        "api_token": str(signal.get("api_token") or "").strip(),
        "inbound_secret": str(signal.get("inbound_secret") or "").strip(),
        "signing_secret": str(signal.get("signing_secret") or "").strip(),
        "require_signature": bool(signal.get("require_signature", False)),
        "allowed_user_ids": _as_list(signal.get("allowed_user_ids")),
        "default_recipient": str(signal.get("default_recipient") or "").strip(),
    }

    teams = raw_for("teams")
    teams_configured = bool(
        teams.get("webhook_url")
        or teams.get("inbound_secret")
        or teams.get("verification_token")
        or teams.get("signing_secret")
    )
    teams_cfg = {
        "name": "teams",
        "enabled": bool(teams.get("enabled", teams_configured)),
        "webhook_url": str(teams.get("webhook_url") or "").strip(),
        "inbound_secret": str(teams.get("inbound_secret") or "").strip(),
        "signing_secret": str(
            teams.get("signing_secret") or teams.get("inbound_secret") or ""
        ).strip(),
        "require_signature": bool(teams.get("require_signature", False)),
        "verification_token": str(teams.get("verification_token") or "").strip(),
        "allowed_user_ids": _as_list(teams.get("allowed_user_ids")),
        "allowed_conversation_ids": _as_list(
            teams.get("allowed_conversation_ids")
        ),
        "default_conversation_id": str(
            teams.get("default_conversation_id") or ""
        ).strip(),
    }

    matrix = raw_for("matrix")
    matrix_configured = bool(
        (matrix.get("homeserver") and matrix.get("access_token"))
        or matrix.get("inbound_secret")
        or matrix.get("signing_secret")
    )
    try:
        sync_timeout = int(matrix.get("sync_timeout", 20))
    except (TypeError, ValueError):
        sync_timeout = 20
    matrix_cfg = {
        "name": "matrix",
        "enabled": bool(matrix.get("enabled", matrix_configured)),
        "homeserver": str(matrix.get("homeserver") or "").strip().rstrip("/"),
        "access_token": str(matrix.get("access_token") or "").strip(),
        "user_id": str(matrix.get("user_id") or "").strip(),
        "allowed_room_ids": _as_list(matrix.get("allowed_room_ids")),
        "allowed_user_ids": _as_list(matrix.get("allowed_user_ids")),
        "default_room_id": str(matrix.get("default_room_id") or "").strip(),
        "inbound_secret": str(matrix.get("inbound_secret") or "").strip(),
        "signing_secret": str(matrix.get("signing_secret") or "").strip(),
        "require_signature": bool(matrix.get("require_signature", False)),
        "poll": bool(matrix.get("poll", True)),
        "sync_timeout": max(0, min(60, sync_timeout)),
    }

    channels = {
        "telegram": telegram_cfg,
        "slack": slack_cfg,
        "discord": discord_cfg,
        "webhook": webhook_cfg,
        "whatsapp": whatsapp_cfg,
        "signal": signal_cfg,
        "teams": teams_cfg,
        "matrix": matrix_cfg,
    }
    for adapter_name, adapter_cls in channel_adapter_classes().items():
        if adapter_name in channels:
            continue
        channels[adapter_name] = adapter_cls.parse_config(
            raw_for(adapter_name), config
        )
    return channels


class GatewayHub:
    def __init__(
        self,
        config: Dict[str, Any],
        handler: Optional[Callable[[str, str, str], str]] = None,
        status_provider: Optional[Callable[[], str]] = None,
        schedule_command: Optional[Callable[[str, str, str], str]] = None,
        transport: Optional[Callable[[str, Dict[str, Any], float], Dict[str, Any]]] = None,
        telegram_transport: Optional[Callable[[str, Dict[str, Any]], Dict[str, Any]]] = None,
        request_transport: Optional[
            Callable[
                [str, str, Dict[str, str], Optional[Dict[str, Any]], float],
                Dict[str, Any],
            ]
        ] = None,
        audio_dir: str = "",
        state_file: Optional[str] = None,
    ):
        self.config = config if isinstance(config, dict) else {}
        gateway_cfg = (
            self.config.get("gateway")
            if isinstance(self.config.get("gateway"), dict)
            else {}
        )
        configured_state = str(gateway_cfg.get("state_file") or "").strip()
        selected_state = str(state_file or configured_state or "").strip()
        self._state_file: Optional[Path] = (
            Path(selected_state).expanduser() if selected_state else None
        )
        self._state_lock = threading.RLock()
        self._lock = threading.Lock()
        self._state = self._load_state()
        loaded_versions = self._state.get("conversation_versions")
        self._conversation_versions: Dict[Tuple[str, str], int] = {}
        if isinstance(loaded_versions, dict):
            for channel_name, senders in loaded_versions.items():
                if not isinstance(senders, dict):
                    continue
                for sender_id, version in senders.items():
                    try:
                        self._conversation_versions[
                            (str(channel_name), str(sender_id))
                        ] = int(version)
                    except (TypeError, ValueError):
                        continue
        try:
            self._telegram_offset = max(
                0, int(self._state.get("telegram_offset") or 0)
            )
        except (TypeError, ValueError):
            self._telegram_offset = 0
        self._matrix_since = str(self._state.get("matrix_since") or "")
        loaded_processed = self._state.get("processed_inbound")
        self._processed_inbound: Dict[str, float] = {}
        if isinstance(loaded_processed, dict):
            for key, timestamp in loaded_processed.items():
                try:
                    self._processed_inbound[str(key)] = float(timestamp)
                except (TypeError, ValueError):
                    continue
        self.channels = parse_channels(self.config)
        self._adapters: Dict[str, ChannelAdapter] = {}
        self._build_adapters()
        self._handler = handler
        self._status_provider = status_provider
        self._schedule_command = schedule_command
        self._transport = transport or _http_post_json
        self._telegram_transport = telegram_transport
        self._request = request_transport or _http_request_json
        self._audio_dir = (
            Path(audio_dir)
            if audio_dir
            else Path(os.environ.get("GRID_WORKDIR") or os.getcwd())
            / "refs"
            / "gateway"
            / "voice"
        )
        self._telegram_bot: Optional[TelegramBot] = None
        self._telegram_thread: Optional[threading.Thread] = None
        self._matrix_thread: Optional[threading.Thread] = None
        self._matrix_lock = threading.Lock()
        self._matrix_last_error = ""
        self._started = False
        self._stop = threading.Event()

    # -- durable state -----------------------------------------------------
    def _load_state(self) -> Dict[str, Any]:
        if self._state_file is None:
            return {}
        try:
            raw = self._state_file.read_text(encoding="utf-8")
            data = json.loads(raw)
            return data if isinstance(data, dict) else {}
        except (OSError, json.JSONDecodeError):
            return {}

    def _state_snapshot_locked(self) -> Dict[str, Any]:
        versions: Dict[str, Dict[str, int]] = {}
        for (channel_name, sender_id), version in self._conversation_versions.items():
            versions.setdefault(channel_name, {})[sender_id] = int(version)
        return {
            "version": 1,
            "conversation_versions": versions,
            "telegram_offset": int(self._telegram_offset),
            "matrix_since": str(self._matrix_since or ""),
            "processed_inbound": {
                key: round(float(value), 3)
                for key, value in self._processed_inbound.items()
            },
        }

    def _save_state_locked(self) -> None:
        if self._state_file is None:
            return
        try:
            self._state_file.parent.mkdir(parents=True, exist_ok=True)
            temp = self._state_file.with_suffix(self._state_file.suffix + ".tmp")
            temp.write_text(
                json.dumps(
                    self._state_snapshot_locked(),
                    indent=2,
                    sort_keys=True,
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
            temp.replace(self._state_file)
            self._state = self._state_snapshot_locked()
        except OSError as exc:
            note_swallowed(exc)

    def _set_telegram_offset(self, offset: int) -> None:
        value = max(0, int(offset or 0))
        with self._state_lock:
            if value > self._telegram_offset:
                self._telegram_offset = value
                self._save_state_locked()

    def _set_matrix_since(self, next_batch: str) -> None:
        clean = str(next_batch or "").strip()
        if not clean:
            return
        with self._state_lock:
            if clean != self._matrix_since:
                self._matrix_since = clean
                self._save_state_locked()

    def _prune_processed_locked(self, now: float) -> None:
        cutoff = now - PROCESSED_INBOUND_TTL
        stale = [
            key for key, timestamp in self._processed_inbound.items()
            if timestamp < cutoff
        ]
        for key in stale:
            self._processed_inbound.pop(key, None)
        if len(self._processed_inbound) > MAX_PROCESSED_INBOUND:
            ordered = sorted(
                self._processed_inbound.items(), key=lambda item: item[1]
            )
            drop_count = len(self._processed_inbound) - MAX_PROCESSED_INBOUND
            for key, _timestamp in ordered[:drop_count]:
                self._processed_inbound.pop(key, None)

    def inbound_message_id(self, channel: str, payload: Dict[str, Any]) -> str:
        """Extract a provider message id for durable inbound deduplication."""
        name = str(channel or "").strip().lower()
        data = payload if isinstance(payload, dict) else {}

        def text(value: Any) -> str:
            return str(value or "").strip()

        if name == "slack":
            event = data.get("event") if isinstance(data.get("event"), dict) else {}
            return text(
                event.get("client_msg_id")
                or event.get("ts")
                or data.get("event_id")
            )
        if name == "discord":
            message = data.get("message") if isinstance(data.get("message"), dict) else {}
            return text(
                data.get("id")
                or data.get("message_id")
                or message.get("id")
            )
        if name == "whatsapp":
            entries = data.get("entry")
            if isinstance(entries, list) and entries and isinstance(entries[0], dict):
                changes = entries[0].get("changes")
                if isinstance(changes, list) and changes and isinstance(changes[0], dict):
                    value = changes[0].get("value")
                    if isinstance(value, dict):
                        messages = value.get("messages")
                        if (
                            isinstance(messages, list)
                            and messages
                            and isinstance(messages[0], dict)
                        ):
                            return text(messages[0].get("id"))
            return text(data.get("message_id") or data.get("id"))
        if name == "signal":
            envelope = data.get("envelope") if isinstance(data.get("envelope"), dict) else {}
            timestamp = text(envelope.get("timestamp"))
            source = text(envelope.get("source") or envelope.get("sourceNumber"))
            if timestamp:
                return f"{source}:{timestamp}"
            return text(data.get("message_id") or data.get("id"))
        if name == "teams":
            return text(data.get("id") or data.get("activity_id") or data.get("message_id"))
        if name == "matrix":
            content = data.get("content") if isinstance(data.get("content"), dict) else {}
            return text(
                data.get("event_id")
                or data.get("eventId")
                or data.get("id")
                or content.get("event_id")
            )
        if name == "feishu":
            header = data.get("header") if isinstance(data.get("header"), dict) else {}
            event = data.get("event") if isinstance(data.get("event"), dict) else {}
            message = event.get("message") if isinstance(event.get("message"), dict) else {}
            return text(
                header.get("event_id")
                or message.get("message_id")
                or data.get("event_id")
                or data.get("message_id")
            )
        if name == "line":
            events = data.get("events")
            if isinstance(events, list):
                for event in events:
                    if not isinstance(event, dict):
                        continue
                    message = event.get("message") if isinstance(event.get("message"), dict) else {}
                    event_id = text(
                        event.get("webhookEventId")
                        or message.get("id")
                        or event.get("eventId")
                    )
                    if event_id:
                        return event_id
                return ""
            message = data.get("message") if isinstance(data.get("message"), dict) else {}
            return text(
                data.get("webhookEventId")
                or message.get("id")
                or data.get("eventId")
                or data.get("message_id")
            )
        if name == "sms":
            return text(
                data.get("MessageSid")
                or data.get("SmsMessageSid")
                or data.get("message_id")
                or data.get("sid")
            )
        if name == "irc":
            return text(
                data.get("msgid")
                or data.get("message_id")
                or data.get("id")
            )
        if name == "googlechat":
            message = data.get("message") if isinstance(data.get("message"), dict) else {}
            return text(
                message.get("name")
                or message.get("messageId")
                or data.get("eventId")
                or data.get("event_id")
            )
        if name == "homeassistant":
            context = data.get("context") if isinstance(data.get("context"), dict) else {}
            return text(
                context.get("id")
                or data.get("event_id")
                or data.get("message_id")
            )
        if name == "imessage":
            nested = data.get("data") if isinstance(data.get("data"), dict) else {}
            return text(
                nested.get("guid")
                or data.get("guid")
                or data.get("message_id")
            )
        nested = data.get("data") if isinstance(data.get("data"), dict) else {}
        return text(
            data.get("message_id")
            or data.get("messageId")
            or data.get("event_id")
            or data.get("eventId")
            or data.get("id")
            or nested.get("guid")
        )

    def claim_inbound(self, channel: str, message_id: str) -> bool:
        """Return True when this channel/message id was already processed."""
        clean = str(message_id or "").strip()
        if not clean:
            return False
        key = f"{str(channel or '').strip().lower()}:{clean}"
        now = time.time()
        with self._state_lock:
            self._prune_processed_locked(now)
            if key in self._processed_inbound:
                return True
            self._processed_inbound[key] = now
            self._save_state_locked()
        return False

    def _processed_count(self) -> int:
        with self._state_lock:
            self._prune_processed_locked(time.time())
            return len(self._processed_inbound)

    def _dedupe_inbound(self, channel: str, payload: Dict[str, Any]) -> bool:
        message_id = self.inbound_message_id(channel, payload)
        return bool(message_id and self.claim_inbound(channel, message_id))

    def _build_adapters(self) -> None:
        self._adapters = {}
        for name, adapter_cls in channel_adapter_classes().items():
            cfg = self.channels.get(name)
            if isinstance(cfg, dict):
                self._adapters[name] = adapter_cls(self, cfg)

    def adapter_names(self) -> List[str]:
        return list(self._adapters.keys())

    def adapter_schema(self) -> Dict[str, Dict[str, Any]]:
        return channel_schema()

    def reload(self, config: Dict[str, Any]) -> None:
        """Apply updated channel config; restarts polling loops if running."""
        was_running = bool(
            self._started
            or (self._telegram_thread is not None and self._telegram_thread.is_alive())
            or (self._matrix_thread is not None and self._matrix_thread.is_alive())
        )
        if was_running:
            self.stop()
        self.config = config if isinstance(config, dict) else {}
        self.channels = parse_channels(self.config)
        self._build_adapters()
        if was_running:
            self.start()

    # -- status / lifecycle ------------------------------------------------
    def channel_config(self, name: str) -> Dict[str, Any]:
        channel = str(name or "").strip().lower()
        cfg = self.channels.get(channel)
        if not cfg:
            raise GatewayError(f"unknown channel: {channel or '(empty)'}")
        return cfg

    def status(self) -> Dict[str, Any]:
        result: Dict[str, Any] = {}
        for name, cfg in self.channels.items():
            enabled = bool(cfg.get("enabled"))
            adapter = self._adapters.get(name)
            if adapter is not None:
                info = adapter.status()
                info["enabled"] = enabled
                result[name] = info
                continue
            if name == "telegram":
                configured = bool(cfg.get("token") and cfg.get("allowed_chat_ids"))
                can_send = bool(enabled and configured)
                can_receive = bool(can_send and cfg.get("poll"))
                details = {
                    "allowed_chat_ids": len(cfg.get("allowed_chat_ids") or []),
                    "default_chat_id": bool(cfg.get("default_chat_id")),
                    "token": bool(cfg.get("token")),
                    "polling": bool(
                        self._telegram_thread and self._telegram_thread.is_alive()
                    ),
                }
            elif name == "slack":
                configured = bool(
                    cfg.get("webhook_url")
                    or cfg.get("inbound_secret")
                    or cfg.get("signing_secret")
                )
                can_send = bool(enabled and cfg.get("webhook_url"))
                require_sig = bool(cfg.get("require_signature"))
                can_receive = bool(
                    enabled
                    and (
                        cfg.get("signing_secret")
                        or (
                            not require_sig
                            and (
                                cfg.get("inbound_secret")
                                or cfg.get("verification_token")
                            )
                        )
                    )
                )
                details = {
                    "webhook": bool(cfg.get("webhook_url")),
                    "inbound_secret": bool(cfg.get("inbound_secret")),
                    "signing_secret": bool(cfg.get("signing_secret")),
                    "require_signature": bool(cfg.get("require_signature")),
                    "verification_token": bool(cfg.get("verification_token")),
                    "allowed_channel_ids": len(cfg.get("allowed_channel_ids") or []),
                    "allowed_user_ids": len(cfg.get("allowed_user_ids") or []),
                }
            elif name == "discord":
                configured = bool(
                    cfg.get("webhook_url")
                    or cfg.get("inbound_secret")
                    or cfg.get("public_key")
                )
                can_send = bool(enabled and cfg.get("webhook_url"))
                require_sig = bool(cfg.get("require_signature"))
                can_receive = bool(
                    enabled
                    and (
                        cfg.get("public_key")
                        or (not require_sig and cfg.get("inbound_secret"))
                    )
                )
                details = {
                    "webhook": bool(cfg.get("webhook_url")),
                    "inbound_secret": bool(cfg.get("inbound_secret")),
                    "public_key": bool(cfg.get("public_key")),
                    "require_signature": bool(cfg.get("require_signature")),
                    "allowed_channel_ids": len(cfg.get("allowed_channel_ids") or []),
                    "allowed_user_ids": len(cfg.get("allowed_user_ids") or []),
                }
            elif name == "whatsapp":
                can_send = bool(
                    enabled
                    and cfg.get("access_token")
                    and cfg.get("phone_number_id")
                )
                require_sig = bool(cfg.get("require_signature"))
                can_receive = bool(
                    enabled
                    and cfg.get("allowed_user_ids")
                    and (
                        cfg.get("app_secret")
                        or (not require_sig and cfg.get("inbound_secret"))
                    )
                )
                configured = bool(
                    (cfg.get("access_token") and cfg.get("phone_number_id"))
                    or cfg.get("inbound_secret")
                    or cfg.get("verify_token")
                    or cfg.get("app_secret")
                )
                details = {
                    "access_token": bool(cfg.get("access_token")),
                    "phone_number_id": bool(cfg.get("phone_number_id")),
                    "verify_token": bool(cfg.get("verify_token")),
                    "inbound_secret": bool(cfg.get("inbound_secret")),
                    "app_secret": bool(cfg.get("app_secret")),
                    "require_signature": bool(cfg.get("require_signature")),
                    "allowed_user_ids": len(cfg.get("allowed_user_ids") or []),
                }
            elif name == "signal":
                configured = bool(
                    cfg.get("number")
                    or cfg.get("inbound_secret")
                    or cfg.get("signing_secret")
                    or cfg.get("api_url")
                )
                can_send = bool(enabled and cfg.get("number") and cfg.get("api_url"))
                can_receive = bool(
                    enabled
                    and (cfg.get("inbound_secret") or cfg.get("signing_secret"))
                    and cfg.get("allowed_user_ids")
                )
                details = {
                    "api_url": bool(cfg.get("api_url")),
                    "number": bool(cfg.get("number")),
                    "api_token": bool(cfg.get("api_token")),
                    "inbound_secret": bool(cfg.get("inbound_secret")),
                    "signing_secret": bool(cfg.get("signing_secret")),
                    "require_signature": bool(cfg.get("require_signature")),
                    "allowed_user_ids": len(cfg.get("allowed_user_ids") or []),
                }
            elif name == "teams":
                configured = bool(
                    cfg.get("webhook_url")
                    or cfg.get("inbound_secret")
                    or cfg.get("signing_secret")
                    or cfg.get("verification_token")
                )
                can_send = bool(enabled and cfg.get("webhook_url"))
                can_receive = bool(
                    enabled
                    and (
                        cfg.get("inbound_secret")
                        or cfg.get("signing_secret")
                        or cfg.get("verification_token")
                    )
                    and (
                        cfg.get("allowed_user_ids")
                        or cfg.get("allowed_conversation_ids")
                    )
                )
                details = {
                    "webhook": bool(cfg.get("webhook_url")),
                    "inbound_secret": bool(cfg.get("inbound_secret")),
                    "signing_secret": bool(cfg.get("signing_secret")),
                    "require_signature": bool(cfg.get("require_signature")),
                    "verification_token": bool(cfg.get("verification_token")),
                    "allowed_user_ids": len(cfg.get("allowed_user_ids") or []),
                    "allowed_conversation_ids": len(
                        cfg.get("allowed_conversation_ids") or []
                    ),
                }
            elif name == "matrix":
                polling = bool(
                    self._matrix_thread is not None
                    and self._matrix_thread.is_alive()
                )
                configured = bool(
                    (cfg.get("homeserver") and cfg.get("access_token"))
                    or cfg.get("inbound_secret")
                    or cfg.get("signing_secret")
                )
                can_send = bool(
                    enabled and cfg.get("homeserver") and cfg.get("access_token")
                )
                can_receive = bool(
                    enabled
                    and (
                        (
                            cfg.get("poll")
                            and cfg.get("homeserver")
                            and cfg.get("access_token")
                            and cfg.get("allowed_room_ids")
                        )
                        or (
                            (cfg.get("inbound_secret") or cfg.get("signing_secret"))
                            and cfg.get("allowed_room_ids")
                        )
                    )
                )
                details = {
                    "homeserver": bool(cfg.get("homeserver")),
                    "access_token": bool(cfg.get("access_token")),
                    "user_id": bool(cfg.get("user_id")),
                    "polling": polling,
                    "inbound_secret": bool(cfg.get("inbound_secret")),
                    "signing_secret": bool(cfg.get("signing_secret")),
                    "require_signature": bool(cfg.get("require_signature")),
                    "allowed_room_ids": len(cfg.get("allowed_room_ids") or []),
                    "allowed_user_ids": len(cfg.get("allowed_user_ids") or []),
                }
            else:
                configured = bool(
                    cfg.get("url")
                    or cfg.get("inbound_secret")
                    or cfg.get("signing_secret")
                )
                can_send = bool(enabled and cfg.get("url"))
                can_receive = bool(
                    enabled
                    and (cfg.get("inbound_secret") or cfg.get("signing_secret"))
                )
                details = {
                    "url": bool(cfg.get("url")),
                    "inbound_secret": bool(cfg.get("inbound_secret")),
                    "signing_secret": bool(cfg.get("signing_secret")),
                    "require_signature": bool(cfg.get("require_signature")),
                    "allowed_user_ids": len(cfg.get("allowed_user_ids") or []),
                }
            result[name] = {
                "enabled": enabled,
                "configured": configured,
                "can_send": can_send,
                "can_receive": can_receive,
                "details": details,
            }
        return {
            "ok": True,
            "channels": result,
            "send_channels": [name for name, info in result.items() if info["can_send"]],
            "receive_channels": [
                name for name, info in result.items() if info["can_receive"]
            ],
            "channel_schema": self.adapter_schema(),
            "durability": {
                "persistent": self._state_file is not None,
                "processed_inbound": self._processed_count(),
                "matrix_resume_token": bool(self._matrix_since),
                "telegram_offset": int(self._telegram_offset),
            },
        }

    def start(self) -> None:
        self._stop.clear()
        self._started = True
        for adapter in self._adapters.values():
            try:
                adapter.start()
            except Exception as exc:
                note_swallowed(exc)
        self._start_telegram()
        self._start_matrix()

    def _start_telegram(self) -> None:
        telegram = self.channels.get("telegram") or {}
        if not telegram.get("enabled") or not telegram.get("token"):
            return
        if not telegram.get("allowed_chat_ids") or not telegram.get("poll"):
            return
        if self._telegram_thread is not None and self._telegram_thread.is_alive():
            return
        try:
            bot = TelegramBot(
                str(telegram["token"]),
                telegram.get("allowed_chat_ids"),
                api_base=str(telegram.get("api_base") or "https://api.telegram.org"),
                transport=self._telegram_transport,
                offset=self._telegram_offset,
                on_offset=self._set_telegram_offset,
            )
        except TelegramError:
            return
        self._telegram_bot = bot
        self._telegram_thread = threading.Thread(
            target=bot.run,
            args=(self._handle_telegram_message,),
            kwargs={
                "poll_timeout": 30,
                "idle_sleep": 0.4,
                "voice_handler": self._telegram_voice_text,
            },
            name="grid-gateway-telegram",
            daemon=True,
        )
        self._telegram_thread.start()

    def _start_matrix(self) -> None:
        matrix = self.channels.get("matrix") or {}
        if not (
            matrix.get("enabled")
            and matrix.get("homeserver")
            and matrix.get("access_token")
            and matrix.get("allowed_room_ids")
            and matrix.get("poll")
        ):
            return
        if self._matrix_thread is not None and self._matrix_thread.is_alive():
            return
        self._matrix_thread = threading.Thread(
            target=self._matrix_loop,
            name="grid-gateway-matrix",
            daemon=True,
        )
        self._matrix_thread.start()

    def stop(self) -> None:
        self._started = False
        self._stop.set()
        for adapter in self._adapters.values():
            try:
                adapter.stop()
            except Exception as exc:
                note_swallowed(exc)
        bot = self._telegram_bot
        if bot is not None:
            try:
                bot.stop()
            except Exception as exc:
                note_swallowed(exc, "gateway.GatewayHub.stop")
        self._telegram_bot = None
        thread = self._telegram_thread
        if thread is not None and thread.is_alive():
            thread.join(timeout=3)
        self._telegram_thread = None
        matrix_thread = self._matrix_thread
        if matrix_thread is not None and matrix_thread.is_alive():
            matrix_thread.join(timeout=3)
        self._matrix_thread = None

    # -- voice notes -------------------------------------------------------
    @staticmethod
    def _extract_voice_spec(payload: Dict[str, Any]) -> Optional[Dict[str, str]]:
        """Return {path/url, kind} from common inbound voice-note shapes."""
        payload = payload if isinstance(payload, dict) else {}
        for key in ("audio_path", "voice_path", "file_path"):
            value = str(payload.get(key) or "").strip()
            if value:
                return {"path": value, "url": "", "caption": str(payload.get("caption") or payload.get("text") or "").strip()}
        for key in ("audio_url", "voice_url", "media_url"):
            value = str(payload.get(key) or "").strip()
            if value:
                return {"path": "", "url": value, "caption": str(payload.get("caption") or payload.get("text") or "").strip()}
        for key in ("voice", "audio", "attachment", "media"):
            value = payload.get(key)
            if isinstance(value, dict):
                path = str(
                    value.get("path")
                    or value.get("file_path")
                    or value.get("local_path")
                    or ""
                ).strip()
                url = str(
                    value.get("url")
                    or value.get("link")
                    or value.get("media_url")
                    or ""
                ).strip()
                caption = str(
                    value.get("caption")
                    or payload.get("caption")
                    or payload.get("text")
                    or ""
                ).strip()
                if path or url:
                    return {"path": path, "url": url, "caption": caption}
        return None

    def _download_audio(self, url: str) -> Path:
        parsed = urllib.parse.urlparse(url)
        if parsed.scheme not in ("http", "https"):
            raise GatewayError("voice note URL must be http(s)")
        self._audio_dir.mkdir(parents=True, exist_ok=True)
        suffix = Path(parsed.path).suffix.lower()
        if suffix not in (".ogg", ".oga", ".opus", ".mp3", ".m4a", ".wav", ".aac", ".flac", ".mp4", ".webm"):
            suffix = ".ogg"
        name = hashlib.sha256(url.encode("utf-8")).hexdigest()[:16] + suffix
        target = self._audio_dir / name
        if target.is_file() and target.stat().st_size > 0:
            return target
        request = urllib.request.Request(
            url, headers={"User-Agent": "GRID-Gateway"}
        )
        try:
            with urllib.request.urlopen(request, timeout=20) as response:
                chunks = []
                total = 0
                while True:
                    chunk = response.read(65536)
                    if not chunk:
                        break
                    total += len(chunk)
                    if total > MAX_VOICE_BYTES:
                        raise GatewayError("voice note is too large")
                    chunks.append(chunk)
        except GatewayError:
            raise
        except Exception as exc:
            raise GatewayError(
                f"voice note download failed ({exc.__class__.__name__})"
            ) from exc
        target.write_bytes(b"".join(chunks))
        return target

    def _transcribe_voice_file(self, path: Path) -> str:
        from grid_core.stt import SttError, transcribe_audio

        try:
            result = transcribe_audio(str(path), self.config)
        except SttError as exc:
            raise GatewayError(f"local speech-to-text unavailable: {exc}") from exc
        except Exception as exc:
            raise GatewayError(f"speech-to-text failed: {exc.__class__.__name__}") from exc
        text = str((result or {}).get("text") or "").strip()
        if not text:
            raise GatewayError("no speech detected in the voice note")
        return text

    def _voice_text_for_payload(
        self, payload: Dict[str, Any]
    ) -> Tuple[str, Optional[Dict[str, str]]]:
        spec = self._extract_voice_spec(payload)
        if not spec:
            return "", None
        path = Path(spec["path"]).expanduser() if spec.get("path") else None
        if path is not None and not path.is_file():
            path = None
        downloaded = ""
        if path is None and spec.get("url"):
            downloaded_path = self._download_audio(spec["url"])
            path = downloaded_path
            downloaded = str(downloaded_path)
        if path is None:
            raise GatewayError("voice note file was not found")
        transcript = self._transcribe_voice_file(path)
        caption = str(spec.get("caption") or "").strip()
        text = f"{caption}\n[Voice note transcript]: {transcript}" if caption else f"[Voice note transcript]: {transcript}"
        return text, {
            "audio_path": str(path),
            "downloaded": downloaded,
            "transcript": transcript,
        }

    def _telegram_voice_text(self, voice: Dict[str, Any]) -> str:
        file_id = str((voice or {}).get("file_id") or "").strip()
        bot = self._telegram_bot
        if not file_id or bot is None:
            return "[Voice note received but could not be downloaded.]"
        try:
            path = bot.download_file(file_id, self._audio_dir)
            transcript = self._transcribe_voice_file(path)
            return f"[Voice note transcript]: {transcript}"
        except Exception as exc:
            return f"[Voice note received; transcription unavailable: {exc}]"

    def poll_matrix_once(self, timeout: int = 0) -> int:
        """One Matrix /sync pass (testable; uses the configured request transport)."""
        cfg = self.channel_config("matrix")
        if not cfg.get("homeserver") or not cfg.get("access_token"):
            raise GatewayError("matrix is not configured")
        homeserver = str(cfg["homeserver"]).rstrip("/")
        params: Dict[str, str] = {"timeout": str(max(0, int(timeout)) * 1000)}
        with self._state_lock:
            since = self._matrix_since
        if since:
            params["since"] = since
        url = f"{homeserver}/_matrix/client/v3/sync?{urllib.parse.urlencode(params)}"
        headers = {"Authorization": f"Bearer {cfg.get('access_token')}"}
        data = self._request(
            "GET", url, headers, None, max(5.0, float(timeout) + 5.0)
        )
        if not isinstance(data, dict):
            return 0
        next_batch = str(data.get("next_batch") or "").strip()
        if next_batch:
            self._set_matrix_since(next_batch)
        allowed_rooms = cfg.get("allowed_room_ids") or []
        allowed_users = cfg.get("allowed_user_ids") or []
        bot_user = str(cfg.get("user_id") or "")
        rooms = ((data.get("rooms") or {}).get("join") or {})
        handled = 0
        if not isinstance(rooms, dict):
            return 0
        for room_id, room in rooms.items():
            if allowed_rooms and room_id not in allowed_rooms:
                continue
            events = (((room or {}).get("timeline") or {}).get("events") or [])
            for event in events:
                if not isinstance(event, dict):
                    continue
                if event.get("type") != "m.room.message":
                    continue
                sender = str(event.get("sender") or "")
                if bot_user and sender == bot_user:
                    continue
                if allowed_users and sender not in allowed_users:
                    continue
                content = event.get("content") if isinstance(event.get("content"), dict) else {}
                msgtype = str(content.get("msgtype") or "")
                text = str(content.get("body") or "").strip()
                if not text:
                    continue
                event_id = self.inbound_message_id("matrix", event)
                if event_id and self.claim_inbound("matrix", event_id):
                    continue
                if msgtype == "m.audio":
                    path = content.get("url") or content.get("file_path") or ""
                    if isinstance(path, str) and path.startswith(("http://", "https://")):
                        try:
                            text, _info = self._voice_text_for_payload(
                                {"audio_url": path}
                            )
                        except GatewayError as exc:
                            text = f"[Voice note received; transcription unavailable: {exc}]"
                    else:
                        text = f"[Voice note received: {text}]"
                reply = self.handle_text("matrix", sender or room_id, text)
                if reply:
                    try:
                        self.send("matrix", reply, recipient=room_id)
                    except GatewayError as exc:
                        self._matrix_last_error = str(exc)
                handled += 1
        return handled

    def _matrix_loop(self) -> None:
        while not self._stop.is_set():
            try:
                cfg = self.channels.get("matrix") or {}
                timeout = int(cfg.get("sync_timeout", 20))
                handled = self.poll_matrix_once(timeout=timeout)
                if handled == 0:
                    self._stop.wait(0.5)
            except Exception as exc:
                self._matrix_last_error = str(exc)
                self._stop.wait(3.0)

    def poll_telegram_once(self, timeout: int = 0) -> int:
        """Testable Telegram polling pass using the configured transport."""
        telegram = self.channel_config("telegram")
        if not telegram.get("token") or not telegram.get("allowed_chat_ids"):
            raise GatewayError("telegram is not configured")
        bot = TelegramBot(
            str(telegram["token"]),
            telegram.get("allowed_chat_ids"),
            api_base=str(telegram.get("api_base") or "https://api.telegram.org"),
            transport=self._telegram_transport,
            offset=self._telegram_offset,
            on_offset=self._set_telegram_offset,
        )
        self._telegram_bot = bot
        return bot.poll_once(
            self._handle_telegram_message,
            timeout=timeout,
            voice_handler=self._telegram_voice_text,
        )

    # -- sending -----------------------------------------------------------
    def _telegram_allowed(self, chat_id: Any) -> bool:
        allowed = self.channel_config("telegram").get("allowed_chat_ids") or []
        return bool(allowed) and str(chat_id) in {str(item) for item in allowed}

    def send(
        self, channel: str, text: str, recipient: Optional[str] = None
    ) -> Dict[str, Any]:
        name = str(channel or "").strip().lower()
        cfg = self.channel_config(name)
        if not cfg.get("enabled"):
            raise GatewayError(f"channel '{name}' is disabled")
        parts = _chunks(text)
        if not parts:
            raise GatewayError("message text is empty")
        target = str(recipient or "").strip()
        adapter = self._adapters.get(name)
        if adapter is not None:
            try:
                return adapter.send(parts, target)
            except GatewayError:
                raise
            except Exception as exc:
                raise GatewayError(str(exc) or exc.__class__.__name__) from exc
        if name == "telegram":
            token = str(cfg.get("token") or "")
            if not token:
                raise GatewayError("telegram token is not configured")
            chat_id = target or str(cfg.get("default_chat_id") or "")
            if not chat_id:
                raise GatewayError("telegram recipient chat id is required")
            if not self._telegram_allowed(chat_id):
                raise GatewayError("telegram recipient is not in allowed_chat_ids")
            try:
                bot = TelegramBot(
                    token,
                    cfg.get("allowed_chat_ids"),
                    api_base=str(cfg.get("api_base") or "https://api.telegram.org"),
                    transport=self._telegram_transport,
                )
                for part in parts:
                    bot.send(chat_id, part)
            except TelegramError as exc:
                raise GatewayError(str(exc)) from exc
            return {
                "ok": True,
                "channel": name,
                "recipient": chat_id,
                "messages": len(parts),
            }
        if name == "slack":
            url = str(cfg.get("webhook_url") or "")
            if not url:
                raise GatewayError("slack webhook_url is not configured")
            for part in parts:
                self._transport(url, {"text": part}, 15.0)
            return {
                "ok": True,
                "channel": name,
                "recipient": target or str(cfg.get("default_channel_id") or ""),
                "messages": len(parts),
            }
        if name == "discord":
            url = str(cfg.get("webhook_url") or "")
            if not url:
                raise GatewayError("discord webhook_url is not configured")
            for part in parts:
                self._transport(url, {"content": part}, 15.0)
            return {
                "ok": True,
                "channel": name,
                "recipient": target or str(cfg.get("default_channel_id") or ""),
                "messages": len(parts),
            }
        if name == "whatsapp":
            token = str(cfg.get("access_token") or "")
            phone_id = str(cfg.get("phone_number_id") or "")
            if not token or not phone_id:
                raise GatewayError("whatsapp access_token and phone_number_id are required")
            recipient = target or str(cfg.get("default_recipient") or "")
            allowed = {str(item) for item in (cfg.get("allowed_user_ids") or [])}
            if not recipient:
                raise GatewayError("whatsapp recipient phone number is required")
            if allowed and recipient not in allowed:
                raise GatewayError("whatsapp recipient is not in allowed_user_ids")
            api_base = str(cfg.get("api_base") or "https://graph.facebook.com/v21.0").rstrip("/")
            url = f"{api_base}/{phone_id}/messages"
            headers = {"Authorization": f"Bearer {token}"}
            for part in parts:
                self._request(
                    "POST",
                    url,
                    headers,
                    {
                        "messaging_product": "whatsapp",
                        "recipient_type": "individual",
                        "to": recipient,
                        "type": "text",
                        "text": {"preview_url": False, "body": part},
                    },
                    20.0,
                )
            return {"ok": True, "channel": name, "recipient": recipient, "messages": len(parts)}
        if name == "signal":
            api_url = str(cfg.get("api_url") or "").rstrip("/")
            number = str(cfg.get("number") or "")
            if not api_url or not number:
                raise GatewayError("signal api_url and number are required")
            recipient = target or str(cfg.get("default_recipient") or "")
            allowed = {str(item) for item in (cfg.get("allowed_user_ids") or [])}
            if not recipient:
                raise GatewayError("signal recipient number is required")
            if allowed and recipient not in allowed:
                raise GatewayError("signal recipient is not in allowed_user_ids")
            headers = {}
            if cfg.get("api_token"):
                headers["Authorization"] = f"Bearer {cfg.get('api_token')}"
            for part in parts:
                self._request(
                    "POST",
                    f"{api_url}/v2/send",
                    headers,
                    {"message": part, "number": number, "recipients": [recipient]},
                    20.0,
                )
            return {"ok": True, "channel": name, "recipient": recipient, "messages": len(parts)}
        if name == "teams":
            url = str(cfg.get("webhook_url") or "")
            if not url:
                raise GatewayError("teams webhook_url is not configured")
            recipient = target or str(cfg.get("default_conversation_id") or "")
            for part in parts:
                self._transport(
                    url,
                    {
                        "type": "message",
                        "attachments": [
                            {
                                "contentType": "application/vnd.microsoft.card.adaptive",
                                "content": {
                                    "$schema": "http://adaptivecards.io/schemas/adaptive-card.json",
                                    "type": "AdaptiveCard",
                                    "version": "1.4",
                                    "body": [
                                        {
                                            "type": "TextBlock",
                                            "text": part,
                                            "wrap": True,
                                        }
                                    ],
                                },
                            }
                        ],
                    },
                    15.0,
                )
            return {"ok": True, "channel": name, "recipient": recipient, "messages": len(parts)}
        if name == "matrix":
            homeserver = str(cfg.get("homeserver") or "").rstrip("/")
            token = str(cfg.get("access_token") or "")
            if not homeserver or not token:
                raise GatewayError("matrix homeserver and access_token are required")
            room_id = target or str(cfg.get("default_room_id") or "")
            if not room_id:
                raise GatewayError("matrix room id is required")
            allowed_rooms = {str(item) for item in (cfg.get("allowed_room_ids") or [])}
            if allowed_rooms and room_id not in allowed_rooms:
                raise GatewayError("matrix room is not in allowed_room_ids")
            headers = {"Authorization": f"Bearer {token}"}
            for part in parts:
                txn = uuid.uuid4().hex
                url = (
                    f"{homeserver}/_matrix/client/v3/rooms/"
                    f"{urllib.parse.quote(room_id, safe='')}/send/m.room.message/{txn}"
                )
                self._request(
                    "PUT",
                    url,
                    headers,
                    {"msgtype": "m.text", "body": part},
                    20.0,
                )
            return {"ok": True, "channel": name, "recipient": room_id, "messages": len(parts)}
        url = str(cfg.get("url") or "")
        if not url:
            raise GatewayError("webhook url is not configured")
        for part in parts:
            self._transport(
                url,
                {
                    "text": part,
                    "source": "grid",
                    "channel": name,
                    "recipient": target,
                    "sent_at": time.time(),
                },
                15.0,
            )
        return {
            "ok": True,
            "channel": name,
            "recipient": target,
            "messages": len(parts),
        }

    def deliver(
        self, channel: str, text: str, recipient: Optional[str] = None
    ) -> Dict[str, Any]:
        return self.send(channel, text, recipient)

    # -- inbound handling --------------------------------------------------
    def _conversation_key(self, channel: str, sender: str) -> str:
        key = (channel, sender)
        with self._state_lock:
            version = self._conversation_versions.get(key, 0)
        return f"gw-{channel}-{sender}-{version}"

    def _handle_telegram_message(self, text: str) -> str:
        # TelegramBot.poll_once already verified the chat allowlist before
        # invoking the handler.
        return self.handle_text("telegram", "telegram", text)

    def _dispatch(self, channel: str, sender: str, text: str) -> str:
        clean = str(text or "").strip()
        if not clean:
            return "GRID: empty message."
        lowered = clean.lower()
        command, _, args = clean.partition(" ")
        if lowered in ("/start", "/help"):
            return (
                "GRID is online. Send a message to run it.\n"
                "/status - host status\n"
                "/new - start a new conversation\n"
                "/schedule list | add <when> | <prompt> | remove <id> | run <id>\n"
                "/stop - stop Telegram polling (Telegram only)"
            )
        if lowered == "/status":
            if callable(self._status_provider):
                try:
                    return str(self._status_provider())
                except Exception as exc:
                    return f"Status unavailable: {exc}"
            return "GRID host is online."
        if lowered == "/new":
            key = (channel, sender)
            with self._state_lock:
                self._conversation_versions[key] = (
                    self._conversation_versions.get(key, 0) + 1
                )
                self._save_state_locked()
            return "Started a new conversation."
        if command.lower() == "/schedule":
            if callable(self._schedule_command):
                try:
                    return str(self._schedule_command(args.strip(), channel, sender))
                except Exception as exc:
                    return f"Schedule error: {exc}"
            return "Scheduling is not enabled on this host."
        if not callable(self._handler):
            return "GRID: no message handler is attached."
        try:
            reply = self._handler(clean, channel, sender)
            return str(reply or "")
        except Exception as exc:
            return f"GRID error: {exc}"

    def handle_text(self, channel: str, sender_id: str, text: str) -> str:
        """Process an already-authorized message and return the reply text."""
        return self._dispatch(channel, str(sender_id or "unknown"), text)

    def _authorize_inbound(
        self,
        channel: str,
        cfg: Dict[str, Any],
        payload: Dict[str, Any],
        headers: Any,
        raw_body: Any = b"",
    ) -> Tuple[bool, str, int]:
        if not cfg.get("enabled"):
            return False, f"channel '{channel}' is disabled", 403
        if isinstance(raw_body, bytes):
            body_bytes = raw_body
        elif isinstance(raw_body, bytearray):
            body_bytes = bytes(raw_body)
        elif isinstance(raw_body, str) and raw_body:
            body_bytes = raw_body.encode("utf-8", "replace")
        else:
            body_bytes = json.dumps(
                payload, ensure_ascii=False, separators=(",", ":")
            ).encode("utf-8")
        header = lambda name: _header(headers, name)

        # Slack native signing secret: timestamp + HMAC-SHA256 over raw body.
        slack_secret = str(cfg.get("signing_secret") or "")
        if channel == "slack" and (slack_secret or cfg.get("require_signature")):
            if not slack_secret:
                return False, "slack signing_secret is required", 403
            timestamp = header("X-Slack-Request-Timestamp").strip()
            signature = header("X-Slack-Signature").strip()
            try:
                skew = abs(time.time() - int(timestamp))
            except (TypeError, ValueError):
                skew = 10**9
            if not timestamp or skew > 300:
                return False, "stale or missing Slack request timestamp", 403
            base = b"v0:" + timestamp.encode("utf-8") + b":" + body_bytes
            expected = "v0=" + hmac.new(
                slack_secret.encode("utf-8"), base, hashlib.sha256
            ).hexdigest()
            if not signature or not hmac.compare_digest(expected, signature):
                return False, "invalid Slack signature", 403
            return True, "", 200

        # Discord Interactions Ed25519 signature over timestamp + raw body.
        discord_key = str(cfg.get("public_key") or "")
        if channel == "discord" and (discord_key or cfg.get("require_signature")):
            if not discord_key:
                return False, "discord public_key is required", 403
            timestamp = header("X-Signature-Timestamp").strip()
            signature_hex = header("X-Signature-Ed25519").strip()
            try:
                from cryptography.hazmat.primitives.asymmetric.ed25519 import (
                    Ed25519PublicKey,
                )

                key = Ed25519PublicKey.from_public_bytes(
                    bytes.fromhex(discord_key)
                )
                key.verify(
                    bytes.fromhex(signature_hex),
                    timestamp.encode("utf-8") + body_bytes,
                )
                if not timestamp:
                    return False, "missing Discord signature timestamp", 403
                return True, "", 200
            except ImportError:
                return False, "cryptography package required for Discord signatures", 403
            except Exception:
                return False, "invalid Discord signature", 403

        # WhatsApp Cloud API / Meta signature (X-Hub-Signature-256).
        app_secret = str(cfg.get("app_secret") or "")
        meta_sig = header("X-Hub-Signature-256").strip()
        if channel == "whatsapp" and (app_secret or cfg.get("require_signature")):
            if not app_secret:
                return False, "whatsapp app_secret is required", 403
            expected = "sha256=" + hmac.new(
                app_secret.encode("utf-8"), body_bytes, hashlib.sha256
            ).hexdigest()
            if not meta_sig or not hmac.compare_digest(expected, meta_sig):
                return False, "invalid WhatsApp signature", 403
            return True, "", 200

        # Portable HMAC signature for generic webhook / Teams / other adapters.
        # Headers: X-Grid-Gateway-Timestamp + X-Grid-Gateway-Signature.
        gw_timestamp = header("X-Grid-Gateway-Timestamp").strip()
        gw_signature = header("X-Grid-Gateway-Signature").strip()
        generic_secret = str(
            cfg.get("signing_secret")
            or cfg.get("inbound_secret")
            or ""
        )
        if gw_timestamp or gw_signature or cfg.get("require_signature"):
            if not generic_secret:
                return False, "gateway signing secret is not configured", 403
            try:
                skew = abs(time.time() - int(gw_timestamp))
            except (TypeError, ValueError):
                skew = 10**9
            if not gw_timestamp or skew > 300:
                return False, "stale or missing gateway signature timestamp", 403
            expected = hmac.new(
                generic_secret.encode("utf-8"),
                gw_timestamp.encode("utf-8") + b"." + body_bytes,
                hashlib.sha256,
            ).hexdigest()
            presented = gw_signature.lower()
            if presented.startswith("sha256="):
                presented = presented[len("sha256="):]
            if not presented or not hmac.compare_digest(expected, presented):
                return False, "invalid gateway signature", 403
            return True, "", 200

        # Legacy static shared-secret / verification-token callbacks remain
        # supported for private integrations and existing configs. Configure a
        # signing secret (or require_signature) to require signed requests.
        secret = str(cfg.get("inbound_secret") or "")
        header_secret = header("X-Grid-Gateway-Secret")
        allowed_via_secret = bool(
            secret and header_secret and hmac.compare_digest(secret, header_secret)
        )
        verification = str(cfg.get("verification_token") or "")
        payload_token = str(payload.get("token") or "").strip()
        allowed_via_token = bool(
            verification
            and payload_token
            and hmac.compare_digest(verification, payload_token)
        )
        if not (allowed_via_secret or allowed_via_token):
            return False, "gateway callback authentication failed", 403
        return True, "", 200

    def verify_inbound(
        self, channel: str, query: Optional[Dict[str, str]] = None
    ) -> Tuple[int, str]:
        """Handle webhook GET verification challenges (e.g. WhatsApp hub)."""
        name = str(channel or "").strip().lower()
        try:
            cfg = self.channel_config(name)
        except GatewayError as exc:
            return 404, str(exc)
        query = {str(k): str(v) for k, v in (query or {}).items()}
        adapter = self._adapters.get(name)
        if adapter is not None:
            result = adapter.verify_inbound(query)
            if result is not None:
                return result
            return 400, f"webhook verification is not supported for {name}"
        if name == "whatsapp":
            mode = query.get("hub.mode") or query.get("hub_mode") or ""
            token = query.get("hub.verify_token") or query.get("hub_verify_token") or ""
            challenge = query.get("hub.challenge") or query.get("hub_challenge") or ""
            expected = str(cfg.get("verify_token") or "")
            if (
                cfg.get("enabled")
                and expected
                and mode == "subscribe"
                and hmac.compare_digest(expected, token)
            ):
                return 200, challenge
            return 403, "webhook verification failed"
        return 400, "webhook verification is only supported for whatsapp"

    def _inbound_text_or_voice(
        self, payload: Dict[str, Any], text: str
    ) -> Tuple[str, Optional[Dict[str, str]]]:
        if text:
            return text, None
        text, voice = self._voice_text_for_payload(payload)
        return text, voice

    def _deliver_inbound_reply(
        self,
        channel: str,
        cfg: Dict[str, Any],
        reply: str,
        recipient: str,
    ) -> Tuple[bool, str]:
        can_send = bool(
            cfg.get("enabled")
            and (
                (channel == "whatsapp" and cfg.get("access_token") and cfg.get("phone_number_id"))
                or (channel == "signal" and cfg.get("number") and cfg.get("api_url"))
                or (channel == "teams" and cfg.get("webhook_url"))
                or (
                    channel == "matrix"
                    and cfg.get("homeserver")
                    and cfg.get("access_token")
                )
            )
        )
        if not reply or not can_send or not recipient:
            return False, ""
        try:
            self.send(channel, reply, recipient=recipient)
            return True, ""
        except GatewayError as exc:
            return False, str(exc)

    def process_inbound(
        self,
        channel: str,
        payload: Dict[str, Any],
        headers: Any = None,
        raw_body: Any = b"",
    ) -> Tuple[int, Dict[str, Any]]:
        name = str(channel or "").strip().lower()
        if name == "telegram":
            return 400, {
                "ok": False,
                "error": "telegram delivers via long polling, not inbound callbacks",
            }
        try:
            cfg = self.channel_config(name)
        except GatewayError as exc:
            return 404, {"ok": False, "error": str(exc)}
        payload = payload if isinstance(payload, dict) else {}
        adapter = self._adapters.get(name)
        if adapter is not None:
            try:
                return adapter.process_inbound(payload, headers, raw_body)
            except GatewayError as exc:
                return 502, {"ok": False, "error": str(exc)}
            except Exception as exc:
                return 500, {
                    "ok": False,
                    "error": f"{name} inbound failed ({exc.__class__.__name__})",
                }
        if name not in ("slack", "discord", "webhook", "whatsapp", "signal", "teams", "matrix"):
            return 404, {"ok": False, "error": "unsupported inbound channel"}
        ok, error, status = self._authorize_inbound(
            name, cfg, payload, headers, raw_body=raw_body
        )
        if not ok:
            return status, {"ok": False, "error": error}

        if name == "slack":
            if payload.get("type") == "url_verification":
                return 200, {"challenge": str(payload.get("challenge") or "")}
            if payload.get("type") != "event_callback":
                return 200, {"ok": True, "ignored": True}
            event = payload.get("event")
            event = event if isinstance(event, dict) else {}
            if event.get("type") not in ("message", "app_mention"):
                return 200, {"ok": True, "ignored": True}
            if event.get("bot_id") or event.get("subtype"):
                return 200, {"ok": True, "ignored": True}
            sender = str(event.get("user") or payload.get("author") or "").strip()
            channel_id = str(event.get("channel") or "").strip()
            allowed_users = cfg.get("allowed_user_ids") or []
            allowed_channels = cfg.get("allowed_channel_ids") or []
            if not sender and not channel_id:
                return 400, {"ok": False, "error": "slack event is missing user/channel"}
            if allowed_users and sender not in allowed_users:
                return 403, {"ok": False, "error": "sender is not in slack allowed_user_ids"}
            if allowed_channels and channel_id not in allowed_channels:
                return 403, {
                    "ok": False,
                    "error": "channel is not in slack allowed_channel_ids",
                }
            if not allowed_users and not allowed_channels:
                return 403, {"ok": False, "error": "slack allowlists are empty"}
            text = re.sub(r"<@[^>]+>", " ", str(event.get("text") or ""))
            text = " ".join(text.split())
            voice = None
            if not text:
                try:
                    text, voice = self._inbound_text_or_voice(payload, "")
                except GatewayError as exc:
                    return 415, {"ok": False, "error": str(exc)}
            if not text:
                return 200, {"ok": True, "ignored": True}
            if self._dedupe_inbound(name, payload):
                return 200, {"ok": True, "duplicate": True, "ignored": True}
            reply = self.handle_text(name, sender or channel_id, text)
            delivered = False
            if reply and cfg.get("webhook_url"):
                try:
                    self.send(name, reply, recipient=channel_id or None)
                    delivered = True
                except GatewayError as exc:
                    return 502, {
                        "ok": True,
                        "reply": reply,
                        "delivered": False,
                        "delivery_error": str(exc),
                    }
            result = {"ok": True, "reply": reply, "delivered": delivered}
            if voice:
                result["voice"] = voice
            return 200, result

        if name == "discord":
            sender = str(
                payload.get("user_id")
                or payload.get("author")
                or payload.get("sender")
                or ""
            ).strip()
            channel_id = str(
                payload.get("channel_id") or payload.get("channel") or ""
            ).strip()
            text = str(payload.get("text") or payload.get("content") or "").strip()
            allowed_users = cfg.get("allowed_user_ids") or []
            allowed_channels = cfg.get("allowed_channel_ids") or []
            if allowed_users and sender not in allowed_users:
                return 403, {
                    "ok": False,
                    "error": "sender is not in discord allowed_user_ids",
                }
            if allowed_channels and channel_id not in allowed_channels:
                return 403, {
                    "ok": False,
                    "error": "channel is not in discord allowed_channel_ids",
                }
            if not allowed_users and not allowed_channels:
                return 403, {"ok": False, "error": "discord allowlists are empty"}
            voice = None
            if not text:
                try:
                    text, voice = self._inbound_text_or_voice(payload, "")
                except GatewayError as exc:
                    return 415, {"ok": False, "error": str(exc)}
            if not text:
                return 400, {"ok": False, "error": "text is required"}
            if self._dedupe_inbound(name, payload):
                return 200, {"ok": True, "duplicate": True, "ignored": True}
            reply = self.handle_text(name, sender or channel_id, text)
            delivered = False
            if reply and cfg.get("webhook_url"):
                try:
                    self.send(name, reply, recipient=channel_id or None)
                    delivered = True
                except GatewayError as exc:
                    return 502, {
                        "ok": True,
                        "reply": reply,
                        "delivered": False,
                        "delivery_error": str(exc),
                    }
            result = {"ok": True, "reply": reply, "delivered": delivered}
            if voice:
                result["voice"] = voice
            return 200, result

        if name == "whatsapp":
            msg: Dict[str, Any] = {}
            entries = payload.get("entry")
            if isinstance(entries, list) and entries and isinstance(entries[0], dict):
                changes = entries[0].get("changes")
                if isinstance(changes, list) and changes and isinstance(changes[0], dict):
                    value = changes[0].get("value")
                    if isinstance(value, dict):
                        messages = value.get("messages")
                        if isinstance(messages, list) and messages and isinstance(messages[0], dict):
                            msg = messages[0]
            sender = str(
                msg.get("from")
                or payload.get("sender")
                or payload.get("user_id")
                or payload.get("from")
                or ""
            ).strip()
            allowed_users = cfg.get("allowed_user_ids") or []
            if not allowed_users:
                return 403, {"ok": False, "error": "whatsapp allowed_user_ids are empty"}
            if sender not in allowed_users:
                return 403, {"ok": False, "error": "sender is not in whatsapp allowed_user_ids"}
            text_value = msg.get("text")
            if isinstance(text_value, dict):
                text_value = text_value.get("body")
            text = str(
                text_value
                or payload.get("text")
                or payload.get("body")
                or payload.get("message")
                or ""
            ).strip()
            voice_payload = dict(payload)
            if isinstance(msg.get("audio"), dict):
                voice_payload["audio"] = msg["audio"]
            elif isinstance(msg.get("voice"), dict):
                voice_payload["voice"] = msg["voice"]
            try:
                text, voice = self._inbound_text_or_voice(voice_payload, text)
            except GatewayError as exc:
                return 415, {"ok": False, "error": str(exc)}
            if not text:
                return 400, {"ok": False, "error": "text is required"}
            if self._dedupe_inbound(name, payload):
                return 200, {"ok": True, "duplicate": True, "ignored": True}
            reply = self.handle_text(name, sender, text)
            delivered, delivery_error = self._deliver_inbound_reply(
                name, cfg, reply, sender
            )
            result = {"ok": True, "reply": reply, "delivered": delivered}
            if delivery_error:
                result["delivery_error"] = delivery_error
            if voice:
                result["voice"] = voice
            return (200 if delivered or not delivery_error else 502), result

        if name == "signal":
            envelope = payload.get("envelope") if isinstance(payload.get("envelope"), dict) else {}
            data_message = (
                envelope.get("dataMessage")
                if isinstance(envelope.get("dataMessage"), dict)
                else {}
            )
            sender = str(
                payload.get("sender")
                or payload.get("user_id")
                or payload.get("from")
                or envelope.get("source")
                or envelope.get("sourceNumber")
                or ""
            ).strip()
            text = str(
                payload.get("text")
                or payload.get("message")
                or data_message.get("message")
                or ""
            ).strip()
            allowed_users = cfg.get("allowed_user_ids") or []
            if not allowed_users:
                return 403, {"ok": False, "error": "signal allowed_user_ids are empty"}
            if sender not in allowed_users:
                return 403, {"ok": False, "error": "sender is not in signal allowed_user_ids"}
            voice_payload = dict(payload)
            if isinstance(data_message.get("attachments"), list) and data_message["attachments"]:
                first = data_message["attachments"][0]
                if isinstance(first, dict):
                    voice_payload["audio"] = first
            try:
                text, voice = self._inbound_text_or_voice(voice_payload, text)
            except GatewayError as exc:
                return 415, {"ok": False, "error": str(exc)}
            if not text:
                return 400, {"ok": False, "error": "text is required"}
            if self._dedupe_inbound(name, payload):
                return 200, {"ok": True, "duplicate": True, "ignored": True}
            reply = self.handle_text(name, sender, text)
            delivered, delivery_error = self._deliver_inbound_reply(
                name, cfg, reply, sender
            )
            result = {"ok": True, "reply": reply, "delivered": delivered}
            if delivery_error:
                result["delivery_error"] = delivery_error
            if voice:
                result["voice"] = voice
            return (200 if delivered or not delivery_error else 502), result

        if name == "teams":
            from_value = payload.get("from")
            sender = str(
                payload.get("user_id")
                or payload.get("sender")
                or (
                    from_value.get("id") or from_value.get("user_id")
                    if isinstance(from_value, dict)
                    else from_value
                )
                or ""
            ).strip()
            conversation_value = payload.get("conversation")
            conversation_id = str(
                payload.get("conversation_id")
                or payload.get("channel_id")
                or (
                    conversation_value.get("id")
                    if isinstance(conversation_value, dict)
                    else conversation_value
                )
                or ""
            ).strip()
            allowed_users = cfg.get("allowed_user_ids") or []
            allowed_conversations = cfg.get("allowed_conversation_ids") or []
            if not allowed_users and not allowed_conversations:
                return 403, {"ok": False, "error": "teams allowlists are empty"}
            if allowed_users and sender not in allowed_users:
                return 403, {"ok": False, "error": "sender is not in teams allowed_user_ids"}
            if allowed_conversations and conversation_id not in allowed_conversations:
                return 403, {
                    "ok": False,
                    "error": "conversation is not in teams allowed_conversation_ids",
                }
            text = str(payload.get("text") or payload.get("message") or "").strip()
            try:
                text, voice = self._inbound_text_or_voice(payload, text)
            except GatewayError as exc:
                return 415, {"ok": False, "error": str(exc)}
            if not text:
                return 400, {"ok": False, "error": "text is required"}
            if self._dedupe_inbound(name, payload):
                return 200, {"ok": True, "duplicate": True, "ignored": True}
            reply = self.handle_text(name, sender or conversation_id, text)
            delivered, delivery_error = self._deliver_inbound_reply(
                name, cfg, reply, conversation_id
            )
            result = {"ok": True, "reply": reply, "delivered": delivered}
            if delivery_error:
                result["delivery_error"] = delivery_error
            if voice:
                result["voice"] = voice
            return (200 if delivered or not delivery_error else 502), result

        if name == "matrix":
            sender = str(payload.get("sender") or payload.get("user_id") or "").strip()
            room_id = str(payload.get("room_id") or payload.get("room") or "").strip()
            content = payload.get("content") if isinstance(payload.get("content"), dict) else {}
            text = str(payload.get("text") or content.get("body") or "").strip()
            allowed_rooms = cfg.get("allowed_room_ids") or []
            allowed_users = cfg.get("allowed_user_ids") or []
            if not allowed_rooms and not allowed_users:
                return 403, {"ok": False, "error": "matrix allowlists are empty"}
            if allowed_rooms and room_id not in allowed_rooms:
                return 403, {"ok": False, "error": "room is not in matrix allowed_room_ids"}
            if allowed_users and sender not in allowed_users:
                return 403, {"ok": False, "error": "sender is not in matrix allowed_user_ids"}
            if str(content.get("msgtype") or "") == "m.audio" and isinstance(content.get("url"), str):
                payload = {**payload, "audio_url": content["url"]}
            try:
                text, voice = self._inbound_text_or_voice(payload, text)
            except GatewayError as exc:
                return 415, {"ok": False, "error": str(exc)}
            if not text:
                return 400, {"ok": False, "error": "text is required"}
            if self._dedupe_inbound(name, payload):
                return 200, {"ok": True, "duplicate": True, "ignored": True}
            reply = self.handle_text(name, sender or room_id, text)
            delivered, delivery_error = self._deliver_inbound_reply(
                name, cfg, reply, room_id
            )
            result = {"ok": True, "reply": reply, "delivered": delivered}
            if delivery_error:
                result["delivery_error"] = delivery_error
            if voice:
                result["voice"] = voice
            return (200 if delivered or not delivery_error else 502), result

        # Generic webhook inbound: local integrations / bridges.
        sender = str(
            payload.get("user_id") or payload.get("sender") or "webhook"
        ).strip()
        text = str(payload.get("text") or payload.get("message") or "").strip()
        allowed_users = cfg.get("allowed_user_ids") or []
        if allowed_users and sender not in allowed_users:
            return 403, {
                "ok": False,
                "error": "sender is not in webhook allowed_user_ids",
            }
        try:
            text, voice = self._inbound_text_or_voice(payload, text)
        except GatewayError as exc:
            return 415, {"ok": False, "error": str(exc)}
        if not text:
            return 400, {"ok": False, "error": "text is required"}
        if self._dedupe_inbound(name, payload):
            return 200, {"ok": True, "duplicate": True, "ignored": True}
        reply = self.handle_text(name, sender, text)
        result = {"ok": True, "reply": reply}
        if voice:
            result["voice"] = voice
        return 200, result

    def conversation_id(self, channel: str, sender_id: str) -> str:
        return self._conversation_key(str(channel or ""), str(sender_id or "unknown"))
