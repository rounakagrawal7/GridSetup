"""Feishu / Lark custom-bot webhook + event callback adapter."""

from __future__ import annotations

import hashlib
import hmac
import json
import re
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
class FeishuAdapter(ChannelAdapter):
    name = "feishu"
    label = "Feishu / Lark"
    description = (
        "Send messages through a Feishu/Lark custom bot webhook or app API and "
        "accept Feishu event callbacks."
    )
    fields = (
        ChannelField(
            "webhook_url",
            "Custom bot webhook URL",
            "secret",
            "https://open.feishu.cn/open-apis/bot/v2/hook/...",
        ),
        ChannelField("app_id", "App ID", "str", "cli_...", "Optional app API mode"),
        ChannelField("app_secret", "App secret", "secret", "App API secret"),
        ChannelField(
            "api_base",
            "Open API base",
            "str",
            "https://open.feishu.cn",
        ),
        ChannelField(
            "verification_token",
            "Event verification token",
            "secret",
            "Feishu event subscription token",
        ),
        ChannelField(
            "allowed_user_ids",
            "Allowed sender open/user IDs",
            "list",
            "ou_xxx, alice@example.com",
        ),
        ChannelField(
            "allowed_chat_ids",
            "Allowed chat IDs",
            "list",
            "oc_xxx",
        ),
        ChannelField("default_chat_id", "Default chat ID", "str", "oc_xxx"),
        *COMMON_SIGNATURE_FIELDS,
    )
    credential_fields = (
        "webhook_url",
        "app_id",
        "app_secret",
        "verification_token",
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
            or "https://open.feishu.cn",
            "allowed_user_ids": adapter_list(
                raw.get("allowed_user_ids") or raw.get("allowed_open_ids")
            ),
            "allowed_chat_ids": adapter_list(
                raw.get("allowed_chat_ids") or raw.get("allowed_chats")
            ),
            "default_chat_id": adapter_text(
                raw.get("default_chat_id") or raw.get("chat_id")
            ),
            "require_signature": True,
        }

    @classmethod
    def is_configured_config(
        cls, cfg: Dict[str, Any], config: Dict[str, Any]
    ) -> bool:
        return bool(
            cfg.get("webhook_url")
            or (cfg.get("app_id") and cfg.get("app_secret"))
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

    def _can_send(self) -> bool:
        if self.cfg.get("webhook_url"):
            return True
        return bool(
            self.cfg.get("app_id")
            and self.cfg.get("app_secret")
            and (
                self.cfg.get("default_chat_id")
                or self.cfg.get("allowed_chat_ids")
            )
        )

    def status(self) -> Dict[str, Any]:
        enabled = bool(self.cfg.get("enabled"))
        configured = bool(
            self.cfg.get("webhook_url")
            or (self.cfg.get("app_id") and self.cfg.get("app_secret"))
            or self._has_inbound_auth()
        )
        allowlisted = bool(
            self.cfg.get("allowed_user_ids") or self.cfg.get("allowed_chat_ids")
        )
        can_send = bool(enabled and self._can_send())
        can_receive = bool(enabled and allowlisted and self._has_inbound_auth())
        details = {
            "webhook": bool(self.cfg.get("webhook_url")),
            "app_id": bool(self.cfg.get("app_id")),
            "app_secret": bool(self.cfg.get("app_secret")),
            "verification_token": bool(self.cfg.get("verification_token")),
            "inbound_secret": bool(self.cfg.get("inbound_secret")),
            "signing_secret": bool(self.cfg.get("signing_secret")),
            "require_signature": bool(self.cfg.get("require_signature")),
            "allowed_user_ids": len(self.cfg.get("allowed_user_ids") or []),
            "allowed_chat_ids": len(self.cfg.get("allowed_chat_ids") or []),
            "default_chat_id": bool(self.cfg.get("default_chat_id")),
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
        secret = str(self.cfg.get("signing_secret") or "")
        if self.cfg.get("require_signature") or secret:
            if secret:
                timestamp = adapter_header(headers, "X-Lark-Request-Timestamp").strip()
                nonce = adapter_header(headers, "X-Lark-Request-Nonce").strip()
                signature = adapter_header(headers, "X-Lark-Signature").strip()
                if timestamp and nonce and signature:
                    if isinstance(raw_body, (bytes, bytearray)):
                        body = bytes(raw_body).decode("utf-8", "replace")
                    elif isinstance(raw_body, str) and raw_body:
                        body = raw_body
                    else:
                        body = json.dumps(
                            payload, ensure_ascii=False, separators=(",", ":")
                        )
                    expected = hashlib.sha256(
                        (timestamp + nonce + secret + body).encode("utf-8")
                    ).hexdigest()
                    if hmac.compare_digest(expected, signature.lower()):
                        return True, "", 200
                    return False, "invalid Feishu/Lark signature", 403
            return super().authorize_inbound(
                payload, headers, raw_body=raw_body
            )
        token = str(self.cfg.get("verification_token") or "")
        if token:
            header = payload.get("header") if isinstance(payload.get("header"), dict) else {}
            supplied = adapter_text(
                header.get("token")
                or payload.get("token")
                or payload.get("verificationToken")
            )
            if self.constant_match(token, supplied):
                return True, "", 200
        return super().authorize_inbound(payload, headers, raw_body=raw_body)

    def _api_token(self) -> str:
        api_base = str(
            self.cfg.get("api_base") or "https://open.feishu.cn"
        ).rstrip("/")
        response = self.hub._request(
            "POST",
            f"{api_base}/open-apis/auth/v3/tenant_access_token/internal",
            {"Content-Type": "application/json"},
            {
                "app_id": str(self.cfg.get("app_id") or ""),
                "app_secret": str(self.cfg.get("app_secret") or ""),
            },
            20.0,
        )
        if not isinstance(response, dict):
            return ""
        token = response.get("tenant_access_token")
        if not token and isinstance(response.get("data"), dict):
            token = response["data"].get("tenant_access_token")
        return adapter_text(token)

    def send(self, parts: List[str], recipient: str = "") -> Dict[str, Any]:
        webhook_url = str(self.cfg.get("webhook_url") or "").strip()
        if webhook_url:
            for part in parts:
                self.hub._transport(
                    webhook_url,
                    {"msg_type": "text", "content": {"text": part}},
                    15.0,
                )
            return {
                "ok": True,
                "channel": self.name,
                "recipient": recipient
                or str(self.cfg.get("default_chat_id") or ""),
                "messages": len(parts),
            }
        app_id = str(self.cfg.get("app_id") or "")
        app_secret = str(self.cfg.get("app_secret") or "")
        if not app_id or not app_secret:
            raise_hub_error(
                "feishu webhook_url or app_id/app_secret are required"
            )
        target = str(
            recipient or self.cfg.get("default_chat_id") or ""
        ).strip()
        if not target:
            raise_hub_error("feishu recipient or default_chat_id is required")
        allowed = self.cfg.get("allowed_chat_ids") or []
        if allowed and target not in allowed:
            raise_hub_error("feishu recipient is not in allowed_chat_ids")
        token = self._api_token()
        if not token:
            raise_hub_error("feishu tenant_access_token was not returned")
        api_base = str(
            self.cfg.get("api_base") or "https://open.feishu.cn"
        ).rstrip("/")
        headers = {
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
        }
        for part in parts:
            self.hub._request(
                "POST",
                f"{api_base}/open-apis/im/v1/messages?receive_id_type=chat_id",
                headers,
                {
                    "receive_id": target,
                    "msg_type": "text",
                    "content": json.dumps(
                        {"text": part}, ensure_ascii=False
                    ),
                },
                20.0,
            )
        return {
            "ok": True,
            "channel": self.name,
            "recipient": target,
            "messages": len(parts),
        }

    @staticmethod
    def _parse_content(raw: Any) -> Dict[str, Any]:
        if isinstance(raw, dict):
            return raw
        text = str(raw or "").strip()
        if not text:
            return {}
        try:
            parsed = json.loads(text)
        except (TypeError, ValueError):
            return {"text": text}
        return parsed if isinstance(parsed, dict) else {}

    @staticmethod
    def _sender_id(event: Dict[str, Any]) -> str:
        sender = event.get("sender")
        sender = sender if isinstance(sender, dict) else {}
        ids = sender.get("sender_id")
        ids = ids if isinstance(ids, dict) else {}
        for key in ("open_id", "user_id", "union_id"):
            value = adapter_text(ids.get(key))
            if value:
                return value
        return adapter_text(event.get("sender_id") or sender.get("open_id"))

    def handle_inbound(
        self,
        payload: Dict[str, Any],
        headers: Any,
        raw_body: Any = b"",
    ) -> Tuple[int, Dict[str, Any]]:
        if adapter_text(payload.get("type")) == "url_verification":
            return 200, {"challenge": adapter_text(payload.get("challenge"))}
        if payload.get("challenge") and not payload.get("header"):
            return 200, {"challenge": adapter_text(payload.get("challenge"))}
        header = payload.get("header") if isinstance(payload.get("header"), dict) else {}
        event = payload.get("event") if isinstance(payload.get("event"), dict) else {}
        event_type = adapter_text(
            header.get("event_type") or payload.get("type")
        )
        if event_type and event_type != "im.message.receive_v1":
            return 200, {"ok": True, "ignored": True}
        message = event.get("message")
        message = message if isinstance(message, dict) else {}
        message_type = adapter_text(message.get("message_type"))
        if message_type and message_type != "text":
            return 200, {"ok": True, "ignored": True}
        content = self._parse_content(
            message.get("content") if message else payload.get("content")
        )
        text = adapter_text(
            content.get("text")
            or payload.get("text")
            or payload.get("message")
        )
        text = re.sub(r"@_user_\d+", " ", text)
        text = " ".join(text.split())
        sender = self._sender_id(event)
        chat_id = adapter_text(
            message.get("chat_id")
            or event.get("chat_id")
            or payload.get("chat_id")
        )
        allowed_users = self.cfg.get("allowed_user_ids") or []
        allowed_chats = self.cfg.get("allowed_chat_ids") or []
        if not allowed_users and not allowed_chats:
            return 403, {"ok": False, "error": "feishu allowlists are empty"}
        if allowed_users and sender not in allowed_users:
            return 403, {
                "ok": False,
                "error": "sender is not in feishu allowed_user_ids",
            }
        if allowed_chats and chat_id not in allowed_chats:
            return 403, {
                "ok": False,
                "error": "chat is not in feishu allowed_chat_ids",
            }
        if not text:
            return 400, {"ok": False, "error": "text is required"}
        message_id = self.hub.inbound_message_id(self.name, payload)
        if message_id and self.hub.claim_inbound(self.name, message_id):
            return 200, {"ok": True, "duplicate": True, "ignored": True}
        reply = self.hub.handle_text(self.name, sender or chat_id, text)
        delivered = False
        delivery_error = ""
        if reply and self._can_send():
            try:
                self.send([reply], recipient=chat_id or sender)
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
