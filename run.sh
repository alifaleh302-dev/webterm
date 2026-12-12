#!/usr/bin/env bash
# Start webterm. Usage: ./run.sh [port]
set -euo pipefail

cd "$(dirname "$0")"

# local settings (WEBTERM_PASSWORD, WEBTERM_PORT)
if [ -f .env ]; then set -a; . ./.env; set +a; fi

PORT="${1:-${WEBTERM_PORT:-12000}}"
export WEBTERM_PORT="$PORT"

if [ ! -x .venv/bin/python ]; then
  python3 -m venv .venv
  .venv/bin/pip install -q --upgrade pip
  .venv/bin/pip install -q -r requirements.txt
fi

mkdir -p logs
exec .venv/bin/python server.py
