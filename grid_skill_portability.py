"""Import and export portable Agent Skills for GRID.

GRID already reads the Agent Skills `SKILL.md` format from `skills/`,
`skill_library/` and `skill_library/external/`. This module adds the missing
filesystem bridge: validate a package, copy it into the external root, and
export a procedure without its GRID-only manifest.
"""

from __future__ import annotations

import re
import shutil
from pathlib import Path
from typing import Any, Dict, List, Optional, Set

from grid_skilldocs import BASE_DIR, SkillDoc, SkillDocManager

AGENT_NAME_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
EXTERNAL_ROOT = BASE_DIR / "skill_library" / "external"
MAX_PACKAGE_FILES = 500
MAX_PACKAGE_BYTES = 5_000_000
SKIP_NAMES = {"__pycache__", ".git", ".DS_Store", "Thumbs.db"}


class SkillPortabilityError(ValueError):
    pass


def is_agent_skill_name(name: str) -> bool:
    return bool(AGENT_NAME_RE.fullmatch(str(name or "")))


def _package_files(root: Path) -> List[Path]:
    if not root.is_dir():
        raise SkillPortabilityError(f"not a skill folder: {root}")
    files: List[Path] = []
    for path in root.rglob("*"):
        if path.is_symlink():
            raise SkillPortabilityError("skill packages cannot contain symlinks")
        if path.is_dir():
            continue
        if not path.is_file():
            continue
        files.append(path)
    return files


def validate_agent_skill(
    path: Path,
    require_agent_name: bool = True,
) -> SkillDoc:
    """Validate one skill folder using GRID's existing SKILL.md parser."""
    path = Path(path)
    if path.name.lower() == "skill.md":
        path = path.parent
    skill_file = path / "SKILL.md"
    if not skill_file.is_file():
        raise SkillPortabilityError(f"missing {skill_file}")

    manager = SkillDocManager([path.parent])
    doc = manager.skills.get(path.name)
    if doc is None:
        raise SkillPortabilityError("skill was not discovered")
    if doc.error:
        raise SkillPortabilityError(doc.error)
    if require_agent_name and not is_agent_skill_name(doc.name):
        raise SkillPortabilityError(
            "Agent Skills names must be lowercase words separated by hyphens"
        )

    files = _package_files(path)
    if len(files) > MAX_PACKAGE_FILES:
        raise SkillPortabilityError(
            f"skill package has too many files ({len(files)})"
        )
    total = sum(item.stat().st_size for item in files)
    if total > MAX_PACKAGE_BYTES:
        raise SkillPortabilityError(
            f"skill package is too large ({total} bytes)"
        )
    return doc


def _copy_package(
    source: Path,
    destination: Path,
    skip_names: Optional[Set[str]] = None,
) -> None:
    skip = set(skip_names or set()) | SKIP_NAMES
    _package_files(source)
    destination.parent.mkdir(parents=True, exist_ok=True)
    if destination.exists():
        raise SkillPortabilityError(f"destination already exists: {destination}")
    shutil.copytree(
        source,
        destination,
        ignore=shutil.ignore_patterns(*sorted(skip)),
    )


def import_skill(
    source: Path,
    dest_root: Optional[Path] = None,
    force: bool = False,
) -> Dict[str, Any]:
    """Copy a validated Agent Skill into the local external skill root.

    This is an explicit human import, not a DNA adoption. The skill is
    available to the local GRID instance after the skill manager refreshes or
    the host restarts.
    """
    source = Path(source).expanduser().resolve()
    if source.name.lower() == "skill.md":
        source = source.parent
    doc = validate_agent_skill(source, require_agent_name=True)
    name = doc.name
    dest_root = Path(dest_root or EXTERNAL_ROOT).expanduser().resolve()
    destination = dest_root / name

    if dest_root == EXTERNAL_ROOT.resolve():
        existing = SkillDocManager().skills.get(name)
        if existing is not None and existing.source == "user":
            raise SkillPortabilityError(
                f"a user/DNA skill named '{name}' already exists; "
                "the imported copy would be shadowed"
            )

    if destination == source:
        raise SkillPortabilityError("skill is already in the external root")
    if destination.exists() and not force:
        raise SkillPortabilityError(
            f"skill '{name}' is already imported; pass --force to replace it"
        )
    if destination.exists():
        shutil.rmtree(destination)

    _copy_package(source, destination)
    copied = validate_agent_skill(destination, require_agent_name=True)
    return {
        "ok": True,
        "name": name,
        "source": str(source),
        "path": str(destination),
        "description": copied.description,
        "license": copied.license,
    }


