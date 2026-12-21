"""CLI for GRID REA evidence graphs (local reports under refs/rea/)."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import List, Optional

from grid_core.rea_evidence import (
    EvidenceError,
    EvidenceGraph,
    assets_text,
    assets_view,
    exploration_text,
    exploration_view,
    findings_text,
    findings_view,
    find_report_dir,
    record_retest,
    summary_text,
    verify_evidence_graph,
)


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        prog="grid_rea_evidence.py",
        description="Inspect and retest GRID REA evidence graphs",
    )
    sub = parser.add_subparsers(dest="command", required=True)
    for name in ("summary", "verify", "findings", "assets", "exploration"):
        cmd = sub.add_parser(name)
        cmd.add_argument("report_dir")
        cmd.add_argument("--json", action="store_true")
    retest = sub.add_parser("retest", help="record a retest linked to findings")
    retest.add_argument("report_dir")
    retest.add_argument("--status", required=True)
    retest.add_argument("--note", default="")
    retest.add_argument("--finding", action="append", default=[])
    retest.add_argument("--artifact", action="append", default=[])
    retest.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    try:
        if args.command == "retest":
            result = record_retest(
                args.report_dir,
                args.status,
                args.note,
                finding_ids=args.finding or None,
                artifacts=args.artifact or None,
            )
            if args.json:
                print(json.dumps(result, indent=2, ensure_ascii=False))
            else:
                print(
                    f"Recorded {result['retest_id']} ({result['status']}) for "
                    f"{len(result['findings'])} finding(s)."
                )
            return 0
        report = find_report_dir(args.report_dir)
        graph = EvidenceGraph.load(report)
        if args.command == "verify":
            result = verify_evidence_graph(graph, report)
            if args.json:
                print(json.dumps(result, indent=2, ensure_ascii=False))
            else:
                print(
                    f"Evidence graph verified: {'OK' if result['ok'] else 'FAILED'} "
                    f"({result['bound_findings']}/{result['findings']} findings bound, "
                    f"{result['retests']} retest(s))"
                )
                for error in result.get("errors") or []:
                    print(f"  error: {error}", file=sys.stderr)
            return 0 if result["ok"] else 1
        if args.command == "summary":
            if args.json:
                print(
                    json.dumps(
                        {
                            "summary": graph.summary(),
                            "verification": verify_evidence_graph(graph, report),
                            "meta": graph.meta,
                        },
                        indent=2,
                        ensure_ascii=False,
                    )
                )
            else:
                print(summary_text(graph, verify_evidence_graph(graph, report)))
            return 0
        if args.command == "findings":
            if args.json:
                print(json.dumps(findings_view(graph), indent=2, ensure_ascii=False))
            else:
                print(findings_text(graph))
            return 0
        if args.command == "assets":
            if args.json:
                print(json.dumps(assets_view(graph), indent=2, ensure_ascii=False))
            else:
                print(assets_text(graph))
            return 0
        if args.command == "exploration":
            if args.json:
                print(json.dumps(exploration_view(graph), indent=2, ensure_ascii=False))
            else:
                print(exploration_text(graph))
            return 0
    except EvidenceError as exc:
        print(f"Evidence error: {exc}", file=sys.stderr)
        return 1
    return 1


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
