"""Make text from other systems safe to pass on: no hidden characters, no markup, bounded length."""

from __future__ import annotations

import html
import re
import unicodedata

_TAGS = re.compile(r"<[^<>]{0,2000}>")
_SPACES = re.compile(r"[ \t\r\f\v]+")
ELLIPSIS = "..."


def plain(value: object, limit: int) -> str:
    if value is None:
        return ""
    text = html.unescape(_TAGS.sub(" ", str(value)[: limit * 8]))
    # Categories starting with C hold control, invisible, direction-changing and private characters.
    text = "".join(c for c in text if c == "\n" or not unicodedata.category(c).startswith("C"))
    text = _SPACES.sub(" ", text).strip()
    return text if len(text) <= limit else text[: limit - len(ELLIPSIS)].rstrip() + ELLIPSIS


def one_line(value: object, limit: int) -> str:
    return " ".join(plain(value, limit).split())


def person_name(first: object, last: object, fallback: object) -> str:
    return one_line(f"{first or ''} {last or ''}", 200) or one_line(fallback, 200) or "No name"
