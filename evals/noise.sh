#!/bin/bash
# Adds noise to the recordings of evals/voices.py and saves them as phones do: a quiet room, a van, a loud site.
set -euo pipefail
cd "$(dirname "$0")/../.local/evals/voices"
NOISE=("anoisesrc=c=pink:a=0.002" "anoisesrc=c=brown:a=0.10" "anoisesrc=c=pink:a=0.05")
AT=0
for file in *.mp3; do
  [ -e "$file" ] || exit 0
  ffmpeg -v error -y -i "$file" -f lavfi -i "${NOISE[AT % 3]}" -ac 1 -ar 16000 -c:a aac -b:a 48k \
    -filter_complex "[0:a]volume=0.8[v];[v][1:a]amix=inputs=2:duration=first:normalize=0" "${file%.mp3}.m4a" < /dev/null
  rm "$file"; AT=$((AT + 1))
done
