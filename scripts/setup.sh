#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
command -v uv >/dev/null || { echo "uvをインストールしてください: https://docs.astral.sh/uv/getting-started/installation/" >&2; exit 1; }
export UV_CACHE_DIR="${UV_CACHE_DIR:-$PWD/.data/uv-cache}"
mkdir -p .data/npm-cache
uv sync --locked
node scripts/build-frontend.cjs
uv pip check
