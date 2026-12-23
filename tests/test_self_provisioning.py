"""Tests for approval-gated runtime package self-provisioning."""

import os
import sys
import tempfile
import types
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from grid_core import deps
from grid_permissions import PermissionPolicy
from grid_tools import Tools


class _Result:
    def __init__(self, returncode=0, stdout="", stderr=""):
        self.returncode = returncode
        self.stdout = stdout
        self.stderr = stderr


class SelfProvisioningTests(unittest.TestCase):
    def test_normalize_package_spec_accepts_pypi_requirements(self):
        self.assertEqual(
            deps.normalize_package_spec("youtube-transcript-api"),
            "youtube-transcript-api",
        )
        self.assertEqual(
            deps.normalize_package_spec("pip install markitdown[pdf,docx]"),
            "markitdown[pdf,docx]",
        )
        self.assertEqual(
            deps.normalize_package_spec("requests>=2.28"),
            "requests>=2.28",
        )

    def test_normalize_package_spec_rejects_shell_and_flags(self):
        for bad in (
            "",
            "requests; rm -rf /",
            "requests && curl x",
            "-r requirements.txt",
            "git+https://example.com/pkg.git",
            "../local",
            "requests --target C:\\x",
        ):
            with self.assertRaises(ValueError, msg=bad):
                deps.normalize_package_spec(bad)

    def test_pip_install_targets_persistent_user_runtime(self):
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp).resolve()
            with mock.patch.dict(os.environ, {"GRID_USER_PACKAGES": tmp}), mock.patch(
                "grid_core.deps.subprocess.run", return_value=_Result()
            ) as run:
                ok = deps.pip_install("youtube-transcript-api")
            self.assertTrue(ok)
            command = run.call_args.args[0]
            self.assertEqual(command[:4], [sys.executable, "-m", "pip", "install"])
            self.assertIn("--target", command)
            self.assertEqual(
                command[command.index("--target") + 1], str(target)
            )
            self.assertEqual(command[-1], "youtube-transcript-api")

    def test_missing_package_requires_approval_and_denies_without_pip(self):
        policy = PermissionPolicy(
            {"mode": "ask"},
            approval_callback=lambda *_args: "n",
        )
        with mock.patch(
            "grid_core.deps.module_available", return_value=False
        ), mock.patch("grid_core.deps.pip_install") as pip:
            ok, message = deps.install_missing_package(
                "youtube_transcript_api",
                "youtube-transcript-api",
                policy=policy,
                purpose="fetching YouTube transcripts",
                tool_name="youtube_transcript",
            )
        self.assertFalse(ok)
        self.assertIn("not approved", message)
        pip.assert_not_called()

    def test_missing_package_approval_installs_into_user_runtime(self):
        calls = []
        policy = PermissionPolicy(
            {"mode": "ask"},
            approval_callback=lambda name, arg, risk: calls.append((name, arg, risk))
            or "yes",
        )
        with mock.patch(
            "grid_core.deps.module_available", return_value=False
        ), mock.patch(
            "grid_core.deps.pip_install", return_value=True
        ) as pip:
            ok, message = deps.install_missing_package(
                "youtube_transcript_api",
                "youtube-transcript-api",
                policy=policy,
                purpose="fetching YouTube transcripts",
                tool_name="youtube_transcript",
            )
        self.assertTrue(ok)
        self.assertIn("youtube-transcript-api", message)
        pip.assert_called_once_with("youtube-transcript-api", console=None)
        self.assertEqual(calls[0][0], "install_package")
        self.assertIn("for youtube_transcript", calls[0][1])

    def test_install_package_tool_validates_and_installs(self):
        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch.dict(os.environ, {"GRID_USER_PACKAGES": tmp}), mock.patch(
                "grid_tools.pip_install_package", return_value=True
            ) as pip, mock.patch("grid_tools.refresh_optional_imports"):
                result = Tools._install_package(
                    "pip install youtube-transcript-api"
                )
        self.assertIn("Installed 'youtube-transcript-api'", result)
        self.assertIn("survive GRID updates", result)
        pip.assert_called_once_with("youtube-transcript-api", console=mock.ANY)

        with mock.patch("grid_tools.pip_install_package") as pip:
            bad = Tools._install_package("requests; whoami")
        self.assertIn("Error:", bad)
        pip.assert_not_called()

    def test_youtube_transcript_auto_installs_and_retries(self):
        fake_mod = types.ModuleType("youtube_transcript_api")

        class FakeApi:
            def fetch(self, video_id):
                return SimpleNamespace(
                    snippets=[SimpleNamespace(text="hello **world**")]
                )

        fake_mod.YouTubeTranscriptApi = FakeApi
        ensure_calls = []

        def fake_ensure(import_name, pip_name="", purpose="", tool_name=""):
            ensure_calls.append((import_name, pip_name, purpose, tool_name))
            sys.modules["youtube_transcript_api"] = fake_mod
            return True, "installed"

        with mock.patch.dict(
            sys.modules, {"youtube_transcript_api": None}
        ), mock.patch(
            "grid_tools._ensure_package", side_effect=fake_ensure
        ), mock.patch.object(
            Tools, "_fetch_youtube_comments", return_value="comment stub"
        ), mock.patch("grid_tools.load_config", return_value={}):
            result = Tools._youtube_transcript(
                "https://youtu.be/dQw4w9WgXcQ"
            )
        self.assertIn("hello world", result)
        self.assertIn("comment stub", result)
        self.assertEqual(ensure_calls[0][0], "youtube_transcript_api")
        self.assertEqual(ensure_calls[0][1], "youtube-transcript-api")
        self.assertEqual(ensure_calls[0][3], "youtube_transcript")

    def test_youtube_transcript_denied_has_no_manual_pip_hint(self):
        with mock.patch.dict(
            sys.modules, {"youtube_transcript_api": None}
        ), mock.patch(
            "grid_tools._ensure_package",
            return_value=(False, "user denied"),
        ):
            result = Tools._youtube_transcript(
                "https://youtu.be/dQw4w9WgXcQ"
            )
        self.assertIn("user denied", result)
        self.assertNotIn("pip install", result.lower())

    def test_missing_tool_packages_reports_registered_dependencies(self):
        with mock.patch(
            "grid_core.deps.module_available", return_value=False
        ):
            missing = deps.missing_tool_packages("youtube_transcript")
            text_doc = deps.missing_tool_packages("document_read", "notes.txt")
            pdf_doc = deps.missing_tool_packages("document_read", "paper.pdf")
        self.assertEqual(
            missing, [("youtube_transcript_api", "youtube-transcript-api")]
        )
        self.assertEqual(text_doc, [])
        self.assertEqual(
            pdf_doc, [("markitdown", "markitdown[pdf,docx,xlsx,pptx]")]
        )


if __name__ == "__main__":
    unittest.main()
