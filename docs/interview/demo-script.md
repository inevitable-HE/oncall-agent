# 演示脚本（≤15 分钟，AC-10）

## 准备（2 分钟）

```bash
uv run alembic upgrade head
uv run uvicorn apps.api.main:app --port 8000          # 终端 1
cd apps/web && npm run dev                            # 终端 2（或 docker compose up --build）
```

## 1. 知识库上传与版本（2 分钟）

1. 打开 http://localhost:5173/knowledge，上传 `data/knowledge/payment-service-runbook-v2.md`
2. 展示：状态 ready + chunk 数；列表出现；点击文档 → 版本区（上传 v1 后 force 重建 v2 → superseded 标注——若已演示过则直接展示现有版本）
3. 检索调试：输入"数据库连接池耗尽怎么处理"→ 阶段候选（bm25/fusion 分数）

## 2. 对话：RAG 引用 + 工具调用 + SSE（3 分钟）

1. `/chat` 发送"支付服务的处理手册"
2. 观察：token 流式出现 → 工具时间线（query_knowledge_base）→ 引用列表（文件名/页码）
3. 发送"订单服务当前状态以及相关处理手册"→ 一次决策双工具（状态 + 知识库）
4. 发送"1 加上 2 乘以 3"→ calculate 工具

## 3. 运维：Plan → Execute → Evidence → Approval → Report（4 分钟）

1. `/ops` 创建 dry_run=true 任务（payment-service / high_error_rate）
2. 观察事件时间线：plan_created → 步骤（指标/日志/依赖）→ **replan**（证据驱动）→ report 七字段 → done
3. 创建 dry_run=false 任务 → approval_required → 点"审批执行" → 恢复 → completed + 报告
4. 强调：报告 root_cause/evidence_ids 来自证据（非编造）

## 4. 评测结论（2 分钟）

```bash
uv run python -m oncall_agent.evaluation all
```

展示 `reports/evals/summary_*.md`：RAG 四变体 / 工具选择 / 记忆对照 / 运维双变体。

## 5. 收尾（1 分钟）

- 强调三个亮点（评测驱动中文 BM25、真实 checkpoint 审批、确定性安全边界）
- 指引材料：`docs/interview/decisions.md` / `qa.md` / `resume.md`

**要点**：演示前确保数据已上传（E2E setup 同款种子）；故障演示用 payment-service 场景最完整（含 replan + 审批双亮点）。
