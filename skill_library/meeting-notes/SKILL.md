---
name: meeting-notes
description: Turn a local audio recording or transcript into structured meeting notes (summary, decisions, action items, follow-ups, risks, quotes) with local-only transcription, FTS5 search, optional Life commitments and .ics calendar export. Use when the user shares meeting audio/transcript or asks for meeting notes, action items or follow-ups.
license: MIT
compatibility: GRID v3+ with the meetings tool. Optional local faster-whisper or whisper CLI for audio; no cloud services and no auto-install.
metadata:
  author: GRID
  version: "1.0"
---
# GRID Meeting Notes

Convert one meeting into a small set of structured, searchable notes without
sending audio or text to a cloud service. GRID never joins calls, never records
a microphone in the background, and never installs transcription models
automatically.

## Inputs

- A transcript in text, Markdown, WebVTT (.vtt), SubRip (.srt) or JSON
  (`segments` list or `transcript`/`text` field).
- Optional speaker labels and timestamps already present in the transcript or
  segments (`[00:12] Speaker: text` or structured segments). GRID preserves them
  and does not invent speakers or timestamps.
- A local audio file only when the user has installed a local STT engine
  (`faster-whisper` or the `whisper` CLI) or provides an explicit local
  transcriber. If STT is unavailable, ask for a transcript instead of falling
  back to a cloud API.

## Procedure

1. **Prefer local input.** If the user gives a transcript file, import it. If
   they give audio and local STT is available, transcribe locally. If no local
   engine is installed, explain the local options and stop; do not upload audio.
2. **Create the note.** Use the `meetings` tool:
   - `import <file> [--title "..."] [--attendees "Alice,Bob"] [--tags "a,b"]`
   - `transcribe <audio> [--title "..."] [--language xx]`
   - `new <title> | <transcript>` for pasted text.
3. **Review the deterministic extraction.** Show the summary, decisions,
   action items (owner/due when explicitly stated), follow-ups, risks and
   verbatim quotes with attribution. Treat extracted items as drafts: if a line
   is ambiguous, keep it in the follow-ups or risks rather than forcing an
   action item. Never invent a due date, owner or decision that is not supported
   by the transcript.
4. **Store and search locally.** Notes live under `refs/meetings/<id>/`
   (`meeting.json`, `notes.md`, `transcript.txt`, `transcript.json`) with a
   local SQLite FTS5 index. Search with `meetings search <query>`.
5. **Opt-in follow-through only after approval.**
   - `meetings apply <id> life` creates Life commitments for open action items
     and records the linked commitment IDs. Add `--goal` only when the user
     wants a meeting-level follow-up goal. Re-running skips already linked items.
   - `meetings calendar <id> [output.ics]` writes a local RFC 5545 `.ics` file
     for the meeting and due-dated action items; the user imports it into their
     calendar app.
6. **Report artifacts and gaps.** Return the meeting id, where notes were saved,
   the counts of decisions/actions/risks and any unresolved owner/due gaps. Do
   not claim an external calendar event or Life item exists unless the command
   succeeded.

## Optional Anarlog

If the user already uses an installed Anarlog CLI, they may export a transcript
or JSON and pass it to `meetings import`. GRID does not bundle, install or run
Anarlog automatically; `meetings doctor` only reports whether the CLI is present.
Never copy or depend on commercial/enterprise code from external meeting tools.

## Privacy and safety

- No bots join calls; no background microphone capture; no cloud STT or LLM
  fallback. Cloud options would require an explicit future opt-in.
- Do not include credentials, private tokens or unrelated personal data in
  notes; redact sensitive lines if the user asks.
- `meetings delete <id> --yes` is explicit and irreversible for that folder;
  require an explicit request from the user before deleting.
- Local files under `refs/meetings/` are protected from `ops prune`.
