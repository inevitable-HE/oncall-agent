"""Pydantic Settings 配置（按设计 §6 前缀分组命名，密钥仅从环境变量读取）。"""

from __future__ import annotations

from functools import lru_cache

from pydantic import AliasChoices, Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env", env_file_encoding="utf-8", extra="ignore"
    )

    # APP_*
    app_env: str = "dev"
    app_log_level: str = "INFO"

    # LLM_*（Provider-neutral，ADR-013；模型名是 runtime config）
    llm_provider: str = "fake"  # fake | openai_compatible
    llm_model: str = ""
    llm_base_url: str | None = None
    llm_api_key: str | None = None
    llm_temperature: float = 0.1

    # EMBEDDING_*
    embedding_provider: str = "fake"  # fake | openai_compatible
    embedding_model: str = ""
    embedding_base_url: str | None = None
    embedding_api_key: str | None = None
    embedding_dim: int = 1024

    # RERANKER_*（默认关闭 = 消融变体 C）
    reranker_enabled: bool = False
    reranker_provider: str = "fake"  # fake | remote
    reranker_model: str = ""
    reranker_base_url: str | None = None
    reranker_api_key: str | None = None

    # MILVUS_*
    # ONCALL_MILVUS_URI 别名：避免与 pymilvus 自身的 MILVUS_URI 环境变量冲突（M1 已记录）
    milvus_uri: str = Field(
        default="./data/milvus_lite.db",
        validation_alias=AliasChoices("MILVUS_URI", "ONCALL_MILVUS_URI"),
    )
    milvus_collection: str = "oncall_chunks"

    # DATABASE_*
    database_url: str = "sqlite+aiosqlite:///./data/oncall.db"

    # RAG_*
    rag_dense_top_k: int = 20
    rag_sparse_top_k: int = 20
    rag_rerank_top_n: int = 6
    rag_max_context_tokens: int = 6000

    # SPLIT_*（G8：token 近似在配置中声明）
    split_strategy: str = "recursive"  # recursive | structure
    split_chunk_tokens: int = 1000
    split_overlap_tokens: int = 150
    split_chars_per_token: int = 4

    # MEMORY_*（FR-CHAT-02/03）
    memory_mode: str = "summary"  # window | summary（新会话默认）
    memory_window_messages: int = 12
    memory_window_tokens: int = 4000
    memory_summary_trigger_tokens: int = 6000

    # AGENT_*
    agent_max_tool_calls: int = 8
    chat_prompt_version: str = "v2"  # v1 | v2（FR-CHAT-04 对照）

    # OPS_*（FR-OPS-03）
    ops_max_steps: int = 12
    ops_max_replans: int = 3
    ops_dry_run: bool = True

    # CHECKPOINT_*（ADR-015：与业务库物理隔离）
    checkpoint_path: str = "./data/checkpoint.db"
    checkpoint_url: str = "sqlite+aiosqlite:///./data/checkpoint.db"

    # MCP_*（FR-MCP-01）
    mcp_server_command: str = ""
    mcp_server_args: list[str] = ["-m", "oncall_agent.mcp.server_entry"]
    ops_tool_timeout_seconds: int = 30

    # DOCUMENT_*
    document_max_size_mb: int = 20
    upload_dir: str = "./data/uploads"

    # KB_*（G1：P0 单一默认知识库）
    kb_default: str = "kb_default"

    # EVAL_*
    eval_dataset_version: str = "v1"
    eval_output_dir: str = "./reports/evals"

    # SECURITY_*
    security_default_policy: str = "deny"


@lru_cache
def get_settings() -> Settings:
    return Settings()
