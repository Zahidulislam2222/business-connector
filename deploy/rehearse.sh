#!/bin/bash
# Runs the real server files on this computer under other names, then removes everything it made.
set -euo pipefail
cd "$(dirname "$0")/.."
export BC_PROJECT=bc-rehearsal BC_RELEASE=rehearsal BC_PORT=18421 BC_SUBNET=10.203.200.0/28 BC_GATEWAY=10.203.200.1
export MSYS_NO_PATHCONV=1
HERE="$(mktemp -d)"
native() { if command -v cygpath >/dev/null; then cygpath -m "$1"; else echo "$1"; fi; }
export BC_BASE="$HERE" BC_SHARED="$(native "$HERE/shared")"
mkdir -p "$HERE/shared" "$HERE/backups"
word() { openssl rand -hex 24; }
compose() { docker compose -p $BC_PROJECT -f "$(native "$HERE/compose.yaml")" "$@"; }
clean() { compose down -v --timeout 5 >/dev/null 2>&1 || true; docker image rm -f business-connector:rehearsal >/dev/null 2>&1 || true; rm -rf "$HERE"; }
trap clean EXIT
sql() { docker exec -i $BC_PROJECT-db-1 psql -v ON_ERROR_STOP=1 -U postgres -qAt "$@"; }
same() { [ "$1" = "$2" ] || { echo "FAILED: $3 (wanted '$2', got '$1')"; exit 1; }; echo "ok: $3"; }

no_links() {  # call it before the containers are replaced, because their logs go with them
  same "$(docker logs $BC_PROJECT-app-1 2>&1 | grep -c 'welcome/[A-Za-z0-9]' || true)" "0" "logs hold no invitation links"
}

OWNER="$(word)"; APP="$(word)"
printf 'POSTGRES_PASSWORD=%s\nOWNER_PASSWORD=%s\nAPP_PASSWORD=%s\n' "$(word)" "$OWNER" "$APP" > "$HERE/shared/db.env"
printf 'BC_DATABASE_URL=postgresql://connector_owner:%s@db:5432/connector\n' "$OWNER" > "$HERE/shared/migrate.env"
printf 'BC_PUBLIC_URL=http://localhost:%s\nBC_DATABASE_URL=postgresql://connector_app:%s@db:5432/connector\nBC_SECRET_KEY=%s\nBC_ENCRYPTION_KEYS=k1:%s\n' \
  "$BC_PORT" "$APP" "$(word)" "$(openssl rand -base64 32)" > "$HERE/shared/app.env"
word > "$HERE/shared/backup.env"
for file in compose.yaml roles.sh backup.sh restore.sh remove-business.sh; do tr -d '\r' < "deploy/$file" > "$HERE/$file"; done

docker build -q -t business-connector:rehearsal . >/dev/null
compose up -d --wait --wait-timeout 90 >/dev/null 2>&1 || { compose logs --tail 40; exit 1; }
WEB="http://localhost:$BC_PORT"
same "$(curl -fsS "$WEB/readyz")" "ready" "app and database are ready"
same "$(curl -s -o /dev/null -w '%{http_code}' "$WEB/signin")" "200" "sign-in page opens"
same "$(curl -s -o /dev/null -w '%{http_code}' -X POST "$WEB/mcp")" "401" "Claude address asks for sign-in"
same "$(docker inspect -f '{{.Config.User}} {{.HostConfig.ReadonlyRootfs}} {{.HostConfig.CapDrop}}' $BC_PROJECT-app-1)" "10001:10001 true [ALL]" "app runs without extra rights"
same "$(docker port $BC_PROJECT-app-1)" "8400/tcp -> 127.0.0.1:$BC_PORT" "app is reachable only from this computer"
same "$(docker port $BC_PROJECT-db-1)" "" "database is not reachable from outside"
invite() { docker exec $BC_PROJECT-app-1 python manage.py invite --business "$1" --email "$2" --timezone Asia/Dhaka | tail -1; }
LINK="$(invite First first@example.test)"
same "$(curl -s -o /dev/null -w '%{http_code}' "$LINK")" "200" "invitation link opens"

