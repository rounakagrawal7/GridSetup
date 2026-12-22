"""Docker-backed shell execution for GRID.

This is an optional containment layer, not a claim that every host is safe.
When ``security.sandbox.mode`` is ``docker``, shell commands run in a disposable
container with a workspace mount, resource limits and (by default) no network.
If Docker is unavailable the tool fails closed instead of silently running on
the host.
"""

from __future__ import annotations

from grid_core.errors import note_swallowed

import os
import re
import shlex
import shutil
import subprocess
import time
import urllib.parse
from typing import Any, Callable, Dict, List, Optional, Tuple

from grid_core.execution import ExecutionJob, get_execution_backend
from grid_core.security import sandbox_policy

MACHINE_NAME_RE = re.compile(r"^[a-zA-Z][a-zA-Z0-9_-]{0,31}$")
MACHINE_BACKENDS = ("ssh", "docker", "serverless")
DEFAULT_MACHINE_TIMEOUT = 120
LOOPBACK_SERVERLESS_HOSTS = ("localhost", "127.0.0.1", "::1")
AUTH_HEADER_RE = re.compile(r"^[A-Za-z0-9-]{1,64}$")
AUTH_SCHEME_RE = re.compile(r"^[A-Za-z0-9._~+/-]*$")
SERVERLESS_DEFAULT_POLL = 1.0
SERVERLESS_DEFAULT_MAX_OUTPUT = 200_000
SSH_OPTIONS = [
    "-o", "BatchMode=yes",
    "-o", "ConnectTimeout=10",
    "-o", "StrictHostKeyChecking=accept-new",
]


def docker_available() -> bool:
    return shutil.which("docker") is not None


def docker_unavailable_error(result: str) -> bool:
    """True only for the sandbox's own Docker-unavailable error strings."""
    text = str(result or "")
    return text.startswith(
        (
            "Error: shell sandbox is auto but Docker is not available",
            "Error: security.sandbox.mode=docker but Docker is not available",
            "Error: Docker CLI not found",
        )
    )


def host_fallback_required(policy: Optional[Dict[str, Any]] = None) -> bool:
    """True when auto/docker sandboxing cannot run locally and needs Docker.

    Remote SSH/Docker-machine backends do not rely on local Docker. Callers use
    this to offer a narrow one-off host approval instead of asking the user to
    enable the broad Trusted local preset.
    """
    policy = dict(policy or sandbox_policy())
    if str(policy.get("mode") or "").strip().lower() not in ("auto", "docker"):
        return False
    backend = str(policy.get("backend") or "docker").strip().lower()
    if str(policy.get("machine") or "").strip():
        return False
    if backend.startswith(("ssh", "serverless", "machine:")):
        return False
    return not docker_available()


def ssh_available() -> bool:
    return shutil.which("ssh") is not None


