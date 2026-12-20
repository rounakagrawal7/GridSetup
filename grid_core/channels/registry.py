"""Registry for gateway channel adapters."""

from __future__ import annotations

from typing import Any, Dict, List, Optional, Type

from grid_core.channels.base import ChannelAdapter

_REGISTRY: Dict[str, Type[ChannelAdapter]] = {}


def register_channel(adapter_cls: Type[ChannelAdapter]) -> Type[ChannelAdapter]:
    name = str(getattr(adapter_cls, "name", "") or "").strip().lower()
    if not name:
        raise ValueError("channel adapter must define a non-empty name")
    if not isinstance(adapter_cls, type) or not issubclass(
        adapter_cls, ChannelAdapter
    ):
        raise TypeError("register_channel requires a ChannelAdapter subclass")
    _REGISTRY[name] = adapter_cls
    return adapter_cls


def unregister_channel(name: str) -> Optional[Type[ChannelAdapter]]:
    return _REGISTRY.pop(str(name or "").strip().lower(), None)


def get_channel_adapter(name: str) -> Optional[Type[ChannelAdapter]]:
    return _REGISTRY.get(str(name or "").strip().lower())


def channel_adapter_names() -> List[str]:
    return list(_REGISTRY.keys())


def channel_adapter_classes() -> Dict[str, Type[ChannelAdapter]]:
    return dict(_REGISTRY)


def channel_schema() -> Dict[str, Dict[str, Any]]:
    return {name: cls.schema() for name, cls in _REGISTRY.items()}
