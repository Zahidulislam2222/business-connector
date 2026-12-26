"""Writes the words of the Android app into the iPhone app, so that both say the same.

uv run python ios/words.py          write
uv run python ios/words.py --check  only say whether the file is out of date

What only fits one of the phones is in OWN.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SOURCE = ROOT / "android/app/src/main/res/values/strings.xml"
TARGET = ROOT / "ios/App/Words.swift"
STRING = re.compile(r'<string name="(\w+)"[^>]*>(.*?)</string>', re.S)
PLURAL = re.compile(r'<plurals name="(\w+)">(.*?)</plurals>', re.S)
ITEM = re.compile(r'<item quantity="(one|other)">(.*?)</item>', re.S)
PLACE = re.compile(r"%(\d)\$([sd])")
SIGNS = {"&lt;": "<", "&gt;": ">", "&quot;": '"', "&apos;": "'", "&amp;": "&", "\\'": "'", "%%": "%"}

OWN = {
    "camera_refused": "The camera is switched off for this app. Switch it on in the phone's settings, "
    "or choose photos instead.",
    "cannot_open_title": "The work on this phone cannot be opened",
    "cannot_open_text": "Nothing was removed. If you installed an older version of the app, install the newest "
    "one again. Otherwise restart the phone and open the app again.",
    "not_saved_title": "This was not saved",
    "not_saved_text": "The phone could not write it down. Most often its storage is full. Free some space and "
    "do it again.",
    "recording_interrupted": "The recording stopped, for example because of a call. Everything until then is "
    "kept.",
}


def plain(text: str) -> str:
    for sign, meant in SIGNS.items():
        text = text.replace(sign, meant)
    return text


def swift(text: str) -> tuple[str, dict[int, str]]:
    """The text as Swift source, and the kind of each value in it."""
    places = {int(number): kind for number, kind in PLACE.findall(text)}
    text = plain(text).replace("\\n", "\n").replace('\\"', '"')
    text = text.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n")
    return PLACE.sub(lambda place: f"\\({'abc'[int(place[1]) - 1]})", text), places


def name_of(word: str) -> str:
    first, *rest = word.split("_")
    return first + "".join(part.capitalize() for part in rest)


def function(word: str, places: dict[int, str]) -> str:
    kinds = {"s": "String", "d": "Int"}
    values = ", ".join(f"_ {'abc'[at - 1]}: {kinds[places[at]]}" for at in sorted(places))
    return f"    static func {name_of(word)}({values}) -> String {{"


def write(source: str) -> str:
    out = ["// Made from the words of the Android app by ios/words.py. Do not edit.", "", "enum Words {"]
    strings = dict(STRING.findall(source)) | {word: text.replace("%", "%%") for word, text in OWN.items()}
    for word, raw in strings.items():
        text, places = swift(raw)
        if places:
            out += [function(word, places), f'        "{text}"', "    }"]
        else:
            out.append(f'    static let {name_of(word)} = "{text}"')
    for word, items in PLURAL.findall(source):
        forms = {quantity: swift(text) for quantity, text in ITEM.findall(items)}
        out.append(function(word, forms["other"][1] or {1: "d"}))
        out += [f'        a == 1 ? "{forms["one"][0]}" : "{forms["other"][0]}"', "    }"]
    return "\n".join([*out, "}", ""])


def main() -> int:
    wanted = write(SOURCE.read_text(encoding="utf-8"))
    if TARGET.exists() and TARGET.read_text(encoding="utf-8") == wanted:
        return 0
    if "--check" in sys.argv:
        print("out of date:", TARGET.relative_to(ROOT).as_posix())
        return 1
    TARGET.parent.mkdir(parents=True, exist_ok=True)
    TARGET.write_text(wanted, encoding="utf-8", newline="\n")
    print("wrote", TARGET.relative_to(ROOT).as_posix())
    return 0


if __name__ == "__main__":
    sys.exit(main())
