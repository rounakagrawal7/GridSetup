"""Deterministic local motion/explainer planning and QA for GRID.

Standard library only. Builds a frame-accurate timeline + SRT/VTT captions +
contact-sheet schedule from a storyboard JSON, and can probe/contact-sheet an
existing MP4 when local ffprobe/ffmpeg are installed. No network, no cloud
video generation and no auto-install.

Storyboard JSON:
{
  "title": "How GRID Meeting Notes works",
  "fps": 30,
  "width": 1920,
  "height": 1080,
  "wpm": 150,
  "contact_sheet_count": 12,
  "contact_sheet_columns": 4,
  "scenes": [
    {"id": "hook", "duration": 3.0, "text": "Short narration line.",
     "caption": "Optional on-screen caption", "visual": "Title card"}
  ]
}
"""

from __future__ import annotations

import argparse
import json
import math
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional


DEFAULT_FPS = 30
DEFAULT_WPM = 150
DEFAULT_CAPTION_CHARS = 48
MAX_SCENES = 100


class MotionPlanError(ValueError):
    """Raised for invalid storyboard or media QA input."""


def _round(value: float, places: int = 3) -> float:
    return round(float(value), places)


def _finite_positive(value: Any, label: str) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError) as exc:
        raise MotionPlanError(f"{label} must be a number") from exc
    if not math.isfinite(number) or number <= 0:
        raise MotionPlanError(f"{label} must be a positive finite number")
    return number


def split_caption(text: str, max_chars: int = DEFAULT_CAPTION_CHARS) -> List[str]:
    """Greedily split caption text into readable chunks without cutting words."""
    words = str(text or "").split()
    if not words:
        return []
    max_chars = max(12, int(max_chars))
    chunks: List[str] = []
    current = ""
    for word in words:
        candidate = word if not current else f"{current} {word}"
        if len(candidate) <= max_chars:
            current = candidate
            continue
        if current:
            chunks.append(current)
        while len(word) > max_chars:
            chunks.append(word[:max_chars])
            word = word[max_chars:]
        current = word
    if current:
        chunks.append(current)
    return chunks


def contact_sheet_times(duration: float, count: int = 12) -> List[float]:
    duration = _finite_positive(duration, "duration")
    try:
        count = int(count)
    except (TypeError, ValueError) as exc:
        raise MotionPlanError("contact sheet count must be an integer") from exc
    if count < 1 or count > 60:
        raise MotionPlanError("contact sheet count must be between 1 and 60")
    return [_round(duration * (index + 0.5) / count) for index in range(count)]


def _scene_caption_chunks(scene: Dict[str, Any], max_chars: int) -> List[str]:
    raw = scene.get("captions")
    if isinstance(raw, (list, tuple)) and raw:
        chunks: List[str] = []
        for item in raw:
            chunks.extend(split_caption(str(item or ""), max_chars))
        return [chunk for chunk in chunks if chunk]
    text = str(scene.get("caption") or scene.get("text") or scene.get("narration") or "").strip()
    return split_caption(text, max_chars)


