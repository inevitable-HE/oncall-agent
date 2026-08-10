#!/usr/bin/env bash
# 本地 CI 等价脚本（Windows Git Bash 可用；路径含 & 时 npm/npx 需直接 node 调用）
set -euo pipefail
cd "$(dirname "$0")/.."

echo "== backend: ruff =="
uv run ruff check .
uv run ruff format --check .

echo "== backend: mypy =="
uv run mypy src apps

echo "== backend: config check =="
uv run python scripts/check_config.py

echo "== backend: pytest (Fake models) =="
uv run pytest -q

echo "== frontend: typecheck / vitest / build =="
cd apps/web
node node_modules/typescript/bin/tsc --noEmit
node node_modules/vitest/vitest.mjs run
node node_modules/vite/bin/vite.js build

echo "== CI 全部通过 =="
