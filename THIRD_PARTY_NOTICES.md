# Third-party notices

GRID is MIT-licensed (see [LICENSE.md](LICENSE.md)). Third-party components keep
their own licenses.

## Bundled

- **PocketBase** — MIT License, Copyright (c) 2022-present Gani Georgiev.
  The bundled `pocketbase.exe`, its license and its upstream changelog live under
  [`third_party/pocketbase/`](third_party/pocketbase/).
- **ffmpeg-skill** — MIT License, Copyright (c) kajisho5/ffmpeg-skill
  contributors. Upstream: <https://github.com/kajisho5/ffmpeg-skill>
  (commit `69925be3fd4041630b760909738442b5b3cdc516`). Bundled scripts and MCP
  server live under [`third_party/ffmpeg_skill/`](third_party/ffmpeg_skill/).
  FFmpeg/ffprobe binaries are **not** bundled; install them separately under
  their own license.
- **last30days-skill** — MIT License, Copyright (c) 2026 Matt Van Horn.
  Upstream: <https://github.com/mvanhorn/last30days-skill>
  (commit `d95277f2d684b4004383158cd71772e82dfd5cdb`). Bundled engine lives
  under [`third_party/last30days/`](third_party/last30days/). The optional
  native Rust core is not bundled or downloaded by default.
- **Claude-BugHunter** — code under the MIT License and skill/documentation
  content under Creative Commons Attribution 4.0 International (CC BY 4.0),
  Copyright (c) 2026 Sachin Sharma. Upstream:
  <https://github.com/elementalsouls/Claude-BugHunter>
  (commit `f2fbee552cee50e7154e843220fed447db42cd98`). A curated subset of
  skills is bundled under `skill_library/` with per-skill license/notice files;
  full licenses live under
  [`third_party/Claude-BugHunter/`](third_party/Claude-BugHunter/). For owned
  or explicitly authorized security testing only.
- **Superpowers** — MIT License, Copyright (c) 2025 Jesse Vincent. Upstream:
  <https://github.com/obra/superpowers>
  (commit `522986dabe61efd8bee711a6ffe30df679cf6195`). Curated methodology
  skills are bundled under `skill_library/` with per-skill license/notice
  files; the upstream license lives under
  [`third_party/superpowers/`](third_party/superpowers/).
- **CLI-Anything** — Apache License 2.0, Copyright HKUDS / CLI-Anything
  contributors. Upstream: <https://github.com/HKUDS/CLI-Anything>
  (commit `34f519533bc175d2fe287ab8316b0dd99bb9cc43`). Bundled registry
  snapshots live under [`third_party/cli_anything/`](third_party/cli_anything/)
  and methodology references under `skill_library/cli-anything/`. Per-app
  harness packages are not bundled; users install them separately with their
  approval.

See [docs/ECOSYSTEM_INTEGRATIONS.md](docs/ECOSYSTEM_INTEGRATIONS.md) for
usage, pinned commits and safety defaults.

## Installed with pip

The packages in `requirements.txt` are installed separately and retain their own
licenses. The main ones are:

- Rich — MIT
- prompt_toolkit — BSD-3-Clause
- PyYAML — MIT
- Requests — Apache 2.0
- Beautiful Soup — MIT
- DuckDB — MIT
- NumPy — BSD-3-Clause
- Pillow — HPND
- OpenCV — Apache 2.0
- pandas — BSD-3-Clause
- Matplotlib — PSF-based
- phonenumbers — Apache 2.0
- openpyxl — MIT
- Google API client libraries — Apache 2.0

## Optional tools

These are not required and are not bundled. They are installed separately by the
user and keep their own licenses:

- MarkItDown — MIT
- Headroom (`headroom-ai`) — Apache-2.0
- Sherlock — MIT
- Nuclei — MIT
- PlatformIO — Apache-2.0
- pystray — LGPL-3.0 (optional tray host)

This notice is a summary, not legal advice. The license shipped with each
package is authoritative.
