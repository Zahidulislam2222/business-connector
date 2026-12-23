#!/bin/bash
# Removes every business whose owner asked for it and whose waiting time is over. Runs daily (backup.cron).
set -euo pipefail
APP="${BC_PROJECT:-business-connector}"
SHARED="${BC_SHARED:-/srv/apps/business-connector/shared}"
WEB="$(docker ps -q --filter "label=com.docker.compose.project=$APP" --filter label=com.docker.compose.service=app)"
[ -n "$WEB" ] || { echo "the app is not running"; exit 1; }
docker run --rm --read-only --cap-drop ALL --security-opt no-new-privileges:true \
  --network "${APP}_default" --env-file "$SHARED/migrate.env" -v "${APP}_files:/files" \
  "$(docker inspect -f '{{.Config.Image}}' "$WEB")" python manage.py remove_due
echo "$(date -u +%FT%TZ) removals checked"
