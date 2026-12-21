#!/bin/bash
# Install, upgrade or go back to a release. Run as root, from inside the release folder's path:
#   sudo bash /srv/apps/business-connector/releases/<release>/install.sh
# Safe to run again. It never deletes the database volume and never touches other apps.
set -euo pipefail
umask 077
REL="$(cd "$(dirname "$0")" && pwd)"
export BC_RELEASE="$(basename "$REL")"
APP=business-connector
BASE=/srv/apps/$APP
SITE=/etc/caddy/sites.d/$APP.caddy
PORT=18121
[ "$(id -u)" -eq 0 ] || { echo "Run as root"; exit 1; }

echo "== 1/6 check the files"
( cd "$REL" && sha256sum -c --quiet MANIFEST.sha256 )

echo "== 2/6 private settings"
install -d -m 700 -o root -g root "$BASE/shared"
install -d -m 750 -o root -g deploy "$BASE/backups"
for name in db migrate app backup; do
  if [ -f "$BASE/incoming/$name.env" ]; then
    [ -f "$BASE/shared/$name.env" ] && cp -p "$BASE/shared/$name.env" "$BASE/shared/$name.env.before-$BC_RELEASE"
    install -m 600 -o root -g root "$BASE/incoming/$name.env" "$BASE/shared/$name.env"
    shred -u "$BASE/incoming/$name.env"
    echo "installed $name.env"
  fi
  [ -f "$BASE/shared/$name.env" ] || { echo "missing $name.env"; exit 1; }
done

echo "== 3/6 backup before the change"
if docker volume inspect "${APP}_data" >/dev/null 2>&1; then
  # Data exists, so the database must run and be copied before anything changes.
  [ -n "$(docker ps -q --filter "label=com.docker.compose.project=$APP" --filter label=com.docker.compose.service=db)" ] \
    || docker compose -p $APP -f "$REL/compose.yaml" up -d --wait --wait-timeout 90 db
  DB="$(docker ps -q --filter "label=com.docker.compose.project=$APP" --filter label=com.docker.compose.service=db)"
  HAS_DATA="$(docker exec "$DB" psql -U postgres -d connector -qAtc "SELECT to_regclass('connector_action') IS NOT NULL")" \
    || { echo "the database does not answer, so nothing was changed"; exit 1; }
  if [ "$HAS_DATA" = "t" ]; then
    "$REL/backup.sh"
  else
    echo "the database is still empty, nothing to back up"
  fi
else
  echo "first install, nothing to back up"
fi

echo "== 4/6 start"
docker load -q -i "$REL/image.tar.gz"
docker compose -p $APP -f "$REL/compose.yaml" up -d --wait --wait-timeout 180
curl -fsS "http://127.0.0.1:$PORT/readyz"; echo

echo "== 5/6 web address"
PREV=""; [ -f "$SITE" ] && PREV="$(mktemp)" && cp "$SITE" "$PREV"
install -m 644 -o root -g root "$REL/$APP.caddy" "$SITE"
if ! caddy validate --config /etc/caddy/Caddyfile --adapter caddyfile >/dev/null 2>&1; then
  if [ -n "$PREV" ]; then cp "$PREV" "$SITE"; else rm -f "$SITE"; fi
  echo "web address settings were not valid; put back the earlier ones"; exit 1
fi
[ -n "$PREV" ] && rm -f "$PREV"
systemctl reload caddy

echo "== 6/6 daily backup"
ln -sfn "$REL" "$BASE/current-release"
install -m 644 -o root -g root "$REL/backup.cron" /etc/cron.d/$APP-backup
"$REL/backup.sh"

docker ps --filter name=$APP --format '{{.Names}} {{.Status}} {{.Ports}}'
echo "DONE: $BC_RELEASE is running"
