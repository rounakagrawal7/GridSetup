"""Operational hygiene for GRID: security audit/fix, storage retention, diagnostics.

All filesystem work is local. Diagnostics bundles redact secrets and never
include raw config credentials or user reference contents.
"""

from __future__ import annotations

import copy
import json
import os
import platform
import re
import shutil
import sys
import zipfile
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

DEFAULT_STORAGE: Dict[str, Any] = {
    "refs_mb": 500,
    "logs_mb": 100,
    "run_mb": 100,
    "archive_mb": 500,
    "audit_tail_lines": 200,
    "prune_min_age_hours": 24,
}
PROTECTED_REFS = {
    "dna",
    "life",
    "rea",
    "uploads",
    "transcript_index.db",
    "user_model.json",
    "memory_nudges.json",
    "skill_usage.json",
    "last30days",
    "subagent_jobs",
}
PROTECTED_RUN = {
    "subagent_jobs",
    "archive",
    "schedules.json",
    "api_token",
    "dna_token",
    "canvas.json",
    "threads.json",
    "updates",
}
REDACT_KEY_RE = re.compile(
    r"(?i)(token|secret|password|passwd|api[_-]?key|webhook_url|authorization|url$|^endpoint$)"
)


def _now_iso() -> str:
    return datetime.now().isoformat(timespec="seconds")


def _as_int(value: Any, default: int, minimum: int, maximum: int) -> int:
    try:
        number = int(value)
    except (TypeError, ValueError):
        number = default
    return max(minimum, min(maximum, number))


