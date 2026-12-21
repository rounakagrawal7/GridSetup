"""Google Chat space webhook + interaction callback adapter."""

from __future__ import annotations

import re
from typing import Any, Dict, List, Tuple

from grid_core.channels.base import (
    COMMON_SIGNATURE_FIELDS,
    ChannelAdapter,
    ChannelField,
    adapter_header,
    adapter_text,
)
from grid_core.channels.registry import register_channel


@register_channel
class GoogleChatAdapter(ChannelAdapter):
    name = "googlechat"
    label = "Google Chat"
    description = (
        "Send messages to a Google Chat space webhook and accept Chat "
        "interaction callbacks."
    )
    fields = (
        ChannelField(
            "webhook_url",
            "Space webhook URL",
            "secret",
            "https://chat.googleapis.com/v1/spaces/.../messages?key=...",
        ),
        ChannelField(
            "verification_token",
            "Inbound bearer/verification token",
            "secret",
            "Optional Google Chat callback token",
        ),
        ChannelField(
            "allowed_user_ids",
            "Allowed user IDs / emails",
            "list",
            "users/123456, alice@example.com",
        ),
        ChannelField(
            "allowed_space_ids",
            "Allowed space IDs",
            "list",
            "spaces/AAAA...",
        ),
        ChannelField(
            "default_space_id",
            "Default space ID",
            "str",
            "spaces/AAAA...",
        ),
        *COMMON_SIGNATURE_FIELDS,
    )
    credential_fields = (
        "webhook_url",
        "verification_token",
        "inbound_secret",
        "signing_secret",
    )
    supports_voice = False

    @classmethod
    def config_defaults(
        cls, raw: Dict[str, Any], config: Dict[str, Any]
    ) -> Dict[str, Any]:
        return {"require_signature": True}

    @classmethod
    def is_configured_config(
        cls, cfg: Dict[str, Any], config: Dict[str, Any]
    ) -> bool:
        return bool(
            cfg.get("webhook_url")
            or cfg.get("verification_token")
            or cfg.get("inbound_secret")
            or cfg.get("signing_secret")
        )

    def _has_inbound_auth(self) -> bool:
        return bool(
            self.cfg.get("verification_token")
            or self.cfg.get("inbound_secret")
            or self.cfg.get("signing_secret")
        )

    def _inbound_auth_ready(self) -> bool:
        if self.cfg.get("require_signature"):
            return bool(
                self.cfg.get("signing_secret") or self.cfg.get("inbound_secret")
            )
        return self._has_inbound_auth()

    def _can_send(self) -> bool:
        return bool(self.cfg.get("webhook_url"))

    def status(self) -> Dict[str, Any]:
        enabled = bool(self.cfg.get("enabled"))
        configured = bool(
            self.cfg.get("webhook_url")
            or self.cfg.get("verification_token")
            or self.cfg.get("inbound_secret")
            or self.cfg.get("signing_secret")
        )
        can_send = bool(enabled and self._can_send())
        allowlisted = bool(
            self.cfg.get("allowed_user_ids")
            or self.cfg.get("allowed_space_ids")
        )
        can_receive = bool(enabled and allowlisted and self._inbound_auth_ready())
        details = {
            "webhook": bool(self.cfg.get("webhook_url")),
            "verification_token": bool(self.cfg.get("verification_token")),
            "inbound_secret": bool(self.cfg.get("inbound_secret")),
            "signing_secret": bool(self.cfg.get("signing_secret")),
            "require_signature": bool(self.cfg.get("require_signature")),
            "allowed_user_ids": len(self.cfg.get("allowed_user_ids") or []),
            "allowed_space_ids": len(self.cfg.get("allowed_space_ids") or []),
            "default_space_id": bool(self.cfg.get("default_space_id")),
        }
        return self.status_payload(
            configured=configured,
            can_send=can_send,
            can_receive=can_receive,
            details=details,
        )

    def send(self, parts: List[str], recipient: str = "") -> Dict[str, Any]:
        url = str(self.cfg.get("webhook_url") or "")
        if not url:
            raise_hub_error("googlechat webhook_url is not configured")
        for part in parts:
            self.hub._transport(url, {"text": part}, 15.0)
        return {
            "ok": True,
            "channel": self.name,
            "recipient": recipient or str(self.cfg.get("default_space_id") or ""),
            "messages": len(parts),
        }

    def authorize_inbound(
        self,
        payload: Dict[str, Any],
        headers: Any,
        raw_body: Any = b"",
    ) -> Tuple[bool, str, int]:
        if not self.cfg.get("enabled"):
            return False, f"channel '{self.name}' is disabled", 403
        # A configured signing secret (or require_signature) always wins over
        # the static Google Chat verification token.
        if self.cfg.get("require_signature") or self.cfg.get("signing_secret"):
            return super().authorize_inbound(payload, headers, raw_body)
        token = str(self.cfg.get("verification_token") or "")
        if token:
            supplied = self.bearer_token(headers)
            if not supplied:
                supplied = adapter_text(
                    payload.get("token")
                    or payload.get("verificationToken")
                    or payload.get("verification_token")
                )
            if self.constant_match(token, supplied):
                return True, "", 200
        return super().authorize_inbound(payload, headers, raw_body)

    def _identifiers(self, payload: Dict[str, Any]) -> List[str]:
        values: List[str] = []
        user = payload.get("user")
        if isinstance(user, dict):
            for key in ("name", "email", "displayName"):
                value = adapter_text(user.get(key))
                if value:
                    values.append(value)
        for key in ("sender", "user_id", "email"):
            value = adapter_text(payload.get(key))
            if value:
                values.append(value)
        message = payload.get("message")
        if isinstance(message, dict):
            sender = message.get("sender")
            if isinstance(sender, dict):
                for key in ("name", "email", "displayName"):
                    value = adapter_text(sender.get(key))
                    if value:
                        values.append(value)
        seen: List[str] = []
        for value in values:
            if value not in seen:
                seen.append(value)
        return seen

    def _space_id(self, payload: Dict[str, Any]) -> str:
        space = payload.get("space")
        if isinstance(space, dict):
            value = adapter_text(space.get("name") or space.get("displayName"))
            if value:
                return value
        return adapter_text(
            payload.get("space_id")
            or payload.get("spaceId")
            or payload.get("channel_id")
        )

    def handle_inbound(
        self,
        payload: Dict[str, Any],
        headers: Any,
        raw_body: Any = b"",
    ) -> Tuple[int, Dict[str, Any]]:
        event_type = adapter_text(payload.get("type")).upper()
        if event_type and event_type not in (
            "MESSAGE",
            "CARD_CLICKED",
            "ADDED_TO_SPACE",
            "REMOVED_FROM_SPACE",
        ):
            return 200, {"ok": True, "ignored": True}
        if event_type == "ADDED_TO_SPACE":
            return 200, {"ok": True, "text": "GRID is online."}
        message = payload.get("message")
        message = message if isinstance(message, dict) else {}
        if event_type == "CARD_CLICKED" and not message:
            message = payload
        raw_text = adapter_text(
            message.get("text")
            or message.get("argumentText")
            or payload.get("text")
        )
        text = re.sub(r"<@[^>]+>|<users/[^>]+>", " ", raw_text)
        text = " ".join(text.split())
        if not text:
            return 400, {"ok": False, "error": "text is required"}
        identifiers = self._identifiers(payload)
        sender = identifiers[0] if identifiers else ""
        space_id = self._space_id(payload)
        allowed_users = self.cfg.get("allowed_user_ids") or []
        allowed_spaces = self.cfg.get("allowed_space_ids") or []
        if not allowed_users and not allowed_spaces:
            return 403, {"ok": False, "error": "googlechat allowlists are empty"}
        if allowed_users and not any(
            value in allowed_users for value in identifiers
        ):
            return 403, {
                "ok": False,
                "error": "sender is not in googlechat allowed_user_ids",
            }
        if allowed_spaces and space_id not in allowed_spaces:
            return 403, {
                "ok": False,
                "error": "space is not in googlechat allowed_space_ids",
            }
        if self.is_duplicate_inbound(payload):
            return self.duplicate_response()
        reply = self.hub.handle_text(self.name, sender or space_id, text)
        delivered = False
        delivery_error = ""
        if reply and self._can_send():
            try:
                self.send([reply], recipient=space_id)
                delivered = True
            except Exception as exc:
                delivery_error = str(exc)
        result: Dict[str, Any] = {
            "ok": True,
            "reply": reply,
            "delivered": delivered,
        }
        if delivery_error:
            result["delivery_error"] = delivery_error
        return (200 if delivered or not delivery_error else 502), result


def raise_hub_error(message: str) -> None:
    from grid_core.gateway import GatewayError

    raise GatewayError(message)
