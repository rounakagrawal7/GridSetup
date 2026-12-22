# last30days-skill engine (bundled)

- Upstream: https://github.com/mvanhorn/last30days-skill
- Commit: d95277f2d684b4004383158cd71772e82dfd5cdb
- License: MIT (see LICENSE)
- Refreshed: 2026-12-22 (upstream v5.1.2; previously 38a6cfb5).
- Bundled paths: `scripts/` (research engine, stdlib-only), `SKILL.md` (upstream docs/version).
- Not bundled: assets/, tests/, root scripts/, plugin manifests.
- GRID note: `grid_research30.py` runs the engine with `LAST30DAYS_ENGINE=python` by default so no native binary is auto-downloaded, and adds `--no-browser-cookies` unless the user explicitly opts in with `--allow-browser-cookies`.
