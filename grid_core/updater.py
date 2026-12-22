"""Local-first update checks for GRID.

The updater only talks to the configured GitHub Releases API (or a URL passed
in by a test). It never sends telemetry, never auto-installs silently, and
never accepts an arbitrary download URL from a client: the host downloads an
asset advertised by the latest release and verifies its SHA-256 digest when
GitHub publishes one.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Callable, Dict, Optional, Tuple
from urllib.parse import urlparse

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_REPO = "rounakagrawal7/GridSetup"
DEFAULT_API_URL = "https://api.github.com/repos/{repo}/releases/latest"
MAX_DOWNLOAD_BYTES = 600 * 1024 * 1024
_VERSION_RE = re.compile(r"^[vV]?(\d+(?:\.\d+){0,3})(?:[-+].*)?$")
_DIGEST_RE = re.compile(r"^sha256:([0-9a-fA-F]{64})$")
_ALLOWED_RELEASE_HOSTS = {
    "github.com",
    "api.github.com",
    "objects.githubusercontent.com",
    "release-assets.githubusercontent.com",
}


class UpdateError(RuntimeError):
    """Raised when an update check or download fails."""


def current_version() -> str:
    override = os.environ.get("GRID_VERSION", "").strip()
    if override:
        return override.lstrip("vV")
    # Installed standalone builds ship a VERSION file written by the installer
    # builder; source checkouts fall back to pyproject.toml.
    for candidate in (ROOT / "VERSION", ROOT / "grid_core" / "VERSION"):
        try:
            value = candidate.read_text(encoding="utf-8").strip()
            if value:
                return value.lstrip("vV")
        except OSError:
            continue
    try:
        for line in (ROOT / "pyproject.toml").read_text(encoding="utf-8").splitlines():
            if line.strip().startswith("version ="):
                value = line.split("=", 1)[1].strip().strip("\"'")
                if value:
                    return value.lstrip("vV")
    except OSError:
        pass
    return "0.0.0"


def normalize_version(value: str) -> str:
    text = str(value or "").strip()
    match = _VERSION_RE.match(text)
    return match.group(1) if match else text.lstrip("vV")


def version_key(value: str) -> Tuple[int, ...]:
    clean = normalize_version(value)
    parts = [int(piece) for piece in clean.split(".") if piece.isdigit()]
    while len(parts) < 4:
        parts.append(0)
    return tuple(parts[:4])


def _prerelease(value: str) -> str:
    text = str(value or "").strip().lstrip("vV")
    match = re.match(
        r"^\d+(?:\.\d+){0,3}(?:-([^+]*))?(?:\+.*)?$", text
    )
    return (match.group(1) or "") if match else ""


def is_newer(candidate: str, current: str) -> bool:
    if not normalize_version(candidate) or not normalize_version(current):
        return False
    candidate_key = version_key(candidate)
    current_key = version_key(current)
    if candidate_key != current_key:
        return candidate_key > current_key
    candidate_pre = _prerelease(candidate)
    current_pre = _prerelease(current)
    if candidate_pre == current_pre:
        return False
    if not candidate_pre:
        return True
    if not current_pre:
        return False
    return candidate_pre.lower() < current_pre.lower()


def _http_get_bytes(url: str, timeout: float = 8.0) -> bytes:
    request = urllib.request.Request(
        url,
        headers={
            "Accept": "application/vnd.github+json",
            "User-Agent": f"GRID/{current_version()}",
        },
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return response.read()
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            raise UpdateError("no published release found") from exc
        raise UpdateError(f"update server returned HTTP {exc.code}") from exc
    except Exception as exc:
        raise UpdateError(f"could not reach update server: {exc}") from exc


def _asset_digest(asset: Dict[str, Any]) -> str:
    digest = str(asset.get("digest") or "").strip().lower()
    match = _DIGEST_RE.match(digest)
    if match:
        return match.group(1)
    return ""


def _pick_installer_asset(assets: list) -> Optional[Dict[str, Any]]:
    candidates = [asset for asset in assets if isinstance(asset, dict)]
    for asset in candidates:
        name = str(asset.get("name") or "").lower()
        if name.startswith("grid-setup") and name.endswith(".exe"):
            return asset
    for asset in candidates:
        name = str(asset.get("name") or "").lower()
        if name.endswith(".exe") and "setup" in name:
            return asset
    for asset in candidates:
        name = str(asset.get("name") or "").lower()
        if name.endswith(".msi") or name.endswith(".zip"):
            return asset
    return None


def check_for_update(
    current: Optional[str] = None,
    repo: str = DEFAULT_REPO,
    api_url: Optional[str] = None,
    timeout: float = 8.0,
    fetcher: Optional[Callable[[str, float], bytes]] = None,
) -> Dict[str, Any]:
    """Return update status without modifying anything on disk."""
    current_clean = normalize_version(current or current_version())
    url = api_url or DEFAULT_API_URL.format(repo=repo)
    fetch = fetcher or _http_get_bytes
    try:
        raw = fetch(url, timeout)
        payload = json.loads(raw.decode("utf-8") if isinstance(raw, (bytes, bytearray)) else str(raw))
    except UpdateError as exc:
        return {
            "ok": False,
            "current": current_clean,
            "latest": "",
            "update_available": False,
            "error": str(exc),
        }
    except Exception as exc:
        return {
            "ok": False,
            "current": current_clean,
            "latest": "",
            "update_available": False,
            "error": f"invalid update metadata: {exc}",
        }
    if not isinstance(payload, dict):
        return {
            "ok": False,
            "current": current_clean,
            "latest": "",
            "update_available": False,
            "error": "invalid update metadata",
        }
    tag = str(payload.get("tag_name") or payload.get("name") or "").strip()
    latest = normalize_version(tag)
    if not latest:
        return {
            "ok": False,
            "current": current_clean,
            "latest": "",
            "update_available": False,
            "error": "release metadata did not include a tag_name",
        }
    assets = []
    for asset in payload.get("assets") or []:
        if not isinstance(asset, dict):
            continue
        name = str(asset.get("name") or "").strip()
        download_url = str(
            asset.get("browser_download_url") or asset.get("url") or ""
        ).strip()
        if not name or not download_url:
            continue
        assets.append(
            {
                "name": name,
                "size": int(asset.get("size") or 0),
                "url": download_url,
                "digest": _asset_digest(asset),
            }
        )
    installer = _pick_installer_asset(assets)
    return {
        "ok": True,
        "current": current_clean,
        "latest": latest,
        "tag": tag,
        "update_available": is_newer(latest, current_clean),
        "url": str(payload.get("html_url") or ""),
        "notes": str(payload.get("body") or "")[:4000],
        "published_at": str(payload.get("published_at") or ""),
        "asset": installer,
        "assets": assets[:12],
        "error": "",
    }


def _safe_filename(name: str) -> str:
    base = Path(str(name or "")).name
    cleaned = re.sub(r"[^A-Za-z0-9._-]+", "-", base).strip(".-")
    if not cleaned or cleaned in {".", ".."}:
        raise UpdateError("invalid update filename")
    return cleaned[:120]


def _allowed_download_url(url: str) -> bool:
    parsed = urlparse(str(url or ""))
    if parsed.scheme not in ("https", "http"):
        return False
    host = (parsed.hostname or "").lower()
    if host in _ALLOWED_RELEASE_HOSTS:
        return True
    # Allow local test servers only in explicit test/dry environments.
    if os.environ.get("GRID_UPDATER_ALLOW_LOCAL", "").strip() == "1" and host in (
        "127.0.0.1",
        "localhost",
    ):
        return True
    return False


def download_update(
    asset: Dict[str, Any],
    updates_dir: Path,
    timeout: float = 30.0,
    opener: Optional[Callable[[str, float], Any]] = None,
    filename: Optional[str] = None,
) -> Dict[str, Any]:
    """Download one release asset into updates_dir, verifying its digest."""
    if not isinstance(asset, dict):
        raise UpdateError("update asset metadata is required")
    url = str(asset.get("url") or asset.get("browser_download_url") or "").strip()
    if not url:
        raise UpdateError("update asset has no download URL")
    if not _allowed_download_url(url):
        raise UpdateError("update asset URL is not an allowed release host")
    name = _safe_filename(filename or str(asset.get("name") or ""))
    expected_digest = str(asset.get("digest") or "").strip().lower()
    match = _DIGEST_RE.match(expected_digest)
    expected_sha = match.group(1) if match else ""
    updates_dir = Path(updates_dir)
    updates_dir.mkdir(parents=True, exist_ok=True)
    destination = updates_dir / name
    partial = updates_dir / (name + ".part")
    digest = hashlib.sha256()
    size = 0
    request = urllib.request.Request(
        url,
        headers={"User-Agent": f"GRID/{current_version()}"},
    )
    try:
        if opener is not None:
            stream = opener(url, timeout)
        else:
            stream = urllib.request.urlopen(request, timeout=timeout)
        with stream:
            with open(partial, "wb") as out:
                while True:
                    chunk = stream.read(1024 * 1024)
                    if not chunk:
                        break
                    size += len(chunk)
                    if size > MAX_DOWNLOAD_BYTES:
                        raise UpdateError("update asset exceeds the size limit")
                    digest.update(chunk)
                    out.write(chunk)
        if expected_sha and digest.hexdigest().lower() != expected_sha:
            raise UpdateError("update asset checksum mismatch")
        partial.replace(destination)
    except UpdateError:
        try:
            partial.unlink(missing_ok=True)
        except OSError:
            pass
        raise
    except Exception as exc:
        try:
            partial.unlink(missing_ok=True)
        except OSError:
            pass
        raise UpdateError(f"update download failed: {exc}") from exc
    return {
        "ok": True,
        "name": name,
        "path": str(destination),
        "size": size,
        "sha256": digest.hexdigest(),
        "digest_verified": bool(expected_sha),
    }


def _validate_installer_path(path: Path) -> Path:
    target = Path(path)
    if not target.is_file():
        raise UpdateError("downloaded installer not found")
    if target.suffix.lower() not in {".exe", ".msi", ".cmd", ".bat"}:
        raise UpdateError("downloaded file is not a runnable installer")
    return target


def schedule_update_install(
    installer: Path,
    root: Optional[Path] = None,
    version: str = "",
    host_pid: Optional[int] = None,
    install_dir: Optional[Path] = None,
    **helper_options: Any,
) -> Dict[str, Any]:
    """Write an update request and launch a detached stop/exit/install helper."""
    from grid_core import update_helper
    from grid_core.paths import runtime_home

    target = _validate_installer_path(installer).resolve()
    base = Path(root).resolve() if root else Path(runtime_home()).resolve()
    try:
        request = update_helper.write_update_request(
            base,
            target,
            version=version,
            host_pid=host_pid,
            install_dir=install_dir,
            **helper_options,
        )
    except (OSError, ValueError) as exc:
        raise UpdateError(f"could not prepare update request: {exc}") from exc
    request_file = update_helper.update_request_path(base)
    try:
        helper_pid = update_helper.launch_update_helper(request_file, base)
    except Exception as exc:
        try:
            request_file.unlink(missing_ok=True)
        except OSError:
            pass
        raise UpdateError(f"could not start update helper: {exc}") from exc
    return {
        **request,
        "helper_pid": helper_pid,
        "request_file": str(request_file),
    }


def launch_installer(path: Path) -> str:
    """Start a downloaded installer for the current user (interactive)."""
    target = _validate_installer_path(path)
    try:
        if os.name == "nt":
            os.startfile(str(target))  # type: ignore[attr-defined]
        else:
            opener = shutil.which("xdg-open") or shutil.which("open")
            if not opener:
                raise UpdateError("no application launcher available")
            import subprocess

            subprocess.Popen([opener, str(target)])
    except UpdateError:
        raise
    except Exception as exc:
        raise UpdateError(f"could not start installer: {exc}") from exc
    return str(target)
