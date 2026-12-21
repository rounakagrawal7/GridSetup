import contextlib
import importlib.util
import io
import json
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from grid_skilldocs import SkillDocManager


ROOT = Path(__file__).resolve().parent.parent
MOTION_SCRIPT = ROOT / "skill_library" / "motion-video" / "scripts" / "motion_qa.py"


def load_motion_module():
    spec = importlib.util.spec_from_file_location("grid_motion_qa", MOTION_SCRIPT)
    module = importlib.util.module_from_spec(spec)
    assert spec and spec.loader
    spec.loader.exec_module(module)
    return module


class PaperMotionSkillTests(unittest.TestCase):
    def test_skills_validate_and_load_references(self):
        manager = SkillDocManager()
        for name in ("paper-figures", "motion-video"):
            self.assertIn(name, manager.skills, name)
            doc = manager.skills[name]
            self.assertEqual(doc.error, "", name)
            self.assertEqual(doc.source, "builtin")
            self.assertEqual(doc.license, "MIT")
            self.assertIn("GRID", doc.metadata.get("author", ""))
            loaded = manager.load_text(name)
            self.assertIn(f"Skill: {name}", loaded)
            path = ROOT / "skill_library" / name / "SKILL.md"
            self.assertLess(len(path.read_text(encoding="utf-8").splitlines()), 500, name)

        paper = manager.load_text("paper-figures")
        self.assertIn("multi-variant-workflow.md", paper)
        self.assertIn("latex-and-vector-export.md", paper)
        self.assertIn("proofread-checklist.md", paper)
        self.assertIn("figures", paper)
        workflow = manager.read_text(
            "paper-figures/references/multi-variant-workflow.md"
        )
        self.assertIn("variants", workflow.lower())
        self.assertIn("decision.md", workflow)
        latex = manager.read_text(
            "paper-figures/references/latex-and-vector-export.md"
        )
        self.assertIn("\\includegraphics", latex)
        self.assertIn("pdf.fonttype", latex)
        self.assertIn("booktabs", latex)
        proof = manager.read_text(
            "paper-figures/references/proofread-checklist.md"
        )
        self.assertIn("Data integrity", proof)
        self.assertIn("palette_check.py", proof)
        self.assertIn("Alt text", proof)

        motion = manager.load_text("motion-video")
        self.assertIn("motion_qa.py", motion)
        self.assertIn("storyboard", motion.lower())
        self.assertIn("captions.srt", motion)
        self.assertIn("contact_sheet", motion)
        pacing = manager.read_text(
            "motion-video/references/storyboard-and-pacing.md"
        )
        self.assertIn('"scenes"', pacing)
        self.assertIn("120-170 wpm", pacing)
        render = manager.read_text("motion-video/references/render-and-qa.md")
        self.assertIn("-14 LUFS", render)
        self.assertIn("video doctor", render)
        self.assertIn("contact_sheet", render)

    def test_scripts_exist_and_compile(self):
        scripts = [
            "skill_library/paper-figures/SKILL.md",
            "skill_library/motion-video/SKILL.md",
            "skill_library/motion-video/scripts/motion_qa.py",
        ]
        for rel in scripts:
            self.assertTrue((ROOT / rel).is_file(), rel)
        result = subprocess.run(
            [__import__("sys").executable, "-m", "py_compile", str(MOTION_SCRIPT)],
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        )
        self.assertEqual(result.returncode, 0, result.stderr)


