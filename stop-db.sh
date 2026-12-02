#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
pg_bin="${PG_BIN:-$(pg_config --bindir)}"
"$pg_bin/pg_ctl" -D .runtime/postgres stop -m fast
