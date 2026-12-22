# Ecosystem integrations

GRID bundles five MIT/Apache-licensed ecosystem projects so users get more
practical abilities out of the box — locally, with license notices kept in the
repository and installer.

| Integration | What users can now do | Where it lives in GRID | Upstream (pinned commit) | License |
|---|---|---|---|---|
| **ffmpeg-skill** | Edit local video/audio offline: probe, cut/trim/join, remove silence, fit to 9:16/1:1/16:9 for Reels/Shorts/TikTok, captions/karaoke, loudness normalization, audio clean-up, platform exports, delivery QC | `video` tool (`grid_video.py`), `skill_library/video-editing/`, `third_party/ffmpeg_skill/` | [kajisho5/ffmpeg-skill](https://github.com/kajisho5/ffmpeg-skill) `69925be3` | MIT |
| **last30days-skill** | Research what people actually said in the last 30 days across Reddit, X, YouTube, TikTok, Hacker News, Polymarket, GitHub, arXiv, news, podcasts and more — ranked by real engagement | `last30days` tool (`grid_research30.py`), `skill_library/last30days-research/`, `third_party/last30days/` | [mvanhorn/last30days-skill](https://github.com/mvanhorn/last30days-skill) `d95277f2` | MIT |
| **Claude-BugHunter** | Guided, authorized security practice: methodology, triage validation, evidence hygiene, report templates and web/API/cloud hunt checklists for GRID's CTF range and owned/authorized targets | Curated `skill_library/<bug-hunter-skill>/` (21 skills), `third_party/Claude-BugHunter/` | [elementalsouls/Claude-BugHunter](https://github.com/elementalsouls/Claude-BugHunter) `f2fbee55` | MIT (code) + CC BY 4.0 (content) |
| **Superpowers** | Disciplined software workflow: brainstorm → plan → execute → test-driven development → review → verify before completion; plus writing skills | Curated `skill_library/<superpowers-skill>/` (12 skills), `third_party/superpowers/` | [obra/superpowers](https://github.com/obra/superpowers) `522986da` | MIT |
| **CLI-Anything** | Discover and run CLI harnesses that let GRID drive desktop apps such as GIMP, Blender, Inkscape, LibreOffice, Audacity, OBS and 100+ community CLIs; build new harnesses with the methodology | `cli_harness` tool (`grid_cli_harness.py`), `skill_library/cli-anything/`, `third_party/cli_anything/` | [HKUDS/CLI-Anything](https://github.com/HKUDS/CLI-Anything) `34f51953` | Apache-2.0 |

## Tools

Tool registry count: **94** (86 built-in + 8: `video`, `last30days`,
`cli_harness`, `machines`, `catalog`, `ops`, `meetings`, `pilot`), reachable conversationally, from
the Tools tab/dock, and from slash commands in the classic CLI, TUI host,
Desktop, Android and Web Command Deck. See
[RESILIENCE_AND_OPS.md](RESILIENCE_AND_OPS.md) for `machines`, `catalog` and
`ops` plus channel/automation resilience details. New pinned catalog entries
(Matt Pocock, Gemini, Stitch, MengTo, explainer-video, cinetic, PaperDraw) and
the safe skills-only plugin-bundle importer/exporter are described in the
catalog/CLI help; imported skills land in gitignored `skill_library/external/`.

### `video`

Wraps the bundled ffmpeg-skill scripts (`third_party/ffmpeg_skill/scripts/`)
with the local `ffmpeg`/`ffprobe` binaries. No network, no API keys.

```text
video doctor                                  # check ffmpeg/ffprobe
video list                                    # 42 bundled tools
video probe clip.mp4 --json                   # inspect media
video cut clip.mp4 --start 5 --duration 30 -o refs/video/short.mp4
video fit clip.mp4 --aspect 9:16 --fit crop --width 1080 -o vertical.mp4
video loudness clip.mp4 -I -14 --tp -1 -o normalized.mp4
video caption clip.mp4 --help                 # captions/SRT/karaoke options
video export clip.mp4 ...                     # platform masters
video verify clip.mp4 output.mp4
video contract cut                            # compact JSON schema
video mcp                                     # GRID mcp_servers preset
```

Safety: outputs always go to explicit paths; upstream refuses a destination
equal to an input and requires `--overwrite` to replace an existing output.
Requires `ffmpeg` and `ffprobe` on PATH (not bundled). Permission class:
`local_write`.

### `last30days`

Runs the bundled last30days engine (`third_party/last30days/scripts/`) on
Python 3.12+ (the Windows installer embeds 3.12.7). Network required.

```text
last30days "AI video editors" --quick
last30days "NVIDIA earnings reaction" --emit json
last30days "best budget mirrorless camera" --search reddit,hackernews,youtube
last30days diagnose
```

Defaults chosen by GRID:

- `LAST30DAYS_ENGINE=python` so no native Rust binary is automatically
  downloaded from GitHub Releases; set `LAST30DAYS_ENGINE=auto` or `rust` only
  if you want the optional native core.
- `--no-browser-cookies` is always added unless the user explicitly passes
  `--allow-browser-cookies`.
- Reports/raw output save under `refs/last30days/` in the workspace unless
  `--save-dir` is supplied.
- Optional API keys come from the environment (`BRAVE_API_KEY`,
  `SERPER_API_KEY`, `SCRAPECREATORS_API_KEY`, `XAI_API_KEY`, `X_BEARER_TOKEN`,
  `OPENROUTER_API_KEY`, `APIFY_API_TOKEN`, `GITHUB_TOKEN`, ...) — never stored
  or echoed by GRID.

Permission class: `external` (requires approval outside auto/life modes).

### `cli_harness`

Uses bundled snapshots of the CLI-Anything harness registry (79 harnesses) and
public CLI registry (24 CLIs): 103 catalog entries total.

```text
cli_harness list
cli_harness search image
cli_harness categories
cli_harness info gimp
cli_harness installed
cli_harness install blender          # prints user-approved install steps only
cli_harness run gimp --json project list
```

Installation is never automatic: `cli_harness install <name>` / `info <name>`
shows the exact `pip install cli-anything-hub` + `cli-hub install <name>` or
package command for the user to approve. `run` executes the installed
executable with an argv list (no shell). Permission class: `dangerous`.

## Bundled skills

All skills follow the Agent Skills `SKILL.md` format and load on demand.
`skill_search` / `skills_list` list names and descriptions and `skill_load`
loads a procedure; the compact prompt carries only a short skill policy unless
`prompt.skill_index` is enabled.

- **GRID-authored:** `video-editing`, `last30days-research`, `cli-anything`.
- **Claude-BugHunter (21 curated):** `bb-methodology`, `redteam-mindset`,
  `triage-validation`, `report-writing`, `evidence-hygiene`,
  `redteam-report-template`, `bug-bounty`, `recon-scope-triage`, `web2-recon`,
  `security-arsenal`, `hunt-idor`, `hunt-xss`, `hunt-ssrf`, `hunt-sqli`,
  `hunt-auth-bypass`, `hunt-mfa-bypass`, `hunt-file-upload`,
  `hunt-api-misconfig`, `hunt-graphql`, `hunt-jwt-crypto`, `hunt-crypto`.
  Each folder carries `LICENSE` (MIT) + `NOTICE.txt` (CC BY 4.0 attribution to
  Sachin Sharma / elementalsouls/Claude-BugHunter). Use only on systems you
  own or are explicitly authorized to test; GRID's approval/authorization
  gates remain in force.
- **Superpowers (12 curated):** `brainstorming`, `systematic-debugging`,
  `test-driven-development`, `writing-plans`, `executing-plans`,
  `verification-before-completion`, `requesting-code-review`,
  `receiving-code-review`, `finishing-a-development-branch`,
  `dispatching-parallel-agents`, `subagent-driven-development`,
  `writing-skills`. Each folder carries the MIT `LICENSE` and `NOTICE.txt`.
- **CLI-Anything methodology:** `skill_library/cli-anything/references/`
  contains `HARNESS.md`, `QUICKSTART.md`, `PUBLISHING.md`, commands, guides and
  the `SKILL.md.template` under Apache-2.0 (see `LICENSE`/`NOTICE.txt`).

More upstream Claude-BugHunter / Superpowers / CLI-Anything skills can be
imported per user with `python skill_cli.py import <folder>` into gitignored
`skill_library/external/`.

## Packaging and updates

- `third_party/` is staged by both `tools/build_installer.py` and
  `tools/build_bundle.py`, so the bundled engines, registries, licenses and
  NOTICE files ship in the Windows installer and portable bundle.
- Each vendored component has an `UPSTREAM.md` with its repository URL and
  pinned commit. `tests/test_ecosystem_integrations.py` verifies the pins,
  licenses, skill validity, real FFmpeg edit, MCP server tool listing, engine
  mock run and catalog behavior.
- Upstream projects are MIT/Apache/CC BY 4.0; no AGPL or source-unavailable
  code is vendored. FFmpeg binaries, the optional last30days Rust core and
  per-app CLI-Anything harness packages are installed separately by the user
  under their own licenses.
- When updating a vendored component: update the clone at the new commit, rerun
  the vendoring process, refresh `UPSTREAM.md`/pins and notices, and rerun the
  test suite.
