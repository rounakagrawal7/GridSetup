# Local rendering and QA guide

## Local tool check (no auto-install)

```powershell
video doctor          # GRID video tool checks ffmpeg/ffprobe on PATH
voice status          # local TTS backend availability
```

If `ffmpeg`/`ffprobe` or a TTS engine is missing, ask the user how to proceed;
do not download binaries, models or packages automatically.

## Planning and captions (stdlib only)

```powershell
python skill_library/motion-video/scripts/motion_qa.py plan refs/motion_video/demo/storyboard.json --out refs/motion_video/demo/plan
```

Outputs: `timeline.json`, `captions.srt`, `captions.vtt`, `contact_sheet.json`.
The command exits non-zero on invalid storyboard fields and prints pacing
warnings (very short/long scenes, rushed/sparse narration).

## Rendering path options

### A. GRID `video` tool (bundled ffmpeg-skill)

Use for clips assembled from screenshots, local recordings, title cards, TTS
audio and captions:

```powershell
/video probe refs/motion_video/demo/scene.mp4 --json
/video fit refs/motion_video/demo/master.mp4 --aspect 9:16 --fit crop --width 1080 -o refs/motion_video/demo/vertical.mp4
/video loudness refs/motion_video/demo/final.mp4 -I -14 --tp -1 -o refs/motion_video/demo/final-web.mp4
/video caption refs/motion_video/demo/final-web.mp4 --help
/video verify refs/motion_video/demo/final-web.mp4
```

`video` is local-only and requires `ffmpeg`/`ffprobe` on PATH; check its help
for exact export/caption flags. Never write an output over a source file; use
explicit `-o` paths.

### B. Local TTS narration

Use GRID's local `voice` tool (Windows SAPI, macOS `say`, Linux espeak) or an
already-installed local TTS engine:

```powershell
/voice status
/voice save refs/motion_video/demo/narration.wav | Local first means your meeting notes stay on this machine.
```

If the measured narration is longer/shorter than the storyboard scene, update
the scene `duration`, re-run `motion_qa.py plan`, and re-sync captions before
final assembly. Do not stretch audio to hide a mismatch without checking pitch.

### C. Local HTML/Canvas/SVG or Python frames

Keep one reproducible script in the project folder. Render frames with your
installed browser/headless capture or with Pillow/matplotlib and combine with
FFmpeg. Pin dimensions, fps and frame count from `timeline.json`; do not rely
on wall-clock sleeps for timing. For deterministic captures disable random
animation seeds or set an explicit seed, and log the exact command used.

## Contact sheet and video QA

If `ffprobe`/`ffmpeg` are available:

```powershell
python skill_library/motion-video/scripts/motion_qa.py qa refs/motion_video/demo/final.mp4 --storyboard refs/motion_video/demo/storyboard.json --out refs/motion_video/demo/qa --contact-sheet --json
```

This writes `qa/video_qa.json`, compares resolution/fps/duration against the
storyboard plan, flags missing audio and extracts `contact_sheet.png` using the
same evenly spaced times from the plan. Without those binaries the script
reports a clear error instead of guessing.

Manual contact-sheet command pattern (if you need a custom size):

```powershell
ffmpeg -y -i final.mp4 -vf "select='eq(n\,15)+eq(n\,45)',scale=320:180,tile=2x1" -frames:v 1 contact_sheet.png
```

Inspect the sheet for:

- [ ] First frame and hook are understandable without audio.
- [ ] No blank/black frames, clipped text, overlapping captions or cut-off UI.
- [ ] Each scene has enough reading time; no scene flashes by.
- [ ] Captions match narration and stay inside scene boundaries.
- [ ] End card/CTA is legible and held long enough.
- [ ] Resolution/fps/aspect match the requested platform; 9:16 safe areas clear.

## Audio and delivery checks

- Normalize web audio to about **-14 LUFS integrated** and **true peak <= -1 dB**
  using `video loudness` or FFmpeg `loudnorm`; compare speech intelligibility
  and confirm the audio stream exists.
- Keep narration noise-free; do not add music with unclear licensing.
- Export H.264/AAC MP4 with `yuv420p` and faststart for broad compatibility.
- Record final file paths, duration, resolution, fps, caption files, source
  assets and the render/QA commands in the bundle README. State any checks that
  could not run locally.
