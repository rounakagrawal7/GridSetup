# Prompt, tools and context

GRID keeps all **95 tools** available without describing every tool on every
model call. The default **compact** prompt is roughly 1.9k estimated tokens in
text mode, or about 2.6k estimated tokens including the native schemas for the
core tools (4 characters per token estimate). The previous layout was about
10k tokens on the same registry. The saving comes from describing a small core
set up front and loading the rest on demand, plus a hard budget on the prompt.

## What goes into a model call

Every compact request sends messages in this order:

1. **System prompt (stable):** short behaviour rules, the DNA note, the core
   tool list or native schemas, and the deferred tool directory. This section
   is identical between turns so providers can reuse cached prompt prefixes.
2. **Runtime context (volatile):** backend, model, workspace path, and the
   memory context (user profile, user model, recalled facts, past sessions,
   nudges).
3. **Recent conversation** from `memory.md`.
4. **The current user message**.
5. **Tool results** during the tool loop (with large results offloaded or old
   turns compacted into a checkpoint; see below).

Text protocol tools are called with `TOOL_CALL: <name>` / `INPUT: <text>` (or
the `[Tool: <name>]` form). When native tool calling is available, the core
tools are sent as function schemas instead and the text protocol is the
fallback.

## Core tools and the deferred catalog

The compact prompt always describes these 16 core tools directly:

`read_file`, `write_file`, `list_directory`, `file_search`, `run_command`,
`run_code`, `web_search`, `web_fetch`, `memory_add`, `memory_recall`,
`skill_search`, `skill_load`, `skills_list`, `tool_search`, `tool_describe`,
`tool_call`.

The other 82 registry tools are listed by name and group only. To use one:

1. `tool_search <query>` finds matching deferred tools (an empty query lists
   groups).
2. `tool_describe <name>` shows the description, input format and call shape.
3. `tool_call` with input
   `{"tool": "<name>", "input": "<tool_input>"}` invokes it.

`tool_search`, `tool_describe`, `tool_call` and `skills_list` are meta-tools:
they are callable everywhere a tool is allowed, but they are kept outside the
94-tool registry so existing counts, clients and `/api/v1/tools` stay stable.
Dynamic skills created with `save_skill` join the deferred catalog under
`Other`.

**MCP tools are unified into the same deferred catalog.** Each tool exposed by a
configured MCP server appears as `mcp__<server>__<tool>` in `tool_search` and
lists under the **MCP tools** group. `tool_describe mcp__server__tool` shows the
remote description plus its input schema, truncated to
`mcp_servers.<server>.schema_max_chars` (default 1200 characters). Invoking it
uses the normal `tool_call` path:
`{"tool": "mcp__server__tool", "input": "{\"key\": \"value\"}"}`. MCP virtual
tools are always classified `confirm`: read-only mode refuses them, auto/life
need explicit approval or `auto_approve`, and `deny` still wins. Per-server
`allow` lists hide disallowed tools from the catalog and reject calls;
`max_tools` (default 200) and `tool_cache_seconds` (default 60) bound listing.
Raw `mcp_servers`, `mcp_tools` and `mcp_call` remain available.

- **Reconnect:** broken/timed-out stdio clients retry once by default
  (`reconnect_attempts`, `reconnect_backoff_seconds`); JSON-RPC tool errors are
  not retried.
- **OAuth/token injection:** `mcp_servers.<server>.oauth.token_file` reads a
  refreshed token file at launch and injects it into the server environment as
  `MCP_OAUTH_TOKEN` (`token_env`) and `MCP_AUTHORIZATION` (`header_env` +
  `scheme`, default `Bearer`), so secrets stay out of `config.json`, prompts and
  status output.
- Tool listings are cached per server; `tool_search` groups cap long lists at 24
  names with a `(+N more)` hint, and provider schemas stay out of the prompt.

**Permissions are unchanged.** `tool_call` unwraps to the target tool before
the permission check, approval callback, audit entry and tool events run. A
read-only target works in read-only mode, a write target is blocked there, a
deny-listed target stays denied, and approvals show the real target tool name
and input. Disabled tools are omitted from the prompt and refused by
`tool_call`.

## Native tool calling and parallel calls

For Ollama and OpenAI-compatible backends (LM Studio, Magnitude, OpenRouter,
OpenAI), GRID sends only the core tool schemas as native functions. A model can
return several tool calls in one assistant turn; GRID returns every result in
order before the next model call.

