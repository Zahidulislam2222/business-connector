"""Draws the app's icon from the values of design/tokens.json: uv run python ios/icon.py"""

import json
from pathlib import Path

from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parent.parent
TARGET = ROOT / "ios/App/Assets.xcassets/AppIcon.appiconset/icon.png"
SIDE, FINE = 1024, 4
# The paper with a tick, as on Android, on a drawing of 108 by 108 of which the middle 72 are seen.
WHOLE, SEEN = 108, 72
PAPER = [(38, 32), (64, 32), (72, 40), (72, 76), (38, 76)]
LINES = [(44, 46, 60, 49), (44, 54, 66, 57)]
TICK = [(44, 63), (47, 60), (52, 65), (62, 55), (65, 58), (52, 71)]


def place(points: list[tuple[int, int]]) -> list[tuple[float, float]]:
    edge, scale = (WHOLE - SEEN) / 2, SIDE * FINE / SEEN
    return [((x - edge) * scale, (y - edge) * scale) for x, y in points]


def main() -> None:
    brand = json.loads((ROOT / "design/tokens.json").read_text(encoding="utf-8"))["colors"]["brand"]["light"]
    picture = Image.new("RGB", (SIDE * FINE, SIDE * FINE), brand)
    draw = ImageDraw.Draw(picture)
    draw.polygon(place(PAPER), fill="white")
    for left, top, right, bottom in LINES:
        draw.polygon(place([(left, top), (right, top), (right, bottom), (left, bottom)]), fill=brand)
    draw.polygon(place(TICK), fill=brand)
    picture.resize((SIDE, SIDE), Image.Resampling.LANCZOS).save(TARGET, optimize=True)


if __name__ == "__main__":
    main()
