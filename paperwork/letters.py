"""Which letters the fonts of the PDF can print. An issued document can never change, so a letter that cannot be
printed is named before issuing and not found out afterwards.

`fonts/letters.json` lists the ranges that the regular and the semibold font both have. After changing a font, make
it again; a test compares it with what the PDF maker really accepts.
"""

from __future__ import annotations

import json
from bisect import bisect_right
from collections.abc import Iterator
from functools import cache
from pathlib import Path
from typing import Any

INVISIBLE = frozenset("\n\t") | {chr(code) for code in range(0xFE00, 0xFE10)}


@cache
def ranges() -> tuple[list[int], list[int]]:
    rows = json.loads((Path(__file__).parent / "fonts" / "letters.json").read_text(encoding="utf-8"))
    return [first for first, _ in rows], [last for _, last in rows]


def printable(letter: str) -> bool:
    firsts, lasts = ranges()
    at = bisect_right(firsts, ord(letter)) - 1
    return letter in INVISIBLE or (at >= 0 and ord(letter) <= lasts[at])


def texts(value: Any) -> Iterator[str]:
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        yield from (text for inner in value.values() for text in texts(inner))
    elif isinstance(value, list | tuple):
        yield from (text for inner in value for text in texts(inner))


def not_printable(value: Any) -> list[str]:
    """Each such letter once, in the order in which it is found; at most ten are enough to help."""
    found = dict.fromkeys(letter for text in texts(value) for letter in text if not printable(letter))
    return list(found)[:10]