- **Parallel safe reads:** when `prompt.parallel_read_tools` is true (default),
  a native batch whose calls all resolve to policy-allowed read-only operations
  (`classify_tool` + `effective_risk` both `read`, including read-only
  `tool_call` targets) runs concurrently in a small thread pool (up to 4
  workers) with per-call policy context. Results, step logs, tool messages and
  checkpoints keep the model's original call order. Any write/external/unknown
  call, approval-gated path, input error or disabled tool keeps the whole batch
  sequential.
- **Argument validation/coercion:** structured native arguments are validated
  against the compact schema before dispatch — aliases such as `file_path`/
  `cmd`/`link`/`q` resolve to canonical fields, scalar numbers/booleans coerce
  to strings for string fields, missing required arguments and unexpected fields
  raise a clear `Invalid arguments for ...` tool error instead of guessing.
- Responses stream text content through the same callbacks as before.
- A model that narrates `TOOL_CALL: ...` in native mode is still handled.
- If a server rejects tools ("does not support tools", unknown field, etc.),
  GRID switches that session back to the text protocol and retries the turn.
- Set `prompt.native_tools` to `"auto"` (default), `"always"` or `"never"`.

## Skills on demand

SKILL.md workflows use progressive disclosure. The default `skill_index` is
`"none"`: the prompt only explains how to find skills. Call
`skill_search <query>` (or `skills_list`) to see names and descriptions, then
`skill_load <name>` to read the procedure and `skill_read <name>/<path>` for
its references. Covering the same name as a tool automatically loads the skill
instead of executing it.

For small collections where listing helps local models, set
`prompt.skill_index` to `"names"` or `"descriptions"` to include a compact
index in the prompt.

## Tool-result offload and compaction

Long output never needs to fill the window:

- **Offload:** tool results longer than `tool_result_offload_chars` (default
  800) are saved to GRID's ref store and replaced by a preview naming the ref
  id; call `ref_read <id>` for the whole text. `ref_search <query>` finds old
  results. Without a ref store the result is truncated to
  `max_tool_result_chars` (default 3000).
- **Auto-compaction:** when the request approaches the context budget, older
  messages are replaced by a structured deterministic checkpoint with
  **Current goal**, **Open items** (TODO/pending/next/follow-up markers),
  **Decisions**, **Files touched**, user requests, assistant notes, tool counts
  and short tool previews. Recent messages and any assistant tool call/result
  pairs are kept intact. No extra model call is needed, so this works offline on
  CPU-only machines.
- **Optional LLM-assisted checkpoint:** set `prompt.llm_checkpoint: true` to ask
  the active backend to refine the deterministic checkpoint at compaction time
  (goal/decisions/open tasks/file paths/findings, ≤1200 chars). Empty, failed or
  `[Error]` replies silently fall back to the deterministic checkpoint; it is
  off by default and never required.
- **Manual compaction:** `/compact` (classic CLI, TUI, Desktop/Web host
  commands) compacts stored `memory.md` history into a checkpoint and saves it.
  `/memory context` shows the context breakdown and any compaction line.

