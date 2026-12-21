# GRID Design System (DESIGN.md)

**Source of truth:** `web/src/design.css` (tokens and shared primitives). Compose
Desktop and Android mirror the same graphite palette, spacing and typography.
When tokens change, update all clients and this document together.

GRID is a calm, local-first operator workspace: neutral graphite surfaces,
hairline separators, system typography, one restrained blue accent and a
centered chat-first layout. The interface should feel quiet and expensive, not
decorative. Agents writing UI in GRID or for GRID follow this file.

---

## 1. Principles

1. **Neutral graphite canvas, not sci-fi chrome.** Backgrounds are near-black
   neutrals with subtle surface lifts. No neon, aurora, grid, scanline, vignette,
   lens-flare or glow effects. The ambient 3D avatar is optional and compact;
   it never dominates or replaces the chat.
2. **Content first, chrome second.** One primary conversation column centered
   on screen. Sidebars and rails are secondary utilities that collapse before
   the conversation does.
3. **Hairlines over heavy panels.** Use 1px low-contrast borders and surface
   fills; avoid stacked cards, large shadows, glassmorphism and rounded boxes
   inside rounded boxes. `--shadow-panel` is `none`.
4. **One accent colour.** Interactive blue (`--green`, an Apple-system blue) is
   used for primary actions, active tabs, focus rings, links and user bubbles.
   Semantic green (`--success`) is reserved for healthy/online states.
5. **Quiet motion.** Motion explains state change (enter, focus, approval,
   running, error) in 120-220ms. Decorative loops are not allowed; reduced
   motion is always respected.
6. **Accessible by default.** Text contrast, keyboard focus, semantic labels,
   non-colour status cues and touch targets are requirements, not polish.

---

## 2. Color tokens

Canonical dark palette from `web/src/design.css` (`color-scheme: dark`):

| Token | Value | Use |
|---|---|---|
| `--bg` | `#0c0c0e` | App backdrop, login canvas, outermost surface |
| `--bg-2` | `#121214` | Secondary canvas / subtle bands |
| `--main-bg` | `#0f0f11` | Main chat panel background |
| `--sidebar-bg`, `--rail-bg` | `#151517` | Sidebar and right rail background |
| `--panel` | `#18181a` | Standard panel/card fill |
| `--panel-solid` | `#1c1c1e` | Solid elevated panel |
| `--panel-raised` | `#2c2c2e` | Raised controls / selected surface |
| `--surface` | `rgba(255, 255, 255, 0.045)` | Low-emphasis fill (cards, chips) |
| `--surface-strong` | `rgba(255, 255, 255, 0.08)` | Hover / stronger fill |
| `--border` | `rgba(255, 255, 255, 0.09)` | Hairline separators and panel borders |
| `--border-strong` | `rgba(255, 255, 255, 0.18)` | Composer, focusable boundaries, emphasis |
| `--text` | `#f5f5f7` | Primary text and headings |
| `--text-soft` | `#d1d1d6` | Secondary text, inactive controls, list items |
| `--muted` | `#98989d` | Metadata, placeholders, icons, labels |
| `--dim` | `#636366` | Decorative/tertiary hints only (never essential body text) |
| `--green` | `#0a84ff` | Primary accent: buttons, active state, links, user bubbles |
| `--green-bright` | `#409cff` | Links, active icons, accent hover text |
| `--cyan` | `#64d2ff` | Informational accents (running/telemetry) |
| `--cyan-soft` | `#a7ddff` | Soft informational text |
| `--amber` | `#ff9f0a` | Approval pending, warnings, local-badge caution |
| `--red` | `#ff453a` | Errors, destructive actions, offline |
| `--violet` | `#bf5af2` | Occasional secondary category accent |
| `--success` | `#30d158` | Online/healthy/verified status |

Usage rules:

- Body content uses `--text` or `--text-soft`. `--muted` is for labels and
  secondary metadata; `--dim` is only for non-essential timestamps/hints.
- Accent fills are blue (`--green`) with white text. Tints use the accent at
  10-20% alpha (for example `rgba(10, 132, 255, 0.20)` for active pills).
- Status colours are always paired with text or an icon so colour is not the
  only signal. Approval/confirmation uses amber; destructive/error uses red.
