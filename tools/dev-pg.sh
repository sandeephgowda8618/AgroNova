#!/usr/bin/env bash
# Local test PostgreSQL with PostGIS + pgvector (Homebrew postgresql@18 on port 5434), used when Docker is not running.
#   tools/dev-pg.sh start|stop|status       then: export AGN_TEST_PG=postgresql://localhost:5434/postgres
set -euo pipefail
PG=${PG_BIN:-/opt/homebrew/opt/postgresql@18/bin}
DATA=${AGN_DEV_PG_DATA:-$HOME/.local/share/agronova/pg18}
PORT=${AGN_DEV_PG_PORT:-5434}
case "${1:-status}" in
  start)
    [ -d "$DATA" ] || { mkdir -p "$(dirname "$DATA")"; "$PG/initdb" -D "$DATA" -U "$USER" --auth=trust -E UTF8 >/dev/null; }
    "$PG/pg_ctl" -D "$DATA" -o "-p $PORT -k /tmp" -l "$DATA.log" status >/dev/null 2>&1 || \
      "$PG/pg_ctl" -D "$DATA" -o "-p $PORT -k /tmp" -l "$DATA.log" -w start ;;
  stop) "$PG/pg_ctl" -D "$DATA" -m fast stop ;;
  status) "$PG/pg_ctl" -D "$DATA" status ;;
esac
