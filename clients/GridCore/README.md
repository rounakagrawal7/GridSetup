# GRID Core — Unreal Engine 5.9 companion prototype

An **optional, time-boxed prototype** of a game-style GRID client built with Unreal Engine 5.9.
It is **not** a replacement for Compose Desktop, the Web Command Deck, Android or the TUI.
Users who want the wow factor can open GRID Core; users on weak laptops keep the fast Desktop app.

The prototype connects to the **same local GRID host API** (`grid_agent.py --api`) — no second
runtime, no separate memory store and no cloud dependency.

## What is in the prototype

- **Procedural reactor room** — dark chamber, emissive floor grid, reactor dais with orbiting ring,
  corner pylons and a back-wall light array. Everything is built in C++ from engine basic shapes
  and a handful of tiny material assets (`Content/Grid/Materials/`), so there are no heavy asset
  packs or external downloads.
- **Animated GRID avatar** — floating armoured core with chest orb, head/visor, arms, three orbiting
  rings and three sentinel orbs. Its colour, light and motion react to host state:
  - `Idle` — emerald/cyan calm
  - `Thinking` — amber, faster rings
  - `Speaking` — bright cyan pulse
  - `Error` — red alert
- **Native Slate command panel**
  - Host link panel: host URL, optional pairing code / API token, connect button, live status.
  - Auto-loads `run/api_token` from this checkout, so running the GRID host and pressing Play just works.
  - Streaming-safe chat: sends prompts to `POST /api/v1/agent` (SSE) and parses
    `TEXT_MESSAGE_CONTENT` deltas; slash commands use `POST /api/v1/command`.
  - Health polling every 5 seconds keeps the host status/model/backend current.
  - `VOICE: ON/OFF` toggle speaks replies through the host voice (`/voice speak …`, reusing the
    existing GRID TTS engine and settings) and reflects `Speaking` on the avatar.
- **Embedded Web Command Deck / voice panel**
  - Opens the real GRID Web Command Deck (`http://127.0.0.1:8771/`) inside the Unreal window via
    Unreal's CEF `SWebBrowser`.
  - Fetches the current pairing code from `/api/v1/pair/code` and auto-signs-in with
    `POST /api/v1/web/session`, then reloads into the full deck — including **Voice mode**, **Wake word
    (`Hey GRID`)**, Settings, Updates, Messaging Gateway, Scheduled delivery, Canvas, Life, DNA and
    Memory. Waking GRID returns to listening after GRID speaks, and resumes wake-word mode.
  - `HIDE COMMAND DECK` closes the panel without stopping the native command panel.
- **Unreal MCP ready** — the project works with Unreal Engine 5.9's experimental MCP server
  (`http://127.0.0.1:8000/mcp`) and OpenCode global MCP config. The prototype was built and tested
  through MCP: Python asset/level scripting, editor screenshots, PIE start/stop, and Slate
  `WidgetFinder`/`WidgetExecutor` input tests.

## Requirements

- **Unreal Engine 5.9** (tested with `5.9.0-61469031+++UE5+Release-5.9`).
- **Visual Studio 2022** with the C++ toolchain (MSVC 14.44 + Windows SDK tested).
- A running GRID host:
  ```powershell
  .\.venv\Scripts\python.exe grid_agent.py --api --no-input --no-banner
  ```
- Optional but recommended: **Unreal MCP**, **All Toolsets** and **Unreal Assistant** plugins
  (enabled by default in 5.9); MCP auto-starts on `127.0.0.1:8000/mcp`.
- Model provider (Ollama / LM Studio / OpenRouter / OpenAI) configured for the GRID host.
  Local CPU-only models can take a while for full agent turns; `/help` and `/voice status` answer
  immediately through `/api/v1/command`.

## Open and run

1. Start the GRID host (Desktop, `grid_agent.py --api`, or `/host start` in the TUI).
2. Open `clients/GridCore/GridCore.uproject` in Unreal Editor 5.9.
3. Press **Play** (PIE) — the default map is `/Game/Grid/L_GridCore` and the default game mode is
   `GridCoreGameMode`.
