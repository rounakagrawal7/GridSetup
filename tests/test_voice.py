import io
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from grid_core import voice as voice_mod
from grid_core.voice import (
    VOICE_COMMANDS,
    VoiceManager,
    _parse_voices,
    _prepare_text,
    _resolve_audio_path,
    _speech_invocation,
    detect_engine,
    normalize_gender,
    parse_voice_command,
    select_voice_for_gender,
    voice_auto_speak,
    voice_command,
    voice_gender,
    voice_policy,
    voice_status_dict,
    voice_tool,
)
from grid_orchestrator import GridOrchestrator
from grid_permissions import (
    PermissionPolicy,
    classify_tool,
    voice_is_read_only,
)
from grid_subcommands import subcommands_for
from grid_tools import Tools

SAPI_INFO = {
    "engine": "sapi",
    "requested": "auto",
    "available": True,
    "executable": "powershell.exe",
    "reason": "",
}


class FakeVoiceManager:
    def __init__(self, voices=None, speaking=False):
        self.voices = list(voices or [])
        self.speaking = speaking
        self.calls = []
        self.speak_result = "Speaking with default voice (sapi)."
        self.save_result = "Artifact: C:\\tmp\\out.wav\nVoice saved: out.wav (1 KB, engine=sapi)"
        self.stop_result = True

    def is_speaking(self):
        return self.speaking

    def list_voices(self, config=None, force=False):
        self.calls.append(("list_voices", force))
        return list(self.voices), ""

    def resolve_voice(self, config=None):
        policy = voice_policy(config)
        if policy["voice"] or policy["gender"] == "any":
            return policy["voice"], policy["gender"], ""
        match = select_voice_for_gender(self.voices, policy["gender"])
        if match:
            return str(match.get("name") or ""), policy["gender"], ""
        return "", policy["gender"], (
            f"no {policy['gender']} voice found among installed voices"
        )

    def speak(self, text, config=None, workspace=""):
        self.calls.append(("speak", text, workspace))
        return self.speak_result

    def save(self, text, output_path, config=None):
        self.calls.append(("save", text, output_path))
        return self.save_result

    def stop(self):
        self.calls.append(("stop",))
        if not self.stop_result:
            return False
        self.speaking = False
        return True


