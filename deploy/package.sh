#!/bin/bash
# Make a release folder on the PC: deploy/package.sh <release-name>. Output: .local/releases/<release-name>
set -euo pipefail
cd "$(dirname "$0")/.."
NAME="$1"
[[ "$NAME" =~ ^[0-9]{8}-[a-z0-9]+$ ]] || { echo "use a name such as 20261221-01"; exit 1; }
[ -z "$(git status --porcelain)" ] || { echo "commit your changes first"; exit 1; }
OUT=".local/releases/$NAME"
[ ! -e "$OUT" ] || { echo "$OUT already exists"; exit 1; }
mkdir -p "$OUT"
docker build -q --label "org.opencontainers.image.revision=$(git rev-parse HEAD)" -t "business-connector:$NAME" .
docker save "business-connector:$NAME" | gzip -n > "$OUT/image.tar.gz"
for file in compose.yaml roles.sh install.sh backup.sh restore.sh remove-business.sh remove-due.sh backup.cron business-connector.caddy; do
  tr -d '\r' < "deploy/$file" > "$OUT/$file"
done
chmod 755 "$OUT"/*.sh
git rev-parse HEAD > "$OUT/REVISION"
git ls-files api connector intake paperwork server manage.py | sort | tr -d '\r' | xargs -d '\n' sha256sum | tr '*' ' ' > "$OUT/SOURCE.sha256"
( cd "$OUT" && sha256sum image.tar.gz compose.yaml ./*.sh backup.cron business-connector.caddy REVISION SOURCE.sha256 | tr '*' ' ' > MANIFEST.sha256 )
echo "$OUT"
