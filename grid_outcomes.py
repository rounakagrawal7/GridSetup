"""CLI for verified outcomes in GRID.

Examples:
  python grid_outcomes.py record --strategy "video-editing" --skill video-editing \
      --command "python -m unittest" --exit-code 0 --summary "verified render QA"
  python grid_outcomes.py list
  python grid_outcomes.py preferred
"""

from __future__ import annotations

import argparse
import json
import sys
from typing import List, Optional

from grid_core.verified_outcomes import (
    OutcomeError,
    list_outcomes,
    outcomes_report_text,
    preferred_strategies,
    record_verified_outcome,
)


def _build_verification(args: argparse.Namespace) -> dict:
    verification = {"passed": True}
    if args.command:
        verification["commands"] = [
            {
                "command": args.command,
                "exit_code": int(args.exit_code),
                "output": args.output,
            }
        ]
    elif args.evidence:
        verification["evidence"] = args.evidence
    else:
        verification["evidence"] = args.output or "verified manually"
    return verification


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(prog="grid_outcomes.py", description="GRID verified outcomes")
    parser.add_argument("--path", default="", help="outcomes JSON path (default refs/verified_outcomes.json)")
    sub = parser.add_subparsers(dest="command", required=True)
    listing = sub.add_parser("list")
    listing.add_argument("--limit", type=int, default=20)
    listing.add_argument("--json", action="store_true")
    preferred = sub.add_parser("preferred")
    preferred.add_argument("--limit", type=int, default=8)
    preferred.add_argument("--json", action="store_true")
    record = sub.add_parser("record")
    record.add_argument("--strategy", required=True)
    record.add_argument("--skill", default="")
    record.add_argument("--command", default="")
    record.add_argument("--exit-code", type=int, default=0)
    record.add_argument("--output", default="")
    record.add_argument("--evidence", default="")
    record.add_argument("--summary", default="")
    record.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    path = args.path or None
    try:
        if args.command == "record":
            result = record_verified_outcome(
                args.strategy,
                _build_verification(args),
                skill=args.skill,
                summary=args.summary,
                path=path,
            )
            print(
                json.dumps(result, indent=2, ensure_ascii=False)
                if args.json
                else f"Recorded verified outcome {result['outcome']['id']} at {result['path']}"
            )
            return 0
        if args.command == "list":
            rows = list_outcomes(limit=args.limit, path=path)
            if args.json:
                print(json.dumps(rows, indent=2, ensure_ascii=False))
            else:
                print(outcomes_report_text(limit=args.limit, path=path))
            return 0
        if args.command == "preferred":
            rows = preferred_strategies(limit=args.limit, path=path)
            if args.json:
                print(json.dumps(rows, indent=2, ensure_ascii=False))
            else:
                if not rows:
                    print("No verified outcomes recorded yet.")
                for row in rows:
                    print(f"- {row['name']}: {row['verified_successes']} verified success(es)")
            return 0
    except OutcomeError as exc:
        print(f"Outcome error: {exc}", file=sys.stderr)
        return 1
    return 1


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
