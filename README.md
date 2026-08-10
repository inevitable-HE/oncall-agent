# OnCall Agent

企业知识问答 + 智能运维故障处理演示项目（面向 AI 应用开发岗位面试答辩）。

**核心原则**：可运行、可演示、可测试、可评测——任何"更准确 / 更省 token"的结论都由固定数据集和实验报告支持（`reports/evals/`）。

## 快速启动

### Docker Compose（AC-01 一键启动）

```bash
docker compose up --build
# 前端 http://localhost:8080   API http://localhost:8000
```

### 本地开发（uv）

```bash
uv sync
uv run alembic upgrade head
uv run uvicorn apps.api.main:app --port 8000
# 前端（另一终端）
cd apps/web && npm install && npm run dev   # http://localhost:5173（/api 已代理）
```

模型配置：复制 `.env.example` 为 `.env`，填 `LLM_*`/`EMBEDDING_*`（OpenAI-compatible，DeepSeek/通义/豆包皆可）。无 key 时自动以 Fake/Stub 全链路运行（health 标记 degraded，不崩溃）。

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

## 参考与独立实现声明（AC-13）

业务概念参考"小林 coding 智能 OnCall Agent"公开页面（https://www.xiaolincoding.com/project/aioncallagent.html），本项目采用独立的需求、架构与代码实现，不包含其私有课程或源码。
