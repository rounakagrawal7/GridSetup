"""Mission budgets and operating rules for long-running GRID work.

A mission has explicit per-run and per-day budgets for tokens, cost, wall-clock
time, tool calls and external actions. The controller is enforced by the
orchestrator (fail-closed) and can be persisted in durable-run checkpoints so a
budget stop can be resumed/handed off. Daily usage is stored locally under
``run/missions/daily.json`` (override with ``missions.daily_file`` or
``GRID_MISSIONS_DAILY_FILE``).

This module never executes tools, network requests or model calls.
"""

from __future__ import annotations

import json
import os
import tempfile
import threading
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple


DEFAULT_PER_RUN: Dict[str, Any] = {
    "max_tokens": 120_000,
    "max_cost_usd": 10.0,
    "max_seconds": 1800.0,
    "max_tool_calls": 80,
    "max_external_actions": 20,
}
DEFAULT_DAILY: Dict[str, Any] = {
    "max_tokens": 10_000_000,
    "max_cost_usd": 500.0,
    "max_seconds": 20_000.0,
    "max_tool_calls": 20_000,
    "max_external_actions": 1_000,
}
DEFAULT_RULES = [
    "Stay within the user's stated scope and workspace; do not invent new goals.",
    "Ask for approval before external, destructive, credential-sensitive or paid actions.",
    "Stop and hand off clearly when a budget is reached; never bypass budgets or approvals.",
    "Prefer verified outcomes and report what was actually checked.",
]
METRIC_TO_LIMIT = {
    "tokens": "max_tokens",
    "cost_usd": "max_cost_usd",
    "seconds": "max_seconds",
    "tool_calls": "max_tool_calls",
    "external_actions": "max_external_actions",
}
EXTERNAL_RISKS = {"external", "dangerous", "hardware", "confirm"}
_LOCK = threading.RLock()


class MissionBudgetExceeded(RuntimeError):
    """Raised when a mission limit is reached (fail-closed)."""

    def __init__(self, metric: str, limit: Any, used: Any, scope: str):
        self.metric = metric
        self.limit = limit
        self.used = used
        self.scope = scope
        super().__init__(
            f"mission budget reached: {scope} {metric} limit "
            f"{limit} (used {used})"
        )


def _as_limit(value: Any, default: Any) -> Any:
    if value is None:
        return default
    try:
        number = float(value)
    except (TypeError, ValueError):
        return default
    if number <= 0:
        return 0  # unlimited
    if str(default).endswith(".0") or isinstance(default, float):
        return number
    return int(number)


def _normalize_limits(raw: Any, defaults: Dict[str, Any]) -> Dict[str, Any]:
    raw = raw if isinstance(raw, dict) else {}
    result: Dict[str, Any] = {}
    for metric, limit_key in METRIC_TO_LIMIT.items():
        short_key = metric
        value = raw.get(limit_key, raw.get(short_key, defaults.get(limit_key)))
        result[limit_key] = _as_limit(value, defaults.get(limit_key))
    return result


def _empty_usage() -> Dict[str, Any]:
    return {"tokens": 0, "cost_usd": 0.0, "tool_calls": 0, "external_actions": 0}


def _default_daily_path(config: Dict[str, Any]) -> Optional[Path]:
    missions_cfg = config.get("missions") if isinstance(config.get("missions"), dict) else {}
    env_path = str(os.environ.get("GRID_MISSIONS_DAILY_FILE") or "").strip()
    if env_path:
        return Path(os.path.expanduser(env_path))
    configured = str(missions_cfg.get("daily_file") or "").strip()
    if configured:
        return Path(os.path.expanduser(configured))
    persist_default = missions_cfg.get("persist_daily")
    if persist_default is None:
        # Persist daily usage when missions are configured, or in a normal GRID
        # checkout; tests with an empty config can opt out via persist_daily=false.
        persist_default = bool(missions_cfg) or Path("run").is_dir()
    if not persist_default:
        return None
    return Path("run") / "missions" / "daily.json"


