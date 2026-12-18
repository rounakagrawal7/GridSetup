# Magnitude (optional local provider)

GRID includes an optional **Magnitude** provider preset for
[magnitudedev/magnitude](https://github.com/magnitudedev/magnitude) (Apache-2.0).
It is not bundled, installed, started, updated, or given model downloads by GRID.
Ollama stays the recommended default local backend.

## Setup

1. Install and start Magnitude yourself (`magnitude serve`, or the desktop app).
   The default local endpoint is `http://127.0.0.1:10100/inference/v1`.
2. Choose **Magnitude** on first launch, with `/provider magnitude` in the TUI,
   or from the **Model & provider** modal in Desktop/Web. Pick a model from the
   list returned by Magnitude. Magnitude can discover GGUF models already in
   Ollama or LM Studio caches, so you may not need to copy or download anything.
3. If Magnitude is offline, `python grid_agent.py --check` reports
   `Magnitude reachable` with `start with: magnitude serve`. The provider modal
   and `/api/v1/provider/models` errors include the same setup hint. GRID never
   launches Magnitude for you.

Example `config.json` values:

```json
{
  "backend_type": "magnitude",
  "base_url": "http://127.0.0.1:10100/inference/v1",
  "model": "local:12b-qat-it-dequant-safetensors-q4_0:ca73d27ba30a",
  "magnitude_reasoning_effort": "none",
  "magnitude_api_key": ""
}
```

Use the model ID shown by `GET /inference/v1/models` on your Magnitude server.

## Reasoning default

GRID sends `reasoning_effort: "none"` by default for Magnitude. In live testing,
Gemma 4 12B QAT and Bonsai 27B defaulted to high internal reasoning and could
spend an entire short reply budget thinking, returning no visible answer.
Control it with `magnitude_reasoning_effort`:

- `"none"` (default): disable hidden reasoning. `"off"`, `"false"`, `"disabled"`
  and `"no"` also map to `"none"`.
- `"low"`, `"medium"`, `"high"`, `"minimal"` (model-supported values): opt in
  to that reasoning effort.
- `""`, `"auto"`, `"default"` or `"provider-default"`: omit the field and let
  Magnitude use the model's default.

## Remote Magnitude

Keep Magnitude local (`127.0.0.1`). If you enable Magnitude's network access
(`network.enabled` and `network.apiKey` in `~/.magnitude/config.json`), set the
matching key in GRID as `magnitude_api_key` (or enter it in the Model & provider
modal). It is stored host-side in gitignored `config.json` and never written to
browser storage. Local Magnitude accepts a local placeholder key (`magnitude-local`)
and needs no real key. Do not expose Magnitude without network authentication.

## Boundaries and honest performance notes

- **No auto-start, install, or update.** Starting Magnitude once outside GRID
  auto-updated it from 0.3.25 to 0.3.40 on the test PC (~900 MB in the user
  profile). GRID never triggers that.
- **No model downloads.** Models are managed by Magnitude, LM Studio, or Ollama.
- **No speed promises.** Live test on Dec 19, 2026: Windows 11, Intel Core
  i5-11400, 32 GB RAM, Intel UHD 730 iGPU (no supported GPU), NVMe storage;
  Magnitude 0.3.40 headless vs Ollama 0.40.16 on the same `gemma4:12b-it-qat`:
  - Ollama warmed: ~4.0-4.05 tok/s decode, ~93 tok/s prompt processing.
  - Magnitude warmed: ~3.6 tok/s decode, ~21-26 tok/s prompt processing.
  - So on this CPU-only path, **Ollama was faster** for the same 12B model.
- **SSD streaming only matters when the model exceeds memory.** Magnitude
  loaded LM Studio's Bonsai 27B Q1_0 (4.7 GB on disk) entirely into RAM
  (`diskBytes: 0`), warmed decode ~4.4-4.6 tok/s, ~160 s first request, ~25 s
  for subsequent 94-token replies. Test tiered streaming with models larger
  than available RAM/VRAM on supported hardware before relying on it.
