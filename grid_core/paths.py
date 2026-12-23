"""Runtime home resolution for clone, editable and wheel installs."""

from __future__ import annotations

import json
import os
import shutil
import sys
import sysconfig
from pathlib import Path


APP_ROOT = Path(__file__).resolve().parent.parent
_DEFAULT_CONFIG = {
    "backend_type": "ollama",
    "base_url": "http://localhost:11434",
    "model": "gemma4:e2b",
    "permissions": {"mode": "ask"},
}


def _looks_like_clone(path: Path) -> bool:
    return (path / "grid_agent.py").exists()


def _bundled_source() -> Path:
    """Locate skills/config shipped in a clone or installed data files."""
    candidates = [
        APP_ROOT,
        Path(sysconfig.get_path("data")) / "share" / "grid",
        Path(sys.prefix) / "share" / "grid",
    ]
    for candidate in candidates:
        if (
            (candidate / "skills").is_dir()
            or (candidate / "third_party").is_dir()
            or (candidate / "config.example.json").is_file()
        ):
            return candidate
    return APP_ROOT


def runtime_home() -> Path:
    override = os.environ.get("GRID_HOME")
    if override:
        return Path(override).expanduser().resolve()
    if _looks_like_clone(APP_ROOT):
        return APP_ROOT
    launch = Path.cwd()
    if _looks_like_clone(launch):
        return launch
    if sys.platform.startswith("win"):
        base = Path(
            os.environ.get("LOCALAPPDATA")
            or (Path.home() / "AppData" / "Local")
        )
        return base / "GRID"
    base = Path(
        os.environ.get("XDG_DATA_HOME")
        or (Path.home() / ".local" / "share")
    )
    return base / "grid"


def user_packages_dir() -> Path:
    """Persistent optional-package directory, kept outside the installer payload."""
    override = os.environ.get("GRID_USER_PACKAGES", "").strip()
    if override:
        return Path(override).expanduser().resolve()
    if sys.platform.startswith("win"):
        base = Path(
            os.environ.get("LOCALAPPDATA")
            or (Path.home() / "AppData" / "Local")
        )
        return base / "GRID" / "user-packages"
    base = Path(
        os.environ.get("XDG_DATA_HOME")
        or (Path.home() / ".local" / "share")
    )
    return base / "grid" / "user-packages"


def ensure_user_packages_on_path() -> Path:
    """Add the persistent user package directory to ``sys.path`` if needed."""
    target = user_packages_dir()
    text = str(target)
    if text not in sys.path:
        sys.path.append(text)
    return target


def _write_default_config(path: Path) -> None:
    if path.exists():
        return
    try:
        path.write_text(
            json.dumps(_DEFAULT_CONFIG, indent=2) + "\n", encoding="utf-8"
        )
    except OSError:
        pass


def prepare_runtime_home() -> Path:
    home = runtime_home()
    try:
        home.mkdir(parents=True, exist_ok=True)
        for name in ("refs", "run", "logs"):
            (home / name).mkdir(exist_ok=True)
    except OSError:
        return home

    config = home / "config.json"
    source_root = _bundled_source()
    example = source_root / "config.example.json"
    if not config.exists():
        if example.exists():
            try:
                shutil.copy2(example, config)
            except OSError:
                _write_default_config(config)
        else:
            _write_default_config(config)

    for name in ("skills", "skill_library", "third_party"):
        source = source_root / name
        destination = home / name
        if source.exists() and not destination.exists():
            try:
                shutil.copytree(source, destination)
            except OSError:
                pass
    design = source_root / "DESIGN.md"
    if design.is_file() and not (home / "DESIGN.md").exists():
        try:
            shutil.copy2(design, home / "DESIGN.md")
        except OSError:
            pass
    return home
