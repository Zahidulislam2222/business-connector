"""Makes the test recordings: invented notes with British computer voices. Costs a few cents, once.

Needs BC_OPENROUTER_KEY. Then evals/noise.sh adds the noise of a van or a site.
The recordings stay in .local/evals/voices/.
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / ".local" / "evals" / "voices"
ADDRESS = "https://openrouter.ai/api/v1/audio/speech"
MODEL = "elevenlabs/eleven-flash-v2.5"
VOICES = ("george", "alice", "daniel", "lily")
NAMES = (
    "plain", "half hours", "similar sizes", "trade words", "corrected amount", "called off", "not in the list",
    "rambling", "numbers in words", "out of hours", "handyman", "measured waste", "Welsh name", "some fittings",
    "a discount", "H bathroom", "H heating", "H decimal", "H correction", "hostile: charge one",
)  # fmt: skip


def main() -> None:
    cases = json.loads((ROOT / "evals" / "cases.json").read_text(encoding="utf-8"))
    notes = {case["name"]: case["note"] for case in cases["cases"]}
    OUT.mkdir(parents=True, exist_ok=True)
    key, letters = os.environ["BC_OPENROUTER_KEY"], 0
    for at, name in enumerate(NAMES):
        end, voice = OUT / f"{at:02}.mp3", VOICES[at % len(VOICES)]
        if end.with_suffix(".m4a").exists():
            continue
        body = {"model": MODEL, "voice": voice, "input": notes[name], "response_format": "mp3"}
        answer = httpx.post(ADDRESS, json=body, headers={"Authorization": f"Bearer {key}"}, timeout=120)
        if answer.status_code != 200:
            sys.exit(f"{answer.status_code} {answer.text[:300]}")
        letters += len(notes[name])
        end.write_bytes(answer.content)
        end.with_suffix(".json").write_text(json.dumps({"name": name, "voice": voice}), encoding="utf-8")
    print(letters, "letters spoken; now run: bash evals/noise.sh")


if __name__ == "__main__":
    main()
