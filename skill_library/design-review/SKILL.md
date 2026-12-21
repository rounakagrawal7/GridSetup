---
name: design-review
description: Present 2-3 UI, copy or motion variants in a local token-protected review page, collect user comments/edits and implement only the approved variant from decision.json. Use before coding ambiguous visual or interaction design work, or to audit UI against GRID's DESIGN.md.
license: MIT
compatibility: GRID v3+ with grid_core.design_review / grid_design_review.py. Loopback HTTP server using the Python standard library; no external services or uploads.
metadata:
  author: GRID
  version: "1.0"
---
# GRID Design Review

Use a short, human-approved design loop before implementing UI, copy or motion
changes. The goal is to align on a concrete visual direction with the user, not
to generate a large gallery. GRID's visual rules live in the repository root
`DESIGN.md` (graphite palette, hairline borders, system type, restrained blue,
centered chat-first layout).

## Use this skill when

- a task changes a screen, component, layout, copy hierarchy, empty/approval/
  error state or animation;
- two or more reasonable visual directions exist and guessing would waste time;
- a coding agent (OpenCode/DNA/GRID) needs a design contract before editing UI.

Skip it for a tiny deterministic fix (typo, spacing bug explicitly specified) or
when the user already approved an exact design.

## Procedure

1. **Read the system.** Read `DESIGN.md` and the relevant styles/components
   (for GRID Web: `web/src/design.css`; for Desktop/Android: the matching theme
   files). Note existing tokens and components to reuse. Never copy external
   brand design docs, logos, fonts or assets.
2. **Create 2-3 concrete variants.** Each variant is a self-contained HTML
   snippet or file using GRID tokens (no external network, fonts or images;
   inline CSS and data-URI images only). Keep variants meaningfully different:
   layout, hierarchy or copy — not three colour swaps. Put draft files under
   `refs/design_reviews/<draft>/` and write a `variants.json` with
   `title`, `brief`, and a `variants` list (`name`, `description`, `notes`,
   `html` or `html_file`). Do not include `<script>` or external URLs.
3. **Open a local review session.** Run (from the GRID checkout):
   `python grid_design_review.py create --title "<title>" --brief "<brief>" --variants <variants.json>`
   then `python grid_design_review.py serve <session-id>`.
   Give the user the printed loopback URL (it includes a random token). The
   server never auto-opens a browser and never uploads anything.
4. **Wait for the human.** In the browser the user can preview each variant in
   a sandboxed iframe (no scripts/same-origin/network), post comments, edit
   name/description/notes/HTML, select a variant and click **Approve selected
   variant**. Do not approve on the user's behalf, do not call store approval
   APIs from the agent, and do not implement the UI while the review is open.
5. **Read the decision.** After approval, read
   `refs/design_reviews/<session-id>/decision.json` or run
   `python grid_design_review.py decision <session-id>`. Use the selected
   variant's final HTML (including the user's edits) and address every comment
   and approval note. If the decision is still open, keep waiting or ask the
   user; if they want changes after approval, create a new session.
6. **Implement and verify.** Reuse GRID tokens/components, keep the approved
   copy and layout, and check responsive breakpoints, focus states, contrast,
   reduced motion and empty/loading/error/approval states. Mention the review
   session id in the implementation note or commit message.
7. **Report artifacts.** Return the session id, selected variant, comments
   addressed, files changed and verification performed. Do not claim approval
   if `decision.json` does not exist.

## Commands

```powershell
python grid_design_review.py create --title "Settings card" --brief "Compare two card layouts." --variants refs/design_reviews/draft/variants.json
python grid_design_review.py list
python grid_design_review.py show <session-id>
python grid_design_review.py serve <session-id> --port 8766
python grid_design_review.py decision <session-id>
```

## Security and privacy rules

- Server binds loopback (`127.0.0.1`/`localhost`/`::1`) only and requires the
  random token on every route and form POST.
- Preview iframes use `sandbox=""`; preview responses send
  `Content-Security-Policy: default-src 'none'; ...` and `Referrer-Policy:
  no-referrer`. Do not weaken these headers or add `allow-scripts` /
  `allow-same-origin`.
- No external assets, no analytics, no cloud screenshots, no uploads. Notes and
  decisions stay local under `refs/design_reviews/` (protected from `ops prune`).
- Approval is final and locks edits. Never bypass it or edit `decision.json`
  by hand; create a new session for follow-up changes.
- Do not copy `DESIGN.md` files from external galleries or unlicensed repos.
  GRID's root `DESIGN.md` is authored from our own tokens.
