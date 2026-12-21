"""Linux Landlock detection/doctor helpers for GRID.

Landlock is a Linux kernel LSM that lets unprivileged processes restrict their
own filesystem access. GRID reports whether the kernel exposes it and whether
enforcement was requested; the Docker sandbox remains the fail-closed default
for shell commands. Non-Linux platforms report unsupported cleanly.
"""

from __future__ import annotations

import ctypes
import errno
import os
import platform
import sys
from pathlib import Path
from typing import Any, Dict


LANDLOCK_CREATE_RULESET_VERSION = 1
# Landlock syscalls share number 444 across x86_64, arm64 and riscv64.
LANDLOCK_CREATE_RULESET_SYSCALL = 444


def _read_lsm_list() -> str:
    for path in (
        "/sys/kernel/security/lsm",
        "/sys/kernel/security/landlock",
    ):
        try:
            candidate = Path(path)
            if candidate.is_file():
                return candidate.read_text(encoding="utf-8", errors="replace").strip()
        except OSError:
            continue
    return ""


def _detect_abi() -> tuple:
    """Return (abi_version or None, reason)."""
    try:
        libc = ctypes.CDLL(None, use_errno=True)
    except Exception as exc:
        return None, f"libc unavailable: {exc}"
    try:
        ctypes.set_errno(0)
        result = int(
            libc.syscall(
                ctypes.c_long(LANDLOCK_CREATE_RULESET_SYSCALL),
                ctypes.c_void_p(0),
                ctypes.c_size_t(0),
                ctypes.c_uint32(LANDLOCK_CREATE_RULESET_VERSION),
            )
        )
    except Exception as exc:
        return None, f"Landlock syscall failed: {exc}"
    if result >= 1:
        return result, ""
    err = ctypes.get_errno()
    if err == errno.ENOSYS:
        return None, "kernel has no Landlock syscall (ENOSYS)"
    if err == errno.EOPNOTSUPP:
        return None, "Landlock is disabled or unsupported by this kernel (EOPNOTSUPP)"
    if err == errno.EPERM:
        return None, "Landlock syscall blocked by permissions/seccomp (EPERM)"
    if err == errno.EINVAL:
        return None, "Landlock ABI version query returned EINVAL"
    return None, f"Landlock syscall unavailable (errno {err})"


def landlock_status(config: Dict[str, Any] | None = None) -> Dict[str, Any]:
    """Inspect Landlock availability and optional enforcement configuration."""
    cfg = config if isinstance(config, dict) else {}
    security = cfg.get("security") if isinstance(cfg.get("security"), dict) else {}
    ll_cfg = security.get("landlock") if isinstance(security.get("landlock"), dict) else {}
    enforce_requested = bool(ll_cfg.get("enforce", False))
    is_linux = sys.platform.startswith("linux")
    status: Dict[str, Any] = {
        "platform": sys.platform,
        "linux": is_linux,
        "kernel": platform.release() if is_linux else "",
        "lsm_active": None,
        "abi_version": None,
        "supported": False,
        "available": False,
        "enforce_requested": enforce_requested,
        "enforced": False,
        "reason": "",
        "notes": [],
    }
    if not is_linux:
        status["reason"] = "Landlock is only available on Linux; Docker sandbox remains the default where available."
        return status
    lsm_text = _read_lsm_list()
    if lsm_text:
        entries = [
            item.strip().lower()
            for item in lsm_text.replace("\n", ",").split(",")
            if item.strip()
        ]
        status["lsm_active"] = "landlock" in entries
    abi, reason = _detect_abi()
    if abi is not None:
        status["abi_version"] = abi
        status["supported"] = True
        status["available"] = True
        status["notes"].append(
            f"Landlock ABI v{abi} detected; optional enforcement is available on this kernel."
        )
        if status["lsm_active"] is False:
            status["notes"].append(
                "Syscall probe succeeded but /sys/kernel/security/lsm did not list landlock."
            )
        if enforce_requested:
            # GRID reports the request; it does not silently claim a shell process
            # was Landlock-restricted when the Docker backend is in use.
            status["enforced"] = False
            status["notes"].append(
                "security.landlock.enforce=true requested; shell commands still use the "
                "configured sandbox backend (Docker fail-closed by default). This doctor "
                "confirms kernel support; use a Landlock-aware runner to apply it."
            )
    else:
        status["reason"] = reason or "Landlock unavailable"
        status["notes"].append(status["reason"])
    return status


class LandlockError(RuntimeError):
    """Raised when optional Landlock enforcement cannot be applied."""


