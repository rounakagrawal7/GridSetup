"""Docker-backed shell execution for GRID.

This is an optional containment layer, not a claim that every host is safe.
When ``security.sandbox.mode`` is ``docker``, shell commands run in a disposable
container with a workspace mount, resource limits and (by default) no network.
If Docker is unavailable the tool fails closed instead of silently running on
the host.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import time
from typing import Any, Dict, List, Optional

from grid_core.security import sandbox_policy


def docker_available() -> bool:
    return shutil.which("docker") is not None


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
) -> str:
    policy = policy or sandbox_policy()
    if not docker_available():
        if policy.get("mode") == "auto":
            return (
                "Error: shell sandbox is auto but Docker is not available. "
                "Install Docker, or use the Trusted local preset to run "
                "commands on the host explicitly."
            )
        return (
            "Error: security.sandbox.mode=docker but Docker is not available. "
            "Install Docker or set security.sandbox.mode=host."
        )
    args = docker_command(command, workspace, policy)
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
        return f"Sandbox exit code {process.returncode}:\n{detail}"
    except FileNotFoundError:
        return (
            "Error: Docker CLI not found. Install Docker Desktop or set "
            "security.sandbox.mode=host."
        )
    except Exception as exc:
        return f"Sandbox error: {exc}"
    finally:
        if process is not None and process.poll() is None:
            try:
                process.kill()
            except Exception:
                pass
