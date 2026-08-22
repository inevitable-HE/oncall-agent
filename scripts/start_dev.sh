#!/usr/bin/env bash
# 一键启动开发环境：迁移 + 后端(8000) + 前端(5173)
# 用法: bash scripts/start_dev.sh
# 停止: Ctrl+C（本脚本会同时结束前后端）；或另开终端 taskkill //F //IM python.exe && taskkill //F //IM node.exe
set -euo pipefail
cd "$(dirname "$0")/.."
export PATH="$HOME/.local/bin:$PATH"

echo "== 初始化数据库 =="
uv run alembic upgrade head

echo "== 启动后端 :8000 =="
uv run uvicorn apps.api.main:app --port 8000 &
BACK_PID=$!

echo "== 启动前端 :5173 =="
cd apps/web
# 路径含 & 时 npm/npx 脚本在 Windows cmd 解析失败 → 直接 node 调用（等价 npm run dev）
node node_modules/vite/bin/vite.js --port 5173 &
FRONT_PID=$!

trap 'echo; echo "== 停止前后端 =="; kill $BACK_PID $FRONT_PID 2>/dev/null' EXIT
echo "== 已就绪：前端 http://localhost:5173（Ctrl+C 停止全部）=="
wait
