"""LINE Messaging API push + webhook callback adapter."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
from typing import Any, Dict, List, Tuple

from grid_core.channels.base import (
    COMMON_SIGNATURE_FIELDS,
    ChannelAdapter,
    ChannelField,
    adapter_header,
    adapter_list,
    adapter_text,
)
from grid_core.channels.registry import register_channel


@register_channel
class LineAdapter(ChannelAdapter):
    name = "line"
    label = "LINE"
    description = (
        "Send LINE push messages through the Messaging API and accept signed "
        "LINE webhook callbacks."
    )
    fields = (
        ChannelField(
            "channel_access_token",
            "Channel access token",
            "secret",
            "LINE Messaging API long-lived channel access token",
        ),
        ChannelField(
            "channel_secret",
            "Channel secret",
            "secret",
            "Signs X-Line-Signature webhook callbacks",
        ),
        ChannelField(
            "api_base",
            "API base",
            "str",
            "https://api.line.me",
        ),
        ChannelField(
            "allowed_user_ids",
            "Allowed LINE user IDs",
            "list",
            "Uxxxxxxxxxxxxxxxx",
        ),
        ChannelField(
            "default_recipient",
            "Default recipient user/group ID",
            "str",
            "Uxxxxxxxxxxxxxxxx",
        ),
        *COMMON_SIGNATURE_FIELDS,
    )
    credential_fields = (
        "channel_access_token",
        "channel_secret",
        "inbound_secret",
        "signing_secret",
    )
    supports_voice = False

    @classmethod
    def config_defaults(
        cls, raw: Dict[str, Any], config: Dict[str, Any]
    ) -> Dict[str, Any]:
        return {
            "api_base": adapter_text(raw.get("api_base") or raw.get("base_url"))
            or "https://api.line.me",
            "allowed_user_ids": adapter_list(
                raw.get("allowed_user_ids") or raw.get("allowed_users")
            ),
            "default_recipient": adapter_text(
                raw.get("default_recipient") or raw.get("default_user_id")
            ),
            "require_signature": True,
        }

    @classmethod
    def is_configured_config(
        cls, cfg: Dict[str, Any], config: Dict[str, Any]
    ) -> bool:
        return bool(
            cfg.get("channel_access_token")
            or cfg.get("channel_secret")
            or cfg.get("inbound_secret")
            or cfg.get("signing_secret")
        )

    def _has_inbound_auth(self) -> bool:
        return bool(
            self.cfg.get("channel_secret")
            or self.cfg.get("inbound_secret")
            or self.cfg.get("signing_secret")
        )

    def status(self) -> Dict[str, Any]:
        enabled = bool(self.cfg.get("enabled"))
        configured = bool(
            self.cfg.get("channel_access_token")
            or self.cfg.get("channel_secret")
            or self.cfg.get("inbound_secret")
            or self.cfg.get("signing_secret")
        )
        can_send = bool(enabled and self.cfg.get("channel_access_token"))
        can_receive = bool(
            enabled and self.cfg.get("allowed_user_ids") and self._has_inbound_auth()
        )
        details = {
            "channel_access_token": bool(self.cfg.get("channel_access_token")),
            "channel_secret": bool(self.cfg.get("channel_secret")),
            "inbound_secret": bool(self.cfg.get("inbound_secret")),
            "signing_secret": bool(self.cfg.get("signing_secret")),
            "require_signature": bool(self.cfg.get("require_signature")),
            "allowed_user_ids": len(self.cfg.get("allowed_user_ids") or []),
            "default_recipient": bool(self.cfg.get("default_recipient")),
        }
        return self.status_payload(
            configured=configured,
            can_send=can_send,
            can_receive=can_receive,
            details=details,
        )

    def authorize_inbound(
        self,
        payload: Dict[str, Any],
        headers: Any,
        raw_body: Any = b"",
    ) -> Tuple[bool, str, int]:
        if not self.cfg.get("enabled"):
            return False, f"channel '{self.name}' is disabled", 403
        secret = str(self.cfg.get("channel_secret") or "")
        signature = adapter_header(headers, "X-Line-Signature").strip()
        if secret and (signature or self.cfg.get("require_signature")):
            if not signature:
                return False, "missing LINE signature", 403
            if isinstance(raw_body, (bytes, bytearray)):
                body = bytes(raw_body)
            elif isinstance(raw_body, str) and raw_body:
                body = raw_body.encode("utf-8", "replace")
            else:
                body = json.dumps(
                    payload, ensure_ascii=False, separators=(",", ":")
                ).encode("utf-8")
            expected = base64.b64encode(
                hmac.new(secret.encode("utf-8"), body, hashlib.sha256).digest()
            ).decode("ascii")
            if hmac.compare_digest(expected, signature):
                return True, "", 200
            return False, "invalid LINE signature", 403
        return super().authorize_inbound(payload, headers, raw_body=raw_body)

    def send(self, parts: List[str], recipient: str = "") -> Dict[str, Any]:
        token = str(self.cfg.get("channel_access_token") or "")
        if not token:
            raise_hub_error("line channel_access_token is required")
        target = str(
            recipient or self.cfg.get("default_recipient") or ""
        ).strip()
        if not target:
            raise_hub_error("line recipient or default_recipient is required")
        allowed = self.cfg.get("allowed_user_ids") or []
        if allowed and target not in allowed:
            raise_hub_error("line recipient is not in allowed_user_ids")
        api_base = str(
            self.cfg.get("api_base") or "https://api.line.me"
        ).rstrip("/")
        headers = {
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
        }
        for part in parts:
            self.hub._request(
                "POST",
                f"{api_base}/v2/bot/message/push",
                headers,
                {
                    "to": target,
                    "messages": [{"type": "text", "text": part}],
                },
                20.0,
            )
        return {
            "ok": True,
            "channel": self.name,
            "recipient": target,
            "messages": len(parts),
        }

    def handle_inbound(
        self,
        payload: Dict[str, Any],
        headers: Any,
        raw_body: Any = b"",
    ) -> Tuple[int, Dict[str, Any]]:
        events = payload.get("events")
        events = events if isinstance(events, list) else []
        allowed = self.cfg.get("allowed_user_ids") or []
        if not allowed:
            return 403, {"ok": False, "error": "line allowed_user_ids are empty"}
        replies: List[str] = []
        delivered = False
        delivery_error = ""
        for event in events:
            if not isinstance(event, dict):
                continue
            if adapter_text(event.get("type")) != "message":
                continue
            message = event.get("message")
            message = message if isinstance(message, dict) else {}
            if adapter_text(message.get("type")) != "text":
                continue
            source = event.get("source")
            source = source if isinstance(source, dict) else {}
            sender = adapter_text(source.get("userId") or source.get("userId"))
            if not sender or sender not in allowed:
                return 403, {
                    "ok": False,
                    "error": "sender is not in line allowed_user_ids",
                }
            text = adapter_text(message.get("text"))
            if not text:
                continue
            if self.is_duplicate_inbound(event):
                continue
            reply = self.hub.handle_text(self.name, sender, text)
            replies.append(reply)
            if reply and self.cfg.get("channel_access_token"):
                try:
                    self.send([reply], recipient=sender)
                    delivered = True
                except Exception as exc:
                    delivery_error = str(exc)
        if not replies:
            return 200, {"ok": True, "ignored": True}
        result: Dict[str, Any] = {
            "ok": True,
            "reply": replies[-1],
            "replies": replies,
            "delivered": delivered,
        }
        if delivery_error:
            result["delivery_error"] = delivery_error
        return (200 if delivered or not delivery_error else 502), result


def raise_hub_error(message: str) -> None:
    from grid_core.gateway import GatewayError

    raise GatewayError(message)
