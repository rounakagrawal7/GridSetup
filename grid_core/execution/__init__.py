"""Pluggable execution backends (host, Docker, SSH, serverless)."""

from __future__ import annotations

from grid_core.execution.base import (
    ExecutionBackend,
    ExecutionEvent,
    ExecutionJob,
    ExecutionResult,
)
from grid_core.execution.registry import (
    execution_backend_class,
    execution_backend_classes,
    execution_backend_names,
    execution_backend_schema,
    get_execution_backend,
    register_execution_backend,
    unregister_execution_backend,
)

# Importing the built-in backend modules registers them in the registry.
from grid_core.execution import local as _local  # noqa: F401,E402
from grid_core.execution import serverless as _serverless  # noqa: F401,E402

__all__ = [
    "ExecutionBackend",
    "ExecutionEvent",
    "ExecutionJob",
    "ExecutionResult",
    "execution_backend_class",
    "execution_backend_classes",
    "execution_backend_names",
    "execution_backend_schema",
    "get_execution_backend",
    "register_execution_backend",
    "unregister_execution_backend",
]
