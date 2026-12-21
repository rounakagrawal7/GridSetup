"""iMessage channel adapter (BlueBubbles-compatible local/remote bridge)."""

from __future__ import annotations

import urllib.parse
import uuid
from typing import Any, Dict, List, Tuple

from grid_core.channels.base import (
    COMMON_SIGNATURE_FIELDS,
    ChannelAdapter,
    ChannelField,
    adapter_list,
    adapter_text,
)
from grid_core.channels.registry import register_channel


def _identities(value: str) -> set:
    value = str(value or "").strip()
    if not value:
        return set()
    values = {value}
    if ";-;" in value:
        _, _, handle = value.partition(";-;")
        handle = handle.strip()
        if handle:
            values.add(handle)
    return values


def _allowed_handle(target: str, allowed: List[str]) -> bool:
    targets = _identities(target)
    if not targets:
        return False
    allowed_values = set()
    for item in allowed or []:
        allowed_values.update(_identities(item))
    return bool(targets & allowed_values)


@register_channel
class IMessageAdapter(ChannelAdapter):
    name = "imessage"
    label = "iMessage"
    description = (
        "Send and receive iMessages through a local or remote "
        "BlueBubbles-compatible bridge."
    )
    fields = (
        ChannelField(
            "api_url",
            "iMessage bridge URL",
            "str",
            "http://127.0.0.1:1234",
            "BlueBubbles-compatible REST bridge URL",
        ),
        ChannelField(
            "password",
            "Bridge password",
            "secret",
            "BlueBubbles server password",
        ),
        ChannelField(
            "default_recipient",
            "Default chat GUID or handle",
            "str",
            "iMessage;-;+15551234567 or +15551234567",
        ),
        ChannelField(
            "allowed_user_ids",
            "Allowed handles / chat GUIDs",
            "list",
            "+15551234567, iMessage;-;+15551234567",
        ),
        *COMMON_SIGNATURE_FIELDS,
    )
    credential_fields = (
        "api_url",
        "password",
        "default_recipient",
        "inbound_secret",
        "signing_secret",
    )
    supports_voice = False

    @classmethod
    def config_defaults(
        cls, raw: Dict[str, Any], config: Dict[str, Any]
    ) -> Dict[str, Any]:
        url = adapter_text(raw.get("api_url") or raw.get("bridge_url"))
        return {
            "api_url": url,
            "allowed_user_ids": adapter_list(
                raw.get("allowed_user_ids")
                or raw.get("allowed_handles")
            ),
            "require_signature": True,
        }

    @classmethod
    def is_configured_config(
        cls, cfg: Dict[str, Any], config: Dict[str, Any]
    ) -> bool:
        return bool(
            (cfg.get("api_url") and cfg.get("password"))
            or cfg.get("inbound_secret")
            or cfg.get("signing_secret")
        )

    def _has_inbound_auth(self) -> bool:
        return bool(
            self.cfg.get("inbound_secret") or self.cfg.get("signing_secret")
        )

    def _can_send(self) -> bool:
        return bool(self.cfg.get("api_url") and self.cfg.get("password"))

    def status(self) -> Dict[str, Any]:
        enabled = bool(self.cfg.get("enabled"))
        configured = bool(
            (self.cfg.get("api_url") and self.cfg.get("password"))
            or self._has_inbound_auth()
        )
        can_send = bool(enabled and self._can_send())
        can_receive = bool(
            enabled
            and self.cfg.get("allowed_user_ids")
            and self._has_inbound_auth()
        )
        details = {
            "api_url": bool(self.cfg.get("api_url")),
            "password": bool(self.cfg.get("password")),
            "default_recipient": bool(self.cfg.get("default_recipient")),
            "inbound_secret": bool(self.cfg.get("inbound_secret")),
            "signing_secret": bool(self.cfg.get("signing_secret")),
            "require_signature": bool(self.cfg.get("require_signature")),
            "allowed_user_ids": len(self.cfg.get("allowed_user_ids") or []),
        }
        return self.status_payload(
            configured=configured,
            can_send=can_send,
            can_receive=can_receive,
            details=details,
        )

    @staticmethod
    def _chat_guid(target: str) -> str:
        target = str(target or "").strip()
        if ";-;" in target:
            return target
        return f"iMessage;-;{target}"

    def send(self, parts: List[str], recipient: str = "") -> Dict[str, Any]:
        api_url = str(self.cfg.get("api_url") or "").rstrip("/")
        password = str(self.cfg.get("password") or "")
        if not api_url or not password:
            raise_hub_error("imessage api_url and password are required")
        target = str(recipient or self.cfg.get("default_recipient") or "").strip()
        if not target:
            raise_hub_error("imessage recipient or default_recipient is required")
        allowed = self.cfg.get("allowed_user_ids") or []
        if not _allowed_handle(target, allowed):
            raise_hub_error("imessage recipient is not in allowed_user_ids")
        chat_guid = self._chat_guid(target)
        query = urllib.parse.urlencode({"password": password})
        url = f"{api_url}/api/v1/message/text?{query}"
        headers = {"Content-Type": "application/json"}
        for part in parts:
            self.hub._request(
                "POST",
                url,
                headers,
                {
                    "chatGuid": chat_guid,
                    "tempGuid": f"grid-{uuid.uuid4().hex[:16]}",
                    "message": part,
                },
                20.0,
            )
        return {
            "ok": True,
            "channel": self.name,
            "recipient": chat_guid,
            "messages": len(parts),
        }

    @staticmethod
    def _bridge_data(payload: Dict[str, Any]) -> Dict[str, Any]:
        data = payload.get("data")
        return data if isinstance(data, dict) else {}

    def handle_inbound(
        self,
        payload: Dict[str, Any],
        headers: Any,
        raw_body: Any = b"",
    ) -> Tuple[int, Dict[str, Any]]:
        data = self._bridge_data(payload)
        if bool(
            payload.get("isFromMe")
            or data.get("isFromMe")
            or data.get("fromMe")
            or payload.get("from_me")
        ):
            return 200, {"ok": True, "ignored": True}
        handle = data.get("handle")
        if isinstance(handle, dict):
            handle = handle.get("address") or handle.get("id") or ""
        sender = adapter_text(
            payload.get("sender")
            or payload.get("from")
            or data.get("sender")
            or handle
        )
        chat_guid = adapter_text(
            payload.get("chat_guid")
            or payload.get("chatGuid")
            or data.get("chatGuid")
            or data.get("chat_guid")
        )
        if not chat_guid:
            chats = data.get("chats")
            if isinstance(chats, list) and chats and isinstance(chats[0], dict):
                chat_guid = adapter_text(chats[0].get("guid") or chats[0].get("chatGuid"))
        allowed = self.cfg.get("allowed_user_ids") or []
        if not allowed:
            return 403, {"ok": False, "error": "imessage allowed_user_ids are empty"}
        identity = sender or chat_guid
        if not identity or not _allowed_handle(identity, allowed):
            return 403, {
                "ok": False,
                "error": "sender is not in imessage allowed_user_ids",
            }
        text = adapter_text(
            payload.get("text")
            or payload.get("message")
            or data.get("text")
            or data.get("message")
        )
        if not text:
            return 400, {"ok": False, "error": "text is required"}
        if self.is_duplicate_inbound(payload):
            return self.duplicate_response()
        reply = self.hub.handle_text(self.name, sender or chat_guid, text)
        delivered = False
        delivery_error = ""
        if reply and self._can_send():
            try:
                self.send([reply], recipient=chat_guid or sender)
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
