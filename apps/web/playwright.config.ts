import { defineConfig } from "@playwright/test";
import path from "node:path";
import { fileURLToPath } from "node:url";

const here = path.dirname(fileURLToPath(import.meta.url));
const repoRoot = path.resolve(here, "../..");

export default defineConfig({
  testDir: "./e2e",
  timeout: 60_000,
  use: {
    baseURL: "http://localhost:5173",
    trace: "retain-on-failure",
  },
  webServer: [
    {
      command: "node node_modules/vite/bin/vite.js --port 5173 --strictPort",
      url: "http://localhost:5173",
      reuseExistingServer: true,
    },
    {
      // 后端：独立 E2E 环境（隔离 DB/Milvus/checkpoint，避免多进程共享 dev 库导致 collection released）
      command: "uv run alembic upgrade head && uv run uvicorn apps.api.main:app --port 8000",
      url: "http://localhost:8000/health/live",
      reuseExistingServer: false, // 每次全新 E2E 环境（beforeAll 重播种子），保证确定性
      cwd: repoRoot,
      env: {
        DATABASE_URL: "sqlite+aiosqlite:///./data/e2e.db",
        ONCALL_MILVUS_URI: "./data/e2e_milvus.db",
        CHECKPOINT_PATH: "./data/e2e_ck.db",
      },
    },
  ],
});
