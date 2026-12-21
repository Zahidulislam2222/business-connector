#!/bin/sh
# First start only: one account owns the tables, a weaker one runs the app.
set -eu
psql -v ON_ERROR_STOP=1 -U postgres -v owner_word="$OWNER_PASSWORD" -v app_word="$APP_PASSWORD" <<'SQL'
CREATE ROLE connector_owner LOGIN PASSWORD :'owner_word';
CREATE ROLE connector_app LOGIN PASSWORD :'app_word';
CREATE DATABASE connector OWNER connector_owner;
REVOKE ALL ON DATABASE connector FROM PUBLIC;
GRANT CONNECT ON DATABASE connector TO connector_app;
SQL
