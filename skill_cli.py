#!/usr/bin/env python3
"""Inspect, import and export portable Agent Skills for GRID."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from grid_skill_portability import (
    EXTERNAL_ROOT,
    SkillPortabilityError,
    export_skill,
    import_skill,
    is_agent_skill_name,
)
from grid_skilldocs import SkillDocManager


def _print_doc(doc) -> None:
    mark = "PASS" if not doc.error else "FAIL"
    portable = "agent" if is_agent_skill_name(doc.name) else "grid-only-name"
    print(
        f"  {mark} {doc.name:<28} {doc.source:<8} {portable:<14} "
        f"{doc.root}"
    )
    if doc.error:
        print(f"       {doc.error}")


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="GRID Agent Skills portability")
    parser.add_argument("--json", action="store_true")
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("list", help="list discovered skills")
    sub.add_parser("validate", help="validate all discovered SKILL.md files")

    imp = sub.add_parser("import", help="import a portable Agent Skill")
    imp.add_argument("source", help="skill folder containing SKILL.md")
    imp.add_argument("--force", action="store_true", help="replace an existing import")

    exp = sub.add_parser("export", help="export a discovered skill")
    exp.add_argument("name")
    exp.add_argument("destination")
    exp.add_argument(
        "--with-manifest",
        action="store_true",
        help="include GRID's manifest.json",
    )

    args = parser.parse_args(argv)

    if args.command == "list":
        manager = SkillDocManager()
        docs = sorted(manager.skills.values(), key=lambda item: item.name)
        if args.json:
            print(json.dumps(
                [
                    {
                        "name": doc.name,
                        "source": doc.source,
                        "error": doc.error,
                        "path": str(doc.root),
                        "agent_compatible_name": is_agent_skill_name(doc.name),
                    }
                    for doc in docs
                ],
                indent=2,
            ))
        else:
            print(f"Skills ({len(docs)}):")
            for doc in docs:
                _print_doc(doc)
            print(f"External import root: {EXTERNAL_ROOT}")
        return 0

    if args.command == "validate":
        print(SkillDocManager().validate_text())
        return 0

    if args.command == "import":
        try:
            result = import_skill(Path(args.source), force=args.force)
        except SkillPortabilityError as exc:
            print(f"Import failed: {exc}", file=sys.stderr)
            return 1
        if args.json:
            print(json.dumps(result, indent=2))
        else:
            print(f"Imported {result['name']} -> {result['path']}")
            print(f"  {result['description']}")
            print("  Refresh the host or restart GRID to load it into the prompt.")
        return 0

    if args.command == "export":
        try:
            result = export_skill(
                args.name,
                Path(args.destination),
                include_manifest=args.with_manifest,
            )
        except SkillPortabilityError as exc:
            print(f"Export failed: {exc}", file=sys.stderr)
            return 1
        if args.json:
            print(json.dumps(result, indent=2))
        else:
            print(f"Exported {result['name']} -> {result['path']}")
            if not result["agent_compatible_name"]:
                print("  Warning: this name uses underscores; Agent Skills prefer hyphens.")
            if result["tool_outside_package"]:
                print("  Warning: the executable tool lives in skills/<name>.py and was not copied.")
        return 0

    return 1


if __name__ == "__main__":
    sys.exit(main())
