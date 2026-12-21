"""Setuptools hook for data files that must ship inside the wheel.

Code lives in pyproject.toml; this file only adds the bundled skills,
third-party engines/registries and config example under ``share/grid`` so a
wheel run can bootstrap a runtime home without a clone.
"""

from pathlib import Path
import subprocess

from setuptools import setup


ROOT = Path(__file__).resolve().parent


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
                fallback.append(
                    str(item.relative_to(ROOT)).replace("\\", "/")
                )
    return fallback


def _data_files():
    groups = {}

    def add(source: str, destination: str) -> None:
        groups.setdefault(destination, []).append(source)

    for base_name in ("skills", "skill_library", "third_party"):
        for entry in _tracked(base_name):
            path = Path(entry)
            destination = "share/grid"
            if path.parent != Path("."):
                destination = str(
                    Path("share/grid") / path.parent
                ).replace("\\", "/")
            add(entry, destination)

    for entry in _tracked("config.example.json"):
        add(entry, "share/grid")
    for entry in _tracked("DESIGN.md"):
        add(entry, "share/grid")
    for entry in _tracked("web/dist"):
        path = Path(entry)
        destination = "share/grid"
        if path.parent != Path("."):
            destination = str(
                Path("share/grid") / path.parent
            ).replace("\\", "/")
        add(entry, destination)
    return sorted(groups.items())


if __name__ == "__main__":
    setup(data_files=_data_files())
