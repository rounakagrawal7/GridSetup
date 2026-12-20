"""Registry for execution backends."""

from __future__ import annotations

from typing import Any, Dict, List, Optional, Type

from grid_core.execution.base import ExecutionBackend


_REGISTRY: Dict[str, Type[ExecutionBackend]] = {}


def register_execution_backend(
    name_or_cls: Any, cls: Optional[Type[ExecutionBackend]] = None
) -> Any:
    """Register an execution backend.

    Can be used as ``@register_execution_backend`` on a class with a ``name``
    attribute, or called as ``register_execution_backend("name", BackendCls)``.
    """
    if cls is None:
        cls = name_or_cls
        name = str(getattr(cls, "name", "") or "").strip().lower()
    else:
        name = str(name_or_cls or "").strip().lower()
        if name and isinstance(cls, type) and issubclass(cls, ExecutionBackend):
            if not getattr(cls, "name", ""):
                cls.name = name  # type: ignore[assignment]
    if not name:
        raise ValueError("execution backend must define a non-empty name")
    if not isinstance(cls, type) or not issubclass(cls, ExecutionBackend):
        raise TypeError("register_execution_backend requires an ExecutionBackend subclass")
    _REGISTRY[name] = cls
    return cls


def unregister_execution_backend(name: str) -> Optional[Type[ExecutionBackend]]:
    return _REGISTRY.pop(str(name or "").strip().lower(), None)


def get_execution_backend(
    name: str, **kwargs: Any
) -> Optional[ExecutionBackend]:
    cls = _REGISTRY.get(str(name or "").strip().lower())
    if cls is None:
        return None
    return cls(**kwargs)


def execution_backend_class(name: str) -> Optional[Type[ExecutionBackend]]:
    return _REGISTRY.get(str(name or "").strip().lower())


def execution_backend_names() -> List[str]:
    return list(_REGISTRY.keys())


def execution_backend_classes() -> Dict[str, Type[ExecutionBackend]]:
    return dict(_REGISTRY)


def execution_backend_schema() -> Dict[str, Dict[str, Any]]:
    return {name: cls.schema() for name, cls in _REGISTRY.items()}