4. The HUD auto-loads `run/api_token` from the repository and connects to `http://127.0.0.1:8771`.
   If the host is on another port or you want to pair manually, enter the URL and a pairing code
   (from `/pair` in GRID, Desktop's Pair phone, or the host log) or paste the API token, then click
   **CONNECT TO GRID**.
5. Type a directive in the command panel and press **Enter** (or **SEND**). Prefix with `/` to use
   host commands (`/help`, `/voice status`, `/schedule list`, `/gateway status`, …).
6. Click **COMMAND DECK / VOICE** to open the full Web Command Deck in the side panel; it signs in
   automatically and gives you the full web experience including **Voice mode** and **Wake word**.

### Building from the command line

```powershell
& "D:\Epic Games\UE_5.9\Engine\Build\BatchFiles\Build.bat" GridCoreEditor Win64 Development `
  -Project="C:\repos\Grid_Agent\GridSetup\clients\GridCore\GridCore.uproject" -WaitMutex -FromMsBuild
```

Or open `GridCore.sln` in Visual Studio 2022 (generated on first project open).

## Controls and states

| UI / key | Action |
|---|---|
| Command panel input + Enter | Send prompt to GRID (`/api/v1/agent` SSE) or slash command (`/api/v1/command`) |
| `SEND` | Send current input |
| `VOICE: ON/OFF` | Toggle speaking replies through the host `/voice speak` (and `/voice stop` when off) |
| `COMMAND DECK / VOICE` | Toggle embedded Web Command Deck with voice mode + wake word |
| `CONNECT TO GRID` | Connect with host URL + pairing code/token (local token auto-load when blank) |
| Native panel | Avatar reacts to Thinking / Speaking / Idle / Error states |

## Project layout

| Path | Purpose |
|---|---|
| `GridCore.uproject` | UE 5.9 project, `GridCore` runtime module, `WebBrowserWidget` plugin |
| `Config/DefaultEngine.ini` | Default map `/Game/Grid/L_GridCore`, `GridCoreGameMode`, lightweight renderer settings for integrated GPUs |
| `Content/Grid/L_GridCore.umap` | Minimal empty level (scene is spawned procedurally) |
| `Content/Grid/Materials/` | `M_GridFloor`, `M_GridWall`, `M_GridBody`, `M_GridGlow` (GlowColor parameter), `M_GridLine` |
| `Source/GridCore/GridCoreGameMode.*` | Scene spawn, camera drift, HUD host lifecycle, connect, health polling, chat, voice, deck |
| `Source/GridCore/GridCoreApi.*` | HTTP/JSON + SSE client for `/health`, `/pair`, `/pair/code`, `/agent`, `/command` |
| `Source/GridCore/SGridCoreHUD.*` | Slate UI: brand/status, host link, command panel, embedded web deck |
| `Source/GridCore/GridCoreEnvironment.*` | Procedural reactor room and lights |
| `Source/GridCore/GridCoreAvatar.*` | Procedural GRID avatar and mood animation |
| `Source/GridCore/GridCoreVisuals.h` | Basic-shape/material helpers (locations authored in metres → converted to cm) |
| `Source/GridCore/GridCore.Build.cs` | Dependencies: Slate, SlateCore, HTTP, Json, JsonUtilities, WebBrowser |

## Design notes / limitations

- **Time-boxed prototype**: built almost entirely from engine primitive meshes and materials created
  by Python in Unreal Editor. It is intended to prove the GRID Core companion experience and MCP
  workflow before investing in a full art pipeline.
- The room and avatar are spawned at runtime by `AGridCoreGameMode`; the saved level stays empty.
  Add actors to `L_GridCore` later if you want baked lighting/level baking.
- Voice **input** in the Unreal prototype is provided by the embedded Web Command Deck's voice mode
  / wake word (browser speech recognition or host STT). Voice **output** in the native panel uses
  the host `/voice speak` command; it respects GRID's host voice settings.
- If the host model is slow on a CPU-only machine, the avatar stays amber (`THINKING`) while the
  request is in flight; slash commands answer immediately.
- UE 5.9 may show a “Missing support for advanced rendering features” notice on Windows systems
  where DX12 SM6 is unavailable (e.g. some integrated/remote GPUs). Rendering falls back and the
  prototype still runs; the project already disables Lumen hardware ray tracing, Nanite and virtual
  shadow maps for lighter GPUs.
- **MCP/tooling**: Unreal MCP is experimental. This project targets 5.9 and was verified through
  MCP toolsets (`PythonScriptingTools`, `EditorAppToolset`, `WidgetFinder`, `WidgetExecutor`).

## Verified

- C++ module compiles with UnrealBuildTool (`GridCoreEditor Win64 Development` → Succeeded).
- PIE launches on `/Game/Grid/L_GridCore` with `GridCoreGameMode`, procedural room and animated avatar.
- Host auto-connect works via `run/api_token`; `/help` round-trips through Slate → host command API.
- SSE chat path verified against a local mock GRID API (`TEXT_MESSAGE_CONTENT` parsed and rendered).
- Voice toggle changes state; `/voice speak` path invoked for replies.
- Embedded Web Command Deck opens inside the Unreal window and auto-signs-in to the full deck
  (Voice mode, Wake word, Settings, etc. visible and usable).
- Screenshots captured through Unreal MCP `CaptureEditorImage`.
