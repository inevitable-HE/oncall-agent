"""ModelFactory：Provider-neutral 模型抽象（ADR-013，V1 验证结论）。

- ChatModel / Embedding 走 langchain 协议；Reranker 为本项目协议（rag/rerankers.py）
- 无 key 时一律 Fake；readiness 前置拦截，构造即校验
"""

from __future__ import annotations

from langchain_core.embeddings import Embeddings, FakeEmbeddings
from langchain_core.language_models import BaseChatModel
from langchain_core.language_models.fake_chat_models import FakeMessagesListChatModel
from langchain_core.messages import AIMessage
from langchain_openai import ChatOpenAI, OpenAIEmbeddings

from oncall_agent.config import Settings


class ModelFactory:
    def __init__(self, settings: Settings) -> None:
        self._settings = settings

    # ---- ChatModel ----
    def build_chat_model(self) -> BaseChatModel:
        s = self._settings
        if s.llm_provider == "fake":
            return FakeMessagesListChatModel(
                responses=[
                    AIMessage(content="{}")
                ]  # 生成器不直接消费该模型，见 generation.py
            )
        if s.llm_provider == "openai_compatible":
            ok, reason = self.chat_readiness()
            if not ok:
                raise ValueError(reason)
            # V1 验证：langchain-openai 1.x 实际字段名为 model_name/openai_api_base/openai_api_key
            return ChatOpenAI(  # type: ignore[call-arg]
                model_name=s.llm_model,
                openai_api_base=s.llm_base_url,
                openai_api_key=s.llm_api_key,
                temperature=s.llm_temperature,
            )
        raise ValueError(f"不支持的 llm_provider: {s.llm_provider}")

    # ---- Embedding ----
    def build_embedding_model(self) -> Embeddings:
        s = self._settings
        if s.embedding_provider == "fake":
            return FakeEmbeddings(size=s.embedding_dim)
        if s.embedding_provider == "openai_compatible":
            ok, reason = self.embedding_readiness()
            if not ok:
                raise ValueError(reason)
            # 1.x 实际字段名（运行验证），类型存根滞后
            return OpenAIEmbeddings(  # type: ignore[call-arg]
                model=s.embedding_model,
                openai_api_base=s.embedding_base_url,
                openai_api_key=s.embedding_api_key,
            )
        raise ValueError(f"不支持的 embedding_provider: {s.embedding_provider}")

    # ---- Readiness（V1：无 key 时 degraded 而非崩溃）----
    def chat_readiness(self) -> tuple[bool, str]:
        s = self._settings
        if s.llm_provider == "fake":
            return True, "fake"
        if s.llm_provider == "openai_compatible":
            if not s.llm_api_key:
                return False, "degraded: LLM_API_KEY 未配置"
            if not s.llm_base_url:
                return False, "degraded: LLM_BASE_URL 未配置"
            return True, "openai_compatible"
        return False, f"degraded: 未知 provider {s.llm_provider}"

    def embedding_readiness(self) -> tuple[bool, str]:
        s = self._settings
        if s.embedding_provider == "fake":
            return True, "fake"
        if s.embedding_provider == "openai_compatible":
            if not s.embedding_api_key:
                return False, "degraded: EMBEDDING_API_KEY 未配置"
            return True, "openai_compatible"
        return False, f"degraded: 未知 provider {s.embedding_provider}"

    def readiness(self) -> tuple[bool, str]:
        ok_chat, r1 = self.chat_readiness()
        ok_emb, r2 = self.embedding_readiness()
        if ok_chat and ok_emb:
            return True, "模型配置完整"
        return False, f"degraded: chat[{r1}] embedding[{r2}]"

    def embedding_dim(self) -> int:
        return self._settings.embedding_dim
