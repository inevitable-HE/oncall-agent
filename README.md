# OnCall Agent

企业知识问答 + 智能运维故障处理演示项目（面向 AI 应用开发岗位面试答辩）。

**核心原则**：可运行、可演示、可测试、可评测——任何"更准确 / 更省 token"的结论都由固定数据集和实验报告支持（`reports/evals/`）。

## 运行流程（从零到演示）

### 0. 环境要求

- Python 3.11 + [uv](https://docs.astral.sh/uv/)（包管理/运行）
- Node.js 22+（前端）
- 模型 key：DeepSeek（LLM，OpenAI-compatible）+ SiliconFlow（Embedding/Reranker，`platform.siliconflow.cn` 注册送额度）
- （可选）Docker（一键启动）

### 1. 安装依赖与配置

```bash
uv sync                                   # 后端依赖
cd apps/web && npm install && cd ..       # 前端依赖
cp .env.example .env                      # 配置模板
```

`.env` 必填项（密钥只放本地，已被 .gitignore 排除，不会上传）：

```env
LLM_PROVIDER=openai_compatible
LLM_MODEL=deepseek-v4-flash               # 或 deepseek-chat
LLM_BASE_URL=https://api.deepseek.com
LLM_API_KEY=<DeepSeek key>

EMBEDDING_PROVIDER=openai_compatible
EMBEDDING_MODEL=BAAI/bge-m3               # 1024 维
EMBEDDING_BASE_URL=https://api.siliconflow.cn/v1
EMBEDDING_API_KEY=<SiliconFlow key>

RERANKER_ENABLED=true                     # 可选；false = 跳过语义重排（变体 C）
RERANKER_PROVIDER=remote
RERANKER_MODEL=BAAI/bge-reranker-v2-m3
RERANKER_BASE_URL=https://api.siliconflow.cn/v1
RERANKER_API_KEY=<SiliconFlow key>
```

> 无任何 key 也能跑：自动以 Fake/Stub 模型全链路运行，`GET /health` 标记 `degraded` 而非崩溃（CI 与快速体验路径）。

### 2. 初始化数据库

```bash
uv run alembic upgrade head               # 建业务表（documents/chat/ops/evidence 等）
```

### 3. 一键启动（推荐）

```bash
bash scripts/start_dev.sh     # 迁移 + 后端 :8000 + 前端 :5173，Ctrl+C 全部停止
```

或分开启动：

### 4. 启动后端（终端 1）

```bash
uv run uvicorn apps.api.main:app --port 8000
```

验证：`curl http://localhost:8000/health` → `{"status": "ready"}`（或 `degraded` + 原因）。

### 5. 启动前端（终端 2）

```bash
cd apps/web && npm run dev    # 等价于 node node_modules/vite/bin/vite.js --port 5173
```

> 说明：`npm run dev` 与直接 node 调用等价（package.json 的 scripts.dev 即 vite 命令）。
> 当项目路径包含 `&` 等特殊字符时，Windows 的 npm/npx 脚本解析会失败——此时用 `node node_modules/vite/bin/vite.js --port 5173` 直调即可（本机即此情况，`start_dev.sh` 已内置处理）。

访问 http://localhost:5173（/api 自动代理到 8000）。停止：Ctrl+C；残留进程用
`taskkill //F //IM python.exe && taskkill //F //IM node.exe`。

### 6. 首次演示前：准备知识库

打开「知识库」页上传 `data/knowledge/` 下的手册（或直接调 API）：
```bash
curl -F "file=@data/knowledge/payment-service-runbook-v2.md" \
     -F "knowledge_base_id=kb_default" http://localhost:8000/api/v1/documents/upload
```
文档状态变为 `ready` 后即可被检索引用（版本化：重复上传 force 重建 → 旧版本 superseded）。

### 7. 演示三个入口

| 页面 | 演示内容 |
|---|---|
| `/chat` 智能对话 | 发送"支付服务的处理手册"→ 流式 token + 工具调用 + 引用；"订单服务当前状态以及相关处理手册"→ 一次决策双工具；"帮我计算 2 加 3"→ 计算器 |
| `/knowledge` 知识库 | 上传/文档列表/版本详情（superseded 标注）/检索调试（各阶段候选分数） |
| `/ops` 运维中心 | 创建告警任务（dry_run=true）→ 计划/步骤/证据/报告时间线；dry_run=false → **审批按钮 → 恢复 → 完成**（演示真实 checkpoint 审批） |

### 8. 运行评测（复现全部结论）

```bash
uv run python -m oncall_agent.evaluation all   # RAG 四变体 + 工具选择 + 记忆 + 运维双变体
uv run python scripts/verify_real_models.py    # 真实模型 R-1~R-5 验证
uv run python scripts/check_config.py          # 配置检查
```

### 9. 一键启动（Docker，可选）

```bash
docker compose up --build   # 前端 :8080 / API :8000
```

### 10. 测试与 CI

```bash
bash scripts/run_ci.sh      # 后端 ruff/mypy/pytest + 前端 typecheck/vitest/build
cd apps/web && npx playwright test   # E2E 六条主路径（自动拉起前后端）
```

## 三个产品入口（三种内部形态）

| 入口 | 内部形态 | 技术要点 |
|---|---|---|
| 知识库 Agent | 确定性 RAG 工作流 | Milvus 原生 BM25 + Dense → RRF 融合 → 可选 cross-encoder 重排；中文预分词（jieba）；带版本引用（ADR-016） |
| 对话 Agent | 工具调用循环（LangGraph StateGraph） | bind_tools 决策、ToolRegistry 统一治理、window/summary 记忆、SSE 流式 |
| 运维 Agent | Plan-Execute-Replan 状态机 | Planner/Executor/Evaluator/Replanner/Reporter 角色节点；**真实 checkpoint 审批**（interrupt/resume）；PolicyEngine 默认拒绝；证据驱动报告 |

## 评测结论（`uv run python -m oncall_agent.evaluation all`，Stub 基线）

- **RAG**（33 条黄金集，四变体）：BM25 变体 MRR 0.94、引用召回 1.0（中文预分词方案经评测驱动验证）
- **对话**：工具选择准确率 91.7%、格式率 100%（12 例）
- **记忆**：Window 与 Summary 事实保持 100%；Summary 上下文压缩 44.8%
- **运维**：6 场景（3 公开 + 3 隐藏）双变体对照，证据驱动 Replan，**未审批写操作 = 0**

真实模型对照（R-1~R-5）已就绪：`uv run python scripts/verify_real_models.py`（需 key）。

## 文档导航

- 需求基线：`oncall_agent_prd_v1.1.md`（AC-01~13）
- 技术基线：`oncall_agent_technical_design_v1.1.md` + `docs/adr/`（0013~0017）
- 架构总览：`docs/architecture.md`
- 领域词汇表：`CONTEXT.md`
- 里程碑记录：`docs/milestones/`（m0~m5 计划/报告）
- 面试材料：`docs/interview/`（架构讲解/简历/Q&A/演示脚本/decisions）

## 技术栈（版本已锁定）

Python 3.11 · FastAPI · LangChain/LangGraph 1.x · Milvus (Lite/Standalone) · MCP SDK 2.0 · SQLite(SQLAlchemy 2.x+Alembic) · React+TS+Vite+Tailwind · Playwright。完整锁定见 `uv.lock` / `apps/web/package-lock.json`。

## 独立实现声明（AC-13）

本项目为独立完成的需求、架构与代码实现；企业知识问答与智能运维故障处理为行业通用场景，全部代码、数据与文档均可在无任何外部私有材料的情况下运行与复现。
