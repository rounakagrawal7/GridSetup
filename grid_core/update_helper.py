"""Detached helper that safely hands a GRID update to the Windows installer.

The host writes ``run/update_request.json`` and launches this module in a
detached process. The helper waits for the HTTP response to flush, waits for
the host and GRID Desktop processes to exit, retries until files are unlocked,
and only then launches the installer. The installer itself is also
transactional with retries and rollback, so an interrupted update never leaves
a half-written installation.

The helper intentionally depends only on the standard library so it can run
while the host is shutting down.
"""

from __future__ import annotations

import argparse
import ctypes
import errno
import json
import os
import shutil
import signal
import subprocess
import sys
import time
import uuid
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from grid_core.errors import note_swallowed

REQUEST_REL = Path("run") / "update_request.json"
STATUS_REL = Path("run") / "update_status.json"
LOG_REL = Path("run") / "update_helper.log"
RUNNABLE_SUFFIXES = {".exe", ".msi", ".cmd", ".bat"}


def update_request_path(root: Path) -> Path:
    return Path(root) / REQUEST_REL


def update_status_path(root: Path) -> Path:
    return Path(root) / STATUS_REL


def update_log_path(root: Path) -> Path:
    return Path(root) / LOG_REL


def _log(root: Path, message: str) -> None:
    try:
        path = update_log_path(root)
        path.parent.mkdir(parents=True, exist_ok=True)
        with open(path, "a", encoding="utf-8") as handle:
            handle.write(
                f"{time.strftime('%Y-%m-%d %H:%M:%S')} {message}\n"
            )
    except OSError:
        pass


