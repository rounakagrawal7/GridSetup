# GRID Core — Unreal Engine 5.9 open-world companion prototype

An **optional, lightweight open-world GRID client** built with Unreal Engine 5.9. It is **not** a replacement for Compose Desktop, the Web Command Deck, Android or the TUI. It connects to the **same local GRID host API** (`grid_agent.py --api`) — no second runtime, no separate memory store and no cloud dependency.

The prototype started as a single reactor room and has been expanded into a compact **neon sci-fi frontier** — the **GRID Sector** — that you can freely roam while keeping GRID's command panel, voice toggle and embedded Web Command Deck.

## The GRID Sector (Neon Frontier)

- **Open zone** — ~900 m × 900 m procedural terrain built with `UProceduralMeshComponent` (vertex-coloured rolling dunes, moss and rock, flattened landmark terraces and rim mountains), a movable `SkyAtmosphere` + sun + sky light dusk sky, height fog, an unlit banded gas giant and moon, and distant rim megastructures. Everything stays lightweight for integrated GPUs: **no Nanite, Lumen, ray tracing or virtual shadow maps**.
- **Free-roam camera** — fly over the terrain with **WASD / arrow keys**, **hold RMB** and drag to look, **Shift** to boost (2.6×), **mouse wheel** to change altitude (2.2–52 m), **V** to toggle a cinematic orbit around the core and **R** to recall to the core. The camera hugs the terrain height and is clamped to the sector.
- **Glowing routes** — inlaid light tiles and pylon beacons lead from the core to every ground landmark, colour-coded per destination.
- **Scatter & life** — instanced boulders, crystal shards, bioluminescent stalks, four patrol drones, pulsing core rings/sigil/beacon, spinning relay scanner ring, crystal motes and a slowly bobbing/rotating floating citadel.

### Landmarks

| Landmark | Position (m) | What is there |
|---|---|---|
| **GRID CORE** | `0, 0` | Stepped reactor platform with inlaid neon rings, grand backdrop arch with spinning mood sigil, beacon column, the real rigged GRID character, orbiting energy rings and key/fill lighting |
| **RELAY RIDGE** | `-125, 140` | 47 m uplink spire with rotating scanner ring, dishes, equipment shack, crates and a blinking amber beacon |
| **CRYSTAL BASIN** | `100, 140` | Bioluminescent pool, eight large hero crystal clusters, an instanced crystal field in magenta/violet/cyan, floating motes and coloured point lights |
| **ANCIENT GATE** | `-26, -188` | 24-block ring gate in the local YZ plane, rotating inner glyph ring, additive energy veil, monolith pillars and rune strips |
| **FRONTIER OUTPOST** | `192, -128` | Hangar/bunker, containers, fuel tanks, comms mast, landing pad and a parked skiff |
| **DERELICT WRECK** | `-198, -84` | Crashed hauler with broken wing, tail, twin engine cores, scattered debris and an ember light |
| **SKYHOLM** | `128, 210` | Floating low-poly citadel assembled from the Fab pack high in the sky, with thruster beams, point lights and a slow bob/rotation |

### HUD

The existing GRID Core HUD is still there (brand/status, host link, command panel, embedded Web Command Deck), and now adds:

- **Top-centre nav strip** — current zone name and subtitle, mode (`FREE ROAM` / `CINEMATIC ORBIT`), `X / Y / ALT / HDG` readout and the control hint line.
- **Bottom-right sector minimap** — circular radar with landmark dots, core ring, north marker and a player arrow rotated by heading. Hidden while the embedded Command Deck is open.
- **Input** — click the world (or hold RMB) to focus movement; **WASD/arrows move, Shift boost, wheel altitude, V cinematic, R recall, RMB drag look**. The chat input still takes keyboard focus when you click it; click the world to return to flying.

## The avatar — our GLB, imported into Unreal

The rigged GRID character from the project (`art/grid_avatar/grid_avatar_anim.glb`, the uncompressed variant of `web/public/models/grid_avatar.glb`) is used instead of a procedural placeholder:

