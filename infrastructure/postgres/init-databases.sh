#!/bin/bash
# One database and one login role per service (AP-01). Schemas are applied by each service's migrations.
set -euo pipefail
for svc in identity profile assistant knowledge disease market_data forecasting community dealer messaging notification media; do
  db="agn_${svc}"
  psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" <<SQL
CREATE ROLE ${db}_app LOGIN PASSWORD '${AGN_DB_PASSWORD:-agn_dev}';
CREATE DATABASE ${db} OWNER ${db}_app;
REVOKE CONNECT ON DATABASE ${db} FROM PUBLIC;
SQL
done
# Extensions need superuser; create them up front in the databases that use them.
for db in agn_profile agn_dealer agn_market_data; do
  psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" -d "$db" -c "CREATE EXTENSION IF NOT EXISTS postgis;"
done
psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" -d agn_knowledge -c "CREATE EXTENSION IF NOT EXISTS vector;"
for db in agn_identity agn_profile agn_community agn_dealer agn_messaging; do
  psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" -d "$db" -c "CREATE EXTENSION IF NOT EXISTS citext; CREATE EXTENSION IF NOT EXISTS pg_trgm;"
done
psql --username "$POSTGRES_USER" -c "CREATE DATABASE mlflow;"
