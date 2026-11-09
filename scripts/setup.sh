#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
python3 -m venv .venv
mkdir -p .data/pip-cache .data/npm-cache
PIP_CACHE_DIR="$PWD/.data/pip-cache" .venv/bin/python -m pip install -r backend/requirements.lock
(cd frontend && npm ci --no-audit --no-fund --cache "$PWD/../.data/npm-cache" && npm run build)
.venv/bin/python -m pip check
