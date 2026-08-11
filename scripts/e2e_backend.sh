#!/usr/bin/env bash
# E2E 后端启动脚本：清理残留（Windows 文件锁）→ 迁移 → 启动 API
set -euo pipefail
cd "$(dirname "$0")/.."
export PATH="$HOME/.local/bin:$PATH"
rm -rf data/e2e.db data/e2e_ck.db data/e2e_milvus.db
uv run alembic upgrade head
exec uv run uvicorn apps.api.main:app --port 8000
