"""Runtime dependency installation for optional GRID features."""

from __future__ import annotations

import subprocess
import sys


def pip_install(pip_name: str, console=None, executable=None) -> bool:
    """Install a package at runtime, reporting progress through ``console``."""
    printer = console
    executable = executable or sys.executable

    def _print(message, style=None):
        if printer is not None:
            printer.print(message)
        else:
            print(message)

    try:
        _print(f"  [yellow]-> Installing [bold]{pip_name}[/bold]...[/yellow]")
        result = subprocess.run(
            [executable, "-m", "pip", "install", pip_name],
            capture_output=True,
            text=True,
            timeout=120,
        )
        if result.returncode == 0:
            _print(f"  [green][+] [bold]{pip_name}[/bold] installed[/green]")
            return True
        _print(f"  [red][x] Failed to install {pip_name}[/red]")
        for line in result.stderr.strip().splitlines()[-3:]:
            _print(f"    [dim red]{line}[/dim red]")
        return False
    except subprocess.TimeoutExpired:
        _print(f"  [red][x] Installation of {pip_name} timed out[/red]")
        return False
    except Exception as exc:
        _print(f"  [red][x] Error installing {pip_name}: {exc}[/red]")
        return False
