"""Build the standalone Windows GRID installer (GRID-Setup-<version>.exe).

The installer is a self-extracting WinForms bootstrapper compiled with the
.NET Framework C# compiler (csc.exe). It embeds a zip payload containing:

* the GRID host source, web Command Deck (web/dist), skills and docs;
* a private Python runtime (embeddable CPython + requirements-standalone.txt);
* the Compose Desktop distributable (GRID.exe) when built or supplied;
* launch helpers and the per-user uninstall script.

Both optional background autostart options are OFF by default in the installer
UI. Use ``--skip-runtime`` / ``--skip-desktop`` for a fast smoke build in CI.

An optional code-signing hook (``--sign-command`` or ``GRID_SIGN_COMMAND``)
runs for the staged Desktop executables and the final installer. The command
template must contain ``{file}``; builds without it remain unsigned.
"""

from __future__ import annotations

import argparse
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.request
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
STUB_SRC = ROOT / "tools" / "installer" / "GridSetupStub.cs"
UNINSTALL_SRC = ROOT / "tools" / "installer" / "uninstall_installed.ps1"
DEFAULT_REQUIREMENTS = ROOT / "requirements-standalone.txt"
DEFAULT_PYTHON_VERSION = "3.12.7"
EMBED_URL = "https://www.python.org/ftp/python/{version}/python-{version}-embed-amd64.zip"
GET_PIP_URL = "https://bootstrap.pypa.io/get-pip.py"

TOP_FILES = [
    "README.md",
    "LICENSE.md",
    "THIRD_PARTY_NOTICES.md",
    "CHANGELOG.md",
    "DESIGN.md",
    "config.example.json",
    "requirements.txt",
    "requirements-standalone.txt",
    "pyproject.toml",
    "setup.py",
    "grid.cmd",
    "grid.sh",
    "install_grid.ps1",
    "install_grid.sh",
]
TRACKED_DIRS = [
    "grid_core",
    "skills",
    "skill_library",
    "third_party",
    "docs",
]
ANDROID_APK_CANDIDATES = [
    "clients/androidApp/build/outputs/apk/debug/androidApp-debug.apk",
    "clients/androidApp/build/outputs/apk/release/androidApp-release.apk",
]


def log(message: str) -> None:
    print(f"[grid-installer] {message}", flush=True)


def repo_version() -> str:
    try:
        for line in (ROOT / "pyproject.toml").read_text(encoding="utf-8").splitlines():
            if line.strip().startswith("version ="):
                return line.split("=", 1)[1].strip().strip("\"'")
    except OSError:
        pass
    return "0.0.0"


def resolve_version(override: str = "") -> str:
    text = str(override or "").strip().lstrip("vV")
    return text or repo_version()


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
    path = ROOT / rel
    fallback: list[str] = []
    if path.is_file():
        return [rel]
    if path.is_dir():
        for item in path.rglob("*"):
            if item.is_file() and "__pycache__" not in item.parts:
                fallback.append(str(item.relative_to(ROOT)).replace("\\", "/"))
    return fallback


def _copy_file(relative: str, stage: Path) -> None:
    source = ROOT / relative
    if not source.is_file():
        return
    if "__pycache__" in source.parts or source.suffix == ".pyc":
        return
    destination = stage / relative
    destination.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(source, destination)


def _copy_tracked(relative: str, stage: Path) -> None:
    for entry in _tracked(relative):
        _copy_file(entry, stage)


def _copy_tree(source: Path, destination: Path) -> None:
    if not source.is_dir():
        raise FileNotFoundError(f"directory not found: {source}")
    for item in source.rglob("*"):
        if not item.is_file():
            continue
        if "__pycache__" in item.parts or item.suffix == ".pyc":
            continue
        target = destination / item.relative_to(source)
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(item, target)


