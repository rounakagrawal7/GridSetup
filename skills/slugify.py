"""Deterministic URL slugs for GRID.

The module exposes one entry point, ``run(input)``, which accepts text and
returns a lowercase ASCII slug. Standard library only; no I/O or network.
"""

import re
import unicodedata

_NON_SLUG_RE = re.compile(r"[^a-z0-9]+")


def _slugify(text):
    normalised = unicodedata.normalize("NFKD", text)
    ascii_text = "".join(
        char for char in normalised if not unicodedata.combining(char)
    )
    lowered = ascii_text.lower()
    return _NON_SLUG_RE.sub("-", lowered).strip("-")


def run(input: str) -> str:
    """Return a lowercase ASCII slug for ``input``.

    Runs of characters outside ``a-z0-9`` collapse to a single hyphen and
    leading or trailing hyphens are removed. Accent marks are dropped, so
    ``"Café"`` becomes ``"cafe"`` and ``"Crème"`` becomes ``"creme"``. Empty
    input, or input with no usable letters or digits, returns an empty string.

    Raises:
        TypeError: if ``input`` is not a string.
    """
    if not isinstance(input, str):
        raise TypeError("input must be a string")
    return _slugify(input)