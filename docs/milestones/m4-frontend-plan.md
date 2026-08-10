# Milestone 4 — Frontend / E2E 展示层实现计划

> 状态：**待批准**（2026-08-10，M3 验收通过后）
> 依据：PRD Phase 4（AC-01/10）、技术设计 §21（前端设计）/§15（SSE）、冻结决策 Q6（React+TS+Vite + Tailwind + shadcn/ui + TanStack Query；SSE 局部 reducer）、M0-V6（SSE 前端约束）
> 范围：三页面 + SSE 完整消费 + 运维轨迹展示 + Playwright E2E
> **不含**：后端新能力 / API 重构 / 认证 / 复杂后台管理

## 1. 技术栈与工程（冻结 Q6）

- `apps/web/`：React 18 + TypeScript + Vite；Tailwind CSS + shadcn/ui（按需组件：button/card/dialog/badge/textarea/select）；TanStack Query（服务端数据）+ `useReducer`（SSE 流局部状态，不引入 Redux/Zustand）；react-router 三个路由。
- 开发代理：Vite dev server 将 `/api` 与 `/health` 代理到 `http://localhost:8000`（避免 CORS 配置，后端零改动）。
- 生产：Docker Compose 增加 `web` 服务（`nginx` 静态托管 + 反代 `/api`），`docker compose up --build` 一键起（AC-01）。
- 前端不保存密钥；所有请求走 `/api/v1` 规范入口。

## 2. 页面与路由

| 路由 | 页面 | 核心交互 |
|---|---|---|
| `/chat` | 智能对话 | session 输入（用作 session_id，前端本地维护）、memory_mode 切换、消息列表、SSE 流式展示（token/工具事件/引用）、回答与引用区 |
| `/knowledge` | 知识库管理 | 文件上传（类型/大小提示）、文档列表（GET /documents）、版本详情（GET /{id}，superseded 标注）、检索调试（rag/query debug=true → 阶段候选） |
| `/ops` | 运维中心 | 告警创建表单（service/alert_type/severity/dry_run）、任务详情（GET /tasks/{id}）、**EventSource 事件时间线**、审批按钮、结构化报告、证据面板 |

布局：顶部 Tab 导航三入口 + 全局 TraceDrawer（最近请求 trace_id + 延迟，演示可观测性）。

## 3. SSE 消费（重点 2：完整事件展示）

### 3.1 聊天流（POST + Fetch 流式，M0-V6 约束）

- `useChatStream` hook：`fetch('/api/v1/chat/stream', {method:'POST', body})` → 逐行解析 SSE（`event:`/`data:`/`id:`）→ `useReducer` 追加事件：
  - `metadata{session_id, trace_id, model, started_at}` → 头部信息条；
  - `token{text}` → 追加到当前回答（打字机效果）；
  - `tool_start{tool_name, call_id, arguments_summary}` → 工具时间线条目（进行中标记）；
  - `tool_result{tool_name, call_id, status, summary, duration_ms}` → 时间线条目完成（success/error/timeout 徽章）；
  - `citation{...}` → 回答下方引用列表（source_name/页码/路径）；
  - `done{resource_url, usage?, duration_ms}` → 流结束 + 耗时展示；
  - `error{code, message, trace_id}` → 错误横幅 + 停止流（G4：error 后关闭）。
- 断线/失败：提示 + 重试按钮（重新发送）；heartbeat 事件静默忽略。
- 纯展示层：消息历史不落后端（后端无会话历史 API，M4 不做——范围约束），前端按 session 保留本次会话内消息。

### 3.2 运维事件流（GET + 原生 EventSource，V6 形态）

- `EventSource('/api/v1/ops/tasks/{id}/events')`；`lastEventId` 断线重连（浏览器原生 Last-Event-ID 行为）；heartbeat 忽略；`error` 事件 → 关闭 + 提示。
- 事件按 G4 九类渲染到时间线（见 §4）。

