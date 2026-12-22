"""Base contract for gateway channel adapters."""

from __future__ import annotations

from grid_core.errors import note_swallowed

import hashlib
import hmac
import json
from dataclasses import dataclass
from typing import Any, ClassVar, Dict, List, Optional, Tuple


@dataclass(frozen=True)
class ChannelField:
    """One configurable field exposed by a channel adapter."""

    key: str
    label: str
    kind: str = "str"  # str | secret | list | bool | int
    placeholder: str = ""
    help: str = ""

    def as_dict(self) -> Dict[str, Any]:
        return {
            "key": self.key,
            "label": self.label,
            "kind": self.kind,
            "secret": self.kind == "secret",
            "list": self.kind == "list",
            "boolean": self.kind == "bool",
            "placeholder": self.placeholder,
            "help": self.help,
        }


COMMON_SIGNATURE_FIELDS: Tuple[ChannelField, ...] = (
    ChannelField(
        "inbound_secret",
        "Inbound shared secret",
        "secret",
        "Sent as X-Grid-Gateway-Secret header",
    ),
    ChannelField(
        "signing_secret",
        "Callback signing secret (HMAC)",
        "secret",
        "Checks X-Grid-Gateway-Timestamp + X-Grid-Gateway-Signature",
    ),
    ChannelField(
        "require_signature",
        "Require signed callbacks",
        "bool",
        "",
        "Rejects legacy shared-secret callbacks",
    ),
)


def adapter_list(value: Any) -> List[str]:
    if value is None:
        return []
    if isinstance(value, (list, tuple, set)):
        return [str(item).strip() for item in value if str(item).strip()]
    text = str(value).strip()
    if not text:
        return []
    return [part.strip() for part in text.split(",") if part.strip()]


def adapter_text(value: Any) -> str:
    return str(value or "").strip()


def adapter_bool(value: Any, default: bool = False) -> bool:
    if value is None:
        return default
    if isinstance(value, bool):
        return value
    return str(value).strip().lower() in ("1", "true", "yes", "on")


def adapter_header(headers: Any, name: str) -> str:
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
                note_swallowed(exc, "base.adapter_header")
    try:
        for key, value in dict(headers).items():
            if str(key).lower() == name.lower():
                return str(value)
    except Exception as exc:
        note_swallowed(exc, "base.adapter_header")
    return ""