def build_plan(storyboard: Dict[str, Any]) -> Dict[str, Any]:
    if not isinstance(storyboard, dict):
        raise MotionPlanError("storyboard must be a JSON object")
    try:
        fps = int(storyboard.get("fps", DEFAULT_FPS))
    except (TypeError, ValueError) as exc:
        raise MotionPlanError("fps must be an integer") from exc
    if fps < 1 or fps > 120:
        raise MotionPlanError("fps must be between 1 and 120")
    width = int(_finite_positive(storyboard.get("width", 1920), "width"))
    height = int(_finite_positive(storyboard.get("height", 1080), "height"))
    if width > 7680 or height > 7680:
        raise MotionPlanError("width/height must be <= 7680")
    wpm = _finite_positive(storyboard.get("wpm", DEFAULT_WPM), "wpm")
    if wpm < 60 or wpm > 260:
        raise MotionPlanError("wpm must be between 60 and 260")
    try:
        caption_chars = int(storyboard.get("caption_chars", DEFAULT_CAPTION_CHARS))
    except (TypeError, ValueError) as exc:
        raise MotionPlanError("caption_chars must be an integer") from exc
    caption_chars = max(16, min(100, caption_chars))
    scenes_raw = storyboard.get("scenes")
    if not isinstance(scenes_raw, (list, tuple)) or not scenes_raw:
        raise MotionPlanError("storyboard must include a non-empty scenes list")
    if len(scenes_raw) > MAX_SCENES:
        raise MotionPlanError(f"storyboard supports at most {MAX_SCENES} scenes")
    warnings: List[str] = []
    if width % 2 or height % 2:
        warnings.append("width/height should be even for common video codecs")
    scenes: List[Dict[str, Any]] = []
    captions: List[Dict[str, Any]] = []
    seen_ids = set()
    start_frame = 0
    for index, raw_scene in enumerate(scenes_raw, start=1):
        if not isinstance(raw_scene, dict):
            raise MotionPlanError(f"scene {index} must be an object")
        scene_id = str(raw_scene.get("id") or f"s{index}").strip()[:40]
        if not scene_id:
            scene_id = f"s{index}"
        if scene_id in seen_ids:
            raise MotionPlanError(f"duplicate scene id: {scene_id}")
        seen_ids.add(scene_id)
        raw_duration = raw_scene.get("duration")
        if raw_duration is None:
            words = len(str(raw_scene.get("text") or raw_scene.get("narration") or "").split())
            raw_duration = max(1.5, round(max(1, words) / wpm * 60.0, 1))
            if words == 0:
                raw_duration = 2.0
        duration = _finite_positive(raw_duration, f"scene {scene_id} duration")
        if duration > 600:
            raise MotionPlanError(f"scene {scene_id} duration is too long (max 600s)")
        frames = max(1, int(round(duration * fps)))
        actual_duration = frames / fps
        if actual_duration < 1.2:
            warnings.append(f"scene {scene_id} is very short ({actual_duration:.2f}s)")
        if actual_duration > 12.0:
            warnings.append(f"scene {scene_id} is long ({actual_duration:.2f}s); consider splitting")
        words_text = str(raw_scene.get("text") or raw_scene.get("narration") or "").strip()
        word_count = len(words_text.split())
        if words_text:
            spoken_wpm = word_count / actual_duration * 60.0
            if spoken_wpm > wpm * 1.45:
                warnings.append(
                    f"scene {scene_id} narration is fast (~{spoken_wpm:.0f} wpm vs target {wpm:.0f})"
                )
            elif word_count >= 3 and spoken_wpm < wpm * 0.45:
                warnings.append(
                    f"scene {scene_id} narration is sparse (~{spoken_wpm:.0f} wpm vs target {wpm:.0f})"
                )
        scene_captions = _scene_caption_chunks(raw_scene, caption_chars)
        scene_out = {
            "id": scene_id,
            "index": index,
            "start_frame": start_frame,
            "frames": frames,
            "start_seconds": _round(start_frame / fps),
            "duration_seconds": _round(actual_duration),
            "end_seconds": _round((start_frame + frames) / fps),
            "text": words_text,
            "caption": str(raw_scene.get("caption") or "").strip(),
            "visual": str(raw_scene.get("visual") or "").strip()[:500],
            "transition": str(raw_scene.get("transition") or "cut").strip()[:40] or "cut",
        }
        scenes.append(scene_out)
        if scene_captions:
            count = len(scene_captions)
            for chunk_index, chunk in enumerate(scene_captions):
                local_start = int(round(frames * chunk_index / count))
                local_end = int(round(frames * (chunk_index + 1) / count))
                if local_end <= local_start:
                    local_end = min(frames, local_start + 1)
                captions.append(
                    {
                        "index": len(captions) + 1,
                        "scene_id": scene_id,
                        "start_seconds": _round((start_frame + local_start) / fps),
                        "end_seconds": _round((start_frame + local_end) / fps),
                        "text": chunk,
                    }
                )
        start_frame += frames
    total_frames = start_frame
    total_duration = total_frames / fps
    if total_duration > 1800:
        warnings.append("total video is longer than 30 minutes; consider splitting into episodes")
    try:
        sheet_count = int(storyboard.get("contact_sheet_count", 12))
    except (TypeError, ValueError):
        sheet_count = 12
    sheet_count = max(1, min(60, sheet_count))
    try:
        sheet_columns = int(storyboard.get("contact_sheet_columns", 4))
    except (TypeError, ValueError):
        sheet_columns = 4
    sheet_columns = max(1, min(8, sheet_columns))
    return {
        "version": 1,
        "title": str(storyboard.get("title") or "Motion explainer").strip()[:160],
        "fps": fps,
        "width": width,
        "height": height,
        "aspect": f"{width}:{height}",
        "wpm": wpm,
        "total_frames": total_frames,
        "duration_seconds": _round(total_duration),
        "scenes": scenes,
        "captions": captions,
        "contact_sheet": {
            "count": sheet_count,
            "columns": sheet_columns,
            "rows": int(math.ceil(sheet_count / sheet_columns)),
            "times": contact_sheet_times(total_duration, sheet_count),
        },
        "warnings": warnings,
    }