## 4. 运维轨迹展示（重点 3）

时间线按事件顺序渲染完整轨迹：`plan_created`（目标 + 步骤数）→ 每步 `step_started`/`step_completed`（工具名、状态徽章、证据摘要、耗时）→ `replan`（原因码）→ `approval_required`（操作摘要 + 风险级别 + **审批按钮**）→ 审批后 `step_started`（恢复）→ `report`（结构化七字段）→ `done`。

- **Evidence 面板**：由报告 `evidence_ids` + 步骤 `evidence_id` 汇总展示（evidence_id/source/摘要），体现"结论基于证据"（ADR-010）。
- **报告组件 IncidentReport**：summary / root_cause / confidence / evidence_ids / executed_steps / recommendations / assumptions 七区块（对应 M3 结构化 OpsReport）。
- 审批按钮仅当任务状态 `waiting_approval` 时出现；点击 → `POST /approve {approver: 'demo', decision: 'approved'}` → 时间线继续（resume 事件自然流入）。
- 任务状态徽章：created/planning/running/waiting_approval/replanning/completed/failed。

## 5. 组件清单（设计 §21.2 子集）

`SseChatStream`（reducer）/ `MessageList` / `ToolCallTimeline` / `CitationList` / `DocumentUploader` / `DocumentList` / `DocumentVersionList` / `RetrievalDebugPanel` / `OpsTaskForm` / `OpsEventTimeline` / `ApprovalDialog` / `IncidentReport` / `EvidencePanel` / `TraceDrawer`。

## 6. Playwright E2E（重点 4，AC-10 演示路径）

前置：启动后端（uvicorn）+ 种子数据（E2E setup 上传预置知识文档）。用例：

| # | 路径 | 断言 |
|---|---|---|
| E-01 | 知识库：上传手册 → 列表出现 → 详情含版本 | 状态 ready、chunk_count>0 |
| E-02 | 对话：发送"支付服务的处理手册" → token 渐进出现 → tool_start/tool_result → 回答含引用 | 事件完整、citation 渲染 |
| E-03 | 对话：无关问题 → 证据不足提示 | insufficient 文案 |
| E-04 | 运维：创建 dry_run 任务 → 时间线出现 plan_created/steps/report/done | 全轨迹展示 |
| E-05 | 运维：非 dry_run → approval_required → 点击审批 → 恢复 → completed + 报告七字段 | 审批闭环 |
| E-06 | 导航：三 Tab 可切换 | 路由正常 |

- `playwright.config.ts`：webServer 起 vite dev（apiServer 起 uvicorn 或复用 docker）；CI 用 `npx playwright install chromium`。

## 7. 前端验证与门禁

- `npm run typecheck`（tsc --noEmit）、`npm run lint`（eslint 最小集）、`npm run build`（vite build）、`npm run test`（vitest：SSE reducer 事件顺序/错误分支单测）。
- 后端侧不改动；新增 docker-compose `web` 服务；AC-01 一键启动验证（E2E 覆盖）。
- 无新增后端 API。

## 8. 执行步骤（获批后按序，每步展示证据）

1. apps/web 脚手架（vite+ts+tailwind+shadcn 最小集 + router + api client + 代理）→ `npm run build` 通过
2. 聊天页 + useChatStream reducer + SSE 完整事件展示 → vitest reducer 单测 + 手工流式演示
3. 知识库页（上传/列表/详情/检索调试）
4. 运维页（表单/EventSource 时间线/审批/报告/证据面板）
5. Playwright E2E（E-01~06）+ docker-compose web 服务 + AC-01
6. lint/typecheck/build/测试 + 汇总报告 `docs/milestones/m4-frontend-report.md`

## 9. 范围声明

- **含**：三页面、SSE 完整消费、运维轨迹与报告展示、Playwright 主路径、docker compose web。
- **不含**：后端新能力/API 改动、认证、会话历史服务端持久化 UI、复杂管理后台、M5 的评测 UI。
