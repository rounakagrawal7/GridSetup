#!/usr/bin/env python3
"""Check palette contrast and grayscale separation (standard library only)."""

from __future__ import annotations

import argparse
import json
import sys
from itertools import combinations
from typing import Any, Dict, Iterable, List, Tuple

# A compact, colorblind-friendly default set for categorical marks.
GRID_PALETTE = [
    "#0072B2",  # blue
    "#D55E00",  # vermillion
    "#009E73",  # bluish green
    "#CC79A7",  # reddish purple
    "#E69F00",  # orange
    "#56B4E9",  # sky blue
    "#000000",  # black
]


def parse_hex(value: str) -> Tuple[int, int, int]:
    raw = str(value or "").strip().lstrip("#")
    if len(raw) == 3:
        raw = "".join(ch * 2 for ch in raw)
    if len(raw) != 6:
        raise ValueError(f"invalid hex color: {value!r}")
    try:
        return tuple(int(raw[index : index + 2], 16) for index in (0, 2, 4))  # type: ignore[return-value]
    except ValueError as exc:
        raise ValueError(f"invalid hex color: {value!r}") from exc


def normalize_hex(value: str) -> str:
    r, g, b = parse_hex(value)
    return f"#{r:02X}{g:02X}{b:02X}"


def _linear(channel: int) -> float:
    value = channel / 255.0
    if value <= 0.04045:
        return value / 12.92
    return ((value + 0.055) / 1.055) ** 2.4


def relative_luminance(rgb: Tuple[int, int, int]) -> float:
    r, g, b = (_linear(channel) for channel in rgb)
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def contrast_ratio(first: Tuple[int, int, int], second: Tuple[int, int, int]) -> float:
    a = relative_luminance(first)
    b = relative_luminance(second)
    lighter, darker = max(a, b), min(a, b)
    return (lighter + 0.05) / (darker + 0.05)


def analyze_palette(
    colors: Iterable[str], background: str = "#FFFFFF"
) -> Dict[str, Any]:
    normalized = [normalize_hex(color) for color in colors]
    if not normalized:
        raise ValueError("provide at least one color")
    bg_rgb = parse_hex(background)
    rows: List[Dict[str, Any]] = []
    warnings: List[str] = []
    for value in normalized:
        rgb = parse_hex(value)
        on_bg = contrast_ratio(rgb, bg_rgb)
        on_white = contrast_ratio(rgb, (255, 255, 255))
        on_black = contrast_ratio(rgb, (0, 0, 0))
        row = {
            "hex": value,
            "rgb": list(rgb),
            "luminance": round(relative_luminance(rgb), 4),
            "contrast_on_background": round(on_bg, 2),
            "contrast_on_white": round(on_white, 2),
            "contrast_on_black": round(on_black, 2),
        }
        rows.append(row)
        if on_bg < 3.0:
            warnings.append(
                f"{value} has low contrast on {normalize_hex(background)} "
                f"({on_bg:.2f}:1 < 3:1); add direct labels or a darker/lighter mark"
            )
        elif on_bg < 4.5:
            warnings.append(
                f"{value} is below 4.5:1 text contrast on "
                f"{normalize_hex(background)} ({on_bg:.2f}:1); use for marks/labels "
                "with extra separation, not body text"
            )
    pairs: List[Dict[str, Any]] = []
    for first, second in combinations(normalized, 2):
        ratio = contrast_ratio(parse_hex(first), parse_hex(second))
        pairs.append({"a": first, "b": second, "contrast": round(ratio, 2)})
        if ratio < 1.25:
            warnings.append(
                f"{first} and {second} are close in grayscale ({ratio:.2f}:1); "
                "add different line styles, markers, labels or shapes"
            )
    pairs.sort(key=lambda item: (item["contrast"], item["a"], item["b"]))
    return {
        "background": normalize_hex(background),
        "colors": rows,
        "closest_pairs": pairs[:5],
        "warnings": warnings,
        "ok": not warnings,
        "note": "Advisory contrast/grayscale check only; inspect the final figure visually.",
    }


def format_result(result: Dict[str, Any]) -> str:
    lines = [
        f"Palette check on {result['background']} - "
        f"{'OK' if result.get('ok') else 'REVIEW WARNINGS'}"
    ]
    for row in result.get("colors") or []:
        lines.append(
            f"  {row['hex']}  contrast on background {row['contrast_on_background']:.2f}:1  "
            f"white {row['contrast_on_white']:.2f}:1  black {row['contrast_on_black']:.2f}:1"
        )
    for item in result.get("closest_pairs") or []:
        lines.append(
            f"  closest: {item['a']} vs {item['b']} = {item['contrast']:.2f}:1"
        )
    for warning in result.get("warnings") or []:
        lines.append(f"  warning: {warning}")
    lines.append("  " + str(result.get("note") or ""))
    return "\n".join(lines)


def main(argv: List[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "colors",
        nargs="*",
        help="hex colors such as #0072B2 #D55E00",
    )
    parser.add_argument("--default", action="store_true", help="use the GRID-safe palette")
    parser.add_argument("--background", default="#FFFFFF", help="background hex color")
    parser.add_argument("--json", action="store_true", help="emit JSON")
    parser.add_argument("--strict", action="store_true", help="exit 1 on warnings")
    args = parser.parse_args(argv)
    colors = list(args.colors or [])
    if args.default:
        colors = list(GRID_PALETTE) + [color for color in colors if color not in GRID_PALETTE]
    if not colors:
        parser.error("provide at least one color or pass --default")
    try:
        result = analyze_palette(colors, background=args.background)
    except ValueError as exc:
        print(f"Palette check error: {exc}", file=sys.stderr)
        return 2
    print(json.dumps(result, indent=2) if args.json else format_result(result))
    if args.strict and not result.get("ok"):
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