def _clock(seconds: float, separator: str) -> str:
    total_ms = max(0, int(round(float(seconds) * 1000.0)))
    hours, rem = divmod(total_ms, 3_600_000)
    minutes, rem = divmod(rem, 60_000)
    secs, millis = divmod(rem, 1000)
    return f"{hours:02d}:{minutes:02d}:{secs:02d}{separator}{millis:03d}"


def write_srt(captions: List[Dict[str, Any]]) -> str:
    blocks: List[str] = []
    for index, cue in enumerate(captions or [], start=1):
        text = str(cue.get("text") or "").strip() or "..."
        blocks.append(
            f"{index}\n"
            f"{_clock(cue.get('start_seconds', 0), ',')} --> "
            f"{_clock(cue.get('end_seconds', 0), ',')}\n"
            f"{text}\n"
        )
    return "\n".join(blocks)


def write_vtt(captions: List[Dict[str, Any]]) -> str:
    blocks = ["WEBVTT\n"]
    for index, cue in enumerate(captions or [], start=1):
        text = str(cue.get("text") or "").strip() or "..."
        blocks.append(
            f"{index}\n"
            f"{_clock(cue.get('start_seconds', 0), '.')} --> "
            f"{_clock(cue.get('end_seconds', 0), '.')}\n"
            f"{text}\n"
        )
    return "\n".join(blocks)


