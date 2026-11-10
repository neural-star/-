#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
export UV_CACHE_DIR="${UV_CACHE_DIR:-$PWD/.data/uv-cache}"
if [ ! -x .venv/bin/python ] || [ ! -d frontend/dist ]; then
  echo '先に bash scripts/setup.sh を実行してください。' >&2
  exit 1
fi
exec uv run --locked --no-sync python -m uvicorn backend.app.main:app --no-proxy-headers --no-access-log --host 127.0.0.1 --port "${PORT:-8000}"
