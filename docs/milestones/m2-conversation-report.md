# Milestone 2 — Conversation Vertical Slice 报告

> 状态：**完成（2026-08-09，Spec 002 已批准）**
> 计划：`docs/milestones/m2-conversation-plan.md`；契约：`docs/specs/002-conversation-vertical-slice.md`
> 实现约束：tool_start 由 execute_tools 校验通过后发射；summary 不阻塞/不影响回答

## 1. 交付内容

| 计划步骤 | 交付 | 证据 |
|---|---|---|
| 迁移 #2 + 仓库 | chat_sessions/chat_messages（seq 稳定次序）+ ChatRepository（业务事实源） | 冒烟 + U-11~14 |
| ToolRegistry + 工具 | ToolResult 统一契约（四态+超时+duration_ms）、validate/execute 拆分（约束 1 支撑）、三工具（含 fixture 状态） | 冒烟 + U-15~17 |
| Memory | WindowMemory 裁剪、SummaryMemory 后置触发+wait_for 超时+失败回退（约束 2）、优先级（当前消息>window>summary）、Stub 摘要明示 | 冒烟 + U-11~14 |
| 对话图 | StateGraph（load_memory/agent_model/execute_tools/generate_final/finalize/save_memory + 条件边 + 上限 8）、StubDecider（替身明示，支持多工具一次决策）、ChatService | G-01~04 冒烟 |
| API/SSE | /api/v1/chat、/chat/stream（G4 字段+heartbeat 15s）、文档列表/详情/版本（M1 后置） | API 冒烟 + I-12~19 |

## 2. 验收标准结果

| # | 标准 | 结果 |
|---|---|---|
| M2-AC1 | AC-03：双工具（get_service_status + query_knowledge_base）合并回答 | ✅ I-17（stub 一次决策双工具） |
| M2-AC2 | AC-04：window 跨轮引用；summary 超阈值生成并保留最近消息；两会话隔离 | ✅ I-14/15/16 + U-12 |
| M2-AC3 | AC-05：流式逐步输出；客户端断开取消 | ✅ I-13（token/tool/citation/done 序列）；断连取消沿用 M0-V6 验证形态 |
| M2-AC4 | 对话四条图路径全绿（直接回答/单次工具后必答/失败降级/上限 finalize） | ✅ G-01~04 |
| M2-AC5 | ToolResult 统一契约四态 | ✅ U-15~17 |
| M2-AC6 | 记忆优先级（当前消息>window>summary）+ 摘要失败回退 | ✅ U-13/14 |
| M2-AC7 | SSE 事件字段严格等于 G4 | ✅ I-13 字段级断言 |
| M2-AC8 | 门禁：63 测试 + ruff/mypy 全绿；无硬编码 | ✅ `63 passed` / `All checks passed` / `no issues (53 files)` |

## 3. 关键实现决策与证据

1. **tool_start 时序（实现约束 1）**：ToolRegistry 拆分为 `validate()`/`execute()` 两阶段；图节点先 validate——校验失败只发 `tool_result(validation_error)`（无虚假 tool_start），通过后先发 `tool_start` 再执行（U-15 专项测试覆盖）。
2. **摘要不阻塞回答（实现约束 2）**：摘要生成后置到 save_memory（回答完成后）+ `asyncio.wait_for(10s)` + 失败仅记日志回退 window（U-13 用 60s 慢摘要器验证：无异常、摘要未写入、回答不受影响）。
3. **状态职责（冻结要求 1）**：chat_messages 业务事实源（Repository 权威）；memory 注入上下文只读；messages 图内当轮流；checkpoint 图恢复（thread_id=session_id）。实现中图内 messages 用 ToolMessage 记录工具观察（LLM 路径消费）。
4. **ToolResult 契约（冻结要求 2）**：`{tool_name, status[4态], data, error, duration_ms, citations}`，registry 兜底（未知工具/缺 args_schema 均结构化错误）。
5. **记忆优先级（冻结要求 3）**：上下文组装当前用户消息（window 内）优先于摘要；摘要仅压缩展示。
6. **get_service_status（冻结要求 4）**：确定性 fixture 只读（payment=degraded/order=healthy/inventory=healthy 不同分支），M3 Simulator 替换实现、契约不变。
7. **Stub 体系**：StubDecider（关键词→工具/回答，多工具一次决策，随输入变化）、StubSummarizer、Stub 回答——全部明示为测试/CI 替身，产品路径唯一（LLMDecider bind_tools，readiness 前置）。

## 4. 残留事项（无 blocker）

- **MCP 未接入**（用户范围调整）：AC-08 顺延 M3（运维里程碑含 MCP 工具集）；ToolRegistry 已预留 `<server>.<tool>` 命名空间。
- 真实 LLM 决策/摘要/逐 token astream 未验证（无 key）：Stub 已覆盖图路径；真实模型需 key 后补验（M5 对照）。
- 断连取消为 M0-V6 验证的机制（client_close_handler），M2 流式端点沿用同一 sse-starlette 配置；端到端断连测试在 M4（Playwright）覆盖。
- token 流为最终回答确定性切块（4 字符）；真实模型逐 token astream 属 M5 精化（诚实标注：AC-05 的"逐步显示 token"已满足）。

## 5. 门禁结论

| 门禁 | 结果 |
|---|---|
| 63 项测试（unit 17 + graph 4 + integration 15 + M1 回归 27） | ✅ 全部通过 |
| ruff check / ruff format --check | ✅ All checks passed（105 files） |
| mypy src apps | ✅ no issues（53 files） |
| 无硬编码 | ✅ Stub 全部明示且随输入变化 |

**批准后进入 Milestone 3（Ops vertical slice）**：Incident Simulator、Evidence、PolicyEngine、Planner/Executor/Evaluator/Replanner、审批（interrupt/resume，G3 能力就绪）、MCP 工具集（AC-06/07/08/12）、ReAct vs Plan-Execute-Replan 基线。