class VoicePolicyAndEngineTests(unittest.TestCase):
    def test_policy_defaults_and_clamps(self):
        policy = voice_policy({})
        self.assertTrue(policy["enabled"])
        self.assertEqual(policy["engine"], "auto")
        self.assertEqual(policy["gender"], "any")
        self.assertFalse(policy["auto_speak"])
        self.assertEqual(policy["rate"], 0)
        self.assertEqual(policy["volume"], 100)
        clamped = voice_policy(
            {
                "voice": {
                    "enabled": False,
                    "engine": "nope",
                    "gender": "F",
                    "rate": 99,
                    "volume": -5,
                    "max_chars": 1,
                    "timeout_seconds": 999,
                    "auto_speak": True,
                }
            }
        )
        self.assertFalse(clamped["enabled"])
        self.assertEqual(clamped["engine"], "auto")
        self.assertEqual(clamped["gender"], "female")
        self.assertEqual(clamped["rate"], 10)
        self.assertEqual(clamped["volume"], 0)
        self.assertEqual(clamped["max_chars"], 100)
        self.assertEqual(clamped["timeout_seconds"], 300)
        self.assertTrue(clamped["auto_speak"])
        self.assertEqual(normalize_gender("M"), "male")
        self.assertEqual(normalize_gender("Woman"), "female")
        self.assertEqual(normalize_gender("bogus"), "any")

    def test_parse_aliases(self):
        self.assertEqual(parse_voice_command(""), ("status", ""))
        self.assertEqual(parse_voice_command("say hello there"), ("speak", "hello there"))
        self.assertEqual(parse_voice_command("list"), ("voices", ""))
        self.assertEqual(parse_voice_command("save out.wav | hi"), ("save", "out.wav | hi"))
        self.assertEqual(parse_voice_command("gender female"), ("gender", "female"))
        self.assertEqual(parse_voice_command("set Zira"), ("set", "Zira"))

    def test_voice_gender_detection(self):
        self.assertEqual(voice_gender({"name": "Microsoft David Desktop", "gender": "Male"}), "male")
        self.assertEqual(voice_gender({"name": "Microsoft Zira Desktop", "gender": "Female"}), "female")
        self.assertEqual(voice_gender({"name": "Samantha", "gender": ""}), "female")
        self.assertEqual(voice_gender({"name": "Alex", "gender": ""}), "male")
        self.assertEqual(voice_gender({"name": "Novelty", "gender": ""}), "")
        voices = [
            {"name": "Microsoft David Desktop", "gender": "Male"},
            {"name": "Microsoft Zira Desktop", "gender": "Female"},
        ]
        self.assertEqual(
            select_voice_for_gender(voices, "female")["name"],
            "Microsoft Zira Desktop",
        )
        self.assertEqual(
            select_voice_for_gender(voices, "male")["name"],
            "Microsoft David Desktop",
        )
        self.assertIsNone(select_voice_for_gender(voices, "any"))

    def test_engine_detection_platforms(self):
        with mock.patch("grid_core.voice.sys.platform", "win32"), \
                mock.patch("grid_core.voice.shutil.which", side_effect=lambda name: "powershell.exe" if name == "powershell" else None):
            info = detect_engine({})
            self.assertTrue(info["available"])
            self.assertEqual(info["engine"], "sapi")
            self.assertEqual(info["executable"], "powershell.exe")

        with mock.patch("grid_core.voice.sys.platform", "darwin"), \
                mock.patch("grid_core.voice.shutil.which", side_effect=lambda name: "/usr/bin/say" if name == "say" else None):
            info = detect_engine({})
            self.assertTrue(info["available"])
            self.assertEqual(info["engine"], "say")

        with mock.patch("grid_core.voice.sys.platform", "linux"), \
                mock.patch("grid_core.voice.shutil.which", side_effect=lambda name: "/usr/bin/espeak-ng" if name == "espeak-ng" else None):
            info = detect_engine({})
            self.assertTrue(info["available"])
            self.assertEqual(info["engine"], "espeak")

        with mock.patch("grid_core.voice.sys.platform", "win32"), \
                mock.patch("grid_core.voice.shutil.which", return_value=None):
            info = detect_engine({"voice": {"engine": "say"}})
            self.assertFalse(info["available"])
            self.assertIn("macOS", info["reason"])

        with mock.patch("grid_core.voice.sys.platform", "linux"), \
                mock.patch("grid_core.voice.shutil.which", side_effect=lambda name: "/usr/bin/espeak" if name == "espeak" else None):
            info = detect_engine({"voice": {"engine": "sapi"}})
            self.assertFalse(info["available"])
            self.assertIn("Windows", info["reason"])

    def test_speech_invocations(self):
        text = "Hello ünicode"
        sapi_args, sapi_env = _speech_invocation(
            SAPI_INFO,
            voice_policy({"voice": {"voice": "Zira", "rate": 2, "volume": 80}}),
            text,
            "out.wav",
        )
        self.assertIn("powershell.exe", sapi_args[0])
        self.assertIn("System.Speech", sapi_args[-1])
        self.assertEqual(sapi_env["GRID_TTS_VOICE"], "Zira")
        self.assertEqual(sapi_env["GRID_TTS_RATE"], "2")
        self.assertEqual(sapi_env["GRID_TTS_VOLUME"], "80")
        self.assertEqual(sapi_env["GRID_TTS_OUTPUT"], "out.wav")
        import base64

        self.assertEqual(
            base64.b64decode(sapi_env["GRID_TTS_TEXT_B64"]).decode("utf-8"),
            text,
        )

        say_args, say_env = _speech_invocation(
            {"engine": "say", "executable": "/usr/bin/say"},
            voice_policy({"voice": {"voice": "Alex", "rate": 2}}),
            "hi",
            "out.aiff",
        )
        self.assertIsNone(say_env)
        self.assertEqual(say_args[:2], ["/usr/bin/say", "-v"])
        self.assertIn("Alex", say_args)
        self.assertIn("-o", say_args)
        self.assertEqual(say_args[-1], "hi")

        esp_args, esp_env = _speech_invocation(
            {"engine": "espeak", "executable": "/usr/bin/espeak"},
            voice_policy({"voice": {"voice": "en-us", "rate": -1, "volume": 50}}),
            "hello",
            "out.wav",
        )
        self.assertIsNone(esp_env)
        self.assertEqual(esp_args[0], "/usr/bin/espeak")
        self.assertIn("-w", esp_args)
        self.assertIn("out.wav", esp_args)
        self.assertIn("en-us", esp_args)
        self.assertEqual(esp_args[-1], "hello")

    def test_parse_voices(self):
        sapi = _parse_voices(
            "sapi", "Microsoft Zira Desktop|en-US|Female|Adult\n\n"
        )
        self.assertEqual(sapi[0]["name"], "Microsoft Zira Desktop")
        self.assertEqual(sapi[0]["gender"], "Female")

        say = _parse_voices("say", "Alex                en_US    # Most people recognize me\n")
        self.assertEqual(say[0]["name"], "Alex")
        self.assertEqual(say[0]["culture"], "en_US")

        espeak = _parse_voices(
            "espeak",
            "Pty Language Age/Gender VoiceName File Other\n"
            " 5  en-us       M         english-us en/en-us\n",
        )
        self.assertEqual(espeak[0]["name"], "english-us")
        self.assertEqual(espeak[0]["culture"], "en-us")
        self.assertEqual(voice_gender(espeak[0]), "male")

    def test_prepare_text_and_paths(self):
        text, truncated = _prepare_text("  Hello\x00\n  world  ", 100)
        self.assertEqual(text, "Hello world")
        self.assertFalse(truncated)
        text, truncated = _prepare_text("abcdefghij", 5)
        self.assertTrue(truncated)
        self.assertTrue(text.startswith("abcde"))
        with tempfile.TemporaryDirectory() as tmp:
            path = _resolve_audio_path(
                "clip", ".wav", voice_policy({}), tmp
            )
            self.assertEqual(path.name, "clip.wav")
            self.assertTrue(str(path).startswith(str(Path(tmp).resolve())))
            default = _resolve_audio_path(
                "", ".wav",
                voice_policy({"voice": {"output_dir": "refs/voice"}}),
                tmp,
            )
            self.assertEqual(default.parent.name, "voice")
            self.assertTrue(default.name.startswith("voice_"))
            self.assertEqual(default.suffix, ".wav")


