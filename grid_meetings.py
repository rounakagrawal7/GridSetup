"""Meeting Notes tool and standalone CLI wrapper for GRID.

The implementation lives in :mod:`grid_core.meetings`. Run locally with
``python grid_meetings.py list`` or through the ``meetings`` tool / ``/meeting``
slash command.
"""

from __future__ import annotations

import sys
from typing import Any, Dict, Optional

from grid_core.meetings import MeetingError, MeetingsStore, meetings_main as _core_main


def meetings_main(
    input_str: str = "",
    *,
    root: Optional[Any] = None,
    config: Optional[Dict[str, Any]] = None,
    life: Any = None,
    transcribe: Optional[Any] = None,
) -> str:
    return _core_main(
        input_str,
        root=root,
        config=config,
        life=life,
        transcribe=transcribe,
    )


def main(argv: Optional[list[str]] = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    output = meetings_main(" ".join(args) or "help")
    print(output)
    return 0 if not output.startswith(("Meeting error:", "Transcription failed:")) else 1


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())


__all__ = ["MeetingError", "MeetingsStore", "meetings_main", "main"]