- Light themes follow the same roles with inverted neutral surfaces and the
  same blue accent. Do not introduce new accent hues for brand differentiation.
- Inline HTML previews/artifacts use the same token values; do not embed
  third-party brand palettes or external fonts.

---

## 3. Typography

| Role | Font | Size / weight / tracking |
|---|---|---|
| Display / brand | `--font-display` | 17px, 700, `-0.02em` |
| Page/topbar title | `--font-display` | 15px, 600, `-0.015em` |
| Section heading | `--font-display` | 13-15px, 600 |
| Body / chat text | `--font-display` | 14px, 400, line-height 1.45-1.5, `-0.005em` |
| User bubble text | `--font-display` | 14px, 400, line-height 1.5, white |
| Button / tab / pill | `--font-display` | 12-13px, 500-600 |
| Section label / eyebrow | `--font-display` | 11.5px, 600, `--muted`, sentence case |
| Metadata / timestamps | `--font-display` | 11px, 400-500, `--muted`/`--dim` |
| Micro badge | `--font-display` | 9.5-10.5px, 600 |
| Code / monospace inputs | `--font-mono` | 12px, line-height 1.45 |

Font stacks (no web-font downloads):

```css
--font-display: -apple-system, BlinkMacSystemFont, "SF Pro Text",
  "Segoe UI Variable Text", "Segoe UI", Inter, system-ui, sans-serif;
--font-mono: "SF Mono", "JetBrains Mono", "Cascadia Mono", Consolas,
  ui-monospace, monospace;
```

Rules:

- Sentence case everywhere. Do not uppercase section labels; legacy
  `text-transform: uppercase` is overridden to `none`.
- Headings use tight tracking; body uses near-neutral tracking.
- Avoid weights below 400 or above 700. Use 500/600 for interaction emphasis.
- Keep chat text at 14px; do not reduce primary content below 13px.
- Monospace is for code, paths, IDs, command output and raw HTML editing only.

---

## 4. Spacing, layout and elevation

- **Spacing scale:** 4px base, with common values 2, 3, 4, 6, 8, 10, 12, 14,
  16, 18, 20, 22, 26px. Prefer 8/10/12/16 inside components and 16-22 in page
  gutters.
- **App shell:** `252px` sidebar + `minmax(0, 1fr)` main + `296px` right rail.
  Workspace mode hides the right rail; chrome-hidden mode is a single column.
- **Chat column:** message rows max `820px` centered; composer area max `872px`
  with `6px 26px 14px` padding.
- **Topbar:** `min-height: 54px`, `18px` side padding, 1px bottom hairline,
  translucent `rgba(15, 15, 17, 0.82)` with `blur(22px) saturate(160%)` only.
- **Sidebar:** `16px 12px 12px` padding, `10px` gap, hairline right border.
- **Radii:** `4px` kbd, `6-8px` small controls/list rows, `10px` buttons/inputs,
  `12px` cards, `16px` panels/ambient strip, `18px` overlays, `20px` chat
  bubbles (asymmetric `20px 20px 6px 20px`), `24px` composer, `999px` pills.
  Full circles (`50%`) for icon buttons and send/tool buttons.
- **Elevation:** flat surfaces by default. Only the composer uses a subtle
  shadow (`0 2px 14px rgba(0, 0, 0, 0.22)`); topbar may blur. No multi-layer
  drop shadows, no shadowed panels (`--shadow-panel: none`).
- **Focus ring:** `0 0 0 3px rgba(10, 132, 255, 0.16-0.20)` plus blue border;
  never remove focus indication without a replacement.

---

## 5. Components

### App shell and navigation

- Sidebar: brand mark 30px (`8px` radius), brand name 17px/700 with muted
  subtitle. Workspace switcher is a 3-column grid of compact icon+label tiles
  with `10px` radius; active tile uses `rgba(255,255,255,0.09)` and blue icon.
- New-thread button is a full-width blue button, `10px` radius, `9px 12px`
  padding; kbd hint uses translucent white fill.
- Topbar workspace tabs sit inside a `999px` pill container with a hairline
  border; active tab is a subtle white fill, not blue. Topbar action buttons
  are `999px` pills (`6px 11px`); icon buttons are 30-32px circles.
