#!/bin/bash
# Encrypted database copy. The file name appears only after the copy is complete and was read back.
set -euo pipefail
umask 077
APP=business-connector
BASE="${BC_BASE:-/srv/apps/$APP}"
OUT="$BASE/backups"
NAME="connector-$(date -u +%Y%m%dT%H%M%SZ).dump.gpg"
WORK="$(mktemp -d)"; trap 'rm -rf "$WORK"' EXIT
WORD="$BASE/shared/backup.env"
DB="$(docker ps -q --filter "label=com.docker.compose.project=${BC_PROJECT:-$APP}" --filter label=com.docker.compose.service=db)"
[ -n "$DB" ] || { echo "database is not running"; exit 1; }

seal() { gpg --homedir "$WORK" --batch --yes --quiet --pinentry-mode loopback --passphrase-file "$WORD" "$@"; }
docker exec "$DB" pg_dump -U postgres -Fc connector | seal --symmetric --cipher-algo AES256 -o "$WORK/$NAME"
# "cat" takes the rest of the file, so the whole copy is decrypted and nothing stops half way.
LIST="$(seal --decrypt "$WORK/$NAME" | docker exec -i "$DB" sh -c 'pg_restore --list && cat >/dev/null')"
[[ "$LIST" == *"TABLE DATA public connector_action "* ]] || { echo "the copy is not complete"; exit 1; }
install -m 640 "$WORK/$NAME" "$OUT/.$NAME"
chgrp deploy "$OUT/.$NAME" 2>/dev/null || true
mv "$OUT/.$NAME" "$OUT/$NAME"
find "$OUT" -maxdepth 1 -name 'connector-*.dump.gpg' -mtime +12 -delete  # gone before they are 14 days old
# Data that a real restore put aside is kept for 13 days too.
LIMIT="connector_before_$(date -u -d '13 days ago' +%Y%m%d%H%M%S)"
sql() { docker exec -i "$DB" psql -v ON_ERROR_STOP=1 -U postgres -qAt "$@"; }
for OLD in $(sql -c "SELECT datname FROM pg_database WHERE datname ~ '^connector_before_[0-9]{14}\$' AND datname < '$LIMIT'"); do
  sql -c "DROP DATABASE $OLD"
done
echo "$(date -u +%FT%TZ) backup ok $NAME $(stat -c %s "$OUT/$NAME") bytes"
