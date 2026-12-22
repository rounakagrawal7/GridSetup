"""Local text-to-speech for GRID.

Uses built-in OS speech engines by default: Windows SAPI through PowerShell,
macOS ``say`` and Linux ``espeak-ng``/``espeak``. Speech playback is started in
the background so tool calls do not block; ``stop`` terminates the active
process. Microphone capture/STT is intentionally out of scope.
"""

from __future__ import annotations

from grid_core.errors import note_swallowed

import atexit
import base64
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

from grid_core.config import load_config

DEFAULT_VOICE_POLICY: Dict[str, Any] = {
    "enabled": True,
    "engine": "auto",
    "voice": "",
    "gender": "any",
    "rate": 0,
    "volume": 100,
    "max_chars": 4000,
    "timeout_seconds": 60,
    "output_dir": "refs/voice",
    "auto_speak": False,
}

VOICE_COMMANDS: Tuple[str, ...] = (
    "status",
    "voices",
    "speak",
    "save",
    "stop",
    "auto",
    "gender",
    "set",
    "help",
)

_ALIASES = {
    "say": "speak",
    "list": "voices",
    "?": "help",
}

_SAPI_SPEAK_SCRIPT = r"""
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Speech
$text = [System.Text.Encoding]::UTF8.GetString([Convert]::FromBase64String($env:GRID_TTS_TEXT_B64))
$synth = New-Object System.Speech.Synthesis.SpeechSynthesizer
try {
  if ($env:GRID_TTS_VOICE) { $synth.SelectVoice($env:GRID_TTS_VOICE) }
  $synth.Rate = [int]$env:GRID_TTS_RATE
  $synth.Volume = [int]$env:GRID_TTS_VOLUME
  if ($env:GRID_TTS_OUTPUT) {
    $synth.SetOutputToWaveFile($env:GRID_TTS_OUTPUT)
  } else {
    $synth.SetOutputToDefaultAudioDevice()
  }
  $synth.Speak($text)
} finally {
  $synth.Dispose()
}
"""

_SAPI_VOICES_SCRIPT = r"""
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Speech
$synth = New-Object System.Speech.Synthesis.SpeechSynthesizer
try {
  $synth.GetInstalledVoices() | ForEach-Object {
    if ($_.Enabled) {
      $v = $_.VoiceInfo
      Write-Output ($v.Name + '|' + $v.Culture + '|' + $v.Gender + '|' + $v.Age)
    }
  }
} finally {
  $synth.Dispose()
}
"""