With a known window (16,384 tokens for Ollama/LM Studio by default, or the
backend's reported limit) GRID compacts at 72% of the window, reserves 15% for
the next reply, and keeps the most recent ~28% of the window. Without a known
limit it compacts at 24k estimated tokens and keeps about 6k. Override with
`prompt.threshold_tokens`, `prompt.keep_tokens` and `prompt.reserve_tokens`.

## Configuration

```json
"prompt": {
  "profile": "compact",
  "native_tools": "auto",
  "skill_index": "none",
  "auto_compact": true,
  "tool_result_offload_chars": 800,
  "tool_result_preview_chars": 400,
  "max_tool_result_chars": 3000,
  "checkpoint_max_chars": 4000,
  "llm_checkpoint": false,
  "parallel_read_tools": true,
  "cache": {
    "enabled": false,
    "providers": ["openai"],
    "ttl_seconds": 300,
    "long_ttl_seconds": 3600,
    "retention_short": "in_memory",
    "retention_long": "24h",
    "key": "",
    "strategy": "openai",
    "providers_strategy": {},
    "anthropic_breakpoints": false,
    "min_prefix_tokens": 0
  },
  "tokenizer": {
    "chars_per_token": 4.0,
    "provider_overrides": {},
    "model_overrides": {},
    "mode": "ratio",
    "encoding": "cl100k_base",
    "calibrate_from_usage": false,
    "calibration_file": "refs/tokenizer_calibration.json",
    "min_observations": 3,
    "max_adjustment": 0.5
  }
}
```

- `profile`: `"compact"` (default) or `"full"` for the old verbose prompt with
  every tool description in the system message.
- `native_tools`: `"auto"`, `"always"` or `"never"` (falls back to text when a
  backend cannot do native calling; the text protocol still works).
- `skill_index`: `"none"`, `"names"` or `"descriptions"`.
- `threshold_tokens`, `keep_tokens`, `reserve_tokens`: `0` derives them from
  the context window.
- `llm_checkpoint`: off by default; see above.
- `parallel_read_tools`: default `true`; safe read-only native batches run in
  parallel.
- **Provider prompt-cache hints/TTL:** off by default so arbitrary
  OpenAI-compatible servers never receive unknown fields. When enabled, hints
  are sent only to listed `providers` (default `["openai"]`) using a stable
  `prompt_cache_key` derived from provider/model/stable system prefix (or
  explicit `key`), and `prompt_cache_retention` mapped from `ttl_seconds`
  (`"in_memory"` below `long_ttl_seconds`, default `"24h"` above). Field names
  are configurable via `field` / `retention_field`. `LLMBackend` also records
  `last_cache_usage.cached_input` from OpenAI-compatible
  `prompt_tokens_details.cached_tokens` (or `prompt_cache_hit_tokens`) without
  changing the existing `last_usage` shape. Prompt stats show whether the hint
  applies, its provider, TTL and retention.
- **Cache strategies:** `strategy` defaults to `"openai"` (hints as above);
  set `providers_strategy` (or `strategy: "cache_control"`, or
  `anthropic_breakpoints: true` for OpenRouter) to use Anthropic-style
  `cache_control` blocks marked on the stable system block and latest user
  message. `min_prefix_tokens` skips caching when the system prefix is shorter
  than the threshold, and `cache_control` requests are only rewritten when the
  provider strategy is explicitly selected.
- **Tokenizer calibration:** `prompt.tokenizer.chars_per_token` (4.0 default,
  clamped 1.5–8.0) plus optional `provider_overrides` / `model_overrides`
  calibrate every prompt/context/compaction token estimate; exact model matches
  win, then longest substring, then provider, then default. Default behavior at
  4.0 is unchanged and `/prompt` shows the active ratio/source. Set
  `mode: "tiktoken"` to use the optional local `tiktoken` package (never
  auto-installed/downloaded; falls back to ratio mode with a reason) and
  `calibrate_from_usage: true` to adjust estimates from observed provider usage
  counts, persisted to `calibration_file` and clamped by `max_adjustment` after
  `min_observations` samples.
- **Prompt snapshots:** `tests/fixtures/prompt_snapshot.json` commits the
  deterministic text + native prompt surface, active/core tool names, native
  specs and budget stats for the 94-tool registry.
  `python tools/check_prompt_snapshot.py` (CI) prints a unified diff on drift;
  `--update` intentionally refreshes the fixture after review.

## Measured result on the same machine

One real host-API coding task (create `merge_sorted.py` without `sorted()` or
`.sort()`, then check it with `run_code`) was run against Ollama `gemma4:e4b`
on the same CPU-only Windows PC before and after this change:

| | Legacy prompt | Compact prompt + native core tools |
|---|---|---|
| Prompt style | ~10k-token text prompt | ~2.6k-token native prompt |
| Wall time | 228.2 s | 76.5 s |
| Model input tokens (sum of calls) | 43,344 | 8,685 |
| Model output tokens | 706 | 430 |
| Tool calls | 3 (one failed, retried) | 2 (both succeeded) |
| File verification | 7/7 cases | 7/7 cases |

Actual token counts come from Ollama; prompt-size numbers are the tokenizer
estimate shown by `--prompt-stats`. Exact timings depend on the machine,
model and task, but the savings come from sending roughly a quarter of the
input tokens in each call and avoiding the extra retry turn.

## Diagnostics and budgets

- `/prompt` or `python grid_agent.py --prompt-stats` prints the token estimate
  for base instructions, core tools, deferred catalog, skill policy, the
  calibrated tokenizer ratio and the total against the budget.
- `python tools/check_prompt_snapshot.py` verifies the committed prompt
  snapshot in CI and shows a unified diff when the surface changes.
- `/memory context` prints the per-category context breakdown, Headroom
  compression state and any compaction summary.
- The host's `grid.stats` SSE event includes `prompt` (the latest stats) and
  `context` (with compaction details).
- Unit tests enforce these upstream budgets (`grid_core/prompt.py`):
  base 600, core tools 1.4k, deferred catalog 1.0k, skill policy 400,
  compact text total 3.0k, compact native total 3.3k estimated tokens.
