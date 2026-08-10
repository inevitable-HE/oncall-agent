# Milestone 4 — Frontend / E2E 展示层报告

> 状态：**完成（2026-08-11，M4 Plan 已批准）**
> 依据：`docs/milestones/m4-frontend-plan.md`、冻结决策 Q6、M0-V6（SSE 前端约束）
> 实现约束：reducer 基于稳定字段合并；轻量状态（React Query + local reducer）

## 1. 交付内容（§8 六步全落地）

| 步骤 | 交付 | 证据 |
|---|---|---|
| 脚手架 | apps/web（vite+ts+tailwind v4+shadcn 风格组件+router+api client+代理） | `npm run build`（89KB gzip） |
| 聊天页 | useChatStream（Fetch 流式）+ chatReducer（稳定 id 合并）+ 完整事件展示（metadata/tool_start/tool_result/token/citation/done/error） | vitest 5/5 + E2E E-02/03 |
| 知识库页 | 上传/列表/版本详情（superseded 标注）/检索调试（debug 阶段候选） | E2E E-01 |
| 运维页 | 告警表单 + EventSource 时间线（event_id 合并 + Last-Event-ID 重连）+ 审批按钮 + 结构化报告 + 证据面板 | E2E E-04/05 |
| E2E + 打包 | Playwright 6/6；Dockerfile（api/web）+ nginx（SSE 关缓冲）+ docker-compose | `6 passed` |
| 门禁 | 后端 76 测试 + mypy + ruff；前端 tsc + vitest + build | 全绿 |

## 2. 验收标准结果

| 标准 | 结果 |
|---|---|
| AC-01 一键启动 | ✅ docker-compose.yml（api+web）；本机无 Docker，compose 未实跑（与 Standalone 同因，如实标注） |
| AC-10 演示路径 | ✅ E2E E-01~06 覆盖：知识库上传、对话 SSE 流（token/工具/引用）、运维 Plan→Execute→Evidence→Approval→Resume→Report |
| M4-重点2 SSE 完整消费 | ✅ 七类事件全渲染（E-02 断言 tool_start/tool_result/token/引用；error 横幅 + 重试） |
| M4-重点3 运维轨迹 | ✅ 时间线按事件顺序：plan_created→step→replan→approval_required→审批→report 七字段→done（E-05 断言） |
| 实现约束1 稳定字段合并 | ✅ chatReducer 按 event id 插入去重、乱序 token 组装正确（vitest 专项）；ops reducer 按 event_id 去重（Last-Event-ID 重连合并） |
| 实现约束2 轻量状态 | ✅ 仅 React Query + useReducer，无 Redux/Zustand |

## 3. 关键实现发现（真实运行驱动）

1. **sse-starlette 行尾 `\r\n`**：Fetch 解析器按 `\n` 切行后 `startsWith("event:")` 失配 → 事件全丢。修复：逐行 `replace(/\r$/, "")`。
2. **EventSource 命名事件**：后端发 `event: plan_created` 等命名事件，`onmessage` 只收匿名事件 → 运维时间线空白。修复：按九类事件名 `addEventListener`。
3. **ChatPage 过时闭包**：`await send()` 后读 `state.answer` 是旧值 → 最终回答永不落气泡。修复：effect 在 status=done 时追加（react 官方模式）。
4. **G4 citation 契约缺口（后端修复）**：M2 对话图从未把知识工具引用写入 `state.citations` → citation 事件恒为空。M4 修复（execute_tools 累积 citations），后端测试 76 全绿回归。
5. **Milvus Lite 跨进程 released**：多后端进程共享 Lite 文件 → collection released。修复：E2E 独立环境（DB/Milvus/checkpoint 隔离 + 每次全新启动 + beforeAll 重播种子）。
6. **`MILVUS_URI` 环境冲突再确认**：与 pymilvus 自身 Config 冲突 → 增加 `ONCALL_MILVUS_URI` 别名（Settings validation_alias），正式解决 M1 记录的隐患。

## 4. 门禁结论

| 门禁 | 结果 |
|---|---|
| 后端 pytest 76 + mypy（76 files）+ ruff | ✅ 全绿（含 M4 后端契约修复回归） |
| 前端 tsc / vitest（reducer 5 用例）/ vite build | ✅ 全绿 |
| Playwright E2E 6/6（E-01~06） | ✅ 确定性（每次全新环境） |
| 无硬编码 | ✅ 前端为纯展示层；Stub 回答随输入变化（E-03 明示） |

## 5. 残留事项（无 blocker）

- Docker compose 未实跑（本机无 Docker）——镜像与 nginx SSE 配置按 AC-01 编写，待有 Docker 环境验证。
- E-03 的"证据不足"语义由真实 LLM 判定（Stub 回答不判定语义）——M5 真实模型后补。
- 会话历史服务端持久化 UI 未做（后端无此 API，范围约束）。

**批准后进入 Milestone 5（Hardening）**：CI（GitHub Actions 或本地脚本）、完整评测报告（30+ RAG 集 + 真实模型对照 + Prompt V1/V2 + 记忆对照 + 双变体）、错误码收尾、日志脱敏核查、演示脚本与面试材料（AC-09/11/12/13）。
