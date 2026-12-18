# last30days-skill engine (bundled)

- Upstream: https://github.com/mvanhorn/last30days-skill
- Commit: 38a6cfb52081aa77c3bf9264cc254bc959d3903a
- License: MIT (see LICENSE)
- Bundled paths: `scripts/` (research engine, stdlib-only), `SKILL.md` (upstream docs/version).
- Not bundled: assets/, tests/, root scripts/, plugin manifests.
- GRID note: `grid_research30.py` runs the engine with `LAST30DAYS_ENGINE=python` by default so no native binary is auto-downloaded, and adds `--no-browser-cookies` unless the user explicitly opts in with `--allow-browser-cookies`.
