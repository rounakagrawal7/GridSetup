"""Named remote execution tool for GRID (SSH machines + docker profiles).

Machines are declared in ``config.json`` under ``security.machines``. Only
configured names may be targeted; commands run via the local OpenSSH client
with an argv-based subprocess (no local shell) or through GRID's Docker sandbox.
This tool is classified as dangerous and requires approval in permission mode.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path
from typing import Optional

from grid_core.config import load_config
from grid_core.sandbox import (
    machine_entry,
    machine_info_text,
    machines_doctor_text,
    machines_text,
    parse_machines,
    run_machine_command,
    run_sandboxed,
    sandbox_policy,
)

HELP_TEXT = """GRID named machines (SSH / Docker / serverless HTTP profiles)

Usage:
  machines list                     List configured machines (security.machines)
  machines info <name>              Show one machine's settings/status
  machines doctor [name]            Check ssh/docker/serverless availability and config
  machines run <name> | <command>   Run a command on a named machine (approval required)
  machines sandbox                  Show the default sandbox backend/machine
  machines help                     Show this help

Config example (config.json):
  "security": {
    "machines": {
      "home-server": {
        "backend": "ssh",
        "host": "192.168.1.50",
        "port": 22,
        "user": "me",
        "identity_file": "C:\\\\Users\\\\me\\\\.ssh\\\\id_ed25519",
        "workspace": "/home/me/project",
        "description": "Home lab"
      },
      "docker-profile": {
        "backend": "docker",
        "image": "python:3.12-slim",
        "network": "none",
        "workspace": "C:\\\\work"
      },
      "cloud-sandbox": {
        "backend": "serverless",
        "url": "https://sandbox.example/run",
        "token": "...",
        "workspace": "project",
        "timeout_seconds": 120
      }
    },
    "sandbox": {"mode": "auto", "backend": "docker", "machine": ""}
  }

Notes:
  - Only machines named in security.machines can be targeted; arbitrary hosts
    cannot be passed to this tool.
  - SSH uses BatchMode=yes, ConnectTimeout=10 and StrictHostKeyChecking=accept-new.
  - Serverless endpoints require https (or http on loopback), a bearer token for
    non-loopback hosts, and must be allowed by security.network; GRID never
    provisions or auto-deploys the remote function.
  - Run commands through GRID's approval gate; outputs are returned locally.
"""


def _workspace() -> str:
    mod = sys.modules.get("grid_tools")
    tools = getattr(mod, "Tools", None)
    if tools is not None and getattr(tools, "workspace", None):
        return str(tools.workspace)
    return ""


def machines_main(input_str: str = "") -> str:
    """GRID tool entrypoint for named remote execution targets."""
    raw = str(input_str or "").strip()
    if not raw or raw.lower() in ("help", "--help", "-h", "?"):
        return HELP_TEXT
    parts = raw.split(maxsplit=1)
    command = parts[0].lower()
    rest = parts[1].strip() if len(parts) > 1 else ""
    try:
        config = load_config() or {}
    except Exception as exc:
        return f"Could not load GRID config: {exc}"

    if command in ("list", "status", "ls"):
        return machines_text(config)
    if command == "info":
        if not rest:
            return "Usage: machines info <name>"
        return machine_info_text(config, rest.split()[0])
    if command == "doctor":
        return machines_doctor_text(config, rest.split()[0] if rest else "")
    if command == "sandbox":
        policy = sandbox_policy(config)
        machine = str(policy.get("machine") or "")
        return (
            f"Sandbox: mode={policy.get('mode')} backend={policy.get('backend')} "
            f"image={policy.get('image')} network={policy.get('network')} "
            f"machine={machine or '(none)'}"
        )
    if command == "run":
        if "|" not in rest:
            return "Usage: machines run <name> | <command>"
        name, remote_command = rest.split("|", 1)
        name = name.strip()
        remote_command = remote_command.strip()
        if not name or not remote_command:
            return "Usage: machines run <name> | <command>"
        entry, error = machine_entry(config, name)
        if entry is None:
            return f"Error: {error}"
        if entry["backend"] == "ssh":
            return run_machine_command(config, name, remote_command)
        machine_policy = dict(sandbox_policy(config))
        machine_policy["mode"] = (
            "serverless" if entry["backend"] == "serverless" else "docker"
        )
        machine_policy["backend"] = (
            "serverless" if entry["backend"] == "serverless" else "docker"
        )
        return run_sandboxed(
            remote_command,
            _workspace() or str(Path.cwd()),
            machine_policy,
            timeout=int(entry.get("timeout_seconds") or 120),
            config=config,
            machine=name,
        )
    return f"Unknown machines command '{parts[0]}'. Use `machines help`."


if __name__ == "__main__":  # pragma: no cover - manual helper
    print(machines_main(" ".join(sys.argv[1:]) or "help"))