same "$(curl -s -o /dev/null -w '%{http_code}' -X POST "$LINK")" "403" "a form without its key is refused"
docker logs $BC_PROJECT-app-1 2>&1 | grep -q 'Forbidden.*welcome/-' || { echo "FAILED: the refused form is not in the log"; exit 1; }
no_links
# About 25 MB that does not shrink, so the backup is tested at a realistic size.
sql -d connector -c "CREATE TABLE filler AS SELECT gen_random_uuid() a, gen_random_uuid() b, gen_random_uuid() c FROM generate_series(1, 300000)"
sql -c "CREATE DATABASE connector_before_20200101000000"
touch -d '13 days ago' "$HERE/backups/connector-old.dump.gpg"; touch -d '12 days ago' "$HERE/backups/connector-recent.dump.gpg"
bash "$HERE/backup.sh"
same "$(cd "$HERE/backups" && ls connector-old* connector-recent* 2>/dev/null)" "connector-recent.dump.gpg" "backups are deleted before they are 14 days old"
same "$(sql -c "SELECT count(*) FROM pg_database WHERE datname LIKE 'connector_before_%'")" "0" "old data put aside by a restore is deleted"
rm "$HERE/backups/connector-recent.dump.gpg"
FILE="$(ls "$HERE"/backups/*.gpg)"
same "$(grep -c 'first@example.test' "$FILE" || true)" "0" "backup is not readable without its password"
invite Second second@example.test >/dev/null
bash "$HERE/restore.sh" "$FILE"
same "$(sql -d connector -c 'SELECT count(*) FROM connector_user')" "2" "trial restore leaves live data alone"
bash "$HERE/restore.sh" "$FILE" --live
for _ in $(seq 40); do curl -fs "$WEB/readyz" >/dev/null 2>&1 && break; sleep 0.5; done
same "$(curl -fsS "$WEB/readyz")" "ready" "app works on the restored data"
same "$(sql -d connector -c 'SELECT email FROM connector_user')" "first@example.test" "restored data is the earlier data"
same "$(curl -s -o /dev/null -w '%{http_code}' "$LINK")" "404" "old invitation links do not come back"
same "$(sql -d connector -c 'SELECT count(*) FROM filler')" "300000" "every row came back"
same "$(sql -d connector -c 'SELECT password FROM connector_user')" "!" "old passwords do not come back"
invite Third third@example.test >/dev/null
docker restart $BC_PROJECT-db-1 >/dev/null
for _ in $(seq 40); do curl -fs "$WEB/readyz" >/dev/null 2>&1 && break; sleep 0.5; done
same "$(curl -s -o /dev/null -w '%{http_code}' "$LINK")" "404" "pages work after a database restart"
NEWKEY="k2:$(openssl rand -base64 32)"
sed -i "s#^BC_ENCRYPTION_KEYS=#BC_ENCRYPTION_KEYS=$NEWKEY,#" "$HERE/shared/app.env"
no_links
compose up -d --force-recreate --wait --wait-timeout 90 >/dev/null 2>&1
docker exec $BC_PROJECT-app-1 python manage.py reseal
sed -i "s#^BC_ENCRYPTION_KEYS=.*#BC_ENCRYPTION_KEYS=$NEWKEY#" "$HERE/shared/app.env"
compose up -d --force-recreate --wait --wait-timeout 90 >/dev/null 2>&1
same "$(sql -d connector -c 'SELECT count(*) FROM connector_user')" "2" "data survives new containers"
THIRD="$(invite Third third@example.test)"
same "$(curl -s -o /dev/null -w '%{http_code}' "$THIRD")" "200" "invitations open with only the new key"
bash "$HERE/remove-business.sh" third@example.test | grep -q 'Nothing was removed' || { echo "FAILED: counting before a removal"; exit 1; }
same "$(sql -d connector -c 'SELECT count(*) FROM connector_user')" "2" "counting a business removes nothing"
bash "$HERE/remove-business.sh" third@example.test --confirm >/dev/null
same "$(sql -d connector -c 'SELECT email FROM connector_user')" "first@example.test" "removing a business leaves the others"
same "$(curl -s -o /dev/null -w '%{http_code}' "$THIRD")" "404" "the removed owner's link is gone"
no_links
echo "rehearsal passed"
