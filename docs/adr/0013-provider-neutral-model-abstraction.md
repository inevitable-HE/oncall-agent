# ADR-013: Provider-Neutral Model Abstraction（模型抽象与厂商解耦）

Status: accepted (2026-08-08)

业务层与 Agent 层只依赖模型抽象协议（ChatModel / Embedding / Reranker 三类），由 `ModelFactory` 按运行时配置组装实现；默认走 OpenAI-compatible 协议，兼容 Qwen / DeepSeek / 豆包等供应商。具体模型名称（如 deepseek-chat、Qwen3-Embedding 系列）属于 runtime config，不进入代码或设计决策；CI/测试使用 Fake ChatModel / Fake Embeddings。

理由：厂商绑定会让评测基线（ADR-009）失去跨模型可比性，并使演示环境被单一 API key 可用性绑架；统一协议使"同一数据集、不同模型"的对照成为配置级操作。

被否方案：
- 直接使用各厂商 SDK：双实现成本、锁定；
- 仅抽象 ChatModel、Embedding/Reranker 直连：三者同等影响评测与演示，需同等解耦。

注：ADR-001~012 定义于 `oncall_agent_technical_design_v1.1.md` §2，本文档延续其编号。