- Connected/offline indicators are 6-7px dots plus status text/pill.

### Chat

- Conversations are centered, chat-first. User messages align right in a blue
  bubble (`--green`, white text, asymmetric `20px 20px 6px 20px` radius) with
  muted meta above (10.5px, 72% white).
- Assistant messages are plain text on the canvas (no bubble), aligned left
  with an optional compact avatar badge. Meta uses `--muted`.
- Composer is a rounded pill (`24px` radius, `#1d1d1f` fill, `--border-strong`
  hairline, subtle shadow). Input is transparent 14px text with muted
  placeholder; tool buttons are 34px circles; send button is a 34px blue circle.
  Focus-within uses blue border `rgba(10,132,255,0.6)` and 3px tint ring.
- Meta row uses 11px `--dim`; context chips are `999px` pills with semantic
  warn/high colours.

### Buttons, inputs and pills

- Primary button: `--green` fill, white text, `10px` radius, `8px 14px` padding,
  12.5px/600; hover `#1b8fff`; no transform or glow.
- Ghost button: `rgba(255,255,255,0.06)` fill, `--text-soft` text; hover
  `rgba(255,255,255,0.11)` and `--text`. Small variants: 8-10px radius.
- Danger: red text on `rgba(255,69,58,0.1-0.12)`; hover red tint increases.
  Warn: amber text on `rgba(255,159,10,0.1)`.
- Inputs/textareas/selects: `rgba(255,255,255,0.06)` fill, 1px `--border`,
  `10px` radius, `8px 10px` padding, 13px text. Textareas are monospace 12px.
  Focus: blue border + 3px tint ring. Placeholder `--dim`.
- Badges/status pills: `999px` radius, 11-11.5px/500-600, 5px 10px padding;
  local badge uses blue tint (`#7cc4ff` text), cloud badge uses amber tint.
- Toggles: 18px rounded square (`6px` radius) with hairline border; on state is
  blue with a white check. Never use neon switches.

### Cards, lists and data

- Cards/panels use flat fills (`rgba(255,255,255,0.035-0.05)`), hairline
  borders and `12-16px` radius. Nested cards are avoided; use separators.
- List rows: `8px` radius, `7px 9px` padding, transparent idle, subtle white
  fill on hover/active. Active row uses `0.09` white fill + primary text; no
  left-bar indicator in the chat-first layout.
- Tables and data views use hairline row separators, monospace for numbers/IDs,
  tabular alignment, and Pill/diff colours only for meaningful deltas.
- Approval prompts are visually explicit: amber border/tint for pending,
  red accent for destructive actions, clear Allow once / Always / Deny choices,
  and a visible risk label.
- Error banners: red tint `rgba(255,69,58,0.1-0.12)`, `#ffb3ac` text, 1px red
  hairline, `10px` radius, 12px text.

### Avatar and media

- The 3D avatar is an optional compact ambient strip (`16px` radius panel,
  64px stage) or fullscreen mode. Never centre the app on it; the chat remains
  the primary focus. Keep media/artifact cards bounded with `14px` radius.

---

## 6. Motion

- Standard transition: `120-140ms ease` for background, border, colour,
  transform; `220ms ease` for message enter (`message-in`).
- Use motion to show cause and effect: tool running pulse/status, approval
  highlight, sidebar/workspace transitions, composer focus ring.
- No infinite decorative animations, parallax, scanlines or animated
  backgrounds. The avatar may animate only in its compact/fullscreen stage and
  must idle quietly.
- Respect `@media (prefers-reduced-motion: reduce)`: animation/transition
  durations collapse to `0.001ms`, iteration count 1.
- For Pilot Mode countdowns, pair visual progress with text and a cancel
  control; never rely on animation alone.

---

## 7. Responsive behaviour

| Width | Behaviour |
|---|---|
| `> 1300px` | 3-column shell: 252px / fluid / 296px; composer max 872px |
| `<= 1300px` | Sidebar 240px, right rail 280px, workspace mode 240px + fluid |
| `<= 1180px` | Right rail hidden; shell 240px / fluid; workspace tab labels collapse to icons |
| `<= 860px` | Single-column block layout, full-height main panel, mobile chrome; workspaces switch to full-screen views |
| `<= 520px` | Eyebrow hidden, title max 30vw, status pill compressed, compact meta; touch targets >= 44px |

