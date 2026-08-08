# ADR-016: 文档版本模型——document_id 稳定、版本承载内容

Status: accepted (2026-08-08)

同一业务文档（`document_id`）的多次入库表示为文档版本（`document_version`），而不是新 document_id。分片与向量绑定 `version_id`；新版本入库生成新版本，旧版本保留但状态变为 `superseded`；回答时的引用必须绑定当前 `ready` 版本。删除与版本 diff UI 属 P1。

理由：document_id 稳定使引用、审计和幂等键跨版本可追溯；旧版本保留为 superseded 支持"过期文档不得作为有效引用"（FR-RAG-08）的确定性校验，同时避免级联删除的不可逆性。

被否方案：
- 每次上传即新 document_id、旧分片级联失效（审查初稿）：document_id 失去业务实体语义，引用与审计跨版本断裂。
