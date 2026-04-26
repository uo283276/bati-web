#!/usr/bin/env bash
set -euo pipefail

HOST="${HOST:-127.0.0.1}"
PORT="${PORT:-8000}"

existing_pids="$(lsof -ti ":${PORT}" || true)"
if [[ -n "${existing_pids}" ]]; then
  kill -9 ${existing_pids}
fi

exec uvicorn apps.api.bati_api.main:app --reload --host "${HOST}" --port "${PORT}"
