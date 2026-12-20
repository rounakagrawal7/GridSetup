#!/usr/bin/env python3
"""Check or update the committed compact-prompt snapshot fixture."""

from __future__ import annotations

import argparse
import difflib
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

SNAPSHOT_PATH = ROOT / "tests" / "fixtures" / "prompt_snapshot.json"


def build_current_snapshot():
    from grid_core.prompt import prompt_snapshot
    from grid_tools import Tools

    return prompt_snapshot(Tools.all_registry(), Tools.enabled)


def serialized_snapshot(snapshot) -> str:
    return json.dumps(snapshot, sort_keys=True, ensure_ascii=False, indent=2) + "\n"


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--update",
        action="store_true",
        help="rewrite the committed snapshot from the current prompt surface",
    )
    args = parser.parse_args(argv)
    current = build_current_snapshot()
    if args.update:
        SNAPSHOT_PATH.parent.mkdir(parents=True, exist_ok=True)
        SNAPSHOT_PATH.write_text(
            serialized_snapshot(current), encoding="utf-8", newline="\n"
        )
        print(f"Updated prompt snapshot: {SNAPSHOT_PATH.relative_to(ROOT)}")
        return 0
    if not SNAPSHOT_PATH.is_file():
        print(
            f"Prompt snapshot fixture missing: {SNAPSHOT_PATH.relative_to(ROOT)}. "
            "Run tools/check_prompt_snapshot.py --update."
        )
        return 1
    try:
        expected = json.loads(SNAPSHOT_PATH.read_text(encoding="utf-8"))
    except Exception as exc:
        print(f"Prompt snapshot fixture is invalid JSON: {exc}")
        return 1
    if expected == current:
        print("Prompt snapshot OK")
        return 0
    old_lines = serialized_snapshot(expected).splitlines()
    new_lines = serialized_snapshot(current).splitlines()
    diff = list(difflib.unified_diff(old_lines, new_lines, fromfile="committed", tofile="current", lineterm=""))
    for line in diff[:120]:
        print(line)
    if len(diff) > 120:
        print(f"... ({len(diff) - 120} more diff lines)")
    print(
        "Prompt surface changed. Review the diff, then update intentionally with: "
        "python tools/check_prompt_snapshot.py --update"
    )
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