- The raw GLB contains **116 separate skinned mesh nodes**; importing it directly created 116 skeletal meshes. It was joined in **Blender 5.3** into one mesh with the same 23-bone rig, 20 material slots and all six actions, and exported as `SourceAssets/grid_avatar_single.glb`.
- Unreal 5.9's glTF/Interchange importer creates **1 skeletal mesh, 1 skeleton, 6 `AnimSequence`s and 20 material instances** under `/Game/Grid/Avatar/grid_avatar_single/...`.
- `AGridCoreAvatar` loads the skeletal mesh, scales it (~1.34×), faces it toward the arrival camera, and maps host mood to animations:
  - `Idle` → `Idle`
  - `Thinking` → `Thinking`
  - `Speaking` → `Speaking`
  - `Error` → `Error`
  - `Tool` and `Approval` are imported and available for future wiring.
- Holographic rings, sentinel orbs, a halo disc, a mood-coloured core light and warm key / cool fill lights surround her; the whole set shares the host mood with the core site (`AGridCoreEnvironment::SetCoreMood`), including the platform rings, sigil and beacon column.

### Rebuilding the joined GLB (optional)

If you change the source avatar, open `art/grid_avatar/grid_avatar_anim.glb` in Blender, select all mesh objects, join them into one mesh (the armature modifier and vertex groups are preserved), keep the armature selected, and export GLB with **Animation mode = Actions** to `clients/GridCore/SourceAssets/grid_avatar_single.glb`. Re-import into `/Game/Grid/Avatar` via Unreal's Interchange glTF importer.

## Fab assets (free, curated)

Unreal 5.9's Fab toolset (via Unreal MCP) was used to install free assets from the signed-in account and import them into this project. Only the pieces used in the scene are kept, and heavy textures were avoided so the project stays lightweight (~35 MB of `Content/` in total):