class ChannelAdapter:
    """Base class for a gateway channel adapter.

    Subclasses define ``name``/``label``, ``fields`` and ``credential_fields``,
    implement ``parse_config`` (or use the generic helper), then at least
    ``status`` and either ``send`` or ``handle_inbound`` as applicable.
    """

    name: ClassVar[str] = ""
    label: ClassVar[str] = ""
    description: ClassVar[str] = ""
    fields: ClassVar[Tuple[ChannelField, ...]] = ()
    credential_fields: ClassVar[Tuple[str, ...]] = ()
    supports_voice: ClassVar[bool] = False
    supports_polling: ClassVar[bool] = False

    def __init__(self, hub: Any, config: Dict[str, Any]):
        self.hub = hub
        self.cfg: Dict[str, Any] = dict(config or {})

    # -- schema / config ------------------------------------------------

    @classmethod
    def field_map(cls) -> Dict[str, ChannelField]:
        return {field.key: field for field in cls.fields}

    @classmethod
    def update_fields(cls) -> Dict[str, str]:
        mapping: Dict[str, str] = {}
        for field in cls.fields:
            if field.kind in ("bool", "list", "int"):
                mapping[field.key] = field.kind
            else:
                mapping[field.key] = "str"
        mapping["enabled"] = "bool"
        return mapping

    @classmethod
    def schema(cls) -> Dict[str, Any]:
        return {
            "name": cls.name,
            "label": cls.label,
            "description": cls.description,
            "fields": [field.as_dict() for field in cls.fields],
            "credential_fields": list(cls.credential_fields),
            "supports_voice": cls.supports_voice,
            "supports_polling": cls.supports_polling,
        }

    @classmethod
    def parse_config(
        cls, raw: Dict[str, Any], config: Dict[str, Any]
    ) -> Dict[str, Any]:
        """Normalize one channel block from ``gateway.channels.<name>``.

        The generic implementation handles the common field kinds and leaves
        defaults/aliases to subclasses via ``_defaults``.
        """
        raw = raw if isinstance(raw, dict) else {}
        cfg: Dict[str, Any] = {"name": cls.name}
        defaults = cls.config_defaults(raw, config)
        for field in cls.fields:
            value = raw.get(field.key)
            if field.kind == "list":
                if value is None:
                    value = defaults.get(field.key)
                cfg[field.key] = adapter_list(value)
            elif field.kind == "bool":
                cfg[field.key] = adapter_bool(value, bool(defaults.get(field.key, False)))
            elif field.kind == "int":
                fallback = int(defaults.get(field.key, 0) or 0)
                try:
                    parsed = int(value) if value is not None else fallback
                except (TypeError, ValueError):
                    parsed = fallback
                cfg[field.key] = parsed
            else:
                text = adapter_text(value)
                cfg[field.key] = text or str(defaults.get(field.key) or "")
        configured = cls.is_configured_config(cfg, config)
        cfg["enabled"] = adapter_bool(raw.get("enabled"), configured)
        return cfg

    @classmethod
    def config_defaults(
        cls, raw: Dict[str, Any], config: Dict[str, Any]
    ) -> Dict[str, Any]:
        return {}

    @classmethod
    def is_configured_config(
        cls, cfg: Dict[str, Any], config: Dict[str, Any]
    ) -> bool:
        return any(bool(cfg.get(field)) for field in cls.credential_fields)

    # -- status ---------------------------------------------------------

    @staticmethod
    def status_payload(
        *,
        configured: bool,
        can_send: bool,
        can_receive: bool,
        details: Dict[str, Any],
    ) -> Dict[str, Any]:
        return {
            "configured": bool(configured),
            "can_send": bool(can_send),
            "can_receive": bool(can_receive),
            "details": details,
        }

    def status(self) -> Dict[str, Any]:
        raise NotImplementedError

    # -- inbound / outbound --------------------------------------------

    def authorize_inbound(
        self,
        payload: Dict[str, Any],
        headers: Any,
        raw_body: Any = b"",
    ) -> Tuple[bool, str, int]:
        return self.hub._authorize_inbound(
            self.name, self.cfg, payload, headers, raw_body=raw_body
        )

    def process_inbound(
        self,
        payload: Dict[str, Any],
        headers: Any = None,
        raw_body: Any = b"",
    ) -> Tuple[int, Dict[str, Any]]:
        payload = payload if isinstance(payload, dict) else {}
        ok, error, status = self.authorize_inbound(payload, headers, raw_body)
        if not ok:
            return status, {"ok": False, "error": error}
        return self.handle_inbound(payload, headers, raw_body)

    def handle_inbound(
        self,
        payload: Dict[str, Any],
        headers: Any,
        raw_body: Any = b"",
    ) -> Tuple[int, Dict[str, Any]]:
        return 501, {
            "ok": False,
            "error": f"channel '{self.name}' does not support inbound messages",
        }

    def verify_inbound(
        self, query: Dict[str, str]
    ) -> Optional[Tuple[int, str]]:
        return None

    def send(self, parts: List[str], recipient: str = "") -> Dict[str, Any]:
        raise NotImplementedError

    def start(self) -> None:
        return None

    def stop(self) -> None:
        return None

    # -- small auth helpers --------------------------------------------

    def bearer_token(self, headers: Any) -> str:
        auth = adapter_header(headers, "Authorization").strip()
        if auth.lower().startswith("bearer "):
            return auth[7:].strip()
        return ""

    @staticmethod
    def constant_match(expected: str, supplied: str) -> bool:
        return bool(
            expected
            and supplied
            and hmac.compare_digest(str(expected), str(supplied))
        )

    @staticmethod
    def hmac_matches(secret: str, body: bytes, expected_hex: str) -> bool:
        if not secret or not expected_hex:
            return False
        digest = hmac.new(
            secret.encode("utf-8"), body, hashlib.sha256
        ).hexdigest()
        presented = expected_hex.strip().lower()
        if presented.startswith("sha256="):
            presented = presented[len("sha256="):]
        return hmac.compare_digest(digest, presented)

    @staticmethod
    def payload_text(payload: Dict[str, Any]) -> str:
        for key in ("text", "message", "body", "content", "caption"):
            value = payload.get(key)
            if isinstance(value, str) and value.strip():
                return value.strip()
        return ""

    def is_duplicate_inbound(self, payload: Dict[str, Any]) -> bool:
        """Return True when this provider message id was already processed."""
        message_id = self.hub.inbound_message_id(self.name, payload)
        return bool(message_id and self.hub.claim_inbound(self.name, message_id))

    @staticmethod
    def duplicate_response() -> Tuple[int, Dict[str, Any]]:
        return 200, {"ok": True, "duplicate": True, "ignored": True}
