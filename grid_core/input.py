"""Interactive prompt helper for tool code that runs without the CLI session."""

from __future__ import annotations


def prompt_input(prompt: str) -> str:
    """Read one line (with backslash continuation) or return '' on EOF."""
    try:
        from rich.prompt import Prompt

        line = Prompt.ask(prompt).rstrip()
        if not line.endswith("\\"):
            return line
        parts = [line.rstrip("\\")]
        while True:
            nxt = Prompt.ask("  >")
            if not nxt.strip():
                break
            parts.append(nxt)
        return "\n".join(parts)
    except (EOFError, KeyboardInterrupt):
        return ""
    except Exception:
        return ""