def stage_app_files(stage: Path, version: str, requirements: Path) -> None:
    """Copy the tracked GRID source, web build, launch helpers and metadata."""
    stage.mkdir(parents=True, exist_ok=True)
    for rel in TOP_FILES:
        _copy_file(rel, stage)
    for entry in _tracked("*.py"):
        if "/" in entry or "\\" in entry:
            continue
        _copy_file(entry, stage)
    for rel in TRACKED_DIRS:
        _copy_tracked(rel, stage)

    web_dist = ROOT / "web" / "dist"
    if not (web_dist / "index.html").is_file():
        raise RuntimeError(
            "web/dist/index.html is missing; run 'npm ci && npm run build' in web/ first."
        )
    _copy_tree(web_dist, stage / "web" / "dist")

    if requirements.is_file():
        shutil.copy2(requirements, stage / "requirements-standalone.txt")
    shutil.copy2(UNINSTALL_SRC, stage / "uninstall.ps1")
    (stage / "VERSION").write_text(version + "\n", encoding="utf-8")
    (stage / "launch_grid.cmd").write_text(
        "@echo off\r\n"
        "setlocal\r\n"
        'cd /d "%~dp0"\r\n'
        'if exist "desktop\\GRID.exe" (\r\n'
        '  start "" "desktop\\GRID.exe"\r\n'
        "  exit /b 0\r\n"
        ")\r\n"
        'if exist "runtime\\python\\python.exe" (\r\n'
        '  start "" /B "runtime\\python\\python.exe" grid_agent.py --api --no-input --no-banner\r\n'
        "  timeout /t 2 /nobreak >nul\r\n"
        '  start "" "http://127.0.0.1:8771/"\r\n'
        "  exit /b 0\r\n"
        ")\r\n"
        "echo GRID runtime is missing. Reinstall GRID.\r\n"
        "pause\r\n",
        encoding="utf-8",
    )


def _download(url: str, destination: Path, timeout: float = 120.0) -> None:
    log(f"Downloading {url}")
    request = urllib.request.Request(
        url, headers={"User-Agent": "GRID-Installer-Builder"}
    )
    destination.parent.mkdir(parents=True, exist_ok=True)
    with urllib.request.urlopen(request, timeout=timeout) as response:
        with open(destination, "wb") as handle:
            shutil.copyfileobj(response, handle)


def patch_embeddable_pth(python_dir: Path) -> None:
    """Enable site-packages, the app root and persistent user packages."""
    pth_files = sorted(python_dir.glob("python*._pth"))
    for pth in pth_files:
        lines = [
            line.strip()
            for line in pth.read_text(encoding="utf-8").splitlines()
            if line.strip()
        ]
        normalized = [line.lstrip("#").strip() for line in lines]
        wanted = [
            "Lib\\site-packages",
            "..\\..",
            "..\\..\\..\\user-packages",
            "import site",
        ]
        changed = False
        for entry in wanted:
            if entry.lower() not in {item.lower() for item in normalized}:
                lines.append(entry)
                normalized.append(entry)
                changed = True
        # Uncomment an existing "#import site" line so site processing runs.
        for index, line in enumerate(lines):
            if line.replace(" ", "").lower() == "#importsite":
                lines[index] = "import site"
                changed = True
        if changed or not lines:
            pth.write_text("\n".join(lines) + "\n", encoding="utf-8")


def _run_checked(command: list[str], cwd: Path | None = None, env=None) -> str:
    merged = os.environ.copy()
    merged["PYTHONIOENCODING"] = "utf-8"
    merged["PYTHONUTF8"] = "1"
    if env:
        merged.update(env)
    log("$ " + " ".join(str(part) for part in command))
    result = subprocess.run(
        [str(part) for part in command],
        cwd=str(cwd) if cwd else None,
        env=merged,
        capture_output=True,
        text=True,
        timeout=1200,
        check=False,
    )
    if result.returncode != 0:
        tail = (result.stdout + "\n" + result.stderr).strip()[-2500:]
        raise RuntimeError(
            f"command failed ({result.returncode}): {' '.join(str(p) for p in command)}\n{tail}"
        )
    return result.stdout.strip()