class MotionQaUnitTests(unittest.TestCase):
    def setUp(self):
        self.q = load_motion_module()

    def storyboard(self):
        return {
            "title": "Meeting Notes in 20 seconds",
            "fps": 30,
            "width": 1920,
            "height": 1080,
            "wpm": 150,
            "contact_sheet_count": 12,
            "contact_sheet_columns": 4,
            "scenes": [
                {
                    "id": "hook",
                    "duration": 2.0,
                    "text": "Meetings end but the follow-up gets lost.",
                    "visual": "Two cards",
                },
                {
                    "id": "solve",
                    "text": "Meeting Notes turns a local transcript into decisions and actions.",
                    "visual": "Transcript to cards",
                },
                {
                    "id": "cta",
                    "duration": 3.5,
                    "caption": "Try GRID locally",
                    "visual": "End card",
                },
            ],
        }

    def test_plan_is_frame_accurate_deterministic_and_caption_safe(self):
        plan = self.q.build_plan(self.storyboard())
        self.assertEqual(plan["fps"], 30)
        self.assertEqual(plan["width"], 1920)
        self.assertEqual(plan["height"], 1080)
        self.assertEqual(len(plan["scenes"]), 3)
        hook, solve, cta = plan["scenes"]
        self.assertEqual(hook["frames"], 60)
        self.assertEqual(hook["start_frame"], 0)
        self.assertEqual(hook["start_seconds"], 0.0)
        self.assertEqual(hook["end_seconds"], 2.0)
        self.assertEqual(solve["start_frame"], 60)
        self.assertEqual(solve["duration_seconds"], 4.0)  # 10 words at 150 wpm
        self.assertEqual(solve["frames"], 120)
        self.assertEqual(cta["frames"], 105)
        self.assertEqual(cta["end_seconds"], 9.5)
        self.assertEqual(plan["total_frames"], 60 + 120 + 105)
        self.assertEqual(plan["duration_seconds"], 9.5)
        self.assertEqual(plan, self.q.build_plan(self.storyboard()))
        self.assertTrue(plan["captions"])
        scenes_by_id = {scene["id"]: scene for scene in plan["scenes"]}
        for cue in plan["captions"]:
            self.assertLessEqual(len(cue["text"]), 48)
            self.assertGreater(cue["end_seconds"], cue["start_seconds"])
            scene = scenes_by_id[cue["scene_id"]]
            self.assertGreaterEqual(cue["start_seconds"], scene["start_seconds"])
            self.assertLessEqual(cue["end_seconds"], scene["end_seconds"])
        self.assertIn("Try GRID locally", [cue["text"] for cue in plan["captions"]])
        sheet = plan["contact_sheet"]
        self.assertEqual(sheet["count"], 12)
        self.assertEqual(sheet["columns"], 4)
        self.assertEqual(sheet["rows"], 3)
        self.assertEqual(len(sheet["times"]), 12)
        self.assertTrue(all(0 < value < 9.5 for value in sheet["times"]))
        self.assertEqual(sheet["times"], self.q.contact_sheet_times(9.5, 12))

    def test_plan_warnings_and_validation(self):
        board = self.storyboard()
        board["width"] = 1921
        board["scenes"][0]["duration"] = 0.5
        board["scenes"][2]["duration"] = 20.0
        board["scenes"][2]["text"] = "This scene has far too many words for the time allotted so the narration warning should definitely fire in the plan output."
        plan = self.q.build_plan(board)
        joined = " ".join(plan["warnings"]).lower()
        self.assertIn("short", joined)
        self.assertIn("long", joined)
        self.assertIn("fast", joined)
        self.assertIn("even", joined)

        bad_boards = [
            None,
            {"scenes": []},
            {"fps": 0, "scenes": [{"id": "a", "duration": 2}]},
            {"wpm": 10, "scenes": [{"id": "a", "duration": 2}]},
            {"scenes": [{"id": "a", "duration": 2}, {"id": "a", "duration": 2}]},
            {"scenes": [{"id": "a", "duration": -1}]},
            {"scenes": [{"id": "a", "duration": 700}]},
            {"scenes": [{"id": f"s{i}", "duration": 1} for i in range(101)]},
        ]
        for board in bad_boards:
            with self.subTest(board=board):
                with self.assertRaises(self.q.MotionPlanError):
                    self.q.build_plan(board)
        with self.assertRaises(self.q.MotionPlanError):
            self.q.contact_sheet_times(0, 12)
        with self.assertRaises(self.q.MotionPlanError):
            self.q.contact_sheet_times(10, 0)
        self.assertEqual(
            self.q.split_caption("word " * 30, 20),
            ["word word word word"] * 7 + ["word word"],
        )

    def test_captions_srt_vtt_and_assets(self):
        plan = self.q.build_plan(self.storyboard())
        srt = self.q.write_srt(plan["captions"])
        vtt = self.q.write_vtt(plan["captions"])
        self.assertTrue(srt.startswith("1\n00:00:00,000 --> "))
        self.assertTrue(vtt.startswith("WEBVTT\n"))
        self.assertIn("00:00:02.000 -->", vtt)
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "plan"
            files = self.q.write_assets(plan, out)
            for path in files.values():
                self.assertTrue(Path(path).is_file(), path)
            timeline = json.loads((out / "timeline.json").read_text(encoding="utf-8"))
            self.assertEqual(timeline, plan)
            sheet = json.loads((out / "contact_sheet.json").read_text(encoding="utf-8"))
            self.assertEqual(len(sheet["times"]), 12)
            self.assertIn("note", sheet)

    def test_contact_sheet_command_and_video_evaluation(self):
        plan = self.q.build_plan(self.storyboard())
        command = self.q.build_contact_sheet_command(
            "final.mp4", "sheet.png", [0.5, 1.0], fps=30, columns=2
        )
        self.assertEqual(command[0], "ffmpeg")
        self.assertIn("select='eq(n\\,15)+eq(n\\,30)'", command[5])
        self.assertIn("tile=2x1", command[5])
        self.assertEqual(command[-1], "sheet.png")
        with self.assertRaises(self.q.MotionPlanError):
            self.q.build_contact_sheet_command("final.mp4", "sheet.png", [])
        probe = {
            "path": "final.mp4",
            "duration_seconds": 9.5,
            "width": 1920,
            "height": 1080,
            "fps": 30.0,
            "has_audio": True,
        }
        self.assertTrue(self.q.evaluate_video(probe, plan)["ok"])
        mismatch = dict(probe, width=1080, has_audio=False, duration_seconds=8.0)
        report = self.q.evaluate_video(mismatch, plan)
        self.assertFalse(report["ok"])
        warnings = " ".join(report["warnings"]).lower()
        self.assertIn("resolution", warnings)
        self.assertIn("audio", warnings)
        self.assertIn("duration", warnings)

    def test_probe_video_parses_fake_ffprobe(self):
        fake = {
            "format": {"duration": "9.5", "size": "12345"},
            "streams": [
                {
                    "codec_type": "video",
                    "codec_name": "h264",
                    "width": 1920,
                    "height": 1080,
                    "avg_frame_rate": "30/1",
                },
                {
                    "codec_type": "audio",
                    "codec_name": "aac",
                    "sample_rate": "48000",
                    "channels": 2,
                },
            ],
        }
        completed = subprocess.CompletedProcess(
            args=["ffprobe"], returncode=0, stdout=json.dumps(fake), stderr=""
        )
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "final.mp4"
            path.write_bytes(b"fake")
            with mock.patch.object(self.q.shutil, "which", return_value="ffprobe"), mock.patch.object(
                self.q.subprocess, "run", return_value=completed
            ):
                probe = self.q.probe_video(path)
            self.assertEqual(probe["width"], 1920)
            self.assertEqual(probe["fps"], 30.0)
            self.assertEqual(probe["duration_seconds"], 9.5)
            self.assertTrue(probe["has_audio"])
            self.assertEqual(probe["audio_codec"], "aac")
            with self.assertRaises(self.q.MotionPlanError):
                self.q.probe_video(Path(tmp) / "missing.mp4")

    def test_cli_plan_writes_files_and_rejects_bad_storyboard(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            storyboard = base / "storyboard.json"
            storyboard.write_text(json.dumps(self.storyboard()), encoding="utf-8")
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                code = self.q.main(
                    ["plan", str(storyboard), "--out", str(base / "plan"), "--json"]
                )
            self.assertEqual(code, 0)
            payload = json.loads(out.getvalue())
            self.assertTrue(payload["ok"])
            self.assertEqual(payload["plan"]["total_frames"], 285)
            self.assertTrue((base / "plan" / "timeline.json").is_file())
            self.assertTrue((base / "plan" / "captions.srt").is_file())
            self.assertTrue((base / "plan" / "captions.vtt").is_file())
            bad = base / "bad.json"
            bad.write_text(json.dumps({"scenes": []}), encoding="utf-8")
            err = io.StringIO()
            with contextlib.redirect_stderr(err):
                self.assertEqual(
                    self.q.main(["plan", str(bad), "--out", str(base / "bad")]), 1
                )
            self.assertIn("Motion plan error", err.getvalue())


if __name__ == "__main__":
    unittest.main()