class FakeProc:
    pid = 4242

    def __init__(self, quick_rc=None, stderr_text=""):
        self.running = True
        self.returncode = None
        self.quick_rc = quick_rc
        self.stderr = io.StringIO(stderr_text)
        self.terminated = False

    def wait(self, timeout=None):
        if self.quick_rc is not None:
            self.returncode = self.quick_rc
            return self.quick_rc
        raise subprocess.TimeoutExpired("tts", timeout)

    def poll(self):
        return None if self.running else self.returncode

    def terminate(self):
        self.terminated = True
        self.running = False
        self.returncode = 0

    def kill(self):
        self.terminate()


class VoiceManagerTests(unittest.TestCase):
    def test_list_voices_caches_results(self):
        manager = VoiceManager()
        completed = subprocess.CompletedProcess(
            args=[], returncode=0,
            stdout="Microsoft Zira Desktop|en-US|Female|Adult\n",
            stderr="",
        )
        with mock.patch("grid_core.voice.detect_engine", return_value=SAPI_INFO), \
                mock.patch("grid_core.voice.subprocess.run", return_value=completed) as run:
            voices, error = manager.list_voices({})
            self.assertEqual(error, "")
            self.assertEqual(voices[0]["name"], "Microsoft Zira Desktop")
            voices2, _ = manager.list_voices({})
            self.assertEqual(len(voices2), 1)
            self.assertEqual(run.call_count, 1)
            manager.list_voices({}, force=True)
            self.assertEqual(run.call_count, 2)

    def test_speak_background_and_stop(self):
        manager = VoiceManager()
        proc = FakeProc()
        with mock.patch("grid_core.voice.detect_engine", return_value=SAPI_INFO), \
                mock.patch("grid_core.voice.subprocess.Popen", return_value=proc), \
                mock.patch("grid_core.voice._terminate_process", side_effect=lambda p: p.terminate()):
            result = manager.speak("hello", {})
            self.assertTrue(result.startswith("Speaking with"))
            self.assertTrue(manager.is_speaking())
            self.assertTrue(manager.stop())
            self.assertFalse(manager.is_speaking())
            self.assertTrue(proc.terminated)
            self.assertFalse(manager.stop())

    def test_speak_quick_failure_reports_stderr(self):
        manager = VoiceManager()
        proc = FakeProc(quick_rc=1, stderr_text="voice not found")
        with mock.patch("grid_core.voice.detect_engine", return_value=SAPI_INFO), \
                mock.patch("grid_core.voice.subprocess.Popen", return_value=proc):
            result = manager.speak("hello", {})
        self.assertTrue(result.startswith("Error: TTS failed"))
        self.assertIn("voice not found", result)
        self.assertFalse(manager.is_speaking())

    def test_speak_quick_success(self):
        manager = VoiceManager()
        proc = FakeProc(quick_rc=0)
        with mock.patch("grid_core.voice.detect_engine", return_value=SAPI_INFO), \
                mock.patch("grid_core.voice.subprocess.Popen", return_value=proc):
            result = manager.speak("hello", {})
        self.assertTrue(result.startswith("Spoke with"))
        self.assertFalse(manager.is_speaking())

    def test_speak_disabled_and_unavailable(self):
        manager = VoiceManager()
        self.assertIn(
            "disabled",
            manager.speak("hi", {"voice": {"enabled": False}}),
        )
        self.assertIn(
            "nothing to speak",
            manager.speak("   ", {}),
        )
        with mock.patch(
            "grid_core.voice.detect_engine",
            return_value={
                "engine": "espeak", "requested": "espeak",
                "available": False, "executable": "",
                "reason": "not installed",
            },
        ):
            self.assertIn("unavailable", manager.speak("hi", {}))

    def test_gender_selects_installed_voice(self):
        manager = VoiceManager()
        voices = [
            {"name": "Microsoft David Desktop", "gender": "Male",
             "culture": "en-US", "age": "Adult"},
            {"name": "Microsoft Zira Desktop", "gender": "Female",
             "culture": "en-US", "age": "Adult"},
        ]
        proc = FakeProc()
        with mock.patch("grid_core.voice.detect_engine", return_value=SAPI_INFO), \
                mock.patch.object(manager, "list_voices", return_value=(voices, "")), \
                mock.patch("grid_core.voice.subprocess.Popen", return_value=proc) as popen:
            result = manager.speak("hello", {"voice": {"gender": "female"}})
            self.assertIn("Microsoft Zira Desktop", result)
            env = popen.call_args.kwargs["env"]
            self.assertEqual(env["GRID_TTS_VOICE"], "Microsoft Zira Desktop")

            result_male = manager.speak("hello", {"voice": {"gender": "male"}})
            self.assertIn("Microsoft David Desktop", result_male)
            env = popen.call_args.kwargs["env"]
            self.assertEqual(env["GRID_TTS_VOICE"], "Microsoft David Desktop")
        with mock.patch("grid_core.voice.detect_engine", return_value=SAPI_INFO), \
                mock.patch.object(
                    manager, "list_voices",
                    return_value=([voices[0]], ""),
                ):
            failed = manager.speak("hello", {"voice": {"gender": "female"}})
        self.assertTrue(failed.startswith("Error:"))
        self.assertIn("no female voice found", failed)

    def test_save_writes_artifact(self):
        manager = VoiceManager()
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "hello.wav"

            def fake_run(args, **kwargs):
                env = kwargs.get("env") or {}
                target = env.get("GRID_TTS_OUTPUT") or str(out)
                Path(target).write_bytes(b"RIFF" + b"0" * 500)
                return subprocess.CompletedProcess(args, 0, stdout="", stderr="")

            with mock.patch("grid_core.voice.detect_engine", return_value=SAPI_INFO), \
                    mock.patch("grid_core.voice.subprocess.run", side_effect=fake_run):
                result = manager.save("Hello", str(out), {})
            self.assertTrue(result.startswith("Artifact: "))
            self.assertIn(str(out.resolve()), result)
            self.assertIn("engine=sapi", result)
            self.assertTrue(out.is_file())

    def test_save_errors_when_no_file_or_failed(self):
        manager = VoiceManager()
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "missing.wav"
            with mock.patch("grid_core.voice.detect_engine", return_value=SAPI_INFO), \
                    mock.patch(
                        "grid_core.voice.subprocess.run",
                        return_value=subprocess.CompletedProcess([], 0, "", ""),
                    ):
                result = manager.save("Hello", str(out), {})
            self.assertTrue(result.startswith("Error:"))
            self.assertIn("no audio file", result)

            with mock.patch("grid_core.voice.detect_engine", return_value=SAPI_INFO), \
                    mock.patch(
                        "grid_core.voice.subprocess.run",
                        return_value=subprocess.CompletedProcess([], 1, "", "boom"),
                    ):
                result = manager.save("Hello", str(out), {})
            self.assertTrue(result.startswith("Error:"))
            self.assertIn("boom", result)


