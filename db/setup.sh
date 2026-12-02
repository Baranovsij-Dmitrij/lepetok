#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
project_dir=$(pwd)
pg_bin="${PG_BIN:-$(pg_config --bindir)}"
runtime_dir="$project_dir/.runtime"
mkdir -p "$runtime_dir/socket"
chmod 700 "$runtime_dir" "$runtime_dir/socket"
if [[ ! -f "$runtime_dir/postgres/PG_VERSION" ]]; then
    "$pg_bin/initdb" -D "$runtime_dir/postgres" --auth-local=trust --auth-host=reject --encoding=UTF8 --no-locale > "$runtime_dir/init.log"
fi
if ! "$pg_bin/pg_ctl" -D "$runtime_dir/postgres" status >/dev/null 2>&1; then
    "$pg_bin/pg_ctl" -D "$runtime_dir/postgres" -l "$runtime_dir/postgres.log" \
        -o "-k '$runtime_dir/socket' -p 55432 -c listen_addresses=''" start
fi
export PGHOST="$runtime_dir/socket" PGPORT=55432
if ! psql -X -d postgres -Atc "SELECT 1 FROM pg_database WHERE datname='lepetok_studio'" | grep -qx 1; then
    createdb lepetok_studio
fi
psql -X -v ON_ERROR_STOP=1 -d lepetok_studio -f db/initialize.sql