def storage_policy(config: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    raw = (config or {}).get("storage") if isinstance(config, dict) else {}
    raw = raw if isinstance(raw, dict) else {}
    policy = dict(DEFAULT_STORAGE)
    policy.update(
        {
            "refs_mb": _as_int(raw.get("refs_mb"), 500, 1, 100_000),
            "logs_mb": _as_int(raw.get("logs_mb"), 100, 1, 100_000),
            "run_mb": _as_int(raw.get("run_mb"), 100, 1, 100_000),
            "archive_mb": _as_int(raw.get("archive_mb"), 500, 1, 100_000),
            "audit_tail_lines": _as_int(raw.get("audit_tail_lines"), 200, 0, 5000),
            "prune_min_age_hours": _as_int(
                raw.get("prune_min_age_hours"), 24, 0, 24 * 365
            ),
        }
    )
    return policy


def _dir_stats(path: Path) -> Tuple[int, int]:
    if not path.exists():
        return 0, 0
    files = 0
    total = 0
    for item in path.rglob("*"):
        if item.is_file():
            files += 1
            try:
                total += item.stat().st_size
            except OSError:
                pass
    return files, total


def _human_bytes(value: int) -> str:
    size = float(max(0, int(value)))
    for unit in ("B", "KB", "MB", "GB"):
        if size < 1024 or unit == "GB":
            return f"{size:.1f} {unit}" if unit != "B" else f"{int(size)} B"
        size /= 1024
    return f"{size:.1f} GB"


def storage_stats(base_dir: Optional[Path | str] = None) -> Dict[str, Any]:
    base = Path(base_dir).expanduser() if base_dir else Path.cwd()
    stats: Dict[str, Any] = {"base_dir": str(base)}
    for name in ("refs", "logs", "run", "run/archive"):
        files, total = _dir_stats(base / name)
        stats[name] = {"files": files, "bytes": total}
    return stats


def storage_report_text(
    config: Optional[Dict[str, Any]] = None,
    base_dir: Optional[Path | str] = None,
) -> str:
    policy = storage_policy(config)
    stats = storage_stats(base_dir)
    lines = [f"GRID storage report ({stats['base_dir']}):"]
    for key, budget_key, label in (
        ("refs", "refs_mb", "refs"),
        ("logs", "logs_mb", "logs"),
        ("run", "run_mb", "run"),
        ("run/archive", "archive_mb", "archive"),
    ):
        info = stats[key]
        budget = int(policy[budget_key]) * 1024 * 1024
        status = "over budget" if info["bytes"] > budget else "ok"
        lines.append(
            f"  {label:<8} {info['files']:>5} files  "
            f"{_human_bytes(info['bytes']):>10} / {policy[budget_key]} MB  [{status}]"
        )
    lines.append(
        f"  retention: prune files older than {policy['prune_min_age_hours']}h "
        "when a budget is exceeded; archive to run/archive/ first."
    )
    lines.append(
        "  Run `ops prune` (approval) or `python grid_ops.py prune --apply` to prune."
    )
    return "\n".join(lines)


def _is_protected_ref(relative: Path) -> bool:
    parts = relative.parts
    if not parts:
        return True
    if parts[0] in PROTECTED_REFS:
        return True
    return any(part in PROTECTED_REFS for part in parts)


def _is_protected_run(relative: Path) -> bool:
    parts = relative.parts
    if not parts:
        return True
    return parts[0] in PROTECTED_RUN


def _candidates(
    base: Path,
    section: str,
    protected: set,
    now_ts: float,
    min_age_seconds: float,
) -> List[Tuple[float, int, str, Path]]:
    root = base / section
    if not root.is_dir():
        return []
    rows: List[Tuple[float, int, str, Path]] = []
    for path in root.rglob("*"):
        if not path.is_file():
            continue
        rel = path.relative_to(root)
        if rel.parts and rel.parts[0] in protected:
            continue
        if any(part in protected for part in rel.parts):
            continue
        try:
            stat = path.stat()
        except OSError:
            continue
        age = now_ts - stat.st_mtime
        if age < min_age_seconds:
            continue
        rows.append((stat.st_mtime, stat.st_size, str(rel).replace("\\", "/"), path))
    rows.sort(key=lambda row: row[0])
    return rows


def prune_storage(
    config: Optional[Dict[str, Any]] = None,
    base_dir: Optional[Path | str] = None,
    *,
    apply: bool = False,
    now_ts: Optional[float] = None,
) -> Dict[str, Any]:
    """Archive+delete oldest files when refs/logs/run exceed budgets."""
    base = Path(base_dir).expanduser() if base_dir else Path.cwd()
    policy = storage_policy(config)
    now_ts = float(now_ts if now_ts is not None else datetime.now().timestamp())
    min_age = float(policy["prune_min_age_hours"]) * 3600.0
    selected: List[Tuple[Path, str]] = []

    for section, budget_key, protected in (
        ("refs", "refs_mb", PROTECTED_REFS),
        ("logs", "logs_mb", set()),
        ("run", "run_mb", PROTECTED_RUN),
    ):
        root = base / section
        _files, total = _dir_stats(root)
        budget = int(policy[budget_key]) * 1024 * 1024
        if total <= budget:
            continue
        target = int(budget * 0.8)
        rows = _candidates(base, section, protected, now_ts, min_age)
        freed = 0
        for _mtime, size, rel_from_section, path in rows:
            if total - freed <= target:
                break
            selected.append((path, f"{section}/{rel_from_section}"))
            freed += size
        if total - freed > budget:
            # Even after eligible files we are still over budget; report as note later.
            pass

    # Keep archive directory within its own budget by dropping oldest archives.
    archive_root = base / "run" / "archive"
    archive_budget = int(policy["archive_mb"]) * 1024 * 1024
    archive_files = sorted(
        (path for path in archive_root.glob("*") if path.is_file()),
        key=lambda path: path.stat().st_mtime if path.exists() else 0,
    )
    archive_total = sum(path.stat().st_size for path in archive_files if path.exists())
    archives_to_remove: List[Path] = []
    if archive_total > archive_budget:
        for path in archive_files:
            if archive_total <= int(archive_budget * 0.8):
                break
            try:
                archive_total -= path.stat().st_size
            except OSError:
                continue
            archives_to_remove.append(path)

    report: Dict[str, Any] = {
        "ok": True,
        "applied": bool(apply),
        "base_dir": str(base),
        "selected": [arcname for _path, arcname in selected],
        "files": len(selected),
        "bytes": sum(path.stat().st_size for path, _ in selected if path.exists()),
        "archive_path": "",
        "archives_removed": [path.name for path in archives_to_remove],
        "errors": [],
    }
    if not apply:
        report["message"] = (
            "Dry run only. Re-run with apply/--apply (or `ops prune`) to archive and remove."
        )
        return report
    if not selected:
        report["message"] = "Nothing to prune (within budgets or files newer than retention age)."
    else:
        archive_root.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        archive_path = archive_root / f"storage-{stamp}.zip"
        try:
            with zipfile.ZipFile(archive_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
                for path, arcname in selected:
                    if path.is_file():
                        zf.write(path, arcname=arcname)
            for path, _arcname in selected:
                try:
                    path.unlink()
                except OSError as exc:
                    report["errors"].append(f"{path}: {exc}")
            report["archive_path"] = str(archive_path)
            report["message"] = (
                f"Archived {len(selected)} file(s) to {archive_path} and removed originals."
            )
        except Exception as exc:
            report["ok"] = False
            report["errors"].append(f"archive failed: {exc}")
            report["message"] = "Prune aborted; originals were not removed."
            return report
    for path in archives_to_remove:
        try:
            path.unlink()
            report["bytes"] += 0
        except OSError as exc:
            report["errors"].append(f"archive remove {path}: {exc}")
    return report


def prune_report_text(report: Dict[str, Any]) -> str:
    lines = [
        f"Storage prune ({'applied' if report.get('applied') else 'dry run'}): "
        f"{report.get('files', 0)} file(s), {_human_bytes(int(report.get('bytes') or 0))}"
    ]
    if report.get("archive_path"):
        lines.append(f"  archive: {report['archive_path']}")
    if report.get("archives_removed"):
        lines.append("  old archives removed: " + ", ".join(report["archives_removed"]))
    if report.get("message"):
        lines.append(f"  {report['message']}")
    for item in report.get("selected") or []:
        lines.append(f"  - {item}")
    for error in report.get("errors") or []:
        lines.append(f"  ! {error}")
    return "\n".join(lines)


def security_audit(
    config: Optional[Dict[str, Any]] = None,
    base_dir: Optional[Path | str] = None,
) -> List[Dict[str, Any]]:
    """Static, local-only security/config audit (finding codes are stable)."""
    cfg = copy.deepcopy(config) if isinstance(config, dict) else {}
    security = cfg.get("security") if isinstance(cfg.get("security"), dict) else {}
    network = security.get("network") if isinstance(security.get("network"), dict) else {}
    sandbox = security.get("sandbox") if isinstance(security.get("sandbox"), dict) else {}
    permissions = cfg.get("permissions") if isinstance(cfg.get("permissions"), dict) else {}
    findings: List[Dict[str, Any]] = []

    mode = str(network.get("mode") or "allowlist").lower()
    allow = [str(item) for item in (network.get("allow") or [])]
    if mode == "open":
        findings.append(
            {
                "code": "network_open",
                "severity": "high",
                "message": "Outbound network allowlist is OPEN (trusted-local override enabled).",
                "fixable": True,
            }
        )
    wildcards = [item for item in allow if item.strip() in ("*", "**", "0.0.0.0/0", "::/0")]
    if wildcards:
        findings.append(
            {
                "code": "network_wildcard",
                "severity": "high",
                "message": "Network allowlist contains a catch-all entry (*).",
                "fixable": True,
            }
        )
    if mode not in ("open", "allowlist", "deny", "none", "blocked"):
        findings.append(
            {
                "code": "network_mode_unknown",
                "severity": "medium",
                "message": f"Unknown network mode '{mode}'.",
                "fixable": True,
            }
        )
    sandbox_mode = str(sandbox.get("mode") or "auto").lower()
    if sandbox_mode == "host":
        findings.append(
            {
                "code": "sandbox_host",
                "severity": "medium",
                "message": "Shell sandbox mode is host (commands run directly on this machine).",
                "fixable": True,
            }
        )
    elif sandbox_mode == "auto":
        try:
            from grid_core.sandbox import docker_available

            docker_ok = docker_available()
        except Exception:
            docker_ok = False
        if not docker_ok:
            findings.append(
                {
                    "code": "sandbox_auto_no_docker",
                    "severity": "low",
                    "message": "Shell sandbox is auto but Docker is not installed; shell commands fail closed.",
                    "fixable": False,
                }
            )
    perm_mode = str(permissions.get("mode") or "ask").lower()
    if perm_mode in ("auto", "life"):
        findings.append(
            {
                "code": "permissions_broad",
                "severity": "medium" if perm_mode == "auto" else "low",
                "message": f"Permission mode is '{perm_mode}': low-risk tools run without per-call approval.",
                "fixable": False,
            }
        )
    api = cfg.get("api") if isinstance(cfg.get("api"), dict) else {}
    api_host = str(api.get("host") or "127.0.0.1").strip().lower()
    if api_host not in ("127.0.0.1", "localhost", "::1", "::"):
        findings.append(
            {
                "code": "api_exposed_lan",
                "severity": "medium",
                "message": f"GRID API host is {api_host} (reachable beyond loopback); ensure pairing/token security.",
                "fixable": False,
            }
        )
    web = cfg.get("web") if isinstance(cfg.get("web"), dict) else {}
    if not bool(web.get("cookie_secure", False)):
        findings.append(
            {
                "code": "web_cookie_insecure",
                "severity": "info",
                "message": "Web session cookies are not Secure-flagged (normal for local HTTP; enable behind HTTPS).",
                "fixable": False,
            }
        )
    if cfg.get("gateway"):
        try:
            from grid_core.gateway import parse_channels

            channels = parse_channels(cfg)
        except Exception:
            channels = {}
        for name, chan in channels.items():
            if not chan.get("enabled"):
                continue
            if name == "telegram":
                if chan.get("token") and not chan.get("allowed_chat_ids"):
                    findings.append(
                        {
                            "code": "telegram_no_allowlist",
                            "severity": "medium",
                            "message": "Telegram token is set but allowed_chat_ids is empty.",
                            "fixable": False,
                        }
                    )
            elif name == "whatsapp":
                if not chan.get("allowed_user_ids"):
                    findings.append(
                        {
                            "code": "whatsapp_no_allowlist",
                            "severity": "medium",
                            "message": "WhatsApp is enabled but allowed_user_ids is empty.",
                            "fixable": False,
                        }
                    )
            elif name == "matrix" and chan.get("poll"):
                if not chan.get("allowed_room_ids"):
                    findings.append(
                        {
                            "code": "matrix_no_allowlist",
                            "severity": "medium",
                            "message": "Matrix polling is enabled but allowed_room_ids is empty.",
                            "fixable": False,
                        }
                    )
            elif name == "slack" and chan.get("inbound_secret"):
                if not (chan.get("allowed_user_ids") or chan.get("allowed_channel_ids")):
                    findings.append(
                        {
                            "code": "slack_no_allowlist",
                            "severity": "medium",
                            "message": "Slack inbound is enabled without user/channel allowlists.",
                            "fixable": False,
                        }
                    )
            elif name == "discord" and chan.get("inbound_secret"):
                if not (chan.get("allowed_user_ids") or chan.get("allowed_channel_ids")):
                    findings.append(
                        {
                            "code": "discord_no_allowlist",
                            "severity": "medium",
                            "message": "Discord inbound is enabled without user/channel allowlists.",
                            "fixable": False,
                        }
                    )
            elif name == "homeassistant":
                if not (chan.get("allowed_user_ids") or chan.get("allowed_entity_ids")):
                    findings.append(
                        {
                            "code": "homeassistant_no_allowlist",
                            "severity": "medium",
                            "message": "Home Assistant is enabled without sender/entity allowlists.",
                            "fixable": False,
                        }
                    )
            elif name == "imessage":
                if not chan.get("allowed_user_ids"):
                    findings.append(
                        {
                            "code": "imessage_no_allowlist",
                            "severity": "medium",
                            "message": "iMessage is enabled without allowed_user_ids.",
                            "fixable": False,
                        }
                    )
            elif name == "googlechat":
                if not (chan.get("allowed_user_ids") or chan.get("allowed_space_ids")):
                    findings.append(
                        {
                            "code": "googlechat_no_allowlist",
                            "severity": "medium",
                            "message": "Google Chat is enabled without user/space allowlists.",
                            "fixable": False,
                        }
                    )
            elif name == "feishu":
                if not (chan.get("allowed_user_ids") or chan.get("allowed_chat_ids")):
                    findings.append(
                        {
                            "code": "feishu_no_allowlist",
                            "severity": "medium",
                            "message": "Feishu/Lark is enabled without user/chat allowlists.",
                            "fixable": False,
                        }
                    )
            elif name == "line":
                if not chan.get("allowed_user_ids"):
                    findings.append(
                        {
                            "code": "line_no_allowlist",
                            "severity": "medium",
                            "message": "LINE is enabled without allowed_user_ids.",
                            "fixable": False,
                        }
                    )
            elif name == "sms":
                if not chan.get("allowed_user_ids"):
                    findings.append(
                        {
                            "code": "sms_no_allowlist",
                            "severity": "medium",
                            "message": "SMS is enabled without allowed_user_ids.",
                            "fixable": False,
                        }
                    )
            elif name == "irc":
                if not chan.get("allowed_user_ids"):
                    findings.append(
                        {
                            "code": "irc_no_allowlist",
                            "severity": "medium",
                            "message": "IRC is enabled without allowed nicknames.",
                            "fixable": False,
                        }
                    )
    machines = security.get("machines") if isinstance(security.get("machines"), dict) else {}
    if machines or isinstance(security.get("sandbox"), dict):
        try:
            from grid_core.sandbox import parse_machines
            from grid_core.security import egress_allowed

            parsed_machines = parse_machines(cfg)
            for name, machine in parsed_machines.items():
                if machine.get("enabled") and not machine.get("valid"):
                    findings.append(
                        {
                            "code": "machine_invalid",
                            "severity": "medium",
                            "message": f"Machine '{name}' is invalid: " + "; ".join(machine.get("errors") or []),
                            "fixable": False,
                        }
                    )
                elif (
                    machine.get("enabled")
                    and machine.get("valid")
                    and machine.get("backend") == "serverless"
                ):
                    allowed, reason = egress_allowed(
                        str(machine.get("url") or ""), cfg
                    )
                    if not allowed:
                        findings.append(
                            {
                                "code": "serverless_host_not_allowed",
                                "severity": "medium",
                                "message": (
                                    f"Serverless machine '{name}' endpoint is "
                                    f"blocked by security.network: {reason}"
                                ),
                                "fixable": False,
                            }
                        )
            sandbox_cfg = (
                security.get("sandbox")
                if isinstance(security.get("sandbox"), dict)
                else {}
            )
            sandbox_mode = str(sandbox_cfg.get("mode") or "").strip().lower()
            sandbox_backend = (
                str(sandbox_cfg.get("backend") or "").strip().lower()
            )
            if (
                sandbox_mode == "serverless"
                or sandbox_backend == "serverless"
                or sandbox_backend.startswith("serverless:")
            ):
                target = str(sandbox_cfg.get("machine") or "").strip()
                if not target and ":" in sandbox_backend:
                    target = sandbox_backend.split(":", 1)[1].strip()
                entry = parsed_machines.get(target) if target else None
                if not target:
                    findings.append(
                        {
                            "code": "serverless_machine_missing",
                            "severity": "medium",
                            "message": (
                                "security.sandbox selects the serverless backend "
                                "without a configured target machine."
                            ),
                            "fixable": False,
                        }
                    )
                elif (
                    entry is None
                    or not entry.get("enabled")
                    or not entry.get("valid")
                    or entry.get("backend") != "serverless"
                ):
                    findings.append(
                        {
                            "code": "serverless_machine_unusable",
                            "severity": "medium",
                            "message": (
                                f"security.sandbox targets '{target}', which is "
                                "not an enabled, valid serverless machine."
                            ),
                            "fixable": False,
                        }
                    )
        except Exception:
            pass
    # Config file world-readability hint on POSIX (Windows ACLs not inspected).
    if base_dir and os.name != "nt":
        path = Path(base_dir) / "config.json"
        try:
            if path.is_file() and (path.stat().st_mode & 0o077):
                findings.append(
                    {
                        "code": "config_permissions",
                        "severity": "low",
                        "message": "config.json is readable by other local users; run chmod 600 config.json.",
                        "fixable": False,
                    }
                )
        except OSError:
            pass
    return findings


def apply_audit_fixes(
    config: Optional[Dict[str, Any]],
    findings: Optional[List[Dict[str, Any]]] = None,
) -> Tuple[Dict[str, Any], List[str]]:
    """Apply safe fixes only (network open/wildcards/unknown, sandbox host)."""
    fixed = copy.deepcopy(config) if isinstance(config, dict) else {}
    security = fixed.setdefault("security", {})
    if not isinstance(security, dict):
        security = {}
        fixed["security"] = security
    network = security.setdefault("network", {})
    if not isinstance(network, dict):
        network = {}
        security["network"] = network
    sandbox = security.setdefault("sandbox", {})
    if not isinstance(sandbox, dict):
        sandbox = {}
        security["sandbox"] = sandbox
    applied: List[str] = []
    mode = str(network.get("mode") or "allowlist").lower()
    wildcard_values = ("*", "**", "0.0.0.0/0", "::/0", "/0")
    had_wildcard = any(
        str(item).strip() in wildcard_values for item in (network.get("allow") or [])
    )
    if mode in ("open", "unknown"):
        from grid_core.security import DEFAULT_ALLOW

        network["mode"] = "allowlist"
        current = [
            str(item)
            for item in (network.get("allow") or [])
            if str(item).strip() and str(item).strip() not in wildcard_values
        ]
        network["allow"] = current or list(DEFAULT_ALLOW)
        applied.append("network_open")
    if had_wildcard:
        from grid_core.security import DEFAULT_ALLOW

        cleaned = [
            str(item)
            for item in (network.get("allow") or [])
            if str(item).strip() not in wildcard_values
        ]
        network["allow"] = cleaned or list(DEFAULT_ALLOW)
        if "network_wildcard" not in applied:
            applied.append("network_wildcard")
    if str(network.get("mode") or "allowlist").lower() not in ("open", "allowlist", "deny", "none", "blocked"):
        network["mode"] = "allowlist"
        applied.append("network_mode_unknown")
    if str(sandbox.get("mode") or "auto").lower() == "host":
        sandbox["mode"] = "auto"
        sandbox.setdefault("backend", "docker")
        applied.append("sandbox_host")
    return fixed, applied


def audit_text(findings: List[Dict[str, Any]], fixes: Optional[List[str]] = None) -> str:
    lines: List[str] = []
    if fixes:
        lines.append("Applied safe fixes: " + ", ".join(sorted(set(fixes))))
    if not findings:
        return "\n".join(lines + ["Security audit: no findings."])
    order = {"high": 0, "medium": 1, "low": 2, "info": 3}
    rows = sorted(findings, key=lambda row: order.get(str(row.get("severity")), 9))
    lines.append(f"Security audit ({len(rows)} finding(s)):")
    for row in rows:
        fix = " [fixable]" if row.get("fixable") else ""
        lines.append(
            f"  [{str(row.get('severity')).upper():<6}] {row.get('code')}: {row.get('message')}{fix}"
        )
    return "\n".join(lines)


def audit_and_fix(
    config: Optional[Dict[str, Any]],
    base_dir: Optional[Path | str] = None,
    *,
    apply: bool = False,
) -> Dict[str, Any]:
    original = copy.deepcopy(config) if isinstance(config, dict) else {}
    findings = security_audit(original, base_dir)
    fixes: List[str] = []
    final_config = original
    if apply and any(row.get("fixable") for row in findings):
        final_config, fixes = apply_audit_fixes(original, findings)
        findings = security_audit(final_config, base_dir)
    return {
        "ok": True,
        "applied": bool(apply and fixes),
        "fixes": fixes,
        "findings": findings,
        "config": final_config,
        "changed": final_config != original,
    }


def redact_config(config: Any) -> Any:
    if isinstance(config, dict):
        result = {}
        for key, value in config.items():
            if REDACT_KEY_RE.search(str(key)):
                result[key] = "[redacted]" if value not in ("", None, False) else value
            else:
                result[key] = redact_config(value)
        return result
    if isinstance(config, list):
        return [redact_config(item) for item in config]
    return config


def _read_audit_tail(base: Path, lines: int) -> List[str]:
    path = base / "logs" / "audit.jsonl"
    if not path.is_file() or lines <= 0:
        return []
    try:
        content = path.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return []
    return content[-lines:]


def diagnostics_bundle(
    config: Optional[Dict[str, Any]] = None,
    base_dir: Optional[Path | str] = None,
    output: Optional[Path | str] = None,
    runtime_info: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Create a redacted support/health zip. Never includes refs content."""
    base = Path(base_dir).expanduser() if base_dir else Path.cwd()
    cfg = config if isinstance(config, dict) else {}
    policy = storage_policy(cfg)
    version = "unknown"
    try:
        from grid_core.updater import current_version

        version = str(current_version())
    except Exception:
        pass
    tools_count = 0
    try:
        from grid_tools import Tools

        tools_count = len(Tools.registry)
    except Exception:
        pass
    skills_count = 0
    try:
        from grid_skilldocs import SkillDocManager

        skills_count = len(SkillDocManager().valid())
    except Exception:
        pass
    gateway_status: Dict[str, Any] = {}
    try:
        from grid_core.gateway import GatewayHub

        gateway_status = GatewayHub(cfg).status()
    except Exception:
        gateway_status = {}
    jobs: List[Dict[str, Any]] = []
    try:
        from grid_core.subagent_jobs import list_jobs

        jobs = [
            {
                "run_id": job.get("run_id"),
                "role": job.get("role"),
                "status": job.get("status"),
                "turns": job.get("turns", 0),
                "resume_count": job.get("resume_count", 0),
            }
            for job in list_jobs(limit=50, workspace=str(base))
        ]
    except Exception:
        pass
    summary = {
        "created_at": _now_iso(),
        "version": version,
        "python": sys.version.split()[0],
        "platform": platform.platform(),
        "base_dir": str(base),
        "tool_count": tools_count,
        "skill_count": skills_count,
        "storage": storage_stats(base),
        "storage_policy": policy,
        "security_findings": security_audit(cfg, base),
        "gateway": {
            "send_channels": gateway_status.get("send_channels", []),
            "receive_channels": gateway_status.get("receive_channels", []),
            "channels": {
                name: {
                    "enabled": bool(info.get("enabled")),
                    "configured": bool(info.get("configured")),
                    "can_send": bool(info.get("can_send")),
                    "can_receive": bool(info.get("can_receive")),
                }
                for name, info in (gateway_status.get("channels") or {}).items()
            },
        },
        "subagent_jobs": jobs,
        "runtime": runtime_info if isinstance(runtime_info, dict) else {},
    }
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    target = (
        Path(output).expanduser()
        if output
        else base / "logs" / f"grid-diagnostics-{stamp}.zip"
    )
    target.parent.mkdir(parents=True, exist_ok=True)
    files = [
        ("summary.json", json.dumps(summary, indent=2, ensure_ascii=False) + "\n"),
        (
            "config.redacted.json",
            json.dumps(redact_config(cfg), indent=2, ensure_ascii=False) + "\n",
        ),
        (
            "audit.tail.jsonl",
            "\n".join(_read_audit_tail(base, int(policy["audit_tail_lines"]))) + "\n",
        ),
        (
            "subagent_jobs.json",
            json.dumps(jobs, indent=2, ensure_ascii=False) + "\n",
        ),
    ]
    try:
        with zipfile.ZipFile(target, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            for name, content in files:
                zf.writestr(name, content)
    except Exception as exc:
        return {"ok": False, "error": f"could not write diagnostics bundle: {exc}"}
    return {
        "ok": True,
        "path": str(target),
        "size_bytes": target.stat().st_size,
        "files": [name for name, _content in files],
        "summary": summary,
    }