class VoiceCommandTests(unittest.TestCase):
    def test_status_voices_speak_save_stop(self):
        manager = FakeVoiceManager(
            voices=[
                {"name": "Microsoft Zira Desktop", "culture": "en-US",
                 "gender": "Female", "age": "Adult"},
                {"name": "Microsoft David Desktop", "culture": "en-US",
                 "gender": "Male", "age": "Adult"},
            ]
        )
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch("grid_core.voice.detect_engine", return_value=SAPI_INFO):
            config = {"voice": {"voice": "Microsoft Zira Desktop"}}
            status = voice_command("status", config=config, manager=manager)
            self.assertIn("Voice/TTS: enabled", status)
            self.assertIn("Microsoft Zira Desktop", status)

            voices = voice_command("voices", config=config, manager=manager)
            self.assertIn("* 1. Microsoft Zira Desktop", voices)
            self.assertIn("Microsoft David Desktop", voices)

            spoke = voice_command(
                "say Hello from GRID", config=config, manager=manager,
                workspace=tmp,
            )
            self.assertIn("Speaking", spoke)
            self.assertEqual(manager.calls[-1][0], "speak")
            self.assertEqual(manager.calls[-1][1], "Hello from GRID")

            saved = voice_command(
                "save clip | Hello there", config=config,
                manager=manager, workspace=tmp,
            )
            self.assertIn("Artifact:", saved)
            self.assertEqual(manager.calls[-1][0], "save")
            self.assertEqual(manager.calls[-1][1], "Hello there")
            self.assertEqual(Path(manager.calls[-1][2]).name, "clip.wav")

            default_saved = voice_command(
                "save | Default path", config=config,
                manager=manager, workspace=tmp,
            )
            self.assertIn("Artifact:", default_saved)
            self.assertTrue(
                Path(manager.calls[-1][2]).name.startswith("voice_")
            )

            self.assertIn("Stopped", voice_command("stop", config=config, manager=manager))
            manager.stop_result = False
            self.assertIn("No active speech", voice_command("stop", config=config, manager=manager))

    def test_gender_and_set_commands(self):
        manager = FakeVoiceManager(
            voices=[
                {"name": "Microsoft David Desktop", "culture": "en-US",
                 "gender": "Male", "age": "Adult"},
                {"name": "Microsoft Zira Desktop", "culture": "en-US",
                 "gender": "Female", "age": "Adult"},
            ]
        )
        saved = []
        with mock.patch("grid_core.voice.detect_engine", return_value=SAPI_INFO):
            self.assertEqual(
                voice_command("gender", config={}, manager=manager),
                "Voice gender: any",
            )
            self.assertIn(
                "Usage", voice_command("gender maybe", config={}, manager=manager)
            )
            self.assertIn(
                "Error", voice_command("gender female", config={}, manager=manager)
            )
            msg = voice_command(
                "gender female",
                config={"voice": {"voice": "Microsoft David Desktop"}},
                manager=manager,
                save=lambda update: saved.append(update),
            )
            self.assertIn("Voice gender set to female", msg)
            self.assertIn("Microsoft Zira Desktop", msg)
            self.assertEqual(
                saved[-1],
                {"voice": {"voice": "", "gender": "female"}},
            )
            status = voice_command(
                "gender", config={"voice": {"gender": "female"}},
                manager=manager,
            )
            self.assertIn("Voice gender: female", status)
            self.assertIn("Microsoft Zira Desktop", status)

            self.assertIn(
                "Usage", voice_command("set", config={}, manager=manager)
            )
            self.assertIn(
                "Error", voice_command("set Unknown", config={}, manager=manager)
            )
            set_msg = voice_command(
                "set Microsoft David Desktop",
                config={"voice": {}},
                manager=manager,
                save=lambda update: saved.append(update),
            )
            self.assertIn("Voice set to Microsoft David Desktop", set_msg)
            self.assertEqual(
                saved[-1],
                {"voice": {
                    "voice": "Microsoft David Desktop",
                    "gender": "male",
                }},
            )

    def test_usage_and_auto_toggle(self):
        manager = FakeVoiceManager()
        saved = []
        with mock.patch("grid_core.voice.detect_engine", return_value=SAPI_INFO):
            self.assertIn("Usage", voice_command("speak", config={}, manager=manager))
            self.assertIn("Usage", voice_command("save hello", config={}, manager=manager))
            self.assertIn("Usage", voice_command("save out.wav | ", config={}, manager=manager))
            self.assertEqual(
                voice_command("auto", config={}, manager=manager),
                "Auto-speak: off",
            )
            self.assertIn("Usage", voice_command("auto maybe", config={}, manager=manager))
            self.assertIn(
                "Error", voice_command("auto on", config={}, manager=manager)
            )
            msg = voice_command(
                "auto on",
                config={"voice": {"voice": "Zira"}},
                manager=manager,
                save=lambda update: saved.append(update),
            )
            self.assertIn("enabled", msg)
            self.assertEqual(
                saved,
                [{"voice": {"voice": "Zira", "auto_speak": True}}],
            )
            self.assertIn("unknown", voice_command("bogus", config={}, manager=manager))

    def test_status_dict_and_tool_entry(self):
        manager = FakeVoiceManager(voices=[{"name": "Zira"}], speaking=True)
        with mock.patch("grid_core.voice.detect_engine", return_value=SAPI_INFO):
            status = voice_status_dict({}, manager)
            self.assertTrue(status["enabled"])
            self.assertEqual(status["engine"], "sapi")
            self.assertTrue(status["speaking"])
            self.assertEqual(status["voices"][0]["name"], "Zira")

        old_policy = Tools.policy
        Tools.policy = None
        try:
            with mock.patch("grid_core.voice.load_config", return_value={"voice": {}}), \
                    mock.patch("grid_core.voice.get_voice_manager", return_value=manager), \
                    mock.patch("grid_core.voice.detect_engine", return_value=SAPI_INFO):
                out = voice_tool("voices")
        finally:
            Tools.policy = old_policy
        self.assertIn("Zira", out)

    def test_auto_speak(self):
        manager = FakeVoiceManager()
        with mock.patch("grid_core.voice.get_voice_manager", return_value=manager):
            self.assertEqual(voice_auto_speak("hello", {"voice": {}}), "")
            self.assertEqual(
                voice_auto_speak("hello", {"voice": {"auto_speak": False}}),
                "",
            )
            result = voice_auto_speak(
                "**Hello** world",
                {"voice": {"auto_speak": True}},
            )
        self.assertIn("Speaking", result)
        self.assertEqual(manager.calls[-1][0], "speak")
        self.assertIn("Hello world", manager.calls[-1][1])


