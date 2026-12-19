#!/usr/bin/env bash
set -euo pipefail

echo "[start] Running database migrations..."
alembic upgrade head

echo "[start] Starting web server on port ${PORT:-8000}..."
exec uvicorn app.main:app --host 0.0.0.0 --port "${PORT:-8000}" --proxy-headers --forwarded-allow-ips='*'
