#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
export UV_CACHE_DIR="${UV_CACHE_DIR:-$PWD/.data/uv-cache}"
if [ ! -x .venv/bin/python ]; then
  echo '先に bash scripts/setup.sh を実行してください。' >&2
  exit 1
fi
command -v node >/dev/null || { echo 'Node.jsが必要です。READMEの準備手順を確認してください。' >&2; exit 1; }
node scripts/build-frontend.cjs
revision=$(git rev-parse --short HEAD 2>/dev/null || echo unknown)
echo "NEWS INTELLIGENCE: ソース $revision / http://127.0.0.1:${PORT:-8000}"
echo '既に起動している古いサーバーは自動停止しません。同じポートを使う場合は先にCtrl+Cで停止してください。'
exec uv run --locked --no-sync python -m uvicorn backend.app.main:app --no-proxy-headers --no-access-log --host 127.0.0.1 --port "${PORT:-8000}"