class VoiceIntegrationTests(unittest.TestCase):
    def test_tool_registration_and_permissions(self):
        self.assertIn("voice", Tools.registry)
        self.assertIn("voice:", Tools.SCHEMA)
        self.assertEqual(classify_tool("voice"), "local_write")
        self.assertTrue(voice_is_read_only("status"))
        self.assertTrue(voice_is_read_only("voices"))
        self.assertTrue(voice_is_read_only("stop"))
        self.assertFalse(voice_is_read_only("speak hello"))
        self.assertFalse(voice_is_read_only("save out.wav | hi"))
        readonly = PermissionPolicy({"mode": "read_only"})
        self.assertTrue(readonly.allow("voice", "status")[0])
        self.assertFalse(readonly.allow("voice", "speak hi")[0])
        ask = PermissionPolicy({"mode": "ask"})
        self.assertTrue(ask.allow("voice", "voices")[0])
        self.assertFalse(ask.allow("voice", "speak hi")[0])
        names = [row["name"] for row in subcommands_for("voice")]
        for expected in VOICE_COMMANDS:
            self.assertIn(expected, names)
        self.assertEqual(len(names), len(VOICE_COMMANDS))

    def test_auto_detect_speak_aloud(self):
        class FakeBackend:
            type = "fake"
            model = "fake-model"

            def chat(self, messages, temperature=0.3):
                return "ok"

        orch = GridOrchestrator(FakeBackend(), None)
        self.assertEqual(
            orch._auto_detect_tool("say hello out loud", ""),
            ("voice", "speak hello"),
        )
        self.assertEqual(
            orch._auto_detect_tool("speak out loud: good morning", ""),
            ("voice", "speak good morning"),
        )


if __name__ == "__main__":
    unittest.main()
