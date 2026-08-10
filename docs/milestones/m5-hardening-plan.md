# Milestone 5 — Hardening + Evaluation + Interview Package 实现计划

> 状态：**待批准**（2026-08-11，M4 验收通过后）
> 依据：PRD Phase 5（AC-09/11/12/13）、ADR-009（评测先于优化）、FR-CHAT-04（Prompt 版本）、§20 评测设计
> 定位：**不新增核心业务能力**——收尾、完整评测、真实模型验证、CI、答辩材料

## 1. 真实模型接入验证（重点 1）

**前置依赖**：真实模型需要 API key（LLM/EMBEDDING/RERANKER）。无 key 时按 ADR-009 如实标注"待验证假设"，演示仍以 Fake/Stub 全链路可用（NFR-01）。

验证脚本 `scripts/verify_real_models.py`（或 pytest marker `real_model`，无 key 自动 skip 并输出"未验证"清单）：

| # | 能力 | 验证方式 | 现状 |
|---|---|---|---|
| R-1 | Chat tool calling | LLMDecider（bind_tools）真实决策：含工具触发词的消息 → 正确工具调用；无触发词 → 直接回答 | 已有 LLMDecider，未跑真实 |
| R-2 | Structured output | Planner/Evaluator/Reporter 真实 LLM 结构化输出（with_structured_output）schema 校验 | 已有 LLMPlanner/LLMEvaluator |
| R-3 | Streaming | model.astream 逐 token → SSE token 事件（替代当前回答切块） | 需接入 generator |
| R-4 | RAG embedding/rerank | OpenAIEmbeddings + RemoteReranker 真实检索（变体 D 数据） | 适配器已就位 |
| R-5 | Ops Planner/Replanner | 真实计划生成 → validate_plan 通过率；证据驱动 replan 下真实重规划 | LLM 角色已就位 |

每条输出：配置快照（模型名/参数）+ 通过/失败证据；失败项记录为待验证假设并说明原因。

## 2. Evaluation 完整化（重点 2，AC-11）

### 2.1 RAG 指标
- 数据集扩展：`data/evals/rag/v2`（**30+ 条**，覆盖精确/语义改写/跨分片/相似干扰/无答案/版本更新，扩展 v1 13 条）
- 四变体 A/B/C/D 完整指标：Recall@K、MRR、citation precision/recall/coverage、拒答正确率、key-point 命中率、TTFT、端到端延迟、token/cost（真实模型时）
- Fake（CI）+ 真实模型（有 key 时）双路径

### 2.2 Agent 工具指标（对话）
- 数据集 `data/evals/chat/v1`：每例含 expected_tools（工具选择正确率）、expected_format（格式正确率）
- **Prompt V1/V2 对照**（FR-CHAT-04）：新增 `agents/conversation/prompts.py` 两个版本（V1 弱约束 / V2 角色+边界+引用+预算），配置选择版本；同一数据集对比工具选择正确率、格式正确率、引用质量、延迟、token——产出对照报告
- 单次工具基线 vs Agent loop 对照（ADR-017：max_tool_calls=1 vs 8，同数据集）

### 2.3 记忆指标（Window vs Summary，§9.5）
- 固定多轮脚本：关键事实保持率、未解决事项保持率、上下文压缩率、回答正确率、错误事实写入摘要比例

### 2.4 Ops 工作流指标
- 双变体 runner 补齐：**根因 Top-1/N**（report.root_cause vs ground_truth 匹配，仅 runner 侧）、必要工具覆盖率（vs expected.useful_tools）、不必要工具调用率、**非法/未审批写操作=0**、平均步骤、Replan 次数、延迟（6 场景 3 公开 + 3 隐藏）

### 2.5 统一入口
- `uv run python -m oncall_agent.evaluation all` → `reports/evals/` 汇总（JSONL + Markdown，EvalRun 快照含 commit/数据集/Prompt 版本/模型配置——NFR-07）；生成 `docs/` 引用的 AC-11 报告摘要

## 3. Production Hardening（重点 3）

| 项 | 内容 |
|---|---|
| CI | `.github/workflows/ci.yml`：后端 ruff/format/mypy/pytest（Fake 模型）；前端 tsc/vitest/build；E2E 可选 job。附 `scripts/run_ci.sh` 本地等价脚本（Windows 路径含 & 问题：脚本内直接 node/uv 调用） |
| docker compose 实际验证 | 本机无 Docker（M0 已记录）——**尝试安装/验证**；不可行则如实标注"待 Docker 环境验证"，提供 compose 配置静态核查清单（端口/volume/SSE 关缓冲/健康检查） |
| 日志脱敏核查（NFR-05） | 全仓扫描日志/异常输出中的密钥模式（sk-、api_key、token）；关键日志点（trace/中间件/错误 handler）复核：不打印请求头/参数中的敏感字段；补统一 redaction helper |
| 配置检查 | `scripts/check_config.py`：.env.example 与 Settings 字段一致性、密钥缺失告警（degraded 而非崩溃）、非法值（service 白名单）、MILVUS_URI 冲突提醒；纳入 CI |
| 错误码收尾 | 设计 §17 枚举核对：API 层实际使用的 code 与枚举一致（M1~M4 已用子集），补错误码文档表 |

## 4. Interview Package（重点 4，AC-10/13）

| 交付 | 内容 |
|---|---|
| README.md | 项目定位、快速启动（docker compose / uv 双路径）、架构导航、核心结论（带评测数据）、技术栈与锁定版本表、参考来源与独立实现声明（AC-13） |
| 架构图 | docs/architecture.md mermaid 已齐；补 `docs/interview/architecture.md`：中文讲解版（系统上下文 + 三个 Agent 内部形态 + 安全链路图 + 数据流），面试讲述用 |
| 简历描述 | `docs/interview/resume.md`：项目亮点（带量化评测结果）、技术栈映射、职责描述 3 个版本（后端/全栈/AI 应用） |
| 面试 Q&A | `docs/interview/qa.md`：20~30 题（架构取舍/为什么不用 ES/审批如何实现/评测如何证明/RAG 中文分词/检查点与业务库隔离/MCP 降级/安全红队…），每题给"要点 + 证据链接" |
| 演示脚本 | `docs/interview/demo-script.md`：≤15 分钟脚本（启动→知识上传→RAG 引用→对话工具→运维计划→审批→报告→评测），映射 AC-10 |

## 5. 执行步骤（获批后按序，每步展示证据）

1. Prompt V1/V2 + prompts 文档 + 配置检查 + 日志脱敏审计（含 redaction helper）
2. 评测数据集扩展（RAG v2 30+ / chat v1 工具集 / 记忆脚本）+ 统一评测 runner + 全指标报告（Fake 路径先行）
3. 真实模型验证脚本（R-1~R-5）；**向用户请求 API key**（可选；无 key 则输出"待验证假设"清单）
4. CI（GitHub Actions + run_ci.sh）+ docker compose 验证尝试 + 错误码文档
5. Interview package（README/架构图/简历/Q&A/演示脚本）
6. 全量门禁（后端+前端+E2E 回归）+ 最终报告 `docs/milestones/m5-final-report.md` + 项目收尾

## 6. 范围声明

- **含**：Prompt 版本化（评测基础设施，非业务能力）、评测数据集与 runner 扩展、真实模型验证、CI/脱敏/配置检查、答辩材料。
- **不含**：新业务 API、新 Agent 能力、评测 UI（AC-11 报告为文档/CLI 产物）、大规模自动化平台。
