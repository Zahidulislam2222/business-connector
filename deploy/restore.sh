#!/bin/bash
# Try a backup:      restore.sh <file>          loads it next to the live data, counts rows, removes the trial copy
# Really go back:    restore.sh <file> --live   replaces the live data; the old data is kept as connector_before_<time>
set -euo pipefail
umask 077
FILE="$(readlink -f "$1")"; MODE="${2:-try}"
APP=business-connector
BASE="${BC_BASE:-/srv/apps/$APP}"; PROJECT="${BC_PROJECT:-$APP}"
WORK="$(mktemp -d)"; trap 'rm -rf "$WORK"' EXIT
part() { docker ps -aq --filter "label=com.docker.compose.project=$PROJECT" --filter "label=com.docker.compose.service=$1"; }
DB="$(part db)"; WEB="$(part app)"; PREPARE="$(part migrate)"; NEW=connector_restored
[ -n "$DB" ] && [ -n "$WEB" ] && [ -n "$PREPARE" ] \
  || { echo "a container of this app is missing, so nothing was changed. Run install.sh of the current release first."; exit 1; }
sql() { docker exec -i "$DB" psql -v ON_ERROR_STOP=1 -U postgres -qAt "$@"; }

# A command of the app with the table owner's account and the stored files.
SHARED="${BC_SHARED:-$BASE/shared}"; IMAGE="$(docker inspect -f '{{.Config.Image}}' "$WEB")"
owner_run() {
  docker run --rm --read-only --cap-drop ALL --security-opt no-new-privileges:true --network "${PROJECT}_default" \
    --env-file "$SHARED/migrate.env" -v "${PROJECT}_files:/files" -v "${PROJECT}_copies:/copies:ro" "$IMAGE" "$@"
}

sql -c "DROP DATABASE IF EXISTS $NEW" -c "CREATE DATABASE $NEW OWNER connector_owner"
sql -c "REVOKE ALL ON DATABASE $NEW FROM PUBLIC" -c "GRANT CONNECT ON DATABASE $NEW TO connector_app"
gpg --homedir "$WORK" --batch --quiet --pinentry-mode loopback --passphrase-file "$BASE/shared/backup.env" --decrypt "$FILE" \
  | docker exec -i "$DB" pg_restore -U postgres --exit-on-error -d $NEW
COUNT="SELECT 'table changes ' || count(*) FROM django_migrations UNION ALL SELECT 'businesses ' || count(*) FROM connector_tenant
  UNION ALL SELECT 'actions ' || count(*) FROM connector_action UNION ALL SELECT 'activity ' || count(*) FROM connector_activity"
echo "in the backup:"; sql -d $NEW -c "$COUNT"

if [ "$MODE" != "--live" ]; then sql -c "DROP DATABASE $NEW"; echo "trial finished, live data untouched"; exit 0; fi

# An old copy must not bring back access that was removed since then.
sql -d $NEW <<'SQL'
DELETE FROM connector_claudetoken; DELETE FROM connector_claudecode; DELETE FROM connector_clauderequest;
DELETE FROM connector_connectstate; DELETE FROM connector_connection; DELETE FROM django_session;
UPDATE connector_grant SET revoked_at = now() WHERE revoked_at IS NULL;
UPDATE connector_invite SET used_at = now() WHERE used_at IS NULL;
UPDATE connector_action SET state = 'expired', finished_at = now() WHERE state = 'waiting';
UPDATE connector_user SET password = '!', totp_sealed = NULL;
-- Tables of the apps are missing in a copy from before that release.
DO $$ BEGIN
  IF to_regclass('api_device') IS NOT NULL THEN
    DELETE FROM api_apptoken; DELETE FROM api_appcode; DELETE FROM api_apprequest; DELETE FROM api_recoverycode;
    UPDATE api_device SET removed_at = now(), approval_key = NULL WHERE removed_at IS NULL;
  END IF;
END $$;
SQL
docker stop "$WEB" >/dev/null
OLD="connector_before_$(date -u +%Y%m%d%H%M%S)"
sql -c "SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE datname = 'connector'" >/dev/null
sql -c "ALTER DATABASE connector RENAME TO $OLD" -c "ALTER DATABASE $NEW RENAME TO connector"
docker start -a "$PREPARE"  # adds tables that are newer than the copy
TIME="$(basename "$FILE" | sed -nE 's/^connector-([0-9]{8}T[0-9]{6}Z)\.dump\.gpg$/\1/p')"
owner_run python -m server.filecopy put-back /files /copies "${TIME:-none}"
# Removes again what owners removed after the copy was made, and makes every device load everything again.
owner_run python manage.py after_restore
docker start "$WEB" >/dev/null
for _ in $(seq 60); do
  [ "$(docker inspect -f '{{.State.Health.Status}}' "$WEB")" = "healthy" ] && break
  sleep 1
done
[ "$(docker inspect -f '{{.State.Health.Status}}' "$WEB")" = "healthy" ] || { echo "the app is not ready, see: docker logs $WEB"; exit 1; }
echo "restored. The earlier data is kept as $OLD for 13 days. Make a new invitation link for every owner; they reconnect their tools and Claude, sign in again on their devices and confirm their last document numbers. AI is off until you run: manage.py ai on"
