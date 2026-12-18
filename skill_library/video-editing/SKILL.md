---
name: video-editing
description: Edit local video and audio files with GRID's bundled FFmpeg engine — probe media, cut/trim and join clips, remove silence, fit to 9:16/1:1/16:9 for Reels/Shorts/TikTok, add captions and karaoke, normalize loudness, clean audio, export platform masters and verify the result. Use whenever the user wants to cut, caption, resize, compress, clean up or export video/audio. Works offline with no API keys.
license: MIT
metadata:
  source: GRID original (wraps bundled ffmpeg-skill, MIT)
---

# Video Editing with GRID

GRID ships a local video editor: the `video` tool wraps the MIT-licensed
[ffmpeg-skill](https://github.com/kajisho5/ffmpeg-skill) engine (bundled under
`third_party/ffmpeg_skill/`). It runs `ffmpeg` / `ffprobe` on this machine —
no upload, no account, no API key.

## Fixed workflow

1. **Probe first.** Always inspect the input before editing:
   `video probe <file>` or `video probe <file> --json`.
   Read duration, resolution, fps, codecs and audio layout.
2. **Plan the edit.** Decide the exact in/out points, target aspect
   (`9:16`, `1:1`, `4:5`, `16:9`), target duration or platform, and output path
   (write new files; never try to overwrite a source without `--overwrite`).
3. **Edit with the right tool.** Prefer lossless stream copy (`cut` uses it by
   default); add `--accurate` only when frame-accurate cuts are required.
4. **Verify.** Probe or `video verify <output>` / `video check <output>` and
   report the measured duration, dimensions and loudness — not assumptions.

## Common commands

| Goal | Command |
|---|---|
| List all bundled tools | `video list` |
| Check FFmpeg availability | `video doctor` |
| Inspect media | `video probe clip.mp4` / `video probe clip.mp4 --json` |
| Cut a clip | `video cut clip.mp4 --start 00:00:05 --duration 30 -o refs/video/short.mp4` |
| Cut several segments / remove ranges | `video cut clip.mp4 --segments 0-5,20-35 -o out.mp4` or `--remove 10-14` |
| Trim to a length | `video fit clip.mp4 --duration 30 --method speed -o short.mp4` (pitch-preserving retime) or `--method trim` |
| Vertical 9:16 for Reels/Shorts | `video fit clip.mp4 --aspect 9:16 --fit crop --width 1080 -o vertical.mp4` (use `--fit pad` or `--fit blur` to keep the full frame) |
| Join clips | `video join a.mp4 b.mp4 -o joined.mp4` (or check `video join --help`) |
| Captions (burned or SRT) | `video caption clip.mp4 ...` (use `video caption --help` for auto-transcribe, SRT, karaoke) |
| Normalize volume | `video loudness clip.mp4 -I -14 --tp -1 -o normal.mp4` |
| Find or remove silence | `video silence clip.mp4 --threshold -35` / see `--help` for removal |
| Clean audio (denoise, EQ, ducking) | `video audio clip.mp4 ...` |
| Export platform masters | `video export clip.mp4 ...` (YouTube / Shorts / TikTok sizes) |
| Delivery checks / verify | `video check out.mp4` / `video verify clip.mp4 out.mp4` |
| Whole-edit project render | `video render project.json ...` |
| Tool schema / capabilities | `video contract <tool>` / `video contract` |

Every underlying script accepts its own flags: pass them straight through,
for example `video cut <args...>` runs `third_party/ffmpeg_skill/scripts/cut.py`.
Use `video <tool> --help` for exact options, `--dry-run` to preview an FFmpeg
command, and `--json` for machine-readable output.

## Safety and quality rules

- **Never overwrite a source.** Output goes to a new path. Existing outputs need
  `--overwrite`; the engine refuses destinations that match a declared input.
- **Keep paths inside the user's workspace** and quote paths with spaces
  (`"C:\Users\me\My Video.mp4"`).
- **Report measured facts.** After an edit, run `probe` or `verify` and quote
  duration/size/loudness from the result. If FFmpeg reports an error, show the
  error; don't claim success.
- **Large renders can take time.** Use `--preset veryfast`/`--fast` for drafts;
  keep quality settings for final exports.
- `video mcp` prints a ready-to-paste `mcp_servers` entry for using the same
  engine as an MCP server from other clients.
- Engine source: `third_party/ffmpeg_skill/` (MIT, upstream commit recorded in
  `UPSTREAM.md`). No network access is used by the video tool.