def setup_runtime(
    runtime_dir: Path,
    requirements: Path,
    python_version: str = DEFAULT_PYTHON_VERSION,
    python_runtime_dir: Path | None = None,
    embed_url: str = "",
    get_pip_url: str = GET_PIP_URL,
) -> Path:
    """Prepare a self-contained Windows Python runtime with dependencies."""
    runtime_dir.mkdir(parents=True, exist_ok=True)
    if python_runtime_dir is not None:
        source = Path(python_runtime_dir)
        if not (source / "python.exe").is_file():
            raise RuntimeError(
                f"--python-runtime must contain python.exe: {source}"
            )
        log(f"Copying Python runtime from {source}")
        for item in source.rglob("*"):
            if not item.is_file() or "__pycache__" in item.parts:
                continue
            target = runtime_dir / item.relative_to(source)
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(item, target)
    else:
        url = embed_url or EMBED_URL.format(version=python_version)
        with tempfile.TemporaryDirectory(prefix="grid-python-") as tmp:
            archive = Path(tmp) / "python-embed.zip"
            _download(url, archive)
            log(f"Extracting embeddable Python to {runtime_dir}")
            with zipfile.ZipFile(archive) as zf:
                zf.extractall(runtime_dir)

    patch_embeddable_pth(runtime_dir)
    python_exe = runtime_dir / "python.exe"
    if not python_exe.is_file():
        raise RuntimeError(f"bundled python.exe not found at {python_exe}")

    pip_check = subprocess.run(
        [str(python_exe), "-c", "import pip"],
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    if pip_check.returncode != 0:
        with tempfile.TemporaryDirectory(prefix="grid-getpip-") as tmp:
            get_pip = Path(tmp) / "get-pip.py"
            _download(get_pip_url, get_pip)
            log("Bootstrapping pip inside the bundled runtime")
            _run_checked([str(python_exe), str(get_pip), "--no-warn-script-location"])

    if requirements.is_file():
        log(f"Installing bundled requirements from {requirements}")
        _run_checked(
            [
                str(python_exe),
                "-m",
                "pip",
                "install",
                "--disable-pip-version-check",
                "--no-warn-script-location",
                "-r",
                str(requirements),
            ]
        )
    return python_exe


def _find_desktop_exe_dir(base: Path) -> Path | None:
    if not base.exists():
        return None
    candidates: list[Path] = []
    if any(base.glob("*.exe")):
        candidates.append(base)
    for child in base.iterdir():
        if child.is_dir() and any(child.glob("*.exe")):
            candidates.append(child)
    if not candidates:
        for exe in base.rglob("*.exe"):
            candidates.append(exe.parent)
            break
    if not candidates:
        return None
    candidates.sort(key=lambda path: path.stat().st_mtime, reverse=True)
    return candidates[0]


def resolve_desktop_dir(
    build_desktop: bool,
    desktop_dir: str = "",
) -> Path | None:
    if desktop_dir:
        path = Path(desktop_dir).expanduser().resolve()
        if not path.exists():
            raise RuntimeError(f"--desktop-dir does not exist: {path}")
        found = _find_desktop_exe_dir(path)
        if found is None:
            raise RuntimeError(f"no .exe found in --desktop-dir: {path}")
        return found
    base = (
        ROOT
        / "clients"
        / "desktopApp"
        / "build"
        / "compose"
        / "binaries"
        / "main"
        / "app"
    )
    if build_desktop:
        clients = ROOT / "clients"
        wrapper = (
            clients / ("gradlew.bat" if os.name == "nt" else "gradlew")
        )
        if not wrapper.is_file():
            raise RuntimeError("clients/gradlew wrapper not found")
        log("Building Compose Desktop distributable via Gradle")
        _run_checked(
            [str(wrapper), ":desktopApp:createDistributable", "--console=plain"],
            cwd=clients,
        )
        found = _find_desktop_exe_dir(base)
        if found is None:
            raise RuntimeError(
                f"Gradle finished but no desktop .exe was found under {base}"
            )
        return found
    return _find_desktop_exe_dir(base)


def sign_executable(path: Path, sign_command: str) -> None:
    """Run an optional code-signing command template for one executable.

    The template must contain ``{file}``; the path is substituted before the
    command runs. Any non-zero exit fails the build so a partially signed
    installer/release is never published.
    """
    template = str(sign_command or "").strip()
    if not template:
        return
    if "{file}" not in template:
        raise RuntimeError(
            "GRID_SIGN_COMMAND/--sign-command must contain the {file} placeholder"
        )
    if not path.is_file():
        raise RuntimeError(f"cannot sign missing file: {path}")
    command = template.replace("{file}", str(path))
    log(f"Signing {path.name}")
    result = subprocess.run(
        command,
        shell=True,
        capture_output=True,
        text=True,
        timeout=600,
        check=False,
    )
    output = (result.stdout + "\n" + result.stderr).strip()
    if result.returncode != 0:
        raise RuntimeError(
            f"signing failed for {path.name} (exit {result.returncode}):\n"
            f"{output[-2500:]}"
        )
    if output:
        log(output[-1500:])


def stage_desktop(desktop_source: Path | None, stage: Path) -> bool:
    if desktop_source is None:
        return False
    destination = stage / "desktop"
    log(f"Copying desktop app from {desktop_source}")
    _copy_tree(desktop_source, destination)
    return True


def resolve_android_apk(override: str = "") -> Path | None:
    """Resolve an explicitly supplied or prebuilt Android APK, if present."""
    text = str(override or "").strip()
    if text:
        candidate = Path(text).expanduser().resolve()
        if not candidate.is_file():
            raise RuntimeError(f"--android-apk does not exist: {candidate}")
        return candidate
    for relative in ANDROID_APK_CANDIDATES:
        candidate = ROOT / relative
        if candidate.is_file() and candidate.stat().st_size > 0:
            return candidate
    return None


def stage_android_apk(apk_source: Path, stage: Path) -> Path:
    destination = stage / "android" / "GRID-Android.apk"
    destination.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(apk_source, destination)
    log(
        f"Bundled Android APK from {apk_source} "
        f"({destination.stat().st_size / (1024 * 1024):.1f} MB)"
    )
    return destination


def create_payload_zip(stage: Path, zip_path: Path) -> Path:
    zip_path.parent.mkdir(parents=True, exist_ok=True)
    if zip_path.exists():
        zip_path.unlink()
    files = sorted(
        (item for item in stage.rglob("*") if item.is_file()),
        key=lambda item: str(item.relative_to(stage)).lower(),
    )
    with zipfile.ZipFile(
        zip_path, "w", zipfile.ZIP_DEFLATED, compresslevel=6
    ) as archive:
        for item in files:
            archive.write(item, item.relative_to(stage).as_posix())
    return zip_path


def find_csc() -> Path | None:
    candidates: list[Path] = []
    env_csc = os.environ.get("GRID_CSC", "").strip()
    if env_csc:
        candidates.append(Path(env_csc))
    found = shutil.which("csc.exe") or shutil.which("csc")
    if found:
        candidates.append(Path(found))
    windows = os.environ.get("WINDIR") or r"C:\Windows"
    for sub in (
        r"Microsoft.NET\Framework64\v4.0.30319\csc.exe",
        r"Microsoft.NET\Framework\v4.0.30319\csc.exe",
    ):
        candidates.append(Path(windows) / sub)
    for candidate in candidates:
        try:
            if candidate.is_file():
                return candidate
        except OSError:
            continue
    return None


def compile_installer(
    zip_path: Path,
    output_path: Path,
    stub_path: Path = STUB_SRC,
    csc_path: Path | None = None,
) -> Path:
    if os.name != "nt":
        raise RuntimeError("The standalone installer bootstrapper must be built on Windows")
    csc = csc_path or find_csc()
    if csc is None:
        raise RuntimeError(
            "csc.exe was not found; install .NET Framework 4.x or set GRID_CSC."
        )
    output_path.parent.mkdir(parents=True, exist_ok=True)
    if output_path.exists():
        output_path.unlink()
    resource_arg = f"/resource:{zip_path},GridPayload.zip"
    command = [
        str(csc),
        "/nologo",
        "/target:winexe",
        "/optimize+",
        f"/out:{output_path}",
        "/r:System.Windows.Forms.dll",
        "/r:System.Drawing.dll",
        "/r:System.IO.Compression.dll",
        "/r:System.IO.Compression.FileSystem.dll",
        resource_arg,
        str(stub_path),
    ]
    log("Compiling WinForms installer bootstrapper with csc.exe")
    result = subprocess.run(
        command,
        capture_output=True,
        text=True,
        timeout=300,
        check=False,
    )
    if result.returncode != 0 or not output_path.is_file():
        detail = (result.stdout + "\n" + result.stderr).strip()[-3000:]
        raise RuntimeError(f"csc.exe failed ({result.returncode}):\n{detail}")
    if result.stdout.strip():
        log(result.stdout.strip())
    return output_path


def verify_bundled_runtime(python_exe: Path, stage: Path) -> None:
    code = (
        "import rich, duckdb, textual, requests, openai, ollama, bs4, PIL, numpy; "
        "import grid_agent; "
        "print('standalone runtime OK; tools', len(grid_agent.Tools.registry))"
    )
    output = _run_checked([str(python_exe), "-c", code], cwd=stage)
    log(output)


def build_installer(
    output: Path,
    version: str,
    requirements: Path = DEFAULT_REQUIREMENTS,
    skip_runtime: bool = False,
    skip_desktop: bool = False,
    build_desktop: bool = False,
    desktop_dir: str = "",
    python_runtime_dir: Path | None = None,
    python_version: str = DEFAULT_PYTHON_VERSION,
    embed_url: str = "",
    verify: bool = True,
    keep_stage: bool = False,
    sign_command: str = "",
    android_apk: str = "",
) -> Path:
    sign_command = str(
        sign_command or os.environ.get("GRID_SIGN_COMMAND", "")
    ).strip()
    stage_parent = Path(tempfile.mkdtemp(prefix="grid-installer-"))
    stage = stage_parent / "stage"
    zip_path = stage_parent / "payload.zip"
    try:
        log(f"Staging GRID {version} payload in {stage}")
        stage_app_files(stage, version, requirements)
        desktop_source = None
        if not skip_desktop:
            desktop_source = resolve_desktop_dir(build_desktop, desktop_dir)
            if desktop_source is None:
                log("No desktop distributable found; building host-only installer")
            else:
                stage_desktop(desktop_source, stage)
                if sign_command:
                    desktop_exes = sorted(
                        path
                        for path in (stage / "desktop").rglob("*.exe")
                        if path.is_file()
                    )
                    if not desktop_exes:
                        raise RuntimeError(
                            "signing hook configured but no Desktop .exe was staged"
                        )
                    for executable in desktop_exes:
                        sign_executable(executable, sign_command)
        else:
            log("Skipping desktop distributable (--skip-desktop)")
        apk_source = None
        if android_apk:
            apk_source = resolve_android_apk(android_apk)
        elif not skip_desktop:
            apk_source = resolve_android_apk()
        if apk_source is not None:
            stage_android_apk(apk_source, stage)
        else:
            log(
                "No Android APK bundled; build with "
                "'gradlew :androidApp:assembleDebug' and pass --android-apk"
            )
        if skip_runtime:
            log("Skipping bundled Python runtime (--skip-runtime)")
        else:
            python_exe = setup_runtime(
                stage / "runtime" / "python",
                requirements,
                python_version=python_version,
                python_runtime_dir=python_runtime_dir,
                embed_url=embed_url,
            )
            if verify:
                verify_bundled_runtime(python_exe, stage)
        log("Creating compressed payload archive")
        create_payload_zip(stage, zip_path)
        log(f"Payload size: {zip_path.stat().st_size / (1024 * 1024):.1f} MB")
        result = compile_installer(zip_path, output)
        if sign_command:
            sign_executable(result, sign_command)
        else:
            log("Code signing hook not configured; building unsigned installer")
        log(f"Built installer: {result} ({result.stat().st_size / (1024 * 1024):.1f} MB)")
        return result
    finally:
        if keep_stage:
            log(f"Kept staging directory: {stage_parent}")
        else:
            shutil.rmtree(stage_parent, ignore_errors=True)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Build the standalone GRID Windows installer")
    parser.add_argument("--output", default=None, help="output .exe path")
    parser.add_argument("--version", default="", help="release version override")
    parser.add_argument("--requirements", default=str(DEFAULT_REQUIREMENTS))
    parser.add_argument("--skip-runtime", action="store_true", help="omit bundled Python (smoke builds)")
    parser.add_argument("--skip-desktop", action="store_true", help="omit Compose Desktop distributable")
    parser.add_argument("--build-desktop", action="store_true", help="run Gradle createDistributable")
    parser.add_argument("--desktop-dir", default="", help="prebuilt Compose distributable directory")
    parser.add_argument("--python-runtime", default="", help="existing embeddable Python directory")
    parser.add_argument("--python-version", default=DEFAULT_PYTHON_VERSION)
    parser.add_argument("--python-url", default="", help="override embeddable Python zip URL")
    parser.add_argument("--no-verify", action="store_true", help="skip bundled runtime import check")
    parser.add_argument("--keep-stage", action="store_true", help="keep temporary staging directory")
    parser.add_argument(
        "--android-apk",
        default="",
        help=(
            "Android APK to bundle at android/GRID-Android.apk; "
            "defaults to a prebuilt debug/release APK when present"
        ),
    )
    parser.add_argument(
        "--sign-command",
        default="",
        help=(
            "optional code-signing command template containing {file}; "
            "defaults to GRID_SIGN_COMMAND environment variable"
        ),
    )
    args = parser.parse_args(argv)
    version = resolve_version(args.version)
    output = (
        Path(args.output).expanduser().resolve()
        if args.output
        else (ROOT / "dist" / f"GRID-Setup-{version}.exe").resolve()
    )
    requirements = Path(args.requirements).expanduser().resolve()
    python_runtime = (
        Path(args.python_runtime).expanduser().resolve()
        if args.python_runtime
        else None
    )
    try:
        build_installer(
            output=output,
            version=version,
            requirements=requirements,
            skip_runtime=args.skip_runtime,
            skip_desktop=args.skip_desktop,
            build_desktop=args.build_desktop,
            desktop_dir=args.desktop_dir,
            python_runtime_dir=python_runtime,
            python_version=args.python_version,
            embed_url=args.python_url,
            verify=not args.no_verify,
            keep_stage=args.keep_stage,
            sign_command=args.sign_command,
            android_apk=args.android_apk,
        )
    except Exception as exc:
        print(f"[grid-installer] ERROR: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