| Pack | Author | Source | What is used here |
|---|---|---|---|
| **Low Poly Flying Sci Fi Island City** | Mnostva Art | [fab.com listing](https://www.fab.com/listings/81e34e7d-d23a-43c3-a9e0-b44265a21d3f) | Floating island mesh + 12 citadel meshes (Skyscraper 1/2, Buildings 1/2, Planetarium, Antenna, Monument, Solar Station, Landing Station, Spaceship, Crystal, Streetlight), shared 512 texture and low-poly material — placed as **SKYHOLM** |
| **5 Free Stylized Sci-Fi Skyscrapers** | Meanopoly | [fab.com listing](https://www.fab.com/listings/484f9c9e-1108-4391-8887-198238cfdd86) | `SM_Skyscraper_B1_070` and `SM_Skyscraper_B1_082` reused at varying scale/yaw on the horizon. The mesh material slots are remapped to our lightweight `M_GridTower` material, which samples only their base-colour + emissive textures (normal/ORM maps dropped) to keep the repo small |

A third free pack, *Sci-Fi Modular Outpost: Settlement – Free Pack* by Astra Nova ([fab.com listing](https://www.fab.com/listings/91fba78b-82b7-4096-a537-74d322171c40)), was evaluated during development but removed because its 625+ MB of realistic textures did not fit the lightweight stylized target; the Frontier Outpost is procedural.

See [`ThirdPartyNotices.md`](ThirdPartyNotices.md) for license notes.

## Requirements

- **Unreal Engine 5.9** (tested with `5.9.0-61469031+++UE5+Release-5.9`).
- **Visual Studio 2022** with the C++ toolchain (MSVC 14.44 + Windows SDK tested).
- A running GRID host:
  ```powershell
  .\.venv\Scripts\python.exe grid_agent.py --api --no-input --no-banner
  ```
- Optional but recommended: **Unreal MCP**, **All Toolsets** and **Unreal Assistant** plugins (enabled by default in 5.9); MCP auto-starts on `127.0.0.1:8000/mcp`.
- Model provider (Ollama / LM Studio / OpenRouter / OpenAI) configured for the GRID host. Local CPU-only models can take a while for full agent turns; `/help` and `/voice status` answer immediately through `/api/v1/command`.

## Open and run

1. Start the GRID host (Desktop, `grid_agent.py --api`, or `/host start` in the TUI).
2. Open `clients/GridCore/GridCore.uproject` in Unreal Editor 5.9.
3. Press **Play** (PIE) — the default map is `/Game/Grid/L_GridCore` and the default game mode is `GridCoreGameMode`.
4. The HUD auto-loads `run/api_token` from the repository and connects to `http://127.0.0.1:8771`. If the host is on another port or you want to pair manually, enter the URL and a pairing code (from `/pair` in GRID, Desktop's Pair phone, or the host log) or paste the API token, then click **CONNECT TO GRID**.
5. Explore with **WASD**, **hold RMB** to look, **Shift** to boost, **wheel** for altitude, **V** for cinematic orbit, **R** to recall. Press **R** for the core view at any time.
6. Type a directive in the command panel and press **Enter** (or **SEND**). Prefix with `/` to use host commands (`/help`, `/voice status`, `/schedule list`, `/gateway status`, …).
7. Click **COMMAND DECK / VOICE** to open the full Web Command Deck in the side panel; it signs in automatically via pairing code and gives Settings, Updates, Messaging, Schedules, Canvas, Life, DNA, Memory plus **Voice mode** and **Wake word**.

### Building from the command line

```powershell
& "D:\Epic Games\UE_5.9\Engine\Build\BatchFiles\Build.bat" GridCoreEditor Win64 Development `
  -Project="C:\repos\Grid_Agent\GridSetup\clients\GridCore\GridCore.uproject" -WaitMutex -FromMsBuild
```

Or open `GridCore.sln` in Visual Studio 2022 (generated on first project open). Edit while the editor is closed (or use Live Coding) so UBT can replace `UnrealEditor-GridCore.dll`.

## Controls and states

| UI / key | Action |
|---|---|
| `W A S D` / arrow keys | Move camera over the terrain (when the world/HUD has keyboard focus) |
| Hold **RMB** + drag | Look around (yaw/pitch) |
| `Shift` (hold) | Boost (2.6× speed) |
| Mouse wheel | Raise/lower hover altitude (2.2–52 m) |
| `V` | Toggle cinematic orbit around the core |
| `R` | Recall to the core arrival view / leave cinematic |
| Click world / `Esc` | Return keyboard focus to free-roam movement from a UI control |
| Command panel input + Enter | Send prompt to GRID (`/api/v1/agent` SSE) or slash command (`/api/v1/command`) |
| `VOICE: ON/OFF` | Toggle speaking replies through the host `/voice speak` (and `/voice stop` when off) |
| `COMMAND DECK / VOICE` | Toggle embedded Web Command Deck with voice mode + wake word |
| `CONNECT TO GRID` | Connect with host URL + pairing code/token (local token auto-load when blank) |

## Project layout

| Path | Purpose |
|---|---|
| `GridCore.uproject` | UE 5.9 project, `GridCore` runtime module, `WebBrowserWidget` plugin |
| `Config/DefaultEngine.ini` | Default map `/Game/Grid/L_GridCore`, `GridCoreGameMode`, lightweight renderer settings for integrated GPUs |
| `Content/Grid/L_GridCore.umap` | Minimal empty level (terrain, landmarks and sky are spawned procedurally at runtime) |
| `Content/Grid/Materials/` | Core materials: `M_GridFloor/Wall/Body/Line/Glow`; open-world `M_GridTerrain` (vertex colour), `M_GridBeam` (additive unlit), `M_GridPlanet` (unlit banded), `M_GridRock`, `M_GridCrystal` (unlit emissive), `M_GridTower` + `MI_GridTower_070/082` |
| `Content/Grid/Avatar/` | Imported rigged GLB avatar: skeletal mesh, skeleton, 6 animations, 20 material instances |
| `Content/LP_sci_fi_island/` | Curated Fab island pack: 13 meshes, 1 material, 1 512 texture |
| `Content/Free_5_Samples/` | Curated Fab skyscrapers: 2 meshes + base-colour/emissive textures |
| `SourceAssets/grid_avatar_single.glb` | Joined tracked source GLB for the avatar import |
| `Source/GridCore/GridCoreGameMode.*` | Scene/actors/HUD lifecycle, host link, commands, voice, camera rig, free-roam input state, cinematic/recall, nav updates |
| `Source/GridCore/GridCoreEnvironment.*` | Open-world: terrain height function + ProceduralMeshComponent terrain, sky/planet/lighting, all landmarks, routes, scatter, drones, core mood |
| `Source/GridCore/GridCoreAvatar.*` | GLB skeletal avatar + mood animations + orbiting rings/orbs + practical lights (procedural fallback if asset missing) |
| `Source/GridCore/SGridCoreHUD.*` | Slate HUD: brand/status, nav strip, host link, command panel, minimap container, embedded web deck; key/mouse input handling |
| `Source/GridCore/SGridCoreMinimap.*` | Custom-painted radar minimap widget |
| `Source/GridCore/GridCoreApi.*` | HTTP/JSON + SSE client for `/health`, `/pair`, `/pair/code`, `/agent`, `/command` |
| `Source/GridCore/GridCoreVisuals.h` | Basic-shape/material/ISM helpers (locations authored in metres → cm) |
| `Source/GridCore/GridCore.Build.cs` | Dependencies: Slate, SlateCore, HTTP, Json, JsonUtilities, WebBrowser, ProceduralMeshComponent |

## Design notes / limitations

- **Time-boxed prototype**: the world is built at runtime from engine primitives, instanced meshes, a few generated materials and a curated low-poly Fab pack. The saved level stays empty — add actors to `L_GridCore` later if you want baked lighting/level authoring.
- **Fixed dusk exposure**: the project runs with auto exposure disabled; `AGridCoreGameMode::StartPlay` sets `r.ExposureOffset` to `-1.9` (EV) so the sky/terrain stay readable while neon emissives bloom. Tune it there if you change lighting dramatically.
- **Terrain has no collision**: movement samples `AGridCoreEnvironment::TerrainHeightMeters` directly, so the free-roam camera always hovers above the surface and never falls through.
- **Voice input** in the Unreal prototype is provided by the embedded Web Command Deck's voice mode / wake word (browser speech recognition or host STT). Voice **output** in the native panel uses the host `/voice speak` command and respects GRID's host voice settings.
- If the host model is slow on a CPU-only machine, the avatar stays amber (`THINKING`) while the request is in flight; slash commands answer immediately.
- UE 5.9 may show a “Missing support for advanced rendering features” notice on systems where DX12 SM6 is unavailable (e.g. some integrated/remote GPUs). Rendering falls back and the prototype still runs; the project already disables Lumen hardware ray tracing, Nanite and virtual shadow maps for lighter GPUs.
- **Fab content**: only the assets actually used are kept in git; the heavy source packs can be re-downloaded from Fab at the links above. `SM_*` meshes from the skyscraper pack were re-assigned to our `M_GridTower` material; the island pack's 512 texture/material is kept intact.
- **MCP/tooling**: Unreal MCP is experimental. This project targets 5.9 and was built/verified through MCP toolsets (`PythonScriptingTools`, `EditorAppToolset`, `WidgetFinder`, `WidgetExecutor`, `FabToolset`).

## Verified

- C++ module compiles with UnrealBuildTool (`GridCoreEditor Win64 Development` → Succeeded) after the open-world rewrite.
- PIE launches on `/Game/Grid/L_GridCore` with `GridCoreGameMode`: procedural terrain, sky/planet/moon, floating citadel (Fab), horizon skyscrapers (Fab, remapped material), rim towers, core platform, arch, sigil, beacon and animated GLB avatar all render.
- Host auto-connect works via `run/api_token`; `/help` round-trips through Slate → host command API.
- SSE chat path verified against a local mock GRID API (`TEXT_MESSAGE_CONTENT` parsed and rendered); voice toggle invokes `/voice speak`.
- Embedded Web Command Deck opens inside the Unreal window and auto-signs-in to the full deck (Voice mode, Wake word, Settings, etc. visible and usable).
- Free-roam verified live with Slate input tools: `W` flew the camera through the sector with live coordinate/minimap updates; right-mouse drag changed heading (`HDG 90 → 116`); mouse wheel raised altitude (`ALT 2.8 → 5.8 m`); Shift+W boost crossed the map to **Crystal Basin** and **Frontier Outpost** (zone readouts updated); `V` switched to `CINEMATIC ORBIT`; `R` recalled to the core.
- Curated content (35 MB `Content/`) reloads and renders correctly after pruning unused Fab files.
