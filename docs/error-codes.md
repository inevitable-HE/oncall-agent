# 错误码文档（设计 §17 稳定枚举）

统一响应 envelope：`{"error": {"code", "message", "trace_id"}}`（G8）。

## 当前实现使用的错误码（M1~M5 实测覆盖）

| code | HTTP | 场景 | 来源 |
|---|---|---|---|
| DOCUMENT_UNSUPPORTED | 415 | 文件类型/魔数不符 | shared/errors.py |
| DOCUMENT_TOO_LARGE | 413 | 超过大小限制 | shared/errors.py |
| DOCUMENT_PARSE_FAILED | 422 | 空/加密/损坏、KB 非法 | shared/errors.py |
| DOCUMENT_NOT_FOUND | 404 | 文档/任务不存在 | shared/errors.py |
| VECTORSTORE_UNAVAILABLE | 503 | Milvus 不可用/检索失败 | shared/errors.py |
| RETRIEVAL_FAILED | 502 | 检索阶段异常 | shared/errors.py（预留） |
| EMBEDDING_FAILED | 502 | Embedding 调用失败 | shared/errors.py |
| MODEL_UNAVAILABLE | 503 | 模型配置缺失/调用失败 | shared/errors.py |
| VALIDATION_ERROR | 422 | 请求参数校验失败 | FastAPI RequestValidationError |
| INTERNAL_ERROR | 500 | 未处理异常兜底 | main.py handler |

## 工具层结构化错误（ToolResult.status，不属 HTTP envelope）

- `validation_error`（含 TOOL_NOT_FOUND）
- `error`（工具内部错误）
- `timeout`（TOOL_TIMEOUT，超时守卫）
- `success`

## 图/策略层 reason_code（PolicyEngine / Evaluator）

- DENY_UNKNOWN_TOOL / DENY_SERVICE_NOT_ALLOWED / DENY_DEFAULT
- ALLOWED_READ / DRY_RUN / APPROVAL_REQUIRED
- EVIDENCE_DB_POOL_CRITICAL / ALL_STEPS_DONE / LIMIT_REACHED / STEPS_REMAIN

## 未使用的设计枚举（保留，P1+ 扩展）

MODEL_RATE_LIMITED、TOOL_NOT_FOUND、TOOL_TIMEOUT（工具层已有）、AGENT_STEP_LIMIT、PLAN_INVALID、MCP_UNAVAILABLE（工具层归一为 error 消息）、TASK_NOT_FOUND（复用 DOCUMENT_NOT_FOUND 语义）。
