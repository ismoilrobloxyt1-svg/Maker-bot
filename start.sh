#!/usr/bin/env sh
set -e
echo "ISMOIL BOT MAKER: uvicorn ${PORT:-8000}-portda ishga tushmoqda"
exec uvicorn main:app --host 0.0.0.0 --port "${PORT:-8000}" --proxy-headers --forwarded-allow-ips="*" --timeout-graceful-shutdown 10
