"""Home Assistant notification + webhook channel adapter."""

from __future__ import annotations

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
class HomeAssistantAdapter(ChannelAdapter):
    name = "homeassistant"
    label = "Home Assistant"
    description = (
        "Send notifications through a Home Assistant notify service and accept "
        "automation webhooks."
    )
    fields = (
        ChannelField(
            "base_url",
            "Home Assistant URL",
            "str",
            "http://homeassistant.local:8123",
        ),
        ChannelField(
            "access_token",
            "Long-lived access token",
            "secret",
            "Home Assistant profile token",
        ),
        ChannelField(
            "notify_service",
            "Notify service",
            "str",
            "notify.notify",
            "For example notify.mobile_app_phone or notify.persistent_notification",
        ),
        ChannelField("default_title", "Default notification title", "str", ""),
        ChannelField(
            "allowed_user_ids",
            "Allowed sender IDs",
            "list",
            "alice, home-assistant",
        ),
        ChannelField(
            "allowed_entity_ids",
            "Allowed entity IDs",
            "list",
            "automation.front_door, binary_sensor.motion",
        ),
        *COMMON_SIGNATURE_FIELDS,
    )
    credential_fields = (
        "base_url",
        "access_token",
        "inbound_secret",
        "signing_secret",
    )
    supports_voice = False

    @classmethod
    def config_defaults(
        cls, raw: Dict[str, Any], config: Dict[str, Any]
    ) -> Dict[str, Any]:
        return {
            "base_url": adapter_text(raw.get("url")),
            "notify_service": "notify.notify",
            "require_signature": True,
        }

    @classmethod
    def is_configured_config(
        cls, cfg: Dict[str, Any], config: Dict[str, Any]
    ) -> bool:
        return bool(
            (cfg.get("base_url") and cfg.get("access_token"))
            or cfg.get("inbound_secret")
            or cfg.get("signing_secret")
        )

    def _has_inbound_auth(self) -> bool:
        return bool(
            self.cfg.get("inbound_secret") or self.cfg.get("signing_secret")
        )

    def _can_send(self) -> bool:
        return bool(
            self.cfg.get("base_url")
            and self.cfg.get("access_token")
            and self.cfg.get("notify_service")
        )

    def status(self) -> Dict[str, Any]:
        enabled = bool(self.cfg.get("enabled"))
        allowlisted = bool(
            self.cfg.get("allowed_user_ids")
            or self.cfg.get("allowed_entity_ids")
        )
        configured = bool(
            (self.cfg.get("base_url") and self.cfg.get("access_token"))
            or self._has_inbound_auth()
        )
        can_send = bool(enabled and self._can_send())
        can_receive = bool(enabled and allowlisted and self._has_inbound_auth())
        details = {
            "base_url": bool(self.cfg.get("base_url")),
            "access_token": bool(self.cfg.get("access_token")),
            "notify_service": bool(self.cfg.get("notify_service")),
            "default_title": bool(self.cfg.get("default_title")),
            "inbound_secret": bool(self.cfg.get("inbound_secret")),
            "signing_secret": bool(self.cfg.get("signing_secret")),
            "require_signature": bool(self.cfg.get("require_signature")),
            "allowed_user_ids": len(self.cfg.get("allowed_user_ids") or []),
            "allowed_entity_ids": len(
                self.cfg.get("allowed_entity_ids") or []
            ),
        }
        return self.status_payload(
            configured=configured,
            can_send=can_send,
            can_receive=can_receive,
            details=details,
        )

    def send(self, parts: List[str], recipient: str = "") -> Dict[str, Any]:
        base_url = str(self.cfg.get("base_url") or "").rstrip("/")
        token = str(self.cfg.get("access_token") or "")
        if not base_url or not token:
            raise_hub_error(
                "homeassistant base_url and access_token are required"
            )
        service = str(self.cfg.get("notify_service") or "notify.notify")
        if "." not in service:
            service = f"notify.{service}"
        domain, service_name = service.split(".", 1)
        url = f"{base_url}/api/services/{domain}/{service_name}"
        headers = {
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
        }
        title = str(self.cfg.get("default_title") or "").strip()
        for part in parts:
            payload: Dict[str, Any] = {"message": part}
            if title:
                payload["title"] = title
            self.hub._request("POST", url, headers, payload, 20.0)
        return {
            "ok": True,
            "channel": self.name,
            "recipient": recipient or service,
            "messages": len(parts),
        }

    def _sender(self, payload: Dict[str, Any]) -> str:
        user = payload.get("user")
        if isinstance(user, dict):
            user = user.get("id") or user.get("name") or ""
        return adapter_text(
            payload.get("sender")
            or payload.get("user_id")
            or user
            or payload.get("entity_id")
        )

    def _entity(self, payload: Dict[str, Any]) -> str:
        direct = adapter_text(
            payload.get("entity_id")
            or payload.get("entity")
            or payload.get("trigger_entity")
        )
        if direct:
            return direct
        event = payload.get("event")
        if isinstance(event, dict):
            data = event.get("data")
            if isinstance(data, dict):
                return adapter_text(data.get("entity_id") or data.get("new_state"))
        return ""

    def handle_inbound(
        self,
        payload: Dict[str, Any],
        headers: Any,
        raw_body: Any = b"",
    ) -> Tuple[int, Dict[str, Any]]:
        sender = self._sender(payload)
        entity = self._entity(payload)
        allowed_users = self.cfg.get("allowed_user_ids") or []
        allowed_entities = self.cfg.get("allowed_entity_ids") or []
        if not allowed_users and not allowed_entities:
            return 403, {
                "ok": False,
                "error": "homeassistant allowlists are empty",
            }
        if allowed_users and sender not in allowed_users:
            return 403, {
                "ok": False,
                "error": "sender is not in homeassistant allowed_user_ids",
            }
        if allowed_entities and entity not in allowed_entities:
            return 403, {
                "ok": False,
                "error": "entity is not in homeassistant allowed_entity_ids",
            }
        text = adapter_text(
            payload.get("text")
            or payload.get("message")
            or payload.get("body")
            or (
                (payload.get("event") or {}).get("text")
                if isinstance(payload.get("event"), dict)
                else ""
            )
        )
        if not text:
            return 400, {"ok": False, "error": "text is required"}
        if self.is_duplicate_inbound(payload):
            return self.duplicate_response()
        reply = self.hub.handle_text(self.name, sender or entity or "homeassistant", text)
        delivered = False
        delivery_error = ""
        if reply and self._can_send():
            try:
                self.send([reply], recipient=entity or sender)
                delivered = True
            except Exception as exc:
                delivery_error = str(exc)
        result = {"ok": True, "reply": reply, "delivered": delivered}
        if delivery_error:
            result["delivery_error"] = delivery_error
        return (200 if delivered or not delivery_error else 502), result


def raise_hub_error(message: str) -> None:
    from grid_core.gateway import GatewayError

    raise GatewayError(message)
