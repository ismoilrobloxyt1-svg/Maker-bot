#!/usr/bin/env bash
# Codespaces / lokal: mos Python (3.11–3.13) bilan .venv yaratadi, kutubxonalarni o'rnatadi va smoke_test.py ni ishga tushiradi.
# Ishlatish:  bash setup_dev.sh
set -e
cd "$(dirname "$0")"
PY=""
for c in python3.11 python3.12 python3.13; do
  if command -v "$c" >/dev/null 2>&1; then PY="$c"; break; fi
done
rm -rf .venv
if [ -n "$PY" ]; then
  echo "▶ $($PY --version) ishlatiladi"
  "$PY" -m venv .venv
  .venv/bin/python -m pip install -q --upgrade pip
  .venv/bin/pip install --prefer-binary -r requirements-dev.txt
else
  echo "▶ Tizim Python'i ($(python3 --version 2>&1)) mos emas. uv orqali Python 3.12 o'rnatilmoqda..."
  SYS_PY="$(command -v python3)"
  "$SYS_PY" -m pip install -q uv 2>/dev/null || "$SYS_PY" -m pip install -q --user uv 2>/dev/null || "$SYS_PY" -m pip install -q --break-system-packages uv
  "$SYS_PY" -m uv venv --python 3.12 .venv
  "$SYS_PY" -m uv pip install --python .venv/bin/python -r requirements-dev.txt
fi
echo "▶ $(.venv/bin/python --version) | aiogram $(.venv/bin/python -c 'import aiogram;print(aiogram.__version__)') | pydantic $(.venv/bin/python -c 'import pydantic;print(pydantic.VERSION)')"
.venv/bin/python smoke_test.py
