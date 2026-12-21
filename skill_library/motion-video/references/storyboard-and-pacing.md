# Storyboard and pacing guide

## Brief checklist

Write the answers down before generating any frames:

- **Viewer and promise:** who watches and what single idea should they remember?
- **Format:** 16:9 (1920x1080), 9:16 (1080x1920) or 1:1 (1080x1080), fps 24/30
  (screen UI usually 30), platform constraints (safe areas, max duration).
- **Duration:** 15s hook, 30s feature reel, 45-90s explainer; fewer scenes with
  clear holds beat rushing.
- **Narration:** local TTS or silent captions; language; tone; pronunciation notes.
- **Visual source:** existing UI screenshots/recordings, diagrams, synthetic
  data (label as illustrative), or pure typography/motion.
- **Call to action / end card:** what should be on screen at the end?
- **Out of scope:** unsupported claims, unavailable assets, extra aspect ratios.

## Scene schema

```json
{
  "title": "Meeting Notes in 30 seconds",
  "fps": 30,
  "width": 1920,
  "height": 1080,
  "wpm": 150,
  "caption_chars": 48,
  "contact_sheet_count": 12,
  "contact_sheet_columns": 4,
  "scenes": [
    {
      "id": "hook",
      "text": "Meetings end. The follow-up gets lost.",
      "caption": "Meetings end. Follow-up gets lost.",
      "duration": 3.0,
      "visual": "Two quick cards: calendar block, unread action list",
      "transition": "cut"
    },
    {
      "id": "solve",
      "duration": 4.5,
      "text": "Meeting Notes turns a local transcript into decisions and actions.",
      "visual": "Transcript lines collapse into three labelled cards",
      "transition": "slide-up"
    }
  ]
}
```

- `text` drives narration and estimated duration when `duration` is omitted.
- `caption` overrides on-screen caption text; otherwise `text` is split into
  chunks of at most `caption_chars` (default 48).
- `captions` may be a list when manual line breaks are required.
- `visual` is a short production note, not rendered text.
- Durations are snapped to whole frames (`round(duration * fps)`); timeline
  seconds shown in the plan reflect those exact frames.

## Pacing rules of thumb

| Scene type | Typical duration | Notes |
|---|---|---|
| Title/hook card | 1.5-3s | One short line; start story immediately |
| Simple statement + icon | 2-4s | Readable at a glance; leave breathing room |
| Demo/feature with narration | 4-8s | 10-20 words spoken; show one interaction |
| Dense chart/diagram | 6-12s | Split if more than one insight |
| End card/CTA | 2-4s | Hold long enough to read URL/handle |

- Target **120-170 wpm** for narration; the script warns when a scene deviates
  more than ~45% from the storyboard `wpm`.
- Captions should stay within the scene, appear slightly before audio and be
  readable for at least ~1.2s per short line. Each caption chunk should have at
  most 2 lines at your chosen type size.
- Give the viewer a visual anchor in each scene; avoid continuous camera motion
  or text flying in from every direction. Use one motion hierarchy: primary
  subject moves, supporting elements fade/slide subtly, captions hold.
- Keep a consistent margin/safe area (for 9:16 leave headroom for platform UI
  and bottom-safe area); keep key content inside the central 80%.

## Visual system for GRID clips

- Use the graphite palette and tokens from `DESIGN.md`: dark neutral background,
  hairline borders, system type, restrained blue accent, semantic green/amber/
  red only for status. Do not add neon/glow effects.
- If a clip shows a chart, follow the `figures` skill (honest scales, units,
  direct labels, palette checker).
- Reuse UI captures or simple vector shapes; crisp flat frames often read better
  than pseudo-3D scenes and render faster on CPU.
- Render text as vector/HTML/live text where possible; avoid scaling tiny
  raster text. Keep minimum on-screen text large enough for mobile viewing.

## Aspect adaptations

- Design the 16:9 master first with one key message per scene.
- For 9:16, recompose rather than cropping the middle: stack title/visual/
  caption vertically, enlarge key text, keep captions in the upper or lower
  safe zone without covering the subject.
- For 1:1, centre the focal element and shorten captions where needed.
- A single storyboard can produce multiple aspect exports if the render script
  uses layout variables; record each output path.