def export_skill(
    name: str,
    dest_root: Path,
    include_manifest: bool = False,
    roots: Optional[List[Path]] = None,
) -> Dict[str, Any]:
    """Copy one discovered skill into a destination as a portable package."""
    manager = SkillDocManager(roots) if roots else SkillDocManager()
    doc = manager.skills.get(str(name or "").strip())
    if doc is None:
        raise SkillPortabilityError(f"skill '{name}' not found")
    if doc.error:
        raise SkillPortabilityError(f"skill '{name}' is invalid: {doc.error}")

    dest_root = Path(dest_root).expanduser().resolve()
    destination = dest_root / doc.name
    if destination.exists():
        raise SkillPortabilityError(f"destination already exists: {destination}")

    skip: Set[str] = set() if include_manifest else {"manifest.json"}
    _copy_package(doc.root, destination, skip)
    exported = validate_agent_skill(destination, require_agent_name=False)
    tool_path = doc.root.parent / f"{doc.name}.py"
    return {
        "ok": True,
        "name": doc.name,
        "source": doc.source,
        "path": str(destination),
        "agent_compatible_name": is_agent_skill_name(doc.name),
        "tool_outside_package": bool(
            doc.root.parent.name == "skills" and tool_path.is_file()
        ),
        "description": exported.description,
    }


def export_skill_bundle(
    names: Optional[List[str]],
    dest_root: Path,
    include_manifest: bool = False,
    roots: Optional[List[Path]] = None,
) -> Dict[str, Any]:
    """Export one or more skills into a portable ``skills/<name>/`` layout."""
    manager = SkillDocManager(roots) if roots else SkillDocManager()
    requested = [str(name or "").strip() for name in (names or []) if str(name or "").strip()]
    if requested:
        selected = []
        seen = set()
        for name in requested:
            doc = manager.skills.get(name)
            if doc is None:
                raise SkillPortabilityError(f"skill '{name}' not found")
            if doc.error:
                raise SkillPortabilityError(f"skill '{name}' is invalid: {doc.error}")
            if doc.name in seen:
                continue
            seen.add(doc.name)
            selected.append(doc)
    else:
        selected = sorted(manager.valid(), key=lambda item: item.name)
    if not selected:
        raise SkillPortabilityError("no valid skills to export")
    destination_root = Path(dest_root).expanduser().resolve()
    if destination_root.exists() and any(destination_root.iterdir()):
        raise SkillPortabilityError(
            f"destination already exists and is not empty: {destination_root}"
        )
    destination_root.mkdir(parents=True, exist_ok=True)
    exported: List[Dict[str, Any]] = []
    skip: Set[str] = set() if include_manifest else {"manifest.json"}
    for doc in selected:
        destination = destination_root / "skills" / doc.name
        if destination.exists():
            raise SkillPortabilityError(f"destination already exists: {destination}")
        _copy_package(doc.root, destination, skip)
        _copy_package_license_notice(doc.root, destination)
        exported.append(
            {
                "name": doc.name,
                "source": doc.source,
                "path": str(destination),
                "agent_compatible_name": is_agent_skill_name(doc.name),
            }
        )
    return {
        "ok": True,
        "destination": str(destination_root),
        "count": len(exported),
        "skills": exported,
        "layout": "Agent Skills (skills/<name>/SKILL.md)",
    }


def _copy_package_license_notice(source: Path, destination: Path) -> None:
    for pattern in ("LICENSE*", "NOTICE*", "COPYING*"):
        for candidate in sorted(source.glob(pattern)):
            if not candidate.is_file() or candidate.is_symlink():
                continue
            target = destination / candidate.name
            if target.exists():
                continue
            try:
                shutil.copy2(candidate, target)
            except OSError:
                continue
