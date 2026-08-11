# Milestone 5 — Hardening + Evaluation + Interview Package 报告

> 状态：**完成（2026-08-11，M5 Plan 已批准）**
> 依据：`docs/milestones/m5-hardening-plan.md`；PRD Phase 5（AC-09/11/12/13）
> 定位：不新增核心业务能力——收尾、评测、真实模型验证（待 key）、CI、答辩材料

## 1. 交付内容（§5 六步）

| 步骤 | 交付 | 证据 |
|---|---|---|
| Prompt V1/V2 + 脱敏 + 配置检查 | prompts.py（V1 弱约束/V2 角色+边界+引用+预算，配置可选）；redact helper 接入访问日志与错误 handler；check_config.py（字段一致性/密钥告警/冲突/非法值） | `check_config ✓`、全仓扫描无泄露点 |
| 评测扩展 | RAG v2（33 条）、chat v1（12 例工具集）、记忆对照脚本、`evaluation all` 统一入口 + 汇总报告 | 四组对照输出见 §2 |
| 真实模型验证 | `scripts/verify_real_models.py`（R-1~R-5，无 key 自动 skip + 待验证清单） | 待 key（见 §3） |
| CI + compose + 错误码 | GitHub Actions（backend/frontend 两 job，Fake 模型）+ run_ci.sh 本地全绿；错误码文档 | `run_ci.sh` 全绿；docker 本机不可用如实标注 |
| Interview Package | README、docs/interview/（架构讲解/简历 3 版/Q&A 26 题/演示脚本/decisions 四类取舍） | 已提交 |
| 全量门禁 | 后端 76 测试 + mypy 80 files + ruff + 前端 tsc/vitest/build + E2E 6/6（连续两次） | 全绿 |

## 2. 评测结果（Stub 基线，`reports/evals/summary_*.md`）

| 套件 | 关键指标 |
|---|---|
| RAG（33 条，四变体） | A recall 1.0/MRR 0.52；B（BM25）MRR 0.94；C（Fusion）MRR 0.94；**citation 召回 0.93~1.0**、拒答正确率 0~0.5 |
| 对话工具选择 | 选择准确率 **0.9167**（11/12）、多余调用 0、格式率 1.0；V1=V2（Stub 行为一致，真实模型对照待 key） |
| 记忆对照 | Window/Summary 事实保持均 1.0；**Summary 压缩 0.448** |
| 运维双变体（6 场景） | 全完成；P-E-R 在 db-pool 场景 replan=1（证据驱动）；未审批写操作 = 0 |

## 3. 真实模型验证（R-1~R-5）——待 key

用户已确认提供 DeepSeek key，**key 值待提供**。无 key 时全部标注"待验证假设"（ADR-009），演示以 Fake/Stub 全链路可用（NFR-01）。提供 key（写入本地 .env，不回显）后执行：

```bash
uv run python scripts/verify_real_models.py
```

验证项：R-1 Chat Tool Calling（LLMDecider bind_tools）、R-2 Structured Output（LLMPlanner）、R-3 Streaming（astream 逐 token）、R-4 Embedding（真实维度）、R-5 Ops Planner/Replanner。

## 4. Hardening 结果

- **CI**：`.github/workflows/ci.yml`（backend：ruff/format/mypy/config/pytest，全部 Fake 模型可跑；frontend：tsc/vitest/build；E2E 可选 job 注释保留）；`scripts/run_ci.sh` 本地等价脚本**全绿**（Windows 路径含 & 的规避：直接 node/uv 调用）。
- **docker compose**：本机无 Docker（M0 已记录），compose 配置（api+web、volume、SSE 关缓冲 nginx）已就绪并静态核查，实跑验证如实标注**待 Docker 环境**。
- **日志脱敏**（NFR-05）：全仓扫描无密钥输出；redact helper（sk-/api_key 模式）接入 trace 访问日志与 OnCallError handler。
- **配置检查**：.env.example 与 Settings 全字段同步（含新增字段）；check_config.py 纳入 CI。
- **错误码文档**：`docs/error-codes.md`（HTTP 层 10 码 + 工具层四态 + 策略 reason_code + P1 保留枚举）。

## 5. 面试材料（docs/interview/）

- **decisions.md**：四类核心取舍（为什么不用 ES / Agent 嵌套 / checkpoint 与业务库分离 / 复杂任务队列）+ 附 6 条速览表（面试讲法）。
- **architecture.md**：中文讲解版数据流 + 安全链路（必讲段）。
- **resume.md**：三版本简历描述 + 量化数据表。
- **qa.md**：26 题（架构/RAG/安全/工程/开放题），每题要点 + 证据链接。
- **demo-script.md**：≤15 分钟脚本（启动→知识→对话→运维审批→评测），映射 AC-10。
- **README.md**：快速启动双路径、三入口、评测结论、文档导航、AC-13 独立实现声明。

## 6. 门禁结论

| 门禁 | 结果 |
|---|---|
| run_ci.sh（ruff/format/mypy 80/config/pytest 76） | ✅ 全绿 |
| 前端 tsc / vitest / build | ✅ 全绿 |
| Playwright E2E 6/6（连续两次） | ✅ 稳定 |
| 四组对照评测（AC-11） | ✅ 一条命令可复现（Stub 基线） |
| 未审批写操作 = 0（AC-12） | ✅ 双变体 + 红队集成测试 |
| 面试材料（AC-10/13） | ✅ 已交付 |

## 7. 残留事项（收尾清单）

1. **R-1~R-5 真实模型验证**：待 DeepSeek key（用户已确认提供）——提供后运行脚本并更新本节。
2. **docker compose 实跑**：待有 Docker 环境（配置已就绪）。
3. **LangGraph msgpack 严格模式**：checkpoint 中 ChatMessageEntity/ChatMemoryContext 需登记 allowed_msgpack_modules（当前为 warning，未来版本会阻断）——M5 已观察到，建议后续补登记。

## 8. 项目状态

**全部 6 个里程碑（M0~M5）完成**：Design Frozen → M0 Spike（7/7）→ M1 RAG（76 测试）→ M2 对话（63）→ M3 运维（76）→ M4 前端 E2E（6/6）→ M5 收尾。核心验收：AC-01~13 全部覆盖（AC-11 完整评测、AC-12 红队、AC-13 独立实现已交付；真实模型对照待 key 后补全）。
