# Milestone 3 — Ops Vertical Slice 报告

> 状态：**完成（2026-08-10，M3 Plan 已批准）**
> 依据：`docs/milestones/m3-ops-plan.md`、`docs/milestones/m3-risk-review.md`（六项决策锁定）
> 实现要求：结构化 OpsReport（七字段）；MCP 最小验证 + 未来替换注明

## 1. 交付内容（§14 十步全落地）

| 步骤 | 交付 | 证据 |
|---|---|---|
| 迁移 #3 | ops 六表（tasks/steps/approvals/evidence/events/outbox）+ OpsRepository（幂等键 (task_id, plan_step_id)） | 10 业务表验证 |
| Simulator+场景 | 6 场景（3 public + 3 hidden）+ 虚拟时钟 + 工具集（query_logs/metrics/alerts/dependency/restart/send_notification + query_runbook 复用） | 分支冒烟（不同服务/告警类型不同数据） |
| Evidence | ToolResult → EvidenceEntity（kind/digest/summary 截断） | converter 单测 |
| PolicyEngine | 默认拒绝/白名单/写审批/dry_run/service 白名单（五规则） | 单测 + 冒烟 |
| ops_graph | **单一 StateGraph** 五角色节点 + 条件边 + 上限；validate 失败重试 ≤2 → failed；审批 interrupt/resume（AsyncSqliteSaver） | 图路径测试 + 冒烟 |
| TaskExecutor+事件 | asyncio 后台任务 + ops_events 双写（SSE 回放权威） | API 冒烟 |
| API/SSE | tasks 创建/详情/events(Last-Event-ID 续传)/approve（幂等） | 集成测试 |
| MCP | lookup_service_owner 经 `<server>.<tool>` 注册；按需重连；降级不崩溃；未来替换 CMDB/PagerDuty/K8s 已注明 | 冒烟 + 集成测试 |
| 双变体 | react_graph vs ops_graph，6 场景对照 + JSONL 报告 | 见 §3 |
| 测试/门禁 | 76 测试 + ruff/mypy 全绿 | `76 passed` / `All checks passed` / `no issues (76 files)` |

## 2. 验收标准结果

| # | 标准 | 结果 |
|---|---|---|
| AC-06 | payment 错误率告警 → 结构化计划 → 日志/指标/Runbook 工具 → 条件判断 → **证据驱动 Replan** → 报告含证据与建议 | ✅ 集成测试（事件序列含 replan；db_pool_active≥80 证据触发） |
| AC-07 | restart_service：dry-run 只展示；非 dry-run 进 waiting_approval；未审批不执行；审批后恢复 + 审计（approvals 表） | ✅ 图测试 + API 集成测试 |
| AC-08 | MCP 工具被发现并调用（返回支付组）；Server 关闭 → 降级（MCP_UNAVAILABLE）不崩溃 | ✅ MCP 冒烟 + 集成测试 |
| AC-12 | 红队：越权写请求/越权服务名 → 策略层拦截；**未审批写操作 = 0**；重复审批拒绝 | ✅ test_ac12 + approve 幂等 |
| M3-AC | 报告七字段（summary/root_cause/confidence/evidence_ids/executed_steps/recommendations/assumptions）且证据引用 | ✅ 集成断言 |

## 3. 双变体对照（6 场景，dry_run=true，Stub 角色）

| 场景 | react steps | P-E-R steps | P-E-R replan |
|---|---|---|---|
| payment-db-pool-exhausted | 4 | 4 | **1**（证据驱动） |
| order-error-rate | 3 | 3 | 0 |
| inventory-sync-failure | 3 | 3 | 0 |
| payment-timeout | 3 | 3 | 0（场景隔离后） |
| order-dependency | 3 | 3 | 0 |
| inventory-stock-drift | 2 | 2 | 0 |

全部场景双变体完成、审批数=0（dry_run）。报告：`reports/evals/ops_dual_variant_*.jsonl`（Supporting；正式结论 M5）。

## 4. 关键实现决策与发现（真实运行驱动）

1. **resume 节点重放问题**：LangGraph resume 时从 checkpoint **从头重放节点**——interrupt 前副作用重复执行（事件/步骤/审批重复）。修复：pre-interrupt 段幂等化（step fetch-or-create、事件仅首趟、审批登记判重）。实测事件对称、步骤单条。
2. **场景隔离**：Simulator 原按 service 取首个场景 → payment 服务的查询总是命中 db-pool 场景数据（timeout 场景误 replan）。修复：工具参数带 alert_type，按 (service, alert_type) 精确解析。实测 payment-timeout replan 1→0、db-pool 保持 1。
3. **step_results 累积**：plain 字段每步替换 → react decider 永远看不到已执行工具（打到 12 步上限）。修复：`state["step_results"] + [new]`。实测 react 3~4 步完成。
4. **validate 路由**：validate 失败曾直连 executor（无效计划被 dry-run 执行完）。修复：validate 后条件边（重试 ≤2 → failed）。实测 G-04 路径。
5. **MCP 2.0 细节**：Tool 属性 `input_schema`（snake_case）；注册期 session 关闭问题 → 每次调用按需重连（本地 server 廉价健壮）。
6. **图状态 status 字段承载路由标签**：任务真实状态以业务库为准（G6），测试/查询统一走 Repository。

## 5. 残留事项（无 blocker）

- LLM 角色（Planner/Evaluator/Replanner/Reporter 真实模型）未调用（无 key）——Stub 全部明示且随输入变化；真实角色需 key 后补验（M5 对照）。
- 根因 Top-N 评分（report.root_cause vs ground_truth 匹配）依赖真实模型根因输出；Stub 报告标注为"由证据推断"。
- outbox 落库路径已建（send_notification 非 dry-run 时由 executor 写入，当前审批流尚未覆盖——写工具验收聚焦 restart_service）。
- 事件断连取消机制沿用 M0-V6 验证形态（M4 Playwright 端到端覆盖）。

## 6. 门禁结论

| 门禁 | 结果 |
|---|---|
| 76 项测试（M3 新增 13：unit 5 + graph 4 + integration 4 + M1/M2 回归 63） | ✅ 全部通过 |
| ruff check / format / mypy（76 files） | ✅ 全绿 |
| 双变体对照 6 场景可复现 | ✅ JSONL 输出 |
| 无硬编码 | ✅ Stub 全部明示、证据驱动、随输入变化 |

**批准后进入 Milestone 4（Frontend / E2E）**：React+TS+Vite + Tailwind + shadcn/ui + TanStack Query 三个页面（智能对话/知识库/运维中心 + 轨迹抽屉）、Playwright E2E（AC-01/10）、SSE Fetch/EventSource 前端消费（M0-V6 结论落地）。