# Filesystem access bits from the Landlock UAPI.
_LL_WRITE_FILE = 1 << 1
_LL_REMOVE_DIR = 1 << 4
_LL_REMOVE_FILE = 1 << 5
_LL_MAKE_CHAR = 1 << 6
_LL_MAKE_DIR = 1 << 7
_LL_MAKE_REG = 1 << 8
_LL_MAKE_SOCK = 1 << 9
_LL_MAKE_FIFO = 1 << 10
_LL_MAKE_BLOCK = 1 << 11
_LL_MAKE_SYM = 1 << 12
_LL_REFER = 1 << 13
_LL_TRUNCATE = 1 << 14
_PR_SET_NO_NEW_PRIVS = 38


def build_landlock_preexec(
    workspace: str,
    extra_write_paths: tuple | list | None = None,
):
    """Return a subprocess ``preexec_fn`` restricting filesystem writes.

    Only filesystem modification rights are handled (writes, creates, deletes,
    rename/truncate); reads remain available. Allowed write roots are the
    workspace, the system temp directory, and any explicit extra paths. On
    unsupported platforms/kernels this fails closed with ``LandlockError``.
    """
    if not sys.platform.startswith("linux"):
        raise LandlockError("Landlock enforcement is only available on Linux")
    status = landlock_status()
    if not status.get("available"):
        raise LandlockError(
            "Landlock enforcement unavailable: "
            + str(status.get("reason") or "unknown reason")
        )
    try:
        abi = int(status.get("abi_version") or 1)
    except (TypeError, ValueError):
        abi = 1
    handled = (
        _LL_WRITE_FILE
        | _LL_REMOVE_DIR
        | _LL_REMOVE_FILE
        | _LL_MAKE_CHAR
        | _LL_MAKE_DIR
        | _LL_MAKE_REG
        | _LL_MAKE_SOCK
        | _LL_MAKE_FIFO
        | _LL_MAKE_BLOCK
        | _LL_MAKE_SYM
    )
    if abi >= 2:
        handled |= _LL_REFER
    if abi >= 3:
        handled |= _LL_TRUNCATE
    writable = []
    candidates = [str(workspace or os.getcwd())]
    candidates.extend(str(item) for item in (extra_write_paths or []))
    candidates.extend(["/tmp", "/var/tmp"])
    import tempfile

    candidates.append(tempfile.gettempdir())
    for candidate in candidates:
        try:
            path = os.path.realpath(os.path.expanduser(candidate))
        except OSError:
            continue
        if path and os.path.isdir(path) and path not in writable:
            writable.append(path)

    class _RulesetAttr(ctypes.Structure):
        _fields_ = [("handled_access_fs", ctypes.c_uint64)]

    class _PathBeneathAttr(ctypes.Structure):
        _pack_ = 1
        _fields_ = [
            ("allowed_access", ctypes.c_uint64),
            ("parent_fd", ctypes.c_int32),
        ]

    def _preexec() -> None:
        libc = ctypes.CDLL(None, use_errno=True)
        libc.syscall.restype = ctypes.c_long
        ruleset_attr = _RulesetAttr(handled)
        ruleset_fd = int(
            libc.syscall(
                ctypes.c_long(LANDLOCK_CREATE_RULESET_SYSCALL),
                ctypes.byref(ruleset_attr),
                ctypes.c_size_t(ctypes.sizeof(ruleset_attr)),
                ctypes.c_uint32(0),
            )
        )
        if ruleset_fd < 0:
            raise OSError(
                ctypes.get_errno(), "landlock_create_ruleset failed"
            )
        try:
            for directory in writable:
                try:
                    dir_fd = os.open(
                        directory,
                        os.O_RDONLY
                        | getattr(os, "O_DIRECTORY", 0)
                        | getattr(os, "O_CLOEXEC", 0),
                    )
                except OSError:
                    continue
                try:
                    path_attr = _PathBeneathAttr(handled, dir_fd)
                    rc = int(
                        libc.syscall(
                            ctypes.c_long(445),
                            ctypes.c_int(ruleset_fd),
                            ctypes.byref(path_attr),
                            ctypes.c_uint32(0),
                        )
                    )
                    if rc != 0:
                        raise OSError(
                            ctypes.get_errno(),
                            f"landlock_add_rule failed for {directory}",
                        )
                finally:
                    os.close(dir_fd)
            if int(libc.prctl(_PR_SET_NO_NEW_PRIVS, 1, 0, 0, 0)) != 0:
                raise OSError(ctypes.get_errno(), "prctl PR_SET_NO_NEW_PRIVS failed")
            rc = int(
                libc.syscall(
                    ctypes.c_long(446),
                    ctypes.c_int(ruleset_fd),
                    ctypes.c_uint32(0),
                )
            )
            if rc != 0:
                raise OSError(ctypes.get_errno(), "landlock_restrict_self failed")
        finally:
            os.close(ruleset_fd)

    return _preexec
