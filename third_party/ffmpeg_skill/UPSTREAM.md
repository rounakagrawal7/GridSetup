# ffmpeg-skill (bundled)

- Upstream: https://github.com/kajisho5/ffmpeg-skill
- Commit: 69925be3fd4041630b760909738442b5b3cdc516
- License: MIT (see LICENSE)
- Refreshed: 2026-12-22 (upstream v4.40.43; previously 1e05ff16).
- Bundled paths: `scripts/` (41 FFmpeg tools + shared modules), `mcp/server.py` (MCP stdio server).
- Not bundled: site/, docs/, demos/, assets/, tests/, benchmarks/, npm installers.
- GRID usage: the `video` tool (`grid_video.py`) wraps these scripts; `video mcp` prints a GRID MCP preset.