def _security_block(config: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    if not isinstance(config, dict):
        return {}
    if isinstance(config.get("security"), dict):
        return config["security"]
    if any(key in config for key in ("sandbox", "network", "machines")):
        return config
    return {}


def _is_loopback_host(host: str) -> bool:
    return str(host or "").strip().lower().strip(".") in LOOPBACK_SERVERLESS_HOSTS


def _parse_remote_url(value: Any) -> Tuple[str, str, Any, str]:
    """Validate a serverless/proxy URL without echoing credentials."""
    text = str(value or "").strip()
    if not text:
        return "", "", None, "url is required"
    if any(ch.isspace() or ord(ch) < 32 for ch in text):
        return "", "", None, "url contains whitespace or control characters"
    try:
        parsed = urllib.parse.urlparse(text)
    except Exception:
        return "", "", None, "url is invalid"
    if parsed.scheme not in ("http", "https"):
        return "", "", None, "url must use http or https"
    host = (parsed.hostname or "").lower().strip(".")
    if not host:
        return "", "", None, "url host is required"
    if parsed.username or parsed.password:
        return "", "", None, "url must not contain embedded credentials"
    if parsed.scheme == "http" and not _is_loopback_host(host):
        return "", "", None, "https is required for non-loopback serverless endpoints"
    return text, host, parsed, ""


def _parse_machines(config: Optional[Dict[str, Any]]) -> Dict[str, Dict[str, Any]]:
    security = _security_block(config)
    raw = security.get("machines")
    if not isinstance(raw, dict):
        raw = config.get("machines") if isinstance(config, dict) else None
    raw = raw if isinstance(raw, dict) else {}
    result: Dict[str, Dict[str, Any]] = {}
    for name, value in raw.items():
        clean_name = str(name or "").strip()
        if not MACHINE_NAME_RE.match(clean_name) or not isinstance(value, dict):
            continue
        backend = str(value.get("backend") or "ssh").strip().lower()
        try:
            port = int(value.get("port") or 22)
        except (TypeError, ValueError):
            port = 22
        try:
            timeout = int(value.get("timeout_seconds") or DEFAULT_MACHINE_TIMEOUT)
        except (TypeError, ValueError):
            timeout = DEFAULT_MACHINE_TIMEOUT
        try:
            poll_interval = float(
                value.get("poll_interval_seconds")
                if value.get("poll_interval_seconds") is not None
                else SERVERLESS_DEFAULT_POLL
            )
        except (TypeError, ValueError):
            poll_interval = SERVERLESS_DEFAULT_POLL
        try:
            max_wait = int(value.get("max_wait_seconds") or 0)
        except (TypeError, ValueError):
            max_wait = 0
        try:
            max_output = int(
                value.get("max_output_chars") or SERVERLESS_DEFAULT_MAX_OUTPUT
            )
        except (TypeError, ValueError):
            max_output = SERVERLESS_DEFAULT_MAX_OUTPUT
        entry: Dict[str, Any] = {
            "name": clean_name,
            "enabled": bool(value.get("enabled", True)),
            "backend": backend,
            "description": str(value.get("description") or "").strip()[:200],
            "timeout_seconds": max(1, min(3600, timeout)),
            "workspace": str(value.get("workspace") or value.get("remote_dir") or "").strip(),
            "host": str(value.get("host") or "").strip(),
            "port": max(1, min(65535, port)),
            "user": str(value.get("user") or "").strip(),
            "identity_file": str(value.get("identity_file") or "").strip(),
            "image": str(value.get("image") or "").strip(),
            "network": str(value.get("network") or "").strip().lower(),
            "memory": str(value.get("memory") or "").strip(),
            "cpus": str(value.get("cpus") or "").strip(),
            "pids_limit": value.get("pids_limit"),
            "user_in_container": str(value.get("user_in_container") or value.get("container_user") or "").strip(),
            "pull": bool(value.get("pull", False)),
            "url": str(value.get("url") or value.get("endpoint") or "").strip(),
            "token": str(value.get("token") or value.get("api_key") or "").strip(),
            "auth_header": str(value.get("auth_header") or "Authorization").strip(),
            "auth_scheme": (
                "Bearer"
                if value.get("auth_scheme") is None
                else str(value.get("auth_scheme")).strip()
            ),
            "status_url": str(value.get("status_url") or "").strip(),
            "cancel_url": str(value.get("cancel_url") or "").strip(),
            "cleanup_url": str(value.get("cleanup_url") or "").strip(),
            "poll_interval_seconds": max(0.01, min(60.0, poll_interval)),
            "max_wait_seconds": max(0, min(3600, max_wait)),
            "max_output_chars": max(1000, min(2_000_000, max_output)),
        }
        errors: List[str] = []
        if backend not in MACHINE_BACKENDS:
            errors.append(
                f"unsupported backend '{backend}' (use ssh, docker or serverless)"
            )
        elif backend == "ssh":
            if not entry["host"]:
                errors.append("host is required for ssh machines")
            if entry["host"].startswith("-") or any(ch in entry["host"] for ch in " \t\r\n"):
                errors.append("host is invalid")
            if entry["user"] and (entry["user"].startswith("-") or any(ch in entry["user"] for ch in " \t\r\n@:")):
                errors.append("user is invalid")
        elif backend == "docker":
            if entry["workspace"] and not os.path.isdir(os.path.expanduser(entry["workspace"])):
                # The mount path may be created by the user later; keep config valid.
                pass
        elif backend == "serverless":
            url_text, host, parsed, url_error = _parse_remote_url(entry["url"])
            if url_error:
                errors.append(url_error)
            else:
                entry["url"] = url_text
                if not entry["token"] and not _is_loopback_host(host):
                    errors.append(
                        "token is required for non-loopback serverless endpoints"
                    )
                if entry["token"] and any(
                    ch in entry["token"] for ch in "\r\n\x00"
                ):
                    errors.append("token contains invalid control characters")
                if not AUTH_HEADER_RE.match(entry["auth_header"]):
                    errors.append("auth_header is invalid")
                if not AUTH_SCHEME_RE.match(entry["auth_scheme"]):
                    errors.append("auth_scheme is invalid")
                for key in ("status_url", "cancel_url", "cleanup_url"):
                    if not entry[key]:
                        continue
                    _, _, _, extra_error = _parse_remote_url(entry[key])
                    if extra_error:
                        errors.append(f"{key} is invalid: {extra_error}")
        entry["errors"] = errors
        entry["valid"] = not errors
        result[clean_name] = entry
    return result


def parse_machines(config: Optional[Dict[str, Any]]) -> Dict[str, Dict[str, Any]]:
    """Normalize named remote/sandbox machines from config.

    Entries live under ``security.machines`` (top-level ``machines`` is also
    accepted). Secrets are never echoed in status/info helpers; the bearer
    token stays inside the backend instance.
    """
    result = _parse_machines(config)
    return result


def machine_entry(
    config: Optional[Dict[str, Any]],
    name: str,
) -> Tuple[Optional[Dict[str, Any]], str]:
    clean = str(name or "").strip()
    machines = parse_machines(config)
    entry = machines.get(clean)
    if entry is None:
        return None, (
            f"machine '{clean or '(empty)'}' is not configured under security.machines"
        )
    if not entry.get("enabled"):
        return None, f"machine '{clean}' is disabled"
    if not entry.get("valid"):
        return None, (
            f"machine '{clean}' is invalid: " + "; ".join(entry.get("errors") or [])
        )
    return entry, ""


def ssh_command(machine: Dict[str, Any], command: str) -> List[str]:
    """Build the local argv for an SSH machine without shell=True."""
    args = ["ssh", *SSH_OPTIONS, "-p", str(machine.get("port") or 22)]
    identity = str(machine.get("identity_file") or "").strip()
    if identity:
        args.extend(["-i", os.path.expanduser(identity)])
    destination = str(machine.get("host") or "")
    user = str(machine.get("user") or "").strip()
    if user:
        destination = f"{user}@{destination}"
    args.append(destination)
    remote = str(command or "").strip()
    remote_dir = str(machine.get("workspace") or "").strip()
    if remote_dir:
        remote = f"cd {shlex.quote(remote_dir)} && {remote}"
    args.append(remote)
    return args


def docker_machine_policy(
    machine: Dict[str, Any],
    base_policy: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    policy = dict(base_policy or sandbox_policy())
    mapping = {
        "image": "image",
        "network": "network",
        "memory": "memory",
        "cpus": "cpus",
        "pids_limit": "pids_limit",
        "pull": "pull",
    }
    for key, target in mapping.items():
        value = machine.get(key)
        if value not in (None, ""):
            policy[target] = value
    if machine.get("user_in_container"):
        policy["user"] = machine["user_in_container"]
    return policy


def _run_args(
    args: List[str],
    *,
    timeout: int,
    cancel_token=None,
    missing_message: str = "Error: executable not found.",
    runner: Optional[Callable[[List[str], int], Tuple[int, str, str]]] = None,
) -> str:
    if callable(runner):
        try:
            code, out, err = runner(args, int(timeout))
        except Exception as exc:
            return f"Command failed: {exc}"
        out = str(out or "").strip()
        err = str(err or "").strip()
        if code == 0:
            return out if out else "(no output)"
        detail = (err or out or "").strip()
        return f"Exit code {code}:\n{detail}"
    process = None
    try:
        process = subprocess.Popen(
            args,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        deadline = time.time() + max(1, int(timeout))
        while True:
            if cancel_token is not None and cancel_token.is_set():
                process.kill()
                return "Command cancelled by user."
            try:
                out, err = process.communicate(timeout=0.2)
                break
            except subprocess.TimeoutExpired:
                if time.time() >= deadline:
                    process.kill()
                    return f"Command timed out ({timeout}s) in sandbox."
        if process.returncode == 0:
            out = (out or "").strip()
            return out if out else "(no output)"
        detail = (err or out or "").strip()
        return f"Exit code {process.returncode}:\n{detail}"
    except FileNotFoundError:
        return missing_message
    except Exception as exc:
        return f"Command error: {exc}"
    finally:
        if process is not None and process.poll() is None:
            try:
                process.kill()
            except Exception as exc:
                note_swallowed(exc, "sandbox._run_args")


def run_machine_command(
    config: Optional[Dict[str, Any]],
    name: str,
    command: str,
    *,
    timeout: Optional[int] = None,
    cancel_token=None,
    workspace: str = "",
    runner: Optional[Callable[[List[str], int], Tuple[int, str, str]]] = None,
) -> str:
    """Run a command on a named SSH machine (argv-based, no local shell)."""
    clean_command = str(command or "").strip()
    if not clean_command:
        return "Error: command is required."
    machine, error = machine_entry(config, name)
    if machine is None:
        return f"Error: {error}"
    if machine["backend"] != "ssh":
        return (
            f"Error: machine '{machine['name']}' uses backend "
            f"'{machine['backend']}', not ssh; use run_sandboxed for docker profiles."
        )
    if not callable(runner) and not ssh_available():
        return (
            "Error: OpenSSH client ('ssh') is not installed or not on PATH. "
            "Install OpenSSH, or use a docker machine profile."
        )
    effective_timeout = max(
        1,
        min(
            3600,
            int(timeout if timeout is not None else machine.get("timeout_seconds") or DEFAULT_MACHINE_TIMEOUT),
        ),
    )
    args = ssh_command(machine, clean_command)
    return _run_args(
        args,
        timeout=effective_timeout,
        cancel_token=cancel_token,
        missing_message=(
            "Error: OpenSSH client ('ssh') is not installed or not on PATH."
        ),
        runner=runner,
    )


def _serverless_display(entry: Dict[str, Any]) -> str:
    """Show only scheme/host/port for a serverless URL (never path/query/token)."""
    try:
        parsed = urllib.parse.urlparse(str(entry.get("url") or ""))
        host = parsed.hostname or ""
        port = parsed.port
    except Exception:
        return "(invalid url)"
    if not parsed.scheme or not host:
        return "(no url)"
    if port:
        host = f"{host}:{port}"
    return f"{parsed.scheme}://{host}"


def machines_text(config: Optional[Dict[str, Any]]) -> str:
    machines = parse_machines(config)
    if not machines:
        return (
            "No named machines configured.\n"
            "Add entries under security.machines, for example:\n"
            '  "home-server": {"backend": "ssh", "host": "192.168.1.50", '
            '"user": "me", "workspace": "/home/me/project"}\n'
            '  "cloud-sandbox": {"backend": "serverless", '
            '"url": "https://sandbox.example/run", "token": "…", '
            '"workspace": "project"}'
        )
    lines = [f"Named machines ({len(machines)}):"]
    for name, machine in machines.items():
        if machine["backend"] == "ssh":
            target = f"{machine['user'] + '@' if machine['user'] else ''}{machine['host']}:{machine['port']}"
        elif machine["backend"] == "serverless":
            target = _serverless_display(machine)
        else:
            target = machine["image"] or "docker"
        state = "enabled" if machine["enabled"] else "disabled"
        valid = "ok" if machine["valid"] else "INVALID: " + "; ".join(machine["errors"])
        desc = f" - {machine['description']}" if machine["description"] else ""
        lines.append(
            f"  {name}: {machine['backend']} {target} [{state}, {valid}]{desc}"
        )
    lines.append("Run: machines run <name> | <command>  ·  machines info <name>  ·  machines doctor")
    return "\n".join(lines)


def machine_info_text(config: Optional[Dict[str, Any]], name: str) -> str:
    machine, error = machine_entry(config, name)
    machines = parse_machines(config)
    if machine is None:
        raw = machines.get(str(name or "").strip())
        if raw is not None:
            return f"Machine '{name}' is not usable: {error}"
        return f"Error: {error}"
    lines = [
        f"Machine: {machine['name']} ({machine['backend']})",
        f"  enabled: {machine['enabled']}",
        f"  status: {'valid' if machine['valid'] else 'invalid'}",
    ]
    if machine["description"]:
        lines.append(f"  description: {machine['description']}")
    if machine["backend"] == "ssh":
        lines.append(
            f"  target: {machine['user'] + '@' if machine['user'] else ''}{machine['host']}:{machine['port']}"
        )
        if machine["identity_file"]:
            lines.append(f"  identity_file: {machine['identity_file']}")
        if machine["workspace"]:
            lines.append(f"  remote_dir: {machine['workspace']}")
    elif machine["backend"] == "serverless":
        lines.append(f"  endpoint: {_serverless_display(machine)}")
        lines.append(
            f"  token: {'configured' if machine.get('token') else 'not set'}"
        )
        lines.append(f"  auth_header: {machine.get('auth_header') or 'Authorization'}")
        if machine.get("auth_scheme"):
            lines.append(f"  auth_scheme: {machine.get('auth_scheme')}")
        if machine["workspace"]:
            lines.append(f"  workspace: {machine['workspace']}")
        for key in ("status_url", "cancel_url", "cleanup_url"):
            lines.append(
                f"  {key}: {'configured' if machine.get(key) else '(same endpoint)'}"
            )
        lines.append(
            f"  poll_interval_seconds: {machine.get('poll_interval_seconds')}"
        )
        lines.append(
            f"  max_wait_seconds: {machine.get('max_wait_seconds') or '(timeout+30)'}"
        )
    else:
        lines.append(f"  image: {machine['image'] or '(sandbox default)'}")
        for key in ("network", "memory", "cpus", "workspace"):
            if machine.get(key):
                lines.append(f"  {key}: {machine[key]}")
    lines.append(f"  timeout_seconds: {machine['timeout_seconds']}")
    return "\n".join(lines)


def machines_doctor_text(config: Optional[Dict[str, Any]], name: str = "") -> str:
    machines = parse_machines(config)
    lines = [
        "GRID remote execution doctor",
        f"  ssh client:    {'available' if ssh_available() else 'NOT FOUND'}",
        f"  docker:        {'available' if docker_available() else 'NOT FOUND'}",
        f"  configured:    {len(machines)} machine(s)",
    ]
    names = [name.strip()] if name.strip() else list(machines)
    for item in names:
        machine = machines.get(item)
        if machine is None:
            lines.append(f"  {item}: not configured")
            continue
        if not machine["valid"]:
            lines.append(f"  {item}: INVALID - " + "; ".join(machine["errors"]))
        elif not machine["enabled"]:
            lines.append(f"  {item}: disabled")
        elif machine["backend"] == "ssh":
            lines.append(
                f"  {item}: ssh {'ready' if ssh_available() else 'missing ssh client'} "
                f"-> {machine['user'] + '@' if machine['user'] else ''}{machine['host']}:{machine['port']}"
            )
        elif machine["backend"] == "serverless":
            allowed = True
            reason = ""
            try:
                from grid_core.security import egress_allowed

                allowed, reason = egress_allowed(str(machine.get("url") or ""), config)
            except Exception:
                allowed, reason = False, "could not check security.network"
            state = "ready" if allowed else "egress blocked"
            suffix = "" if allowed else f" ({reason})"
            lines.append(
                f"  {item}: serverless {state} -> {_serverless_display(machine)}{suffix}"
            )
        else:
            lines.append(
                f"  {item}: docker {'ready' if docker_available() else 'missing docker'} "
                f"image={machine['image'] or '(default)'}"
            )
    return "\n".join(lines)


def docker_command(
    command: str,
    workspace: str,
    policy: Optional[Dict[str, Any]] = None,
) -> List[str]:
    """Build the docker invocation without running it."""
    policy = policy or sandbox_policy()
    image = str(policy.get("image") or "python:3.12-slim")
    network = str(policy.get("network") or "none")
    memory = str(policy.get("memory") or "512m")
    cpus = str(policy.get("cpus") or "1")
    pids = str(policy.get("pids_limit") or "128")
    user = str(policy.get("user") or "").strip()
    mount = os.path.abspath(workspace)

    args = [
        "docker", "run", "--rm",
        "--network", network,
        "--workdir", "/workspace",
        "-v", f"{mount}:/workspace",
        "--memory", memory,
        "--cpus", cpus,
        "--pids-limit", pids,
        "--cap-drop", "ALL",
        "--security-opt", "no-new-privileges",
    ]
    if user:
        args.extend(["--user", user])
    if policy.get("pull"):
        args.extend(["--pull", "missing"])
    args.extend([
        image,
        "sh", "-lc", command,
    ])
    return args


def run_sandboxed(
    command: str,
    workspace: str,
    policy: Optional[Dict[str, Any]] = None,
    timeout: int = 30,
    cancel_token=None,
    config: Optional[Dict[str, Any]] = None,
    machine: str = "",
    transport: Any = None,
) -> str:
    policy = policy or sandbox_policy(config)
    backend = str(policy.get("backend") or "docker").strip().lower()
    mode = str(policy.get("mode") or "").strip().lower()
    target_machine = str(machine or policy.get("machine") or "").strip()
    if backend.startswith("machine:"):
        target_machine = target_machine or backend.split(":", 1)[1].strip()
    elif backend.startswith("ssh:"):
        target_machine = target_machine or backend.split(":", 1)[1].strip()
    elif backend.startswith("serverless:"):
        target_machine = target_machine or backend.split(":", 1)[1].strip()
    elif backend == "ssh":
        pass
    if (
        target_machine
        or backend in ("ssh", "serverless")
        or mode == "serverless"
    ):
        if not target_machine:
            return (
                "Error: remote sandbox backend requires a configured machine "
                "(set security.sandbox.machine, "
                "security.sandbox.backend=serverless:<name>, or use "
                "machines run <name> | <command>)."
            )
        if config is None:
            config = {"security": {"sandbox": policy}}
        entry, error = machine_entry(config, target_machine)
        if entry is None:
            return f"Error: {error}"
        if entry["backend"] == "ssh":
            return run_machine_command(
                config,
                target_machine,
                command,
                timeout=timeout,
                cancel_token=cancel_token,
                workspace=workspace,
            )
        if entry["backend"] == "serverless":
            serverless = get_execution_backend(
                "serverless",
                config=config,
                machine=entry,
                policy=policy,
                transport=transport,
            )
            if serverless is None:
                return "Error: serverless execution backend is not registered."
            effective_timeout = min(
                max(1, int(timeout)),
                max(1, int(entry.get("timeout_seconds") or timeout)),
            )
            result = serverless.run(
                ExecutionJob(
                    command=str(command or ""),
                    workspace=str(workspace or ""),
                    timeout=effective_timeout,
                    kind="shell",
                ),
                cancel_token=cancel_token,
            )
            return result.text()
        policy = docker_machine_policy(entry, policy)
        if policy.get("mode") in ("host", "none", "disabled"):
            policy["mode"] = "docker"
    docker = get_execution_backend(
        "docker",
        config=config if isinstance(config, dict) else {},
        policy=policy,
    )
    if docker is None:
        return "Error: Docker execution backend is not registered."
    result = docker.run(
        ExecutionJob(
            command=str(command or ""),
            workspace=str(workspace or ""),
            timeout=max(1, min(3600, int(timeout))),
            kind="shell",
        ),
        cancel_token=cancel_token,
    )
    return result.text()
