"""Twilio-compatible SMS adapter (HTTP send + webhook inbound)."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import urllib.parse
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
class SmsAdapter(ChannelAdapter):
    name = "sms"
    label = "SMS"
    description = (
        "Send SMS through a Twilio-compatible Messages API and accept SMS "
        "webhook callbacks (JSON or form-encoded)."
    )
    fields = (
        ChannelField("account_sid", "Account SID", "str", "AC..."),
        ChannelField("auth_token", "Auth token", "secret", "Twilio auth token"),
        ChannelField(
            "from_number",
            "From number",
            "str",
            "+15550000000",
            "Sender phone number (or set messaging_service_sid)",
        ),
        ChannelField(
            "messaging_service_sid",
            "Messaging service SID",
            "str",
            "MG...",
        ),
        ChannelField(
            "api_base",
            "API base",
            "str",
            "https://api.twilio.com",
        ),
        ChannelField(
            "public_url",
            "Public webhook URL",
            "str",
            "https://grid.example/api/v1/gateway/inbound/sms",
            "Optional; used to verify X-Twilio-Signature",
        ),
        ChannelField(
            "allowed_user_ids",
            "Allowed sender numbers",
            "list",
            "+15551112222",
        ),
        ChannelField(
            "default_recipient",
            "Default recipient number",
            "str",
            "+15551112222",
        ),
        *COMMON_SIGNATURE_FIELDS,
    )
    credential_fields = (
        "account_sid",
        "auth_token",
        "from_number",
        "messaging_service_sid",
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
            or "https://api.twilio.com",
            "from_number": adapter_text(raw.get("from_number") or raw.get("from")),
            "allowed_user_ids": adapter_list(
                raw.get("allowed_user_ids") or raw.get("allowed_numbers")
            ),
            "default_recipient": adapter_text(
                raw.get("default_recipient") or raw.get("default_to")
            ),
            "require_signature": True,
        }

    @classmethod
    def is_configured_config(
        cls, cfg: Dict[str, Any], config: Dict[str, Any]
    ) -> bool:
        return bool(
            (
                cfg.get("account_sid")
                and cfg.get("auth_token")
                and (
                    cfg.get("from_number")
                    or cfg.get("messaging_service_sid")
                )
            )
            or cfg.get("inbound_secret")
            or cfg.get("signing_secret")
        )

    def _has_inbound_auth(self) -> bool:
        return bool(
            (self.cfg.get("auth_token") and self.cfg.get("public_url"))
            or self.cfg.get("inbound_secret")
            or self.cfg.get("signing_secret")
        )

    def status(self) -> Dict[str, Any]:
        enabled = bool(self.cfg.get("enabled"))
        configured = bool(
            (
                self.cfg.get("account_sid")
                and self.cfg.get("auth_token")
                and (
                    self.cfg.get("from_number")
                    or self.cfg.get("messaging_service_sid")
                )
            )
            or self.cfg.get("inbound_secret")
            or self.cfg.get("signing_secret")
        )
        can_send = bool(
            enabled
            and self.cfg.get("account_sid")
            and self.cfg.get("auth_token")
            and (
                self.cfg.get("from_number")
                or self.cfg.get("messaging_service_sid")
            )
        )
        can_receive = bool(
            enabled and self.cfg.get("allowed_user_ids") and self._has_inbound_auth()
        )
        details = {
            "account_sid": bool(self.cfg.get("account_sid")),
            "auth_token": bool(self.cfg.get("auth_token")),
            "from_number": bool(self.cfg.get("from_number")),
            "messaging_service_sid": bool(self.cfg.get("messaging_service_sid")),
            "public_url": bool(self.cfg.get("public_url")),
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

    @staticmethod
    def _form_text(payload: Dict[str, Any]) -> str:
        if not isinstance(payload, dict):
            return ""
        values = []
        for key in sorted(payload, key=lambda item: str(item)):
            value = payload[key]
            if isinstance(value, (list, tuple)):
                for item in value:
                    values.append(f"{key}{item}")
            else:
                values.append(f"{key}{value}")
        return "".join(values)

    def authorize_inbound(
        self,
        payload: Dict[str, Any],
        headers: Any,
        raw_body: Any = b"",
    ) -> Tuple[bool, str, int]:
        if not self.cfg.get("enabled"):
            return False, f"channel '{self.name}' is disabled", 403
        public_url = str(self.cfg.get("public_url") or "").strip()
        auth_token = str(self.cfg.get("auth_token") or "").strip()
        signature = adapter_header(headers, "X-Twilio-Signature").strip()
        if public_url and auth_token and signature:
            signed = public_url + self._form_text(payload)
            expected = base64.b64encode(
                hmac.new(
                    auth_token.encode("utf-8"),
                    signed.encode("utf-8"),
                    hashlib.sha1,
                ).digest()
            ).decode("ascii")
            if hmac.compare_digest(expected, signature):
                return True, "", 200
            return False, "invalid Twilio signature", 403
        return super().authorize_inbound(payload, headers, raw_body=raw_body)

    def send(self, parts: List[str], recipient: str = "") -> Dict[str, Any]:
        account_sid = str(self.cfg.get("account_sid") or "")
        auth_token = str(self.cfg.get("auth_token") or "")
        if not account_sid or not auth_token:
            raise_hub_error("sms account_sid and auth_token are required")
        target = str(
            recipient or self.cfg.get("default_recipient") or ""
        ).strip()
        if not target:
            raise_hub_error("sms recipient or default_recipient is required")
        allowed = self.cfg.get("allowed_user_ids") or []
        if allowed and target not in allowed:
            raise_hub_error("sms recipient is not in allowed_user_ids")
        api_base = str(
            self.cfg.get("api_base") or "https://api.twilio.com"
        ).rstrip("/")
        url = f"{api_base}/2010-04-01/Accounts/{account_sid}/Messages.json"
        basic = base64.b64encode(
            f"{account_sid}:{auth_token}".encode("utf-8")
        ).decode("ascii")
        headers = {
            "Authorization": f"Basic {basic}",
            "Content-Type": "application/x-www-form-urlencoded",
        }
        for part in parts:
            data: Dict[str, Any] = {"To": target, "Body": part}
            from_number = str(self.cfg.get("from_number") or "").strip()
            service_sid = str(self.cfg.get("messaging_service_sid") or "").strip()
            if service_sid:
                data["MessagingServiceSid"] = service_sid
            elif from_number:
                data["From"] = from_number
            else:
                raise_hub_error(
                    "sms from_number or messaging_service_sid is required"
                )
            self.hub._request("POST", url, headers, data, 20.0)
        return {
            "ok": True,
            "channel": self.name,
            "recipient": target,
            "messages": len(parts),
        }

    @staticmethod
    def _nested_value(payload: Dict[str, Any], *keys: str) -> str:
        for key in keys:
            value = payload.get(key)
            if isinstance(value, str) and value.strip():
                return value.strip()
        data = payload.get("data")
        if isinstance(data, dict):
            for key in keys:
                value = data.get(key)
                if isinstance(value, str) and value.strip():
                    return value.strip()
        return ""

    def handle_inbound(
        self,
        payload: Dict[str, Any],
        headers: Any,
        raw_body: Any = b"",
    ) -> Tuple[int, Dict[str, Any]]:
        sender = adapter_text(
            self._nested_value(payload, "From", "from", "sender", "user_id", "phone")
        )
        allowed = self.cfg.get("allowed_user_ids") or []
        if not allowed:
            return 403, {"ok": False, "error": "sms allowed_user_ids are empty"}
        if sender not in allowed:
            return 403, {
                "ok": False,
                "error": "sender is not in sms allowed_user_ids",
            }
        text = self._nested_value(payload, "Body", "body", "text", "message")
        if not text:
            return 400, {"ok": False, "error": "text is required"}
        message_id = self.hub.inbound_message_id(self.name, payload)
        if message_id and self.hub.claim_inbound(self.name, message_id):
            return 200, {"ok": True, "duplicate": True, "ignored": True}
        reply = self.hub.handle_text(self.name, sender, text)
        delivered = False
        delivery_error = ""
        can_send = bool(
            self.cfg.get("account_sid")
            and self.cfg.get("auth_token")
            and (
                self.cfg.get("from_number")
                or self.cfg.get("messaging_service_sid")
            )
        )
        if reply and can_send:
            try:
                self.send([reply], recipient=sender)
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