def voice_policy(config: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    override: Dict[str, Any] = {}
    if isinstance(config, dict):
        if isinstance(config.get("voice"), dict):
            override = config["voice"]
        elif any(key in config for key in DEFAULT_VOICE_POLICY):
            override = config
    policy = dict(DEFAULT_VOICE_POLICY)
    if isinstance(override, dict):
        policy.update(override)
    policy["enabled"] = bool(policy.get("enabled", True))
    policy["auto_speak"] = bool(policy.get("auto_speak", False))
    engine = str(policy.get("engine") or "auto").strip().lower()
    if engine not in ("auto", "sapi", "say", "espeak"):
        engine = "auto"
    policy["engine"] = engine
    policy["voice"] = str(policy.get("voice") or "").strip()
    policy["gender"] = normalize_gender(policy.get("gender", "any"))
    policy["output_dir"] = str(
        policy.get("output_dir") or "refs/voice"
    ).strip()

    def _clamp(key: str, default: int, low: int, high: int) -> int:
        try:
            value = int(policy.get(key, default))
        except (TypeError, ValueError):
            value = default
        return max(low, min(high, value))

    policy["rate"] = _clamp("rate", 0, -10, 10)
    policy["volume"] = _clamp("volume", 100, 0, 100)
    policy["max_chars"] = _clamp("max_chars", 4000, 100, 20000)
    policy["timeout_seconds"] = _clamp("timeout_seconds", 60, 5, 300)
    return policy


def parse_voice_command(spec: str) -> Tuple[str, str]:
    text = str(spec or "").strip()
    if not text:
        return "status", ""
    parts = text.split(None, 1)
    action = parts[0].lower()
    action = _ALIASES.get(action, action)
    arg = parts[1].strip() if len(parts) > 1 else ""
    return action, arg


def normalize_gender(value: Any) -> str:
    text = str(value or "").strip().lower()
    if text in ("", "any", "default", "all", "none"):
        return "any"
    if text in ("male", "m", "man", "masculine", "boy"):
        return "male"
    if text in ("female", "f", "woman", "feminine", "girl"):
        return "female"
    return "any"


_FEMALE_VOICE_NAMES = {
    "zira", "hazel", "susan", "samantha", "victoria", "karen", "moira",
    "tessa", "fiona", "allison", "ava", "zoe", "serena", "kate", "joelle",
    "noelle", "paulina", "monica", "amelie", "anna", "ellen", "ioana",
    "laura", "lekha", "luciana", "mariska", "mei-jia", "melina", "milena",
    "sin-ji", "ting-ting", "yuna", "zosia", "sara", "alice", "kathy",
    "agnes", "vicki", "princess", "flo", "sandy", "shelley", "grandma",
    "eva", "linda", "heather", "jenny", "aria", "emma", "sonia", "libby",
}

_MALE_VOICE_NAMES = {
    "david", "mark", "george", "ryan", "guy", "alex", "daniel", "fred",
    "tom", "aaron", "arthur", "gordon", "junior", "ralph", "albert",
    "evan", "nathan", "thomas", "oliver", "lee", "christopher", "eric",
    "roger", "steffan", "william", "james", "liam", "connor", "elliot",
    "grandpa", "eddy", "rocko", "reza", "magnus", "jorge", "diego",
}


def voice_gender(voice: Dict[str, Any]) -> str:
    raw_gender = normalize_gender(voice.get("gender"))
    if raw_gender != "any":
        return raw_gender
    name = str(voice.get("name") or "").strip().lower()
    if not name:
        return ""
    tokens = set(re.findall(r"[a-z]+", name))
    if tokens & _FEMALE_VOICE_NAMES:
        return "female"
    if tokens & _MALE_VOICE_NAMES:
        return "male"
    return ""


def select_voice_for_gender(
    voices: List[Dict[str, Any]], gender: str
) -> Optional[Dict[str, Any]]:
    want = normalize_gender(gender)
    if want == "any":
        return None
    for voice in voices or []:
        if voice_gender(voice) == want:
            return voice
    return None


def _powershell_exe() -> str:
    return shutil.which("powershell") or shutil.which("pwsh") or ""


def detect_engine(config: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    policy = voice_policy(config)
    requested = policy["engine"]

    def _sapi() -> Dict[str, Any]:
        if not sys.platform.lower().startswith("win"):
            return {
                "engine": "sapi", "available": False, "executable": "",
                "reason": "Windows SAPI is only available on Windows.",
            }
        exe = _powershell_exe()
        if not exe:
            return {
                "engine": "sapi", "available": False, "executable": "",
                "reason": "PowerShell is required for Windows SAPI.",
            }
        return {
            "engine": "sapi", "available": True, "executable": exe,
            "reason": "",
        }

    def _say() -> Dict[str, Any]:
        if sys.platform != "darwin":
            return {
                "engine": "say", "available": False, "executable": "",
                "reason": "macOS 'say' is only available on macOS.",
            }
        exe = shutil.which("say") or ""
        if not exe:
            return {
                "engine": "say", "available": False, "executable": "",
                "reason": "'say' was not found on PATH.",
            }
        return {
            "engine": "say", "available": True, "executable": exe,
            "reason": "",
        }

    def _espeak() -> Dict[str, Any]:
        exe = shutil.which("espeak-ng") or shutil.which("espeak") or ""
        if not exe:
            return {
                "engine": "espeak", "available": False, "executable": "",
                "reason": "espeak-ng/espeak was not found on PATH.",
            }
        return {
            "engine": "espeak", "available": True, "executable": exe,
            "reason": "",
        }

    builders = {"sapi": _sapi, "say": _say, "espeak": _espeak}
    if requested == "auto":
        if sys.platform.lower().startswith("win"):
            order = ["sapi", "espeak"]
        elif sys.platform == "darwin":
            order = ["say", "espeak"]
        else:
            order = ["espeak", "say"]
    else:
        order = [requested]
    last = {
        "engine": requested if requested != "auto" else "",
        "available": False,
        "executable": "",
        "reason": "",
    }
    for name in order:
        info = builders[name]()
        last = info
        if info["available"]:
            info = dict(info)
            info["requested"] = requested
            return info
    last = dict(last)
    last["requested"] = requested
    if requested == "auto" and not last["reason"]:
        last["reason"] = "no supported local speech engine found"
    return last


def install_hint(info: Dict[str, Any]) -> str:
    requested = info.get("requested") or "auto"
    if sys.platform.lower().startswith("win"):
        if requested == "say" or info.get("engine") == "say":
            return "Use engine 'auto' or 'sapi' on Windows (built-in SAPI via PowerShell)."
        return "Windows SAPI is built in; ensure PowerShell is available."
    if sys.platform == "darwin":
        return "macOS 'say' is built in; check that /usr/bin/say is on PATH."
    if requested in ("say", "sapi"):
        return "That engine is not available on this OS. Use engine 'auto' or 'espeak'."
    return "Install a local speech engine: apt install espeak-ng (or your distro equivalent)."


def voice_status_dict(
    config: Optional[Dict[str, Any]] = None,
    manager: Optional["VoiceManager"] = None,
) -> Dict[str, Any]:
    policy = voice_policy(config)
    info = detect_engine(config)
    speaking = False
    voices: List[Dict[str, str]] = []
    voices_error = ""
    if manager is not None:
        speaking = manager.is_speaking()
        if info["available"]:
            voices, voices_error = manager.list_voices(config)
    effective_voice = policy["voice"]
    voice_error = ""
    if (
        not effective_voice
        and policy["gender"] != "any"
        and info["available"]
    ):
        match = select_voice_for_gender(voices, policy["gender"])
        if match:
            effective_voice = str(match.get("name") or "")
        else:
            voice_error = (
                f"no {policy['gender']} voice found among installed voices"
            )
    return {
        "enabled": policy["enabled"],
        "engine": info.get("engine", ""),
        "requested_engine": info.get("requested", policy["engine"]),
        "engine_available": bool(info.get("available")),
        "executable": info.get("executable", ""),
        "engine_reason": info.get("reason", ""),
        "speaking": speaking,
        "voices": voices,
        "voices_error": voices_error,
        "gender": policy["gender"],
        "effective_voice": effective_voice,
        "voice_error": voice_error,
        "policy": policy,
    }


def voice_status_text(
    config: Optional[Dict[str, Any]] = None,
    manager: Optional["VoiceManager"] = None,
) -> str:
    status = voice_status_dict(config, manager)
    policy = status["policy"]
    engine = status["engine"] or "unavailable"
    voice_label = status.get("effective_voice") or "(system default)"
    lines = [
        f"Voice/TTS: {'enabled' if status['enabled'] else 'disabled'} | "
        f"engine={engine} | speaking={'yes' if status['speaking'] else 'no'}",
        f"Voice: {voice_label} | gender={status.get('gender', 'any')} | "
        f"rate={policy['rate']} | volume={policy['volume']}",
        f"Auto-speak: {'on' if policy['auto_speak'] else 'off'} | "
        f"output_dir={policy['output_dir']}",
    ]
    if status.get("voice_error"):
        lines.append(f"Voice selection: {status['voice_error']}.")
    if not status["engine_available"]:
        lines.append(
            f"Engine unavailable: {status['engine_reason'] or 'not found'}."
        )
        lines.append(install_hint(
            {"requested": status["requested_engine"], "engine": status["engine"]}
        ))
    else:
        if status["voices"]:
            names = [row.get("name", "") for row in status["voices"] if row.get("name")]
            preview = ", ".join(names[:6])
            if len(names) > 6:
                preview += f", +{len(names) - 6} more"
            lines.append(f"Installed voices ({len(names)}): {preview}")
        elif status["voices_error"]:
            lines.append(f"Voices: {status['voices_error']}")
        lines.append("Use /voice voices to list voice names.")
    lines.append(
        "Commands: /voice status|voices|speak <text>|save [path] | <text>|stop|"
        "auto on|off|gender male|female|any|set <voice>"
    )
    return "\n".join(lines)


def _prepare_text(text: str, max_chars: int) -> Tuple[str, bool]:
    raw = str(text or "")
    raw = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]", " ", raw)
    raw = re.sub(r"\s+", " ", raw).strip()
    if len(raw) > max_chars:
        return raw[:max_chars].rstrip() + "...", True
    return raw, False


def _sapi_env(policy: Dict[str, Any], text: str, output: str = "") -> Dict[str, str]:
    env = dict(os.environ)
    env.update(
        {
            "GRID_TTS_TEXT_B64": base64.b64encode(
                text.encode("utf-8")
            ).decode("ascii"),
            "GRID_TTS_VOICE": str(policy.get("voice") or ""),
            "GRID_TTS_RATE": str(int(policy.get("rate", 0))),
            "GRID_TTS_VOLUME": str(int(policy.get("volume", 100))),
            "GRID_TTS_OUTPUT": str(output or ""),
        }
    )
    return env


def _say_rate(rate: int) -> int:
    return max(80, min(320, 175 + int(rate) * 15))


def _espeak_speed(rate: int) -> int:
    return max(80, min(400, 175 + int(rate) * 18))


def _speech_invocation(
    info: Dict[str, Any],
    policy: Dict[str, Any],
    text: str,
    output: str = "",
) -> Tuple[List[str], Optional[Dict[str, str]]]:
    engine = info.get("engine")
    exe = str(info.get("executable") or "")
    voice = str(policy.get("voice") or "").strip()
    rate = int(policy.get("rate", 0))
    if engine == "sapi":
        args = [
            exe,
            "-NoProfile",
            "-NonInteractive",
            "-Command",
            _SAPI_SPEAK_SCRIPT,
        ]
        return args, _sapi_env(policy, text, output)
    if engine == "say":
        args = [exe]
        if voice:
            args.extend(["-v", voice])
        args.extend(["-r", str(_say_rate(rate))])
        if output:
            args.extend(["-o", output])
        args.append(text)
        return args, None
    if engine == "espeak":
        args = [exe]
        if output:
            args.extend(["-w", output])
        if voice:
            args.extend(["-v", voice])
        args.extend(["-s", str(_espeak_speed(rate))])
        args.extend(["-a", str(int(policy.get("volume", 100)) * 2)])
        args.append(text)
        return args, None
    return [], None


def _voices_invocation(
    info: Dict[str, Any], _policy: Dict[str, Any]
) -> Tuple[List[str], Optional[Dict[str, str]]]:
    engine = info.get("engine")
    exe = str(info.get("executable") or "")
    if engine == "sapi":
        return (
            [
                exe,
                "-NoProfile",
                "-NonInteractive",
                "-Command",
                _SAPI_VOICES_SCRIPT,
            ],
            dict(os.environ),
        )
    if engine == "say":
        return [exe, "-v", "?"], None
    if engine == "espeak":
        return [exe, "--voices"], None
    return [], None


def _parse_voices(engine: str, output: str) -> List[Dict[str, str]]:
    voices: List[Dict[str, str]] = []
    for line in str(output or "").splitlines():
        line = line.strip()
        if not line:
            continue
        if engine == "sapi":
            parts = [part.strip() for part in line.split("|")]
            if len(parts) >= 1 and parts[0]:
                voices.append(
                    {
                        "name": parts[0],
                        "culture": parts[1] if len(parts) > 1 else "",
                        "gender": parts[2] if len(parts) > 2 else "",
                        "age": parts[3] if len(parts) > 3 else "",
                    }
                )
        elif engine == "say":
            match = re.match(
                r"^(.+?)\s{2,}([A-Za-z]{2,3}[_-][A-Za-z0-9_-]+)\s+#", line
            )
            if match:
                voices.append(
                    {
                        "name": match.group(1).strip(),
                        "culture": match.group(2).strip(),
                        "gender": "",
                        "age": "",
                    }
                )
            elif line and not line.lower().startswith("name"):
                pieces = line.split(None, 1)
                if pieces:
                    voices.append(
                        {
                            "name": pieces[0],
                            "culture": pieces[1][:20] if len(pieces) > 1 else "",
                            "gender": "",
                            "age": "",
                        }
                    )
        elif engine == "espeak":
            if line.lower().startswith("pty") or line.startswith("Pty"):
                continue
            parts = line.split()
            if len(parts) >= 4 and parts[0].isdigit():
                voices.append(
                    {
                        "name": parts[3],
                        "culture": parts[1],
                        "gender": parts[2],
                        "age": "",
                    }
                )
    return voices


def _terminate_process(proc: Any) -> None:
    if proc is None:
        return
    try:
        if proc.poll() is not None:
            return
    except Exception as exc:
        note_swallowed(exc, "voice._terminate_process")
    try:
        if sys.platform.lower().startswith("win"):
            subprocess.run(
                ["taskkill", "/T", "/F", "/PID", str(proc.pid)],
                capture_output=True,
                timeout=5,
            )
        else:
            proc.terminate()
            try:
                proc.wait(timeout=2)
            except Exception:
                proc.kill()
    except Exception:
        try:
            proc.terminate()
        except Exception as exc:
            note_swallowed(exc, "voice._terminate_process")


def _output_suffix(config: Optional[Dict[str, Any]] = None) -> str:
    info = detect_engine(config)
    return ".aiff" if info.get("engine") == "say" else ".wav"


def _resolve_audio_path(
    raw_path: str,
    suffix: str,
    policy: Dict[str, Any],
    workspace: str,
) -> Path:
    text = str(raw_path or "").strip().strip("\"'")
    if text and text not in ("-", "default"):
        path = Path(os.path.expanduser(text))
        if not path.is_absolute():
            path = Path(workspace or os.getcwd()) / path
        if path.suffix.lower() != suffix:
            path = path.with_suffix(suffix)
    else:
        base = Path(os.path.expanduser(policy["output_dir"]))
        if not base.is_absolute():
            base = Path(workspace or os.getcwd()) / base
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        path = base / f"voice_{stamp}_{uuid.uuid4().hex[:6]}{suffix}"
    path = path.expanduser()
    path.parent.mkdir(parents=True, exist_ok=True)
    return path.resolve()


class VoiceManager:
    """Starts speech in the background, tracks one active player and caches voices."""

    def __init__(self):
        self._lock = threading.Lock()
        self._process = None
        self._cache_lock = threading.Lock()
        self._voices_cache: Dict[str, Tuple[float, List[Dict[str, str]], str]] = {}

    def is_speaking(self) -> bool:
        with self._lock:
            proc = self._process
            if proc is None:
                return False
            try:
                if proc.poll() is not None:
                    self._process = None
                    return False
            except Exception:
                self._process = None
                return False
            return True

    def stop(self) -> bool:
        with self._lock:
            proc = self._process
            self._process = None
        if proc is None:
            return False
        try:
            if proc.poll() is not None:
                return False
        except Exception:
            return False
        _terminate_process(proc)
        return True

    def resolve_voice(
        self, config: Optional[Dict[str, Any]] = None
    ) -> Tuple[str, str, str]:
        policy = voice_policy(config)
        gender = policy["gender"]
        if policy["voice"] or gender == "any":
            return policy["voice"], gender, ""
        info = detect_engine(config)
        if not info.get("available"):
            return "", gender, info.get("reason") or "TTS engine unavailable"
        voices, error = self.list_voices(config)
        match = select_voice_for_gender(voices, gender)
        if match:
            return str(match.get("name") or ""), gender, ""
        if error and not voices:
            return "", gender, f"could not list voices: {error}"
        names = ", ".join(
            str(v.get("name") or "") for v in voices[:8] if v.get("name")
        )
        detail = names or "none"
        return "", gender, (
            f"no {gender} voice found among installed voices ({detail})"
        )

    def _resolve_policy_voice(
        self,
        config: Optional[Dict[str, Any]],
        policy: Dict[str, Any],
        info: Dict[str, Any],
    ) -> Tuple[Dict[str, Any], str]:
        resolved = dict(policy)
        if resolved["voice"] or resolved["gender"] == "any":
            return resolved, ""
        if not info.get("available"):
            return resolved, ""
        voices, error = self.list_voices(config)
        match = select_voice_for_gender(voices, resolved["gender"])
        if match:
            resolved["voice"] = str(match.get("name") or "")
            resolved["voice_source"] = "gender"
            return resolved, ""
        if error and not voices:
            return resolved, f"could not list voices: {error}"
        names = ", ".join(
            str(v.get("name") or "") for v in voices[:8] if v.get("name")
        )
        return resolved, (
            f"no {resolved['gender']} voice found among installed voices "
            f"({names or 'none'})"
        )

    def list_voices(
        self,
        config: Optional[Dict[str, Any]] = None,
        force: bool = False,
    ) -> Tuple[List[Dict[str, str]], str]:
        info = detect_engine(config)
        if not info.get("available"):
            return [], info.get("reason") or "TTS engine unavailable"
        engine = str(info.get("engine") or "")
        now = time.time()
        with self._cache_lock:
            cached = self._voices_cache.get(engine)
            if cached and not force and now - cached[0] < 120:
                return list(cached[1]), cached[2]
        policy = voice_policy(config)
        args, env = _voices_invocation(info, policy)
        try:
            kwargs: Dict[str, Any] = {
                "capture_output": True,
                "text": True,
                "encoding": "utf-8",
                "errors": "replace",
                "timeout": 20,
            }
            if env is not None:
                kwargs["env"] = env
            result = subprocess.run(args, **kwargs)
            if result.returncode != 0:
                error = (
                    (result.stderr or result.stdout or "").strip()
                    or f"exit code {result.returncode}"
                )[:300]
                voices: List[Dict[str, str]] = []
            else:
                voices = _parse_voices(engine, result.stdout or "")
                error = ""
        except Exception as exc:
            voices = []
            error = str(exc)[:300]
        with self._cache_lock:
            self._voices_cache[engine] = (time.time(), voices, error)
        return list(voices), error

    def speak(
        self,
        text: str,
        config: Optional[Dict[str, Any]] = None,
        workspace: str = "",
    ) -> str:
        policy = voice_policy(config)
        if not policy["enabled"]:
            return "Error: voice is disabled (set voice.enabled=true)."
        prepared, truncated = _prepare_text(text, policy["max_chars"])
        if not prepared:
            return "Error: nothing to speak."
        info = detect_engine(config)
        if not info.get("available"):
            return f"Error: TTS engine unavailable: {info.get('reason') or 'not found'}"
        policy, selection_error = self._resolve_policy_voice(
            config, policy, info
        )
        if selection_error:
            return f"Error: {selection_error}"
        if self.is_speaking():
            self.stop()
        args, env = _speech_invocation(info, policy, prepared)
        try:
            kwargs: Dict[str, Any] = {
                "stdout": subprocess.DEVNULL,
                "stderr": subprocess.PIPE,
                "text": True,
            }
            if env is not None:
                kwargs["env"] = env
            proc = subprocess.Popen(args, **kwargs)
        except Exception as exc:
            return f"Error: could not start TTS: {exc}"
        startup_rc: Optional[int]
        try:
            startup_rc = proc.wait(timeout=0.25)
        except subprocess.TimeoutExpired:
            startup_rc = None
        except Exception:
            startup_rc = None
        if startup_rc is not None:
            err = ""
            try:
                stream = getattr(proc, "stderr", None)
                if stream is not None:
                    err = (stream.read() or "").strip()
            except Exception:
                err = ""
            if startup_rc != 0:
                return (
                    "Error: TTS failed: "
                    + (err[:300] or f"exit code {startup_rc}")
                )
            return (
                f"Spoke with {policy['voice'] or 'default voice'} "
                f"({info.get('engine')})."
            )
        with self._lock:
            self._process = proc
        note = " (truncated)" if truncated else ""
        return (
            f"Speaking with {policy['voice'] or 'default voice'} "
            f"({info.get('engine')}){note}."
        )

    def save(
        self,
        text: str,
        output_path: str,
        config: Optional[Dict[str, Any]] = None,
    ) -> str:
        policy = voice_policy(config)
        if not policy["enabled"]:
            return "Error: voice is disabled (set voice.enabled=true)."
        prepared, _truncated = _prepare_text(text, policy["max_chars"])
        if not prepared:
            return "Error: nothing to speak."
        info = detect_engine(config)
        if not info.get("available"):
            return f"Error: TTS engine unavailable: {info.get('reason') or 'not found'}"
        policy, selection_error = self._resolve_policy_voice(
            config, policy, info
        )
        if selection_error:
            return f"Error: {selection_error}"
        path = Path(output_path)
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
        except Exception as exc:
            return f"Error: could not create output folder: {exc}"
        args, env = _speech_invocation(info, policy, prepared, str(path))
        try:
            kwargs: Dict[str, Any] = {
                "capture_output": True,
                "text": True,
                "timeout": policy["timeout_seconds"],
            }
            if env is not None:
                kwargs["env"] = env
            result = subprocess.run(args, **kwargs)
        except subprocess.TimeoutExpired:
            return (
                f"Error: TTS timed out after {policy['timeout_seconds']}s."
            )
        except Exception as exc:
            return f"Error: TTS failed: {exc}"
        if result.returncode != 0:
            err = (
                (result.stderr or result.stdout or "").strip()
                or f"exit code {result.returncode}"
            )
            return f"Error: TTS failed: {err[:300]}"
        try:
            size = path.stat().st_size if path.is_file() else 0
        except OSError:
            size = 0
        if size <= 0:
            return f"Error: TTS produced no audio file at {path}."
        resolved = path.resolve()
        kb = max(1, size // 1024)
        return (
            f"Artifact: {resolved}\n"
            f"Voice saved: {resolved.name} ({kb} KB, engine={info.get('engine')})"
        )


_MANAGER_LOCK = threading.Lock()
_MANAGER: Optional[VoiceManager] = None


def get_voice_manager() -> VoiceManager:
    global _MANAGER
    with _MANAGER_LOCK:
        if _MANAGER is None:
            _MANAGER = VoiceManager()
        return _MANAGER


def reset_voice_manager() -> None:
    global _MANAGER
    with _MANAGER_LOCK:
        manager = _MANAGER
        _MANAGER = None
    if manager is not None:
        try:
            manager.stop()
        except Exception as exc:
            note_swallowed(exc, "voice.reset_voice_manager")


atexit.register(lambda: reset_voice_manager())


def voice_command(
    args: str,
    *,
    config: Optional[Dict[str, Any]] = None,
    workspace: str = "",
    save: Optional[Callable[[Dict[str, Any]], Any]] = None,
    manager: Optional[VoiceManager] = None,
) -> str:
    if config is None:
        try:
            config = load_config() or {}
        except Exception:
            config = {}
    action, arg = parse_voice_command(args)
    mgr = manager or get_voice_manager()
    if action in ("", "status"):
        return voice_status_text(config, mgr)
    if action in ("voices", "list"):
        voices, error = mgr.list_voices(config)
        if error:
            return f"Error: could not list voices: {error}"
        if not voices:
            return "No installed voices found."
        configured = voice_policy(config)["voice"].lower()
        lines = ["Installed voices:"]
        for index, voice in enumerate(voices, 1):
            name = str(voice.get("name") or "")
            marker = "*" if configured and name.lower() == configured else " "
            details = ", ".join(
                part for part in (
                    voice.get("culture", ""),
                    voice.get("gender", ""),
                    voice.get("age", ""),
                ) if part
            )
            lines.append(
                f"{marker} {index}. {name}" + (f" ({details})" if details else "")
            )
        return "\n".join(lines)
    if action in ("speak", "say"):
        if not arg.strip():
            return "Usage: /voice speak <text>"
        return mgr.speak(arg.strip(), config, workspace)
    if action == "gender":
        policy = voice_policy(config)
        want_raw = arg.strip().lower()
        if not want_raw or want_raw in ("status", "show"):
            current = policy["gender"]
            if current == "any":
                return "Voice gender: any"
            resolver = getattr(mgr, "resolve_voice", None)
            if callable(resolver):
                voice, _gender, error = resolver(config)
            else:
                voices, error = mgr.list_voices(config)
                match = select_voice_for_gender(voices, current)
                voice = str(match.get("name") or "") if match else ""
            text = f"Voice gender: {current}"
            if voice:
                text += f" (selected voice: {voice})"
            elif error:
                text += f" ({error})"
            return text
        choices = {
            "male": "male", "m": "male", "man": "male",
            "female": "female", "f": "female", "woman": "female",
            "any": "any", "default": "any", "all": "any",
        }
        if want_raw not in choices:
            return "Usage: /voice gender [male|female|any]"
        want = choices[want_raw]
        if save is None:
            return (
                "Error: voice gender can only be changed with "
                "/voice gender male|female|any (or edit config.json)."
            )
        existing = config.get("voice") if isinstance(config, dict) else {}
        voice_cfg = dict(existing) if isinstance(existing, dict) else {}
        voice_cfg["gender"] = want
        if want in ("male", "female"):
            voice_cfg["voice"] = ""
        try:
            save({"voice": voice_cfg})
        except Exception as exc:
            return f"Error: could not save voice config: {exc}"
        message = f"Voice gender set to {want}."
        if want != "any":
            voices, error = mgr.list_voices(config)
            match = select_voice_for_gender(voices, want)
            if match:
                message += f" Selected voice: {match.get('name')}."
            elif error and not voices:
                message += f" Could not list voices: {error}."
            else:
                message += (
                    " No matching installed voice found; use /voice voices "
                    "or /voice set <name>."
                )
        return message
    if action == "set":
        if not arg.strip():
            return "Usage: /voice set <voice name>"
        if save is None:
            return (
                "Error: voice selection can only be changed with "
                "/voice set <voice> (or edit config.json)."
            )
        voices, error = mgr.list_voices(config)
        if not voices:
            detail = f": {error}" if error else ""
            return f"Error: no installed voices found{detail}."
        query = arg.strip().lower()
        exact = [
            row for row in voices
            if str(row.get("name") or "").strip().lower() == query
        ]
        matches = exact or [
            row for row in voices
            if query in str(row.get("name") or "").lower()
        ]
        if not matches:
            return f"Error: no installed voice matching '{arg}'. Use /voice voices."
        if len(matches) > 1 and not exact:
            names = ", ".join(str(row.get("name") or "") for row in matches[:6])
            return f"Error: '{arg}' matches multiple voices: {names}."
        picked = matches[0]
        canonical = str(picked.get("name") or arg.strip())
        detected = voice_gender(picked) or "any"
        existing = config.get("voice") if isinstance(config, dict) else {}
        voice_cfg = dict(existing) if isinstance(existing, dict) else {}
        voice_cfg["voice"] = canonical
        voice_cfg["gender"] = detected
        try:
            save({"voice": voice_cfg})
        except Exception as exc:
            return f"Error: could not save voice config: {exc}"
        return f"Voice set to {canonical} (gender={detected})."
    if action == "save":
        if "|" not in arg:
            return "Usage: /voice save [path] | <text>"
        raw_path, text = arg.split("|", 1)
        raw_path = raw_path.strip()
        text = text.strip()
        if not text:
            return "Usage: /voice save [path] | <text>"
        policy = voice_policy(config)
        suffix = _output_suffix(config)
        path = _resolve_audio_path(raw_path, suffix, policy, workspace)
        return mgr.save(text, str(path), config)
    if action == "stop":
        return "Stopped speaking." if mgr.stop() else "No active speech."
    if action == "auto":
        policy = voice_policy(config)
        want = arg.strip().lower()
        if not want or want == "status":
            return f"Auto-speak: {'on' if policy['auto_speak'] else 'off'}"
        if want not in ("on", "off", "true", "false", "yes", "no", "1", "0"):
            return "Usage: /voice auto on|off"
        enabled = want in ("on", "true", "yes", "1")
        if save is None:
            return (
                "Error: auto-speak can only be changed with "
                "/voice auto on|off (or edit config.json)."
            )
        existing = config.get("voice") if isinstance(config, dict) else {}
        voice_cfg = dict(existing) if isinstance(existing, dict) else {}
        voice_cfg["auto_speak"] = enabled
        try:
            save({"voice": voice_cfg})
        except Exception as exc:
            return f"Error: could not save voice config: {exc}"
        return f"Auto-speak {'enabled' if enabled else 'disabled'}."
    if action in ("help", "?"):
        return (
            "Voice/TTS commands:\n"
            "  /voice status                 engine, voice, playback and auto-speak\n"
            "  /voice voices                 list installed voices with gender\n"
            "  /voice speak <text>           speak text on the host speakers\n"
            "  /voice save [path] | <text>   save speech audio (artifact)\n"
            "  /voice stop                   stop current speech\n"
            "  /voice auto on|off            speak chat replies automatically\n"
            "  /voice gender male|female|any select voice gender preference\n"
            "  /voice set <voice>            choose a specific installed voice\n"
        )
    return (
        f"Error: unknown voice command '{action}'. "
        "Use: " + ", ".join(VOICE_COMMANDS)
    )


def voice_tool(spec: str) -> str:
    """Registry tool entry point."""
    from grid_tools import Tools

    try:
        config = load_config() or {}
    except Exception:
        config = {}
    return voice_command(
        spec,
        config=config,
        workspace=str(getattr(Tools, "workspace", "") or os.getcwd()),
        save=None,
    )


def voice_auto_speak(
    text: str,
    config: Optional[Dict[str, Any]] = None,
) -> str:
    """Speak a final reply when voice.auto_speak is enabled; never raises."""
    try:
        cfg = config
        if cfg is None:
            cfg = load_config() or {}
        policy = voice_policy(cfg)
        if not policy["enabled"] or not policy["auto_speak"]:
            return ""
        raw = str(text or "").strip()
        if not raw:
            return ""
        try:
            from grid_core.text import strip_markdown

            raw = strip_markdown(raw)
        except Exception as exc:
            note_swallowed(exc, "voice.voice_auto_speak")
        if not raw.strip():
            return ""
        return get_voice_manager().speak(raw, cfg)
    except Exception:
        return ""
