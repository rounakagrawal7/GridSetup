#!/usr/bin/env python3
"""Run GRID's local load benchmarks (deterministic, no network/model calls)."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from grid_core.load_bench import format_report, run_benchmarks  # noqa: E402


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--iterations",
        type=int,
        default=10,
        help="measured iterations per metric (warm-up is extra)",
    )
    parser.add_argument(
        "--no-cold",
        action="store_true",
        help="skip the fresh-subprocess cold import measurement",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="emit the raw JSON report",
    )
    args = parser.parse_args(argv)
    report = run_benchmarks(
        iterations=max(1, args.iterations),
        include_cold_imports=not args.no_cold,
    )
    if args.json:
        print(json.dumps(report, indent=2, sort_keys=True))
    else:
        print(format_report(report))
    return 0 if report.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
