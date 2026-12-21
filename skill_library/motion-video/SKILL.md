---
name: motion-video
description: Plan and produce deterministic local motion graphics and explainer videos with a frame-accurate storyboard, captions, local TTS/FFmpeg rendering, contact-sheet review and pacing/readability QA. Use for explainers, product demos, feature reels, animated diagrams or vertical/horizontal social cuts without cloud video generation.
license: MIT
compatibility: GRID v3+ and Agent Skills runtimes. Planning/QA script uses only Python stdlib; rendering uses locally installed ffmpeg/ffprobe and local TTS (GRID `voice` or the user's installed engine). No cloud or auto-install.
metadata:
  author: GRID
  version: "1.0"
---
# GRID Motion / Explainer Video

Turn a short brief into a clear, reproducible explainer or motion sequence.
The workflow is deterministic and local: a storyboard drives a frame-accurate
timeline, captions, local narration and FFmpeg assembly; contact sheets and QA
checks verify pacing before delivery. No cloud video generation, stock assets or
hidden model downloads are used.

## Use this skill when

- the user wants an explainer, feature demo, launch clip, kinetic typography,
  animated diagram or social cut (16:9, 9:16, 1:1);
- a script or UI storyboard needs narration, captions, scene timing and QA;
- an existing local MP4 needs trimming, captions, loudness normalization,
  aspect fitting or a contact-sheet review.

For code-only cinematic styles from third-party Three.js skills, GRID's pinned
catalog entries (`explainer-video`, `cinetic-studio`) are optional references
only after separate user approval; this skill does not copy their prompts,
templates, sound libraries or assets. Build the storyboard and rendering
yourself with local tools.

## Procedure

1. **Clarify the one-sentence promise.** Capture audience, platform/aspect
   (16:9, 9:16 or 1:1), target duration (usually 15-60s), tone, must-say facts,
   call to action and whether narration is needed. Do not invent product claims
   or metrics; use the user's source material or label examples as illustrative.
2. **Write a storyboard before rendering.** Read
   `references/storyboard-and-pacing.md`. Save a storyboard JSON (e.g.
   `refs/motion_video/<slug>/storyboard.json`) with 4-12 scenes: `id`, `text`
   (narration) or `caption`, `duration` or word-count estimate, `visual` and
   optional `transition`. Keep one idea per scene; make the visual change carry
   the meaning rather than constant text overload.
3. **Build the deterministic plan and captions.** Use the bundled stdlib script:
   `python skill_library/motion-video/scripts/motion_qa.py plan <storyboard.json> --out refs/motion_video/<slug>/plan`
   It validates fps/size/scenes, computes exact frame counts, writes
   `timeline.json`, `captions.srt`, `captions.vtt` and `contact_sheet.json`, and
   warns about rushed/slow scenes, sparse/fast narration and long videos. Fix
   warnings before rendering. Do not add timestamps to the plan; output is
   deterministic for the same storyboard.
4. **Create visuals locally.** Use one render path: a self-contained local
   HTML/Canvas/SVG animation captured locally, Python/matplotlib/Pillow frames,
   or FFmpeg filter graphs — choose what is already installed and reproducible.
   Keep a source script and a documented render command. Reuse GRID graphite
   tokens and `DESIGN.md` for UI clips; reuse `figures` rules for charts. No
   external brand assets, copyrighted footage, music or fonts without clear
   permission; no auto-downloads or installs.
5. **Narrate and caption locally.** For speech, use GRID's local `voice` tool
   (Windows SAPI, macOS `say`, Linux espeak) or an already-installed local TTS
   engine; save WAV/AIFF under the project folder. Keep narration at the target
   words-per-minute in the storyboard (120-170 wpm is usually comfortable) and
   trim scene durations to the measured audio, then regenerate captions so they
   stay in sync. Add captions for every spoken line (SRT/VTT); check line length
   (<= ~42-48 chars, max 2 lines) and that no caption falls outside its scene.
6. **Assemble with local FFmpeg or GRID `video`.** Read
   `references/render-and-qa.md`. Use the bundled `video` tool for probe,
   cut/trim, fit 9:16/1:1, captions, loudness normalization, export and verify,
   or explicit FFmpeg commands from the source assets. Never overwrite source
   media; write outputs to the project folder. Normalize loudness for web
   (around -14 LUFS; true peak <= -1 dB) and check the result.
7. **Review a contact sheet and QA report.** Extract frames at the plan's
   contact-sheet times (`motion_qa.py qa <video> --storyboard <storyboard.json> --out <plan-dir> --contact-sheet`
   when ffprobe/ffmpeg are available, or run the generated FFmpeg command).
   Inspect the sheet for clipped text, empty frames, overlap, sudden transitions,
   inconsistent margins and unreadable captions. Check pacing scene by scene,
   audio sync, first/last frame, and safe areas for 9:16. Fix the storyboard or
   source and re-render — never hand-fix the final MP4 alone.
8. **Deliver the bundle.** Provide the final MP4(s), aspect variants,
   captions SRT/VTT, poster/thumbnail frame, storyboard JSON, timeline plan,
   render/QA scripts or commands, source/provenance notes, and any unresolved
   warnings. State the resolution/fps/duration/loudness and what was actually
   verified locally.

## Output bundle

```text
refs/motion_video/<slug>/
  storyboard.json
  plan/timeline.json
  plan/captions.srt
  plan/captions.vtt
  plan/contact_sheet.json
  narration.wav (optional local TTS)
  render.py / capture script / ffmpeg command
  final.mp4 (16:9, 9:16, 1:1 as requested)
  contact_sheet.png
  qa/video_qa.json
  README.md
```

## Rules and limits

- Never claim a render, loudness check or contact-sheet review passed unless
  the command ran locally and you inspected the outputs.
- Do not fetch stock footage/music, install ffmpeg/Node packages/TTS models or
  auto-open cloud services. Ask first and use what is already installed.
- Respect `prefers-reduced-motion` principles for UI clips: motion explains
  state, is not frantic, and text remains on screen long enough to read.
- No misleading edits, deepfakes, copied brand assets or unlicensed music.
- Keep drafts and generated media in `refs/motion_video/` (gitignored); only
  publish/commit intentionally selected assets.