def write_assets(plan: Dict[str, Any], out_dir: Path | str) -> Dict[str, str]:
    directory = Path(out_dir).expanduser()
    directory.mkdir(parents=True, exist_ok=True)
    timeline_path = directory / "timeline.json"
    srt_path = directory / "captions.srt"
    vtt_path = directory / "captions.vtt"
    sheet_path = directory / "contact_sheet.json"
    timeline_path.write_text(
        json.dumps(plan, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    srt_path.write_text(write_srt(plan.get("captions") or []), encoding="utf-8")
    vtt_path.write_text(write_vtt(plan.get("captions") or []), encoding="utf-8")
    sheet_path.write_text(
        json.dumps(
            {
                "video": "<render output>",
                **plan.get("contact_sheet", {}),
                "note": (
                    "Use motion_qa.py qa <video> or local ffmpeg to extract frames "
                    "at these times and review pacing/captions/clipping."
                ),
            },
            indent=2,
            ensure_ascii=False,
        )
        + "\n",
        encoding="utf-8",
    )
    return {
        "timeline": str(timeline_path),
        "captions_srt": str(srt_path),
        "captions_vtt": str(vtt_path),
        "contact_sheet": str(sheet_path),
    }


def build_contact_sheet_command(
    video: Path | str,
    output: Path | str,
    times: List[float],
    *,
    fps: int = DEFAULT_FPS,
    columns: int = 4,
    thumb_width: int = 320,
    ffmpeg: str = "ffmpeg",
) -> List[str]:
    if not times:
        raise MotionPlanError("contact sheet needs at least one timestamp")
    columns = max(1, min(8, int(columns)))
    rows = int(math.ceil(len(times) / columns))
    frame_numbers = sorted({max(0, int(round(float(t) * fps))) for t in times})
    select = "+".join(f"eq(n\\,{frame})" for frame in frame_numbers)
    thumb_height = int(round(thumb_width * 9 / 16))
    filters = (
        f"select='{select}',"
        f"scale={thumb_width}:{thumb_height}:force_original_aspect_ratio=decrease,"
        f"pad={thumb_width}:{thumb_height}:(ow-iw)/2:(oh-ih)/2,"
        f"tile={columns}x{rows}"
    )
    return [
        ffmpeg,
        "-y",
        "-i",
        str(video),
        "-vf",
        filters,
        "-frames:v",
        "1",
        str(output),
    ]


def probe_video(video: Path | str, ffprobe: str = "ffprobe") -> Dict[str, Any]:
    path = Path(video).expanduser()
    if not path.is_file():
        raise MotionPlanError(f"video file not found: {path}")
    binary = shutil.which(ffprobe)
    if not binary:
        raise MotionPlanError("ffprobe is not installed or not on PATH")
    completed = subprocess.run(
        [
            binary,
            "-v",
            "error",
            "-show_entries",
            "format=duration,size:stream=index,codec_type,codec_name,width,height,"
            "r_frame_rate,avg_frame_rate,sample_rate,channels",
            "-of",
            "json",
            str(path),
        ],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=60,
    )
    if completed.returncode != 0:
        raise MotionPlanError(f"ffprobe failed: {(completed.stderr or '').strip()[-300:]}")
    try:
        data = json.loads(completed.stdout or "{}")
    except json.JSONDecodeError as exc:
        raise MotionPlanError("ffprobe returned invalid JSON") from exc
    streams = data.get("streams") or []
    video_stream = next((s for s in streams if s.get("codec_type") == "video"), {})
    audio_stream = next((s for s in streams if s.get("codec_type") == "audio"), None)
    fmt = data.get("format") or {}

    def _rate(raw: str) -> float:
        try:
            if "/" in str(raw):
                num, den = str(raw).split("/", 1)
                return round(float(num) / float(den), 3) if float(den) else 0.0
            return round(float(raw), 3)
        except (TypeError, ValueError, ZeroDivisionError):
            return 0.0

    return {
        "path": str(path),
        "duration_seconds": _round(float(fmt.get("duration") or 0.0)) if fmt.get("duration") else 0.0,
        "size_bytes": int(fmt.get("size") or 0) if str(fmt.get("size") or "").isdigit() else path.stat().st_size,
        "width": int(video_stream.get("width") or 0),
        "height": int(video_stream.get("height") or 0),
        "fps": _rate(video_stream.get("avg_frame_rate") or video_stream.get("r_frame_rate") or ""),
        "video_codec": str(video_stream.get("codec_name") or ""),
        "has_audio": audio_stream is not None,
        "audio_codec": str((audio_stream or {}).get("codec_name") or ""),
        "audio_sample_rate": str((audio_stream or {}).get("sample_rate") or ""),
    }


def evaluate_video(probe: Dict[str, Any], plan: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    warnings: List[str] = []
    if not probe.get("width") or not probe.get("height"):
        warnings.append("no video stream dimensions detected")
    if not probe.get("has_audio"):
        warnings.append("no audio stream detected (add local TTS/narration or music)")
    if probe.get("duration_seconds", 0) <= 0:
        warnings.append("video duration is zero or unknown")
    if plan:
        if probe.get("width") != plan.get("width") or probe.get("height") != plan.get("height"):
            warnings.append(
                f"resolution {probe.get('width')}x{probe.get('height')} differs from plan "
                f"{plan.get('width')}x{plan.get('height')}"
            )
        if plan.get("fps") and abs(float(probe.get("fps") or 0) - float(plan["fps"])) > 0.5:
            warnings.append(
                f"fps {probe.get('fps')} differs from plan {plan.get('fps')}"
            )
        if abs(float(probe.get("duration_seconds") or 0) - float(plan.get("duration_seconds") or 0)) > 0.5:
            warnings.append(
                f"duration {probe.get('duration_seconds')}s differs from plan "
                f"{plan.get('duration_seconds')}s"
            )
    return {"ok": not warnings, "warnings": warnings, "probe": probe}


def _cmd_plan(args: argparse.Namespace) -> int:
    storyboard_path = Path(args.storyboard).expanduser()
    if not storyboard_path.is_file():
        print(f"Storyboard not found: {storyboard_path}", file=sys.stderr)
        return 1
    try:
        storyboard = json.loads(storyboard_path.read_text(encoding="utf-8"))
        plan = build_plan(storyboard)
        files = write_assets(plan, args.out)
    except (OSError, json.JSONDecodeError, MotionPlanError) as exc:
        print(f"Motion plan error: {exc}", file=sys.stderr)
        return 1
    if args.json:
        print(json.dumps({"ok": True, "plan": plan, "files": files}, indent=2, ensure_ascii=False))
    else:
        print(
            f"Plan: {plan['title']} | {plan['width']}x{plan['height']} @ {plan['fps']}fps | "
            f"{plan['duration_seconds']}s ({plan['total_frames']} frames)"
        )
        print(f"Scenes: {len(plan['scenes'])}, captions: {len(plan['captions'])}")
        for scene in plan["scenes"]:
            print(
                f"  {scene['id']}: {scene['start_seconds']}s -> {scene['end_seconds']}s "
                f"({scene['frames']} frames) {scene['visual']}".rstrip()
            )
        for warning in plan["warnings"]:
            print(f"  warning: {warning}")
        for label, path in files.items():
            print(f"  {label}: {path}")
    return 0


def _cmd_qa(args: argparse.Namespace) -> int:
    try:
        probe = probe_video(args.video)
        plan = None
        if args.storyboard:
            plan = build_plan(json.loads(Path(args.storyboard).read_text(encoding="utf-8")))
        report = evaluate_video(probe, plan)
    except (OSError, json.JSONDecodeError, MotionPlanError) as exc:
        print(f"Video QA error: {exc}", file=sys.stderr)
        return 1
    out_dir = Path(args.out).expanduser()
    out_dir.mkdir(parents=True, exist_ok=True)
    qa_path = out_dir / "video_qa.json"
    qa_path.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    printed = {"ok": report["ok"], "warnings": report["warnings"], "qa": str(qa_path)}
    if args.contact_sheet:
        times = (
            plan["contact_sheet"]["times"]
            if plan
            else contact_sheet_times(probe.get("duration_seconds") or 1.0, 12)
        )
        columns = plan["contact_sheet"]["columns"] if plan else 4
        fps = plan["fps"] if plan else DEFAULT_FPS
        command = build_contact_sheet_command(
            args.video, out_dir / "contact_sheet.png", times, fps=fps, columns=columns
        )
        printed["contact_sheet_command"] = command
        if shutil.which("ffmpeg"):
            completed = subprocess.run(
                command, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120
            )
            if completed.returncode == 0:
                printed["contact_sheet"] = str(out_dir / "contact_sheet.png")
            else:
                report["warnings"].append(
                    "contact sheet extraction failed: " + (completed.stderr or "").strip()[-200:]
                )
    if args.json:
        print(json.dumps(printed, indent=2, ensure_ascii=False))
    else:
        print(f"Video QA: {'ok' if report['ok'] else 'needs review'}")
        print(f"  {probe['width']}x{probe['height']} @ {probe['fps']}fps, "
              f"{probe['duration_seconds']}s, audio={'yes' if probe['has_audio'] else 'no'}")
        for warning in printed["warnings"]:
            print(f"  warning: {warning}")
        print(f"  report: {qa_path}")
    return 0


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="GRID deterministic motion/explainer QA")
    sub = parser.add_subparsers(dest="command", required=True)
    plan = sub.add_parser("plan", help="build timeline + captions + contact-sheet schedule")
    plan.add_argument("storyboard")
    plan.add_argument("--out", required=True)
    plan.add_argument("--json", action="store_true")
    qa = sub.add_parser("qa", help="probe an MP4 and optionally extract a contact sheet")
    qa.add_argument("video")
    qa.add_argument("--out", required=True)
    qa.add_argument("--storyboard", default="")
    qa.add_argument("--contact-sheet", action="store_true")
    qa.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    if args.command == "plan":
        return _cmd_plan(args)
    if args.command == "qa":
        return _cmd_qa(args)
    return 1


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
