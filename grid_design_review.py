"""Local CLI for GRID Design Review.

Examples:
  python grid_design_review.py create --title "Landing hero" \
      --brief "Two copy/layout options for the new hero." \
      --variants refs/design_reviews/draft/variants.json
  python grid_design_review.py list
  python grid_design_review.py serve dr-20261222-...
  python grid_design_review.py decision dr-20261222-...

The server binds loopback only with a random token and never opens a browser
automatically. Only the user approves in the browser; approval writes
decision.json.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

from grid_core.design_review import (
    DesignReviewError,
    DesignReviewServer,
    DesignReviewStore,
    MAX_HTML_BYTES,
)


def _read_variants_file(path: Path) -> Dict[str, Any]:
    if not path.is_file():
        raise DesignReviewError(f"variants file not found: {path}")
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise DesignReviewError(f"invalid variants JSON: {exc}") from exc
    if isinstance(data, list):
        meta: Dict[str, Any] = {}
        variants = data
    elif isinstance(data, dict):
        meta = dict(data)
        variants = data.get("variants")
    else:
        raise DesignReviewError("variants JSON must be a list or object with 'variants'")
    if not isinstance(variants, list):
        raise DesignReviewError("variants JSON must contain a 'variants' list")
    resolved: List[Dict[str, Any]] = []
    for index, item in enumerate(variants, start=1):
        if not isinstance(item, dict):
            raise DesignReviewError(f"variant {index} must be an object")
        entry = dict(item)
        html_file = entry.pop("html_file", "")
        if html_file and not entry.get("html"):
            source = Path(str(html_file)).expanduser()
            if not source.is_absolute():
                source = (path.parent / source).resolve()
            if not source.is_file():
                raise DesignReviewError(f"variant {index} html_file not found: {source}")
            try:
                raw = source.read_bytes()
            except OSError as exc:
                raise DesignReviewError(f"variant {index} html_file is not readable: {exc}") from exc
            if len(raw) > MAX_HTML_BYTES:
                raise DesignReviewError(
                    f"variant {index} html_file is too large (max {MAX_HTML_BYTES} bytes)"
                )
            entry["html"] = raw.decode("utf-8", errors="replace")
        resolved.append(entry)
    return {"meta": meta, "variants": resolved}


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="grid_design_review.py",
        description="GRID local Design Review (loopback + token; no uploads)",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    create = sub.add_parser("create", help="create a review session from 2-6 variants")
    create.add_argument("--title", default="")
    create.add_argument("--brief", default="")
    create.add_argument("--brief-file", default="")
    create.add_argument("--context", default="")
    create.add_argument("--variants", required=True, help="JSON list/object of variant HTML")
    create.add_argument("--root", default="")
    create.add_argument("--json", action="store_true")

    listing = sub.add_parser("list", help="list review sessions")
    listing.add_argument("--root", default="")
    listing.add_argument("--json", action="store_true")

    show = sub.add_parser("show", help="show one review session JSON")
    show.add_argument("session_id")
    show.add_argument("--root", default="")
    show.add_argument("--json", action="store_true")

    serve = sub.add_parser("serve", help="serve a review session on loopback")
    serve.add_argument("session_id")
    serve.add_argument("--root", default="")
    serve.add_argument("--port", type=int, default=8766)
    serve.add_argument("--host", default="127.0.0.1")

    decision = sub.add_parser("decision", help="print the approved decision JSON")
    decision.add_argument("session_id")
    decision.add_argument("--root", default="")

    return parser


def main(argv: Optional[List[str]] = None) -> int:
    args = _build_parser().parse_args(argv)
    root = getattr(args, "root", "") or None
    store = DesignReviewStore(root=root)
    try:
        if args.command == "create":
            loaded = _read_variants_file(Path(args.variants).expanduser())
            meta = loaded["meta"]
            brief = args.brief or str(meta.get("brief") or "")
            if args.brief_file:
                try:
                    brief = Path(args.brief_file).expanduser().read_text(encoding="utf-8").strip()
                except OSError as exc:
                    raise DesignReviewError(f"brief file is not readable: {exc}") from exc
            title = args.title or str(meta.get("title") or "Design review")
            context = args.context or str(meta.get("context") or "")
            session = store.create(
                title=title,
                brief=brief,
                variants=loaded["variants"],
                context=context,
            )
            if args.json:
                print(json.dumps(session, indent=2, ensure_ascii=False))
            else:
                print(f"Created design review {session['id']} - {session['title']}")
                for variant in session["variants"]:
                    print(
                        f"  {variant['id']}: {variant['name']} "
                        f"({len(str(variant.get('html') or '').encode('utf-8'))} bytes)"
                    )
                print(f"  stored: {store.root / session['id']}")
                print(
                    "  review locally: python grid_design_review.py serve "
                    f"{session['id']}" + (f" --root {root}" if root else "")
                )
            return 0
        if args.command == "list":
            rows = store.list(limit=100)
            if args.json:
                print(json.dumps({"ok": True, "sessions": rows}, indent=2, ensure_ascii=False))
                return 0
            if not rows:
                print("No design review sessions yet.")
                return 0
            print(f"Design review sessions ({len(rows)}):")
            for row in rows:
                print(
                    f"- {row['id']}  [{row['status']}]  {row['title']}  "
                    f"({row['variants']} variants, {row['comments']} comments)"
                )
            return 0
        if args.command == "show":
            session = store.require(args.session_id)
            if args.json:
                print(json.dumps(session, indent=2, ensure_ascii=False))
            else:
                print(f"{session['id']} - {session['title']} [{session['status']}]")
                print(f"Brief: {session.get('brief') or '(none)'}")
                for variant in session.get("variants") or []:
                    print(
                        f"  {variant['id']}: {variant['name']} "
                        f"(revision {variant.get('revision', 1)})"
                    )
                    if variant.get("description"):
                        print(f"    {variant['description']}")
                comments = session.get("comments") or []
                if comments:
                    print(f"Comments ({len(comments)}):")
                    for comment in comments:
                        print(
                            f"  [{comment.get('variant_id')}] {comment.get('author')}: "
                            f"{comment.get('text')}"
                        )
            return 0
        if args.command == "decision":
            decision = store.decision(args.session_id)
            if decision is None:
                print("No approved decision yet (open the review server in a browser first).", file=sys.stderr)
                return 1
            print(json.dumps(decision, indent=2, ensure_ascii=False))
            return 0
        if args.command == "serve":
            store.require(args.session_id)
            server = DesignReviewServer(
                store,
                args.session_id,
                host=args.host,
                port=args.port,
            )
            server.start()
            print(
                "Design review ready (loopback + token, no auto-open):",
                flush=True,
            )
            print(server.url_for(args.session_id), flush=True)
            print("Press Ctrl+C to stop.", flush=True)
            try:
                while True:
                    time.sleep(0.25)
            except KeyboardInterrupt:
                print("\nStopped design review server.")
            finally:
                server.stop()
            return 0
    except DesignReviewError as exc:
        print(f"Design review error: {exc}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        return 0
    return 1


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
