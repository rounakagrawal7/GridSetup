"""Repeatable startup and hot-path load benchmarks for GRID.

The benchmarks intentionally measure only deterministic local work (no model
calls or network) so they can run in CI and on a developer laptop. Budgets are
generous regression guards, not performance targets.
"""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any, Callable, Dict, List

ROOT = Path(__file__).resolve().parent.parent

BUDGETS: Dict[str, float] = {
    "prompt_build_ms_avg": 2500.0,
    "command_catalog_ms_avg": 1000.0,
    "gateway_status_ms_avg": 1000.0,
    "tool_parse_ms_avg": 500.0,
    "memory_search_ms_avg": 1500.0,
    "cold_import_ms": 30000.0,
}


def _measure(fn: Callable[[], Any], iterations: int = 10) -> Dict[str, Any]:
    iterations = max(1, int(iterations))
    fn()  # warm-up
    samples: List[float] = []
    for _ in range(iterations):
        start = time.perf_counter()
        fn()
        samples.append((time.perf_counter() - start) * 1000.0)
    samples.sort()
    average = sum(samples) / len(samples)
    p95_index = min(len(samples) - 1, max(0, int(round(len(samples) * 0.95)) - 1))
    return {
        "avg_ms": round(average, 3),
        "p95_ms": round(samples[p95_index], 3),
        "min_ms": round(samples[0], 3),
        "max_ms": round(samples[-1], 3),
        "iterations": iterations,
    }


def _cold_import_ms() -> float:
    code = (
        "import time; t=time.perf_counter(); "
        "import grid_agent, grid_api, grid_tools, grid_tui; "
        "print(round((time.perf_counter()-t)*1000, 2))"
    )
    try:
        result = subprocess.run(
            [sys.executable, "-c", code],
            cwd=str(ROOT),
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
        )
    except Exception:
        return 0.0
    if result.returncode != 0:
        return 0.0
    try:
        return float((result.stdout or "").strip().splitlines()[-1])
    except (ValueError, IndexError):
        return 0.0


def _memory_search_metric(iterations: int) -> Dict[str, Any]:
    from grid_db import GridDB

    with tempfile.TemporaryDirectory() as tmp:
        db = GridDB(str(Path(tmp) / "bench.duckdb"))
        try:
            for index in range(30):
                db.add_memory_atom(
                    f"Benchmark project fact number {index} about GRID gateway load",
                    f"benchmark fact {index}",
                    index + 1,
                    project="bench",
                )
            return _measure(
                lambda: db.search_memory_rows("benchmark gateway", 5, project="bench"),
                iterations,
            )
        finally:
            db.close()


def run_benchmarks(
    iterations: int = 10,
    *,
    include_cold_imports: bool = False,
) -> Dict[str, Any]:
    """Run the local load benchmark suite and return a JSON-serializable report."""
    import grid_agent  # noqa: F401 - ensures runtime import succeeds
    from grid_core.gateway import GatewayHub
    from grid_core.prompt import build_compact_prompt, over_budget
    from grid_subcommands import build_command_catalog
    from grid_tools import Tools

    iterations = max(1, int(iterations))
    registry = Tools.all_registry()
    enabled = Tools.runtime_enabled()
    build_prompt_fn = lambda: build_compact_prompt(
        registry=registry,
        enabled=enabled,
        identity="GRID",
        backend_type="ollama",
        model="benchmark-model",
        native_tools=True,
        settings={},
    )
    built_prompt = build_prompt_fn()
    prompt_metric = _measure(build_prompt_fn, iterations)

    entries = [
        {"name": name, "description": str(info.get("desc") or "")}
        for name, info in Tools.registry.items()
    ]
    command_metric = _measure(
        lambda: build_command_catalog(entries), iterations
    )

    hub = GatewayHub({"gateway": {"channels": {}}})
    gateway_metric = _measure(hub.status, iterations)

    parse_metric = _measure(
        lambda: Tools.parse_tool_call("TOOL_CALL: web_search\nINPUT: benchmark"),
        iterations,
    )
    memory_metric = _memory_search_metric(iterations)

    metrics: Dict[str, Any] = {
        "prompt_build_ms": prompt_metric,
        "command_catalog_ms": command_metric,
        "gateway_status_ms": gateway_metric,
        "tool_parse_ms": parse_metric,
        "memory_search_ms": memory_metric,
    }
    flat = {
        "prompt_build_ms_avg": prompt_metric["avg_ms"],
        "command_catalog_ms_avg": command_metric["avg_ms"],
        "gateway_status_ms_avg": gateway_metric["avg_ms"],
        "tool_parse_ms_avg": parse_metric["avg_ms"],
        "memory_search_ms_avg": memory_metric["avg_ms"],
    }
    if include_cold_imports:
        cold_ms = _cold_import_ms()
        metrics["cold_import_ms"] = round(cold_ms, 3)
        flat["cold_import_ms"] = cold_ms

    failures = {
        key: {"value": flat[key], "budget": BUDGETS[key]}
        for key in BUDGETS
        if key in flat and flat[key] > BUDGETS[key]
    }
    return {
        "ok": not failures,
        "generated_at": time.time(),
        "python": sys.version.split()[0],
        "iterations": iterations,
        "budgets": dict(BUDGETS),
        "metrics": metrics,
        "budget_failures": failures,
        "prompt": {
            **{
                key: built_prompt["stats"].get(key)
                for key in (
                    "protocol",
                    "core_count",
                    "deferred_count",
                    "visible_tool_count",
                    "total_model_tokens",
                )
            },
            "over_budget": over_budget(built_prompt["stats"]),
        },
        "tools": {
            "registry_count": len(Tools.registry),
            "plugin_tools": len(Tools.plugin_registry()),
            "total_registry": len(registry),
        },
    }


def format_report(report: Dict[str, Any]) -> str:
    lines = [
        "GRID load benchmark",
        f"status: {'OK' if report.get('ok') else 'FAILED'}  "
        f"python {report.get('python', '?')}  iterations {report.get('iterations', 0)}",
    ]
    for name, data in (report.get("metrics") or {}).items():
        if isinstance(data, dict):
            lines.append(
                f"  {name:<18} avg {data.get('avg_ms', 0):>8.2f} ms  "
                f"p95 {data.get('p95_ms', 0):>8.2f} ms  "
                f"max {data.get('max_ms', 0):>8.2f} ms"
            )
        else:
            lines.append(f"  {name:<18} {data}")
    prompt = report.get("prompt") or {}
    lines.append(
        "prompt: "
        f"{prompt.get('visible_tool_count', '?')} tools, "
        f"{prompt.get('total_model_tokens', '?')} estimated tokens, "
        f"over_budget={prompt.get('over_budget') or []}"
    )
    if report.get("budget_failures"):
        lines.append("budget failures:")
        for key, failure in report["budget_failures"].items():
            lines.append(
                f"  {key}: {failure.get('value')} ms > {failure.get('budget')} ms"
            )
    return "\n".join(lines)
