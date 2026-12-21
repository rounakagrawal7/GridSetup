"""Channel adapter SDK for GRID's messaging gateway.

Each channel is a small adapter that owns its config normalization, status,
outbound payloads, inbound authentication/parsing and (optionally) polling.
Third-party integrations can subclass :class:`ChannelAdapter` and register it
with :func:`register_channel`; :class:`GatewayHub` then exposes it through the
same API, allowlist/approval path, status endpoint and UI schema.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Dict, Iterable, List, Optional, Tuple

from grid_core.channels.base import ChannelAdapter, ChannelField
from grid_core.channels.registry import (
    channel_adapter_classes,
    channel_adapter_names,
    channel_schema,
    get_channel_adapter,
    register_channel,
    unregister_channel,
)

# Importing the built-in adapter modules registers the new channels.
from grid_core.channels import feishu as _feishu  # noqa: F401,E402
from grid_core.channels import google_chat as _google_chat  # noqa: F401,E402
from grid_core.channels import home_assistant as _home_assistant  # noqa: F401,E402
from grid_core.channels import imessage as _imessage  # noqa: F401,E402
from grid_core.channels import irc as _irc  # noqa: F401,E402
from grid_core.channels import line as _line  # noqa: F401,E402
from grid_core.channels import sms as _sms  # noqa: F401,E402

__all__ = [
    "ChannelAdapter",
    "ChannelField",
    "channel_adapter_classes",
    "channel_adapter_names",
    "channel_schema",
    "get_channel_adapter",
    "register_channel",
    "unregister_channel",
]
