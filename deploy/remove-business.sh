#!/bin/bash
# Remove a business and everything kept about it, its files too. Without --confirm it only counts.
#   sudo bash remove-business.sh owner@example.com [--confirm]
set -euo pipefail
APP="${BC_PROJECT:-business-connector}"
SHARED="${BC_SHARED:-/srv/apps/business-connector/shared}"
EMAIL="${1:?give the email of the owner}"
[ -z "${2:-}" ] || [ "$2" = "--confirm" ] || { echo "the second word can only be --confirm"; exit 1; }
WEB="$(docker ps -q --filter "label=com.docker.compose.project=$APP" --filter label=com.docker.compose.service=app)"
[ -n "$WEB" ] || { echo "the app is not running"; exit 1; }
docker run --rm --read-only --cap-drop ALL --security-opt no-new-privileges:true \
  --network "${APP}_default" --env-file "$SHARED/migrate.env" -v "${APP}_files:/files" \
  "$(docker inspect -f '{{.Config.Image}}' "$WEB")" \
  python manage.py remove_business --email "$EMAIL" ${2:+"$2"}
