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

import hmac
import json
import re
import threading
import time
import urllib.error
import urllib.request
from typing import Any, Callable, Dict, List, Optional, Tuple

from grid_telegram import TelegramBot, TelegramError

MAX_MESSAGE = 3800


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
            except Exception:
                pass
    try:
        for key, value in dict(headers).items():
            if str(key).lower() == name.lower():
                return str(value)
    except Exception:
        pass
    return ""


def _http_post_json(
    url: str, payload: Dict[str, Any], timeout: float = 15.0
) -> Dict[str, Any]:
    data = json.dumps(payload).encode("utf-8")
    request = urllib.request.Request(
        url,
        data=data,
        method="POST",
        headers={"Content-Type": "application/json", "User-Agent": "GRID-Gateway"},
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            body = response.read().decode("utf-8", errors="replace")
    except urllib.error.HTTPError as exc:
        raise GatewayError(f"channel returned HTTP {exc.code}") from exc
    except Exception as exc:
        # Do not echo the exception text: webhook URLs can contain secrets.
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
    slack_configured = bool(slack.get("webhook_url") or slack.get("inbound_secret"))
    slack_cfg = {
        "name": "slack",
        "enabled": bool(slack.get("enabled", slack_configured)),
        "webhook_url": str(slack.get("webhook_url") or "").strip(),
        "inbound_secret": str(slack.get("inbound_secret") or "").strip(),
        "verification_token": str(slack.get("verification_token") or "").strip(),
        "allowed_channel_ids": _as_list(slack.get("allowed_channel_ids")),
        "allowed_user_ids": _as_list(slack.get("allowed_user_ids")),
        "default_channel_id": str(slack.get("default_channel_id") or "").strip(),
    }

    discord = raw_for("discord")
    discord_configured = bool(discord.get("webhook_url") or discord.get("inbound_secret"))
    discord_cfg = {
        "name": "discord",
        "enabled": bool(discord.get("enabled", discord_configured)),
        "webhook_url": str(discord.get("webhook_url") or "").strip(),
        "inbound_secret": str(discord.get("inbound_secret") or "").strip(),
        "allowed_channel_ids": _as_list(discord.get("allowed_channel_ids")),
        "allowed_user_ids": _as_list(discord.get("allowed_user_ids")),
        "default_channel_id": str(discord.get("default_channel_id") or "").strip(),
    }

    webhook = raw_for("webhook")
    webhook_configured = bool(webhook.get("url") or webhook.get("inbound_secret"))
    webhook_cfg = {
        "name": "webhook",
        "enabled": bool(webhook.get("enabled", webhook_configured)),
        "url": str(webhook.get("url") or "").strip(),
        "inbound_secret": str(
            webhook.get("inbound_secret") or webhook.get("secret") or ""
        ).strip(),
        "allowed_user_ids": _as_list(webhook.get("allowed_user_ids")),
    }

    return {
        "telegram": telegram_cfg,
        "slack": slack_cfg,
        "discord": discord_cfg,
        "webhook": webhook_cfg,
    }


class GatewayHub:
    def __init__(
        self,
        config: Dict[str, Any],
        handler: Optional[Callable[[str, str, str], str]] = None,
        status_provider: Optional[Callable[[], str]] = None,
        schedule_command: Optional[Callable[[str, str, str], str]] = None,
        transport: Optional[Callable[[str, Dict[str, Any], float], Dict[str, Any]]] = None,
        telegram_transport: Optional[Callable[[str, Dict[str, Any]], Dict[str, Any]]] = None,
    ):
        self.config = config if isinstance(config, dict) else {}
        self.channels = parse_channels(self.config)
        self._handler = handler
        self._status_provider = status_provider
        self._schedule_command = schedule_command
        self._transport = transport or _http_post_json
        self._telegram_transport = telegram_transport
        self._conversation_versions: Dict[Tuple[str, str], int] = {}
        self._lock = threading.Lock()
        self._telegram_bot: Optional[TelegramBot] = None
        self._telegram_thread: Optional[threading.Thread] = None
        self._stop = threading.Event()

    def reload(self, config: Dict[str, Any]) -> None:
        """Apply updated channel config; restarts Telegram polling if running."""
        was_running = bool(
            self._telegram_thread is not None and self._telegram_thread.is_alive()
        )
        if was_running:
            self.stop()
        self.config = config if isinstance(config, dict) else {}
        self.channels = parse_channels(self.config)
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
                configured = bool(cfg.get("webhook_url") or cfg.get("inbound_secret"))
                can_send = bool(enabled and cfg.get("webhook_url"))
                can_receive = bool(enabled and cfg.get("inbound_secret"))
                details = {
                    "webhook": bool(cfg.get("webhook_url")),
                    "inbound_secret": bool(cfg.get("inbound_secret")),
                    "verification_token": bool(cfg.get("verification_token")),
                    "allowed_channel_ids": len(cfg.get("allowed_channel_ids") or []),
                    "allowed_user_ids": len(cfg.get("allowed_user_ids") or []),
                }
            elif name == "discord":
                configured = bool(cfg.get("webhook_url") or cfg.get("inbound_secret"))
                can_send = bool(enabled and cfg.get("webhook_url"))
                can_receive = bool(enabled and cfg.get("inbound_secret"))
                details = {
                    "webhook": bool(cfg.get("webhook_url")),
                    "inbound_secret": bool(cfg.get("inbound_secret")),
                    "allowed_channel_ids": len(cfg.get("allowed_channel_ids") or []),
                    "allowed_user_ids": len(cfg.get("allowed_user_ids") or []),
                }
            else:
                configured = bool(cfg.get("url") or cfg.get("inbound_secret"))
                can_send = bool(enabled and cfg.get("url"))
                can_receive = bool(enabled and cfg.get("inbound_secret"))
                details = {
                    "url": bool(cfg.get("url")),
                    "inbound_secret": bool(cfg.get("inbound_secret")),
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
        }

    def start(self) -> None:
        telegram = self.channels.get("telegram") or {}
        if not telegram.get("enabled") or not telegram.get("token"):
            return
        if not telegram.get("allowed_chat_ids") or not telegram.get("poll"):
            return
        if self._telegram_thread is not None and self._telegram_thread.is_alive():
            return
        self._stop.clear()
        try:
            bot = TelegramBot(
                str(telegram["token"]),
                telegram.get("allowed_chat_ids"),
                api_base=str(telegram.get("api_base") or "https://api.telegram.org"),
                transport=self._telegram_transport,
            )
        except TelegramError:
            return
        self._telegram_bot = bot
        self._telegram_thread = threading.Thread(
            target=bot.run,
            args=(self._handle_telegram_message,),
            kwargs={"poll_timeout": 30, "idle_sleep": 0.4},
            name="grid-gateway-telegram",
            daemon=True,
        )
        self._telegram_thread.start()

    def stop(self) -> None:
        self._stop.set()
        bot = self._telegram_bot
        if bot is not None:
            try:
                bot.stop()
            except Exception:
                pass
        self._telegram_bot = None
        thread = self._telegram_thread
        if thread is not None and thread.is_alive():
            thread.join(timeout=3)
        self._telegram_thread = None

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
        )
        self._telegram_bot = bot
        return bot.poll_once(self._handle_telegram_message, timeout=timeout)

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
        with self._lock:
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
            with self._lock:
                self._conversation_versions[key] = (
                    self._conversation_versions.get(key, 0) + 1
                )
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
    ) -> Tuple[bool, str, int]:
        if not cfg.get("enabled"):
            return False, f"channel '{channel}' is disabled", 403
        secret = str(cfg.get("inbound_secret") or "")
        header_secret = _header(headers, "X-Grid-Gateway-Secret")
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

    def process_inbound(
        self,
        channel: str,
        payload: Dict[str, Any],
        headers: Any = None,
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
        if name not in ("slack", "discord", "webhook"):
            return 404, {"ok": False, "error": "unsupported inbound channel"}
        payload = payload if isinstance(payload, dict) else {}
        ok, error, status = self._authorize_inbound(name, cfg, payload, headers)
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
            if not text:
                return 200, {"ok": True, "ignored": True}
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
                        "delivery_error": str(exc),
                    }
            return 200, {"ok": True, "reply": reply, "delivered": delivered}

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
            if not text:
                return 400, {"ok": False, "error": "text is required"}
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
                        "delivery_error": str(exc),
                    }
            return 200, {"ok": True, "reply": reply, "delivered": delivered}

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
        if not text:
            return 400, {"ok": False, "error": "text is required"}
        reply = self.handle_text(name, sender, text)
        return 200, {"ok": True, "reply": reply}

    def conversation_id(self, channel: str, sender_id: str) -> str:
        return self._conversation_key(str(channel or ""), str(sender_id or "unknown"))