def _write_atomic(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temp_name = tempfile.mkstemp(prefix=".tmp-", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(text)
        os.replace(temp_name, path)
    except Exception:
        try:
            os.unlink(temp_name)
        except OSError:
            pass
        raise


class MissionController:
    """Tracks and enforces per-run and per-day mission budgets."""

    def __init__(
        self,
        config: Optional[Dict[str, Any]] = None,
        *,
        resume_state: Optional[Dict[str, Any]] = None,
        clock: Optional[Any] = None,
        daily_path: Optional[Path | str] = None,
    ):
        self.config = config if isinstance(config, dict) else {}
        missions_cfg = self.config.get("missions") if isinstance(self.config.get("missions"), dict) else {}
        self.clock = clock or __import__("time").time
        self.enabled = bool(missions_cfg.get("enabled", True))
        self.per_run = _normalize_limits(
            missions_cfg.get("per_run") or {
                key: missions_cfg.get(key) for key in DEFAULT_PER_RUN if key in missions_cfg
            },
            DEFAULT_PER_RUN,
        )
        self.daily = _normalize_limits(missions_cfg.get("daily"), DEFAULT_DAILY)
        self.input_cost_per_1k = float(
            missions_cfg.get("input_cost_per_1k", missions_cfg.get("cost_per_1k_tokens", 0.0)) or 0.0
        )
        self.output_cost_per_1k = float(
            missions_cfg.get("output_cost_per_1k", missions_cfg.get("cost_per_1k_tokens", 0.0)) or 0.0
        )
        raw_rules = missions_cfg.get("rules")
        self.rules = [
            str(item).strip()
            for item in (raw_rules if isinstance(raw_rules, list) else DEFAULT_RULES)
            if str(item).strip()
        ] or list(DEFAULT_RULES)
        self.inject_rules = bool(missions_cfg) and bool(missions_cfg.get("inject_rules", True))
        self.mission_id = f"mission-{datetime.fromtimestamp(self.clock()).strftime('%Y%m%d-%H%M%S')}"
        self.usage = _empty_usage()
        self.base_elapsed = 0.0
        self.started_at = self.clock()
        self.resumed = False
        if isinstance(resume_state, dict):
            saved = resume_state.get("mission") if isinstance(resume_state.get("mission"), dict) else resume_state
            if isinstance(saved, dict) and saved.get("mission_id"):
                self.mission_id = str(saved.get("mission_id"))
                saved_usage = saved.get("usage") if isinstance(saved.get("usage"), dict) else {}
                self.usage["tokens"] = int(saved_usage.get("tokens") or 0)
                self.usage["cost_usd"] = float(saved_usage.get("cost_usd") or 0.0)
                self.usage["tool_calls"] = int(saved_usage.get("tool_calls") or 0)
                self.usage["external_actions"] = int(saved_usage.get("external_actions") or 0)
                try:
                    self.base_elapsed = float(saved.get("elapsed_seconds") or 0.0)
                except (TypeError, ValueError):
                    self.base_elapsed = 0.0
                if isinstance(saved.get("rules"), list) and saved.get("rules"):
                    self.rules = [str(item) for item in saved["rules"] if str(item).strip()] or self.rules
                self.resumed = True
        self.daily_path = (
            Path(daily_path).expanduser()
            if daily_path is not None
            else _default_daily_path(self.config)
        )
        self._date = datetime.fromtimestamp(self.clock()).strftime("%Y-%m-%d")
        self.daily_usage = _empty_usage()
        self._load_daily()

    # -- daily persistence --------------------------------------------
    def _load_daily(self) -> None:
        if self.daily_path is None or not self.daily_path.is_file():
            return
        try:
            data = json.loads(self.daily_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return
        if not isinstance(data, dict) or data.get("date") != self._date:
            return
        usage = data.get("usage") if isinstance(data.get("usage"), dict) else {}
        for key in self.daily_usage:
            try:
                self.daily_usage[key] = float(usage.get(key) or 0.0) if key == "cost_usd" else int(usage.get(key) or 0)
            except (TypeError, ValueError):
                continue

    def _save_daily(self) -> None:
        if self.daily_path is None:
            return
        payload = {"version": 1, "date": self._date, "usage": dict(self.daily_usage)}
        try:
            with _LOCK:
                _write_atomic(
                    self.daily_path,
                    json.dumps(payload, indent=2, ensure_ascii=False) + "\n",
                )
        except OSError:
            pass

    def _roll_day_if_needed(self) -> None:
        today = datetime.fromtimestamp(self.clock()).strftime("%Y-%m-%d")
        if today != self._date:
            self._date = today
            self.daily_usage = _empty_usage()
            self._save_daily()

    # -- usage and limits ---------------------------------------------
    def elapsed_seconds(self) -> float:
        return max(0.0, self.base_elapsed + (self.clock() - self.started_at))

    def _run_usage(self) -> Dict[str, Any]:
        usage = dict(self.usage)
        usage["seconds"] = round(self.elapsed_seconds(), 3)
        return usage

    def _limits_for(self, scope: str) -> Dict[str, Any]:
        return dict(self.per_run if scope == "run" else self.daily)

    def _remaining(self, scope: str) -> Dict[str, Any]:
        limits = self._limits_for(scope)
        usage = self._run_usage() if scope == "run" else dict(self.daily_usage)
        result: Dict[str, Any] = {}
        for metric, limit_key in METRIC_TO_LIMIT.items():
            limit = limits.get(limit_key) or 0
            used = usage.get(metric, 0)
            if not self.enabled or limit <= 0:
                result[metric] = None
            else:
                value = float(limit) - float(used)
                result[metric] = round(max(0.0, value), 4) if metric == "cost_usd" else (
                    round(max(0.0, value), 2) if metric == "seconds" else max(0, int(value))
                )
        return result

    def exhausted(self) -> List[Dict[str, Any]]:
        if not self.enabled:
            return []
        self._roll_day_if_needed()
        rows: List[Dict[str, Any]] = []
        for scope in ("run", "daily"):
            limits = self._limits_for(scope)
            usage = self._run_usage() if scope == "run" else dict(self.daily_usage)
            for metric, limit_key in METRIC_TO_LIMIT.items():
                limit = limits.get(limit_key) or 0
                if limit <= 0:
                    continue
                used = usage.get(metric, 0)
                if float(used) >= float(limit):
                    rows.append(
                        {
                            "scope": scope,
                            "metric": metric,
                            "limit": limit,
                            "used": used,
                            "remaining": 0,
                        }
                    )
        return rows

    def check_now(self) -> None:
        rows = self.exhausted()
        if rows:
            row = rows[0]
            raise MissionBudgetExceeded(row["metric"], row["limit"], row["used"], row["scope"])

    def check_tool(self, risk: str = "read") -> None:
        if not self.enabled:
            return
        self._roll_day_if_needed()
        rows = self.exhausted()
        if rows:
            row = rows[0]
            raise MissionBudgetExceeded(row["metric"], row["limit"], row["used"], row["scope"])
        counts_external = str(risk or "").lower() in EXTERNAL_RISKS
        for scope in ("run", "daily"):
            limits = self._limits_for(scope)
            usage = self._run_usage() if scope == "run" else dict(self.daily_usage)
            pairs: List[Tuple[str, str, Any, Any]] = [
                ("tool_calls", "max_tool_calls", 1, limits.get("max_tool_calls")),
            ]
            if counts_external:
                pairs.append(
                    ("external_actions", "max_external_actions", 1, limits.get("max_external_actions"))
                )
            for metric, _limit_key, increment, limit in pairs:
                if not limit or float(limit) <= 0:
                    continue
                used = usage.get(metric, 0)
                if float(used) + increment > float(limit):
                    raise MissionBudgetExceeded(metric, limit, used, scope)

    def check_batch(self, risks: List[str]) -> None:
        """Preflight a batch of tool calls (counting cumulative increments)."""
        if not self.enabled or not risks:
            return
        self._roll_day_if_needed()
        rows = self.exhausted()
        if rows:
            row = rows[0]
            raise MissionBudgetExceeded(row["metric"], row["limit"], row["used"], row["scope"])
        needed_tools = len(risks)
        needed_external = sum(1 for risk in risks if str(risk or "").lower() in EXTERNAL_RISKS)
        for scope in ("run", "daily"):
            limits = self._limits_for(scope)
            usage = self._run_usage() if scope == "run" else dict(self.daily_usage)
            for metric, limit_key, needed in (
                ("tool_calls", "max_tool_calls", needed_tools),
                ("external_actions", "max_external_actions", needed_external),
            ):
                limit = limits.get(limit_key) or 0
                if not limit or float(limit) <= 0 or needed <= 0:
                    continue
                used = usage.get(metric, 0)
                if float(used) + needed > float(limit):
                    raise MissionBudgetExceeded(metric, limit, used, scope)

    def record_tool_call(self, risk: str = "read") -> None:
        if not self.enabled:
            return
        self._roll_day_if_needed()
        self.usage["tool_calls"] = int(self.usage.get("tool_calls") or 0) + 1
        self.daily_usage["tool_calls"] = int(self.daily_usage.get("tool_calls") or 0) + 1
        if str(risk or "").lower() in EXTERNAL_RISKS:
            self.usage["external_actions"] = int(self.usage.get("external_actions") or 0) + 1
            self.daily_usage["external_actions"] = int(self.daily_usage.get("external_actions") or 0) + 1
        self._save_daily()

    def record_tokens(
        self,
        input_tokens: int = 0,
        output_tokens: int = 0,
        *,
        total_tokens: Optional[int] = None,
        cost_usd: Optional[float] = None,
    ) -> Dict[str, Any]:
        if not self.enabled:
            return {"tokens": 0, "cost_usd": 0.0}
        self._roll_day_if_needed()
        input_tokens = max(0, int(input_tokens or 0))
        output_tokens = max(0, int(output_tokens or 0))
        tokens = int(total_tokens) if total_tokens is not None else input_tokens + output_tokens
        tokens = max(0, tokens)
        if cost_usd is None:
            cost = (
                input_tokens / 1000.0 * self.input_cost_per_1k
                + output_tokens / 1000.0 * self.output_cost_per_1k
            )
            if tokens and not input_tokens and not output_tokens:
                cost = tokens / 1000.0 * self.input_cost_per_1k
        else:
            cost = max(0.0, float(cost_usd))
        self.usage["tokens"] = int(self.usage.get("tokens") or 0) + tokens
        self.usage["cost_usd"] = round(float(self.usage.get("cost_usd") or 0.0) + cost, 6)
        self.daily_usage["tokens"] = int(self.daily_usage.get("tokens") or 0) + tokens
        self.daily_usage["cost_usd"] = round(float(self.daily_usage.get("cost_usd") or 0.0) + cost, 6)
        self._save_daily()
        return {"tokens": tokens, "cost_usd": round(cost, 6)}

    # -- reporting / handoff ------------------------------------------
    def remaining(self) -> Dict[str, Any]:
        self._roll_day_if_needed()
        rows = self.exhausted()
        return {
            "mission_id": self.mission_id,
            "enabled": self.enabled,
            "resumed": self.resumed,
            "elapsed_seconds": round(self.elapsed_seconds(), 3),
            "rules": list(self.rules),
            "limits": {"per_run": dict(self.per_run), "daily": dict(self.daily)},
            "usage": {"run": self._run_usage(), "daily": dict(self.daily_usage)},
            "remaining": {"run": self._remaining("run"), "daily": self._remaining("daily")},
            "exhausted": rows,
            "ok": not rows,
        }

    def prompt_text(self) -> str:
        status = self.remaining()
        remaining = status["remaining"]["run"]
        parts = []
        for metric in ("tokens", "cost_usd", "seconds", "tool_calls", "external_actions"):
            value = remaining.get(metric)
            parts.append(f"{metric}={'unlimited' if value is None else value}")
        lines = [
            "[Mission budgets and operating rules]",
            f"Mission: {self.mission_id}",
            "Remaining per-run budget: " + ", ".join(parts) + ".",
            "Rules:",
        ]
        lines.extend(f"- {rule}" for rule in self.rules)
        lines.append(
            "If a budget is exhausted, stop and summarize what was completed, "
            "what remains and the exact next step; never bypass budgets or approvals."
        )
        return "\n".join(lines)

    def to_state(self) -> Dict[str, Any]:
        return {
            "mission_id": self.mission_id,
            "usage": dict(self.usage),
            "elapsed_seconds": round(self.elapsed_seconds(), 3),
            "rules": list(self.rules),
        }

    def handoff_text(self, exc: Optional[BaseException] = None) -> str:
        status = self.remaining()
        lines = [
            f"[Mission budget stop{f': {exc}' if exc else ''}]",
            f"Mission: {status['mission_id']}",
            f"Remaining per-run: {status['remaining']['run']}",
            "Progress is checkpointed; resume to continue with a fresh budget or stop here.",
        ]
        return "\n".join(lines)


def mission_status_text(config: Optional[Dict[str, Any]] = None) -> str:
    controller = MissionController(config=config)
    status = controller.remaining()
    lines = [
        f"GRID mission budgets ({status['mission_id']})",
        f"  enabled: {status['enabled']}; elapsed: {status['elapsed_seconds']}s",
        "  per-run usage: " + json.dumps(status["usage"]["run"], sort_keys=True),
        "  per-run remaining: " + json.dumps(status["remaining"]["run"], sort_keys=True),
        "  daily usage: " + json.dumps(status["usage"]["daily"], sort_keys=True),
        "  daily remaining: " + json.dumps(status["remaining"]["daily"], sort_keys=True),
    ]
    if status.get("exhausted"):
        lines.append("  EXHAUSTED: " + json.dumps(status["exhausted"]))
    lines.append("  rules:")
    lines.extend(f"    - {rule}" for rule in status["rules"])
    return "\n".join(lines)
