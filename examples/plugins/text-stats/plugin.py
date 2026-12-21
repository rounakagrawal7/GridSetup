"""Pure-computation text statistics plugin for GRID's tool plugin runtime."""

import json
import re


def run(input: str) -> str:
    text = str(input or "")
    words = re.findall(r"[A-Za-z0-9_']+", text.lower())
    counts = {}
    for word in words:
        counts[word] = counts.get(word, 0) + 1
    top = sorted(counts.items(), key=lambda item: (-item[1], item[0]))[:5]
    return json.dumps(
        {
            "characters": len(text),
            "words": len(words),
            "lines": len(text.splitlines()) if text else 0,
            "unique_words": len(counts),
            "top_terms": [{"term": term, "count": count} for term, count in top],
        },
        ensure_ascii=False,
        indent=2,
    )