def write_json_atomic(path: Path, payload: Dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(
        json.dumps(payload, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    temporary.replace(path)


def default_install_dir(root: Path) -> Path:
    root = Path(root).resolve()
    if (root / "VERSION").is_file() and (root / "desktop").is_dir():
        return root
    if os.name == "nt":
        base = os.environ.get("LOCALAPPDATA") or str(
            Path.home() / "AppData" / "Local"
        )
        return Path(base) / "GRID" / "app"
    return root


def write_update_request(
    root: Path,
    installer: Path,
    *,
    version: str = "",
    host_pid: Optional[int] = None,
    install_dir: Optional[Path] = None,
    expires_in: float = 900.0,
    response_delay: float = 1.0,
    desktop_wait: float = 8.0,
    lock_wait: float = 15.0,
) -> Dict[str, Any]:
    root = Path(root).resolve()
    target = Path(installer)
    if not target.is_absolute():
        target = target.resolve()
    if not target.is_file():
        raise FileNotFoundError(f"downloaded installer not found: {target}")
    if target.suffix.lower() not in RUNNABLE_SUFFIXES:
        raise ValueError(f"downloaded file is not a runnable installer: {target}")
    now = time.time()
    request = {
        "id": uuid.uuid4().hex,
        "installer": str(target),
        "version": str(version or ""),
        "root": str(root),
        "install_dir": str(
            Path(install_dir).resolve()
            if install_dir
            else default_install_dir(root)
        ),
        "host_pid": int(host_pid if host_pid is not None else os.getpid()),
        "created_at": now,
        "expires_at": now + float(expires_in),
        "response_delay": max(0.0, float(response_delay)),
        "desktop_wait": max(0.0, float(desktop_wait)),
        "lock_wait": max(0.0, float(lock_wait)),
    }
    write_json_atomic(update_request_path(root), request)
    return request


def launch_update_helper(
    request_file: Path,
    root: Path,
    python_executable: Optional[str] = None,
) -> int:
    root = Path(root).resolve()
    python = str(
        python_executable
        or os.environ.get("GRID_PYTHON")
        or sys.executable
        or shutil.which("python")
        or "python"
    )
    command = [
        python,
        "-m",
        "grid_core.update_helper",
        "--request",
        str(Path(request_file).resolve()),
    ]
    env = os.environ.copy()
    env["PYTHONPATH"] = str(root) + (
        os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else ""
    )
    env["PYTHONUTF8"] = "1"
    kwargs: Dict[str, Any] = {
        "cwd": str(root),
        "env": env,
        "stdin": subprocess.DEVNULL,
        "stdout": subprocess.DEVNULL,
        "stderr": subprocess.DEVNULL,
        "close_fds": True,
    }
    if os.name == "nt":
        flags = 0
        flags |= getattr(subprocess, "DETACHED_PROCESS", 0)
        flags |= getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
        kwargs["creationflags"] = flags
    else:
        kwargs["start_new_session"] = True
    process = subprocess.Popen(command, **kwargs)
    return int(process.pid)


# -- process and file lock helpers ----------------------------------------

_KERNEL32 = None


def _kernel32():
    global _KERNEL32
    if _KERNEL32 is not None:
        return _KERNEL32
    import ctypes.wintypes as wt

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.OpenProcess.restype = wt.HANDLE
    kernel32.OpenProcess.argtypes = [wt.DWORD, wt.BOOL, wt.DWORD]
    kernel32.CloseHandle.restype = wt.BOOL
    kernel32.CloseHandle.argtypes = [wt.HANDLE]
    kernel32.QueryFullProcessImageNameW.restype = wt.BOOL
    kernel32.QueryFullProcessImageNameW.argtypes = [
        wt.HANDLE,
        wt.DWORD,
        wt.LPWSTR,
        ctypes.POINTER(wt.DWORD),
    ]
    kernel32.GetExitCodeProcess.restype = wt.BOOL
    kernel32.GetExitCodeProcess.argtypes = [
        wt.HANDLE,
        ctypes.POINTER(wt.DWORD),
    ]
    kernel32.TerminateProcess.restype = wt.BOOL
    kernel32.TerminateProcess.argtypes = [wt.HANDLE, wt.UINT]
    kernel32.CreateToolhelp32Snapshot.restype = wt.HANDLE
    kernel32.CreateToolhelp32Snapshot.argtypes = [wt.DWORD, wt.DWORD]
    kernel32.Process32FirstW.restype = wt.BOOL
    kernel32.Process32NextW.restype = wt.BOOL
    _KERNEL32 = kernel32
    return kernel32


def _windows_processes() -> List[tuple[int, str, str]]:
    import ctypes
    import ctypes.wintypes as wt

    TH32CS_SNAPPROCESS = 0x00000002
    PROCESS_QUERY_LIMITED_INFORMATION = 0x1000

    class PROCESSENTRY32W(ctypes.Structure):
        _fields_ = [
            ("dwSize", wt.DWORD),
            ("cntUsage", wt.DWORD),
            ("th32ProcessID", wt.DWORD),
            ("th32DefaultHeapID", ctypes.POINTER(ctypes.c_ulong)),
            ("th32ModuleID", wt.DWORD),
            ("cntThreads", wt.DWORD),
            ("th32ParentProcessID", wt.DWORD),
            ("pcPriClassBase", ctypes.c_long),
            ("dwFlags", wt.DWORD),
            ("szExeFile", wt.WCHAR * 260),
        ]

    kernel32 = _kernel32()
    kernel32.Process32FirstW.argtypes = [
        wt.HANDLE,
        ctypes.POINTER(PROCESSENTRY32W),
    ]
    kernel32.Process32NextW.argtypes = [
        wt.HANDLE,
        ctypes.POINTER(PROCESSENTRY32W),
    ]
    snapshot = kernel32.CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0)
    invalid = ctypes.c_void_p(-1).value
    if not snapshot or snapshot == invalid:
        return []
    rows: List[tuple[int, str, str]] = []
    try:
        entry = PROCESSENTRY32W()
        entry.dwSize = ctypes.sizeof(PROCESSENTRY32W)
        ok = kernel32.Process32FirstW(snapshot, ctypes.byref(entry))
        while ok:
            pid = int(entry.th32ProcessID)
            name = str(entry.szExeFile)
            if pid:
                handle = kernel32.OpenProcess(
                    PROCESS_QUERY_LIMITED_INFORMATION, False, pid
                )
                path = ""
                if handle:
                    try:
                        buffer = ctypes.create_unicode_buffer(32768)
                        size = wt.DWORD(len(buffer))
                        if kernel32.QueryFullProcessImageNameW(
                            handle, 0, buffer, ctypes.byref(size)
                        ):
                            path = buffer.value
                    finally:
                        kernel32.CloseHandle(handle)
                rows.append((pid, name, path))
            ok = kernel32.Process32NextW(snapshot, ctypes.byref(entry))
    finally:
        kernel32.CloseHandle(snapshot)
    return rows


def pid_alive(pid: int) -> bool:
    try:
        pid = int(pid)
    except (TypeError, ValueError):
        return False
    if pid <= 0:
        return False
    if os.name == "nt":
        import ctypes.wintypes as wt

        kernel32 = _kernel32()
        handle = kernel32.OpenProcess(0x1000, False, pid)
        if not handle:
            return False
        try:
            code = wt.DWORD()
            if kernel32.GetExitCodeProcess(handle, ctypes.byref(code)):
                return int(code.value) == 259
            return True
        finally:
            kernel32.CloseHandle(handle)
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True


def wait_for_pid_exit(pid: int, timeout: float) -> bool:
    deadline = time.time() + max(0.0, float(timeout))
    while time.time() < deadline:
        if not pid_alive(pid):
            return True
        time.sleep(0.1)
    return not pid_alive(pid)


def terminate_pid_tree(pid: int) -> None:
    try:
        pid = int(pid)
    except (TypeError, ValueError):
        return
    if pid <= 0 or pid == os.getpid():
        return
    if os.name == "nt":
        # Never use taskkill /T here: the helper is a child of the host/Desktop
        # it is stopping, so killing the tree would terminate the helper too.
        try:
            kernel32 = _kernel32()
            handle = kernel32.OpenProcess(0x0001, False, pid)
            if handle:
                try:
                    kernel32.TerminateProcess(handle, 1)
                    return
                finally:
                    kernel32.CloseHandle(handle)
        except Exception as exc:
            note_swallowed(exc, "update_helper.terminate_pid_tree.kernel32")
        try:
            subprocess.run(
                ["taskkill", "/PID", str(pid), "/F"],
                capture_output=True,
                timeout=10,
                check=False,
            )
        except Exception as exc:
            note_swallowed(exc, "update_helper.terminate_pid_tree.taskkill")
        return
    try:
        os.kill(pid, signal.SIGTERM)
    except OSError:
        return
    if not wait_for_pid_exit(pid, 1.5):
        try:
            os.kill(pid, signal.SIGKILL)
        except OSError:
            pass


def find_install_processes(install_dir: Path) -> List[int]:
    try:
        root = Path(install_dir).resolve()
    except OSError:
        return []
    prefix = os.path.normcase(str(root)).rstrip("\\/") + os.sep
    self_pid = os.getpid()
    pids: List[int] = []
    if os.name == "nt":
        for pid, _name, path in _windows_processes():
            if pid == self_pid or not path:
                continue
            try:
                full = os.path.normcase(os.path.abspath(path))
            except OSError:
                continue
            if full.startswith(prefix):
                pids.append(pid)
    else:
        proc_root = Path("/proc")
        if proc_root.is_dir():
            for entry in proc_root.iterdir():
                if not entry.name.isdigit():
                    continue
                pid = int(entry.name)
                if pid == self_pid:
                    continue
                try:
                    exe = os.path.realpath(str((entry / "exe").readlink()))
                except OSError:
                    continue
                if os.path.normcase(exe).startswith(prefix):
                    pids.append(pid)
    return sorted(set(pids))


def wait_until(predicate: Callable[[], bool], timeout: float) -> bool:
    deadline = time.time() + max(0.0, float(timeout))
    while time.time() < deadline:
        if predicate():
            return True
        time.sleep(0.1)
    return bool(predicate())


def wait_for_app_unlocked(install_dir: Path, timeout: float = 15.0) -> None:
    install_dir = Path(install_dir)
    if not install_dir.is_dir():
        return
    deadline = time.time() + max(0.1, float(timeout))
    locked = ""
    while True:
        locked = ""
        # Only Desktop locks files under desktop/ (JARs, DLLs, GRID.exe). The
        # helper itself runs from runtime/python, so checking that directory
        # would always see its own executable/DLLs as locked.
        for area in ("desktop",):
            base = install_dir / area
            if not base.is_dir():
                continue
            try:
                candidates = sorted(base.rglob("*"))
            except OSError:
                candidates = []
            for path in candidates:
                if not path.is_file():
                    continue
                if path.suffix.lower() not in {
                    ".jar",
                    ".exe",
                    ".dll",
                    ".pyd",
                    ".zip",
                    ".dat",
                    ".pak",
                    ".cfg",
                    ".sha256",
                }:
                    continue
                try:
                    handle = os.open(str(path), os.O_RDWR)
                    os.close(handle)
                except OSError as exc:
                    if exc.errno in (
                        errno.EACCES,
                        errno.EBUSY,
                        errno.EPERM,
                    ) or getattr(exc, "winerror", 0) in (5, 32, 33):
                        locked = str(path)
                        break
                if locked:
                    break
            if locked:
                break
        if not locked:
            return
        if time.time() >= deadline:
            raise RuntimeError(f"GRID files are still locked: {locked}")
        time.sleep(0.25)


def launch_installer_process(
    installer: Path,
    install_dir: Path,
    launcher: Optional[Callable[[List[str], Path], int]] = None,
) -> int:
    target = Path(installer)
    if not target.is_file():
        raise RuntimeError(f"downloaded installer not found: {target}")
    suffix = target.suffix.lower()
    if suffix not in RUNNABLE_SUFFIXES:
        raise RuntimeError(f"downloaded file is not a runnable installer: {target}")
    cwd = Path(install_dir) if Path(install_dir).is_dir() else target.parent
    if os.name == "nt":
        if suffix == ".msi":
            command = ["msiexec.exe", "/i", str(target)]
        elif suffix in (".cmd", ".bat"):
            command = ["cmd.exe", "/c", str(target)]
            cwd = target.parent
        else:
            command = [str(target)]
    else:
        opener = shutil.which("xdg-open") or shutil.which("open")
        if not opener:
            raise RuntimeError("no application launcher available")
        command = [opener, str(target)]
    if launcher is not None:
        return int(launcher(command, cwd))
    process = subprocess.Popen(
        command,
        cwd=str(cwd),
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        close_fds=True,
    )
    return int(process.pid)


def apply_update_request(request: Dict[str, Any]) -> Dict[str, Any]:
    root = Path(str(request.get("root") or ".")).resolve()
    installer = Path(str(request.get("installer") or ""))
    install_dir = Path(
        str(request.get("install_dir") or default_install_dir(root))
    )
    request_file = update_request_path(root)
    response_delay = max(0.0, float(request.get("response_delay") or 0.0))
    desktop_wait = max(0.0, float(request.get("desktop_wait") or 8.0))
    lock_wait = max(0.0, float(request.get("lock_wait") or 15.0))
    host_pid = int(request.get("host_pid") or 0)
    request_id = str(request.get("id") or "")

    def status(state: str, **extra: Any) -> None:
        payload = {
            "id": request_id,
            "state": state,
            "installer": str(installer),
            "version": str(request.get("version") or ""),
            "updated_at": time.time(),
        }
        payload.update(extra)
        try:
            write_json_atomic(update_status_path(root), payload)
        except OSError:
            pass
        _log(root, f"{state}: {extra}")

    try:
        _log(root, f"update helper started id={request_id}")
        status("waiting")
        if response_delay > 0:
            time.sleep(response_delay)
        status("stopping")
        if host_pid and host_pid != os.getpid():
            wait_for_pid_exit(host_pid, min(6.0, max(1.0, desktop_wait)))
            if pid_alive(host_pid):
                _log(root, f"terminating host pid {host_pid}")
                terminate_pid_tree(host_pid)
                wait_for_pid_exit(host_pid, 3.0)

        deadline = time.time() + desktop_wait
        while time.time() < deadline:
            if not find_install_processes(install_dir):
                break
            time.sleep(0.25)
        leftover = find_install_processes(install_dir)
        if leftover:
            _log(root, f"closing remaining GRID processes {leftover}")
            for pid in leftover:
                terminate_pid_tree(pid)
            wait_until(
                lambda: not find_install_processes(install_dir), 6.0
            )
        still_running = find_install_processes(install_dir)
        if still_running:
            raise RuntimeError(
                "could not close GRID processes: "
                + ", ".join(str(pid) for pid in still_running)
            )

        status("waiting_for_files")
        wait_for_app_unlocked(install_dir, lock_wait)

        try:
            request_file.unlink()
        except FileNotFoundError:
            pass
        status("launching")
        installer_pid = 0
        last_error: Optional[Exception] = None
        for attempt in range(3):
            try:
                installer_pid = launch_installer_process(installer, install_dir)
                last_error = None
                break
            except Exception as exc:
                last_error = exc
                _log(root, f"installer launch attempt {attempt + 1} failed: {exc}")
                time.sleep(0.5)
        if last_error is not None:
            raise last_error
        status("launched", installer_pid=installer_pid)
        return {
            "ok": True,
            "state": "launched",
            "installer_pid": installer_pid,
        }
    except Exception as exc:
        try:
            if request_file.exists():
                request_file.unlink()
        except OSError:
            pass
        status("failed", error=str(exc))
        return {"ok": False, "state": "failed", "error": str(exc)}


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="GRID detached update helper")
    parser.add_argument("--request", required=True, help="update request JSON file")
    args = parser.parse_args(argv)
    request_path = Path(args.request)
    try:
        request = json.loads(request_path.read_text(encoding="utf-8"))
    except Exception:
        return 1
    if not isinstance(request, dict):
        return 1
    result = apply_update_request(request)
    return 0 if result.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
