#!/bin/sh
# Runs once, when the database volume is empty. Three roles with different rights:
#   owner      (POSTGRES_USER) creates tables, used only by the migration step
#   audit_app  reads and writes, but may only add to the audit log
#   audit_mcp  may only read the views in schema mcp
set -eu
psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" \
  -v app_password="$APP_DB_PASSWORD" -v mcp_password="$MCP_DB_PASSWORD" <<'SQL'
create role audit_app login password :'app_password';
create role audit_mcp login password :'mcp_password';
alter role audit_mcp set default_transaction_read_only = on;
alter role audit_mcp set statement_timeout = '5s';
SQL
