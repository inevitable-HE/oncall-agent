# ADR-015: 持久化架构——业务数据库与 checkpoint 隔离

Status: accepted (2026-08-08)

业务状态（会话、运维任务、文档、审批、证据等）必须经 Repository 层持久化到业务数据库，作为权威状态源；P0 使用 SQLAlchemy 2.x async + Alembic + SQLite，Production/P1 profile 可切换 PostgreSQL。LangGraph checkpoint 不是业务数据库，不承担业务查询与恢复来源。

Checkpoint 后端按 profile 选择：单元测试用 InMemorySaver；P0 用 AsyncSqliteSaver；生产 profile 用 AsyncPostgresSaver。业务数据库与 checkpoint 在职责与物理配置上相互隔离（独立 DSN/文件），审批后恢复图执行以 `thread_id`（session_id / task_id）为线索。

理由：把 checkpoint 当作业务库会导致查询模型脆弱、审批与领域表脱节、切换 PostgreSQL 时迁移困难。

被否方案：
- checkpoint 作为唯一存储：技术设计 §13.2 已排除；
- checkpoint 与业务库共用一个 SQLite 文件：职责耦合，图执行状态与业务状态相互污染。