Mobile rules: preserve the centered chat and composer; avoid horizontal scroll;
keep composer/input controls reachable above the keyboard; use safe-area insets
on Android/iOS shells; collapse secondary rails before shrinking message text.

---

## 8. Accessibility

- **Contrast:** body text (`--text` on `--bg`/`--main-bg`) and secondary text
  (`--text-soft`) must meet WCAG AA (4.5:1 for normal text, 3:1 for large text).
  `--muted` is for non-critical labels; avoid `--dim` for essential content.
- **Focus:** every interactive element has a visible keyboard focus state.
  Do not remove outlines; use the blue 3px ring convention.
- **Semantics:** use real `button`, `a`, `label`, `input`, `textarea`, `select`
  and heading hierarchy; icon-only buttons need `aria-label`/tooltip. Live
  regions announce run status and errors.
- **Non-colour cues:** status includes text/icon/shape; errors include text;
  charts use colorblind-safe palettes plus direct labels/line styles (see the
  `figures` skill and palette checker).
- **Targets:** icon buttons 30-34px on desktop (min 26px compact), 44px on
  touch/mobile; rows at least 32px tall.
- **Motion:** honour `prefers-reduced-motion`; no flashing or autoplay motion.
- **Content:** plain language, sentence case, short labels; avoid jargon in
  user-facing errors. Never hide destructive consequences behind ambiguous
  labels.

---

## 9. Do and don't

**Do**

- Reuse the CSS custom properties above; keep `web/src/design.css` as the token
  source and mirror tokens in Desktop/Android.
- Keep surfaces flat, separations hairline, accent usage restrained and the
  conversation centered.
- Pair every status colour with text or icon, and every destructive action with
  a clear label and confirmation.
- Present 2-3 UI/copy/motion variants through the `design-review` flow before
  implementing ambiguous visual work; implement only the approved variant.
- Test light/dark readability where a client supports light mode and verify
  `prefers-reduced-motion`.

**Don't**

- Don't add gradients, glows, neon outlines, scanlines, animated grids,
  glassmorphism panels, oversized drop shadows or 3D backgrounds.
- Don't introduce a second brand accent or external web fonts.
- Don't uppercase labels, use 9px body text, or rely on dim grey for meaning.
- Don't stack cards inside cards or turn chat into a dashboard of panels.
- Don't copy brand `DESIGN.md` docs, logos, illustrations or fonts from external
  design galleries; write GRID's own guidance from our tokens.
- Don't auto-approve design decisions in the review server or implement code
  before the user clicks Approve.

---

## 10. Agent prompt guide (for coding agents / GRID)

When asked to change or build UI in GRID:

1. Read `DESIGN.md` (this file) and the relevant component styles in
   `web/src/design.css` plus the matching Desktop/Android theme code.
2. State the user outcome and the specific screen/component affected. Reuse
   existing tokens and components; list any new token only if strictly needed
   and update all clients + this file together.
3. For ambiguous layout, copy or motion work, produce **2-3 concrete variants**
   (self-contained local HTML files, no scripts/external assets) and run the
   `design-review` skill:
   - create a session with `python grid_design_review.py create ...`;
   - give the user the loopback token URL from `grid_design_review.py serve`;
   - wait for their choose/edit/comment/approve action in the browser;
   - read `decision.json` (`grid_design_review.py decision <id>`) and implement
     the approved variant (including the user's edits/comments).
4. Do not implement UI code before approval for a design review; no uploads,
   no cloud screenshots, no auto-opening browsers, no external design assets.
5. Verify: keyboard focus, contrast, responsive breakpoints, reduced motion,
   empty/loading/error/approval states and text overflow. Cite the approval
   session id in the implementation note.
6. Keep the visual language calm and consistent: neutral graphite, hairlines,
   system type, restrained blue, centered conversation.

For multi-phase work, `lean-planning` includes a design-review gate before UI
implementation; OpenCode/DNA coding agents should consume `decision.json` from
`refs/design_reviews/<session_id>/decision.json` as the design contract.
