"""Build a clean portable GRID source bundle.

The bundle contains tracked source, core modules, skills, launchers and docs —
never local config, refs, run data or __pycache__. It still requires Python and
the packages in requirements.txt; this is not a standalone executable.
"""

from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path


ROOT = Path(__file__).resolve().parent.parent
TOP_LEVEL = [
    "README.md",
    "LICENSE.md",
    "THIRD_PARTY_NOTICES.md",
    "DESIGN.md",
    "GRID_Tools_Test_Guide.docx",
    "config.example.json",
    "requirements.txt",
    "requirements-standalone.txt",
    "pyproject.toml",
    "setup.py",
    "grid.cmd",
    "grid.sh",
    "install_grid.ps1",
    "install_grid.sh",
    "install_launchers.ps1",
    "install_launchers.sh",
    "uninstall_launchers.ps1",
    "uninstall_launchers.sh",
]
DIRECTORIES = [
    "grid_core",
    "tools",
    "evals",
    "tests",
    "skills",
    "skill_library",
    "third_party",
    "docs",
    "samples",
    "web",
]


def _tracked(rel: str) -> list[str]:
    try:
        result = subprocess.run(
            ["git", "-C", str(ROOT), "ls-files", "--", rel],
            capture_output=True,
            text=True,
            timeout=20,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        result = None
    if result is not None and result.returncode == 0:
        return [line for line in result.stdout.splitlines() if line.strip()]
    fallback = []
    path = ROOT / rel
    if path.is_file():
        return [rel]
    if path.is_dir():
        for item in path.rglob("*"):
            if item.is_file() and "__pycache__" not in item.parts:
                fallback.append(str(item.relative_to(ROOT)).replace("\\", "/"))
    return fallback


def _copy_tracked(rel: str, stage: Path) -> None:
    for entry in _tracked(rel):
        source = ROOT / entry
        if not source.is_file():
            continue
        if "__pycache__" in source.parts or source.suffix == ".pyc":
            continue
        destination = stage / entry
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, destination)


def _version() -> str:
    try:
        for line in (ROOT / "pyproject.toml").read_text(encoding="utf-8").splitlines():
            if line.strip().startswith("version ="):
                return line.split("=", 1)[1].strip().strip('"')
    except OSError:
        pass
    return "dev"


def build_bundle(output: str | None = None, zip_it: bool = True) -> Path:
    version = _version()
    stage = Path(output) if output else ROOT / "dist" / f"GRID-{version}"
    if stage.exists():
        shutil.rmtree(stage)
    stage.mkdir(parents=True, exist_ok=True)

    for rel in TOP_LEVEL:
        _copy_tracked(rel, stage)
    for entry in _tracked("*.py"):
        if "/" in entry or "\\" in entry:
            continue
        _copy_tracked(entry, stage)
    for rel in DIRECTORIES:
        _copy_tracked(rel, stage)

    start = stage / "START_HERE.txt"
    start.write_text(
        "GRID portable bundle\n"
        "===================\n\n"
        "1. Install Python 3.10+ and Ollama (or another supported provider).\n"
        "2. Windows: powershell -ExecutionPolicy Bypass -File .\\install_grid.ps1\n"
        "   Linux/macOS: ./install_grid.sh\n"
        "3. Run: grid\n\n"
        "Local state (config.json, refs/, run/, logs/) is created beside the\n"
        "bundle by the installer and is never shipped in this archive.\n",
        encoding="utf-8",
    )

    if not zip_it:
        return stage
    archive = stage.parent / f"{stage.name}.zip"
    if archive.exists():
        archive.unlink()
    with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED) as zf:
        for item in sorted(stage.rglob("*")):
            if item.is_file():
                zf.write(item, item.relative_to(stage.parent))
    return archive


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Build a portable GRID bundle")
    parser.add_argument("--output", default=None, help="stage directory")
    parser.add_argument("--no-zip", action="store_true")
    args = parser.parse_args(argv)
    result = build_bundle(args.output, zip_it=not args.no_zip)
    print(result)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
