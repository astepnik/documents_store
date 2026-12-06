#!/bin/sh
# Runs once, when the Postgres data directory is created (docker-entrypoint-initdb.d).
# Creates the three roles of XC-02 and the two databases. Passwords come from the environment.
set -eu
psql -v ON_ERROR_STOP=1 -U postgres \
  -v owner_pw="$DOCSTORE_OWNER_PASSWORD" -v rw_pw="$DOCSTORE_RW_PASSWORD" -v ro_pw="$DOCSTORE_RO_PASSWORD" <<'SQL'
CREATE ROLE docstore_owner LOGIN PASSWORD :'owner_pw';
CREATE ROLE docstore_rw LOGIN PASSWORD :'rw_pw';
CREATE ROLE docstore_ro LOGIN PASSWORD :'ro_pw';
ALTER ROLE docstore_ro SET default_transaction_read_only = on;
CREATE DATABASE docstore OWNER docstore_owner;
CREATE DATABASE docstore_dbos OWNER docstore_rw;
\connect docstore
CREATE EXTENSION IF NOT EXISTS vector;
CREATE EXTENSION IF NOT EXISTS pg_trgm;
REVOKE CREATE ON SCHEMA public FROM PUBLIC;
SQL
