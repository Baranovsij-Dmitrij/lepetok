#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
python_bin="${PYTHON_BIN:-.venv/bin/python}"
if [[ ! -x "$python_bin" ]]; then
    echo 'Создайте окружение: python3 -m venv .venv && .venv/bin/pip install -r requirements.txt' >&2
    exit 1
fi
if [[ -z "${DATABASE_URL:-}" ]]; then
    bash db/setup.sh
    export DATABASE_URL="host=$(pwd)/.runtime/socket port=55432 dbname=lepetok_studio"
fi
pids=()
cleanup() { for pid in "${pids[@]}"; do kill "$pid" 2>/dev/null || true; done; wait 2>/dev/null || true; }
trap cleanup EXIT
trap 'exit 0' INT TERM
for service in directory orders dashboard web; do
    "$python_bin" server.py "$service" &
    pids+=("$!")
done
wait -n
