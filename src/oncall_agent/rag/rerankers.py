"""语义重排（ADR-014 第二阶段：cross-encoder，与融合排序职责分离）。

M1：FakeReranker（确定性，CI）+ RemoteReranker（可配置端点，无 key 时不可用）；
不可用时调用方降级为纯融合（不崩溃）。
"""

from __future__ import annotations

from typing import Protocol

import httpx

from oncall_agent.config import Settings
from oncall_agent.infrastructure.vectorstore.milvus_repo import SearchHit
from oncall_agent.shared.errors import ModelUnavailableError


class Reranker(Protocol):
    async def rerank(
        self, query: str, candidates: list[SearchHit], top_n: int
    ) -> list[SearchHit]: ...


class FakeReranker:
    """确定性重排：保持融合顺序，分数 = 1/(rank+1)（仅供测试/CI）。"""

    async def rerank(
        self, query: str, candidates: list[SearchHit], top_n: int
    ) -> list[SearchHit]:
        for i, hit in enumerate(candidates):
            hit.score = 1.0 / (i + 1)
        return candidates[:top_n]


class RemoteReranker:
    """远程 cross-encoder（默认 Qwen3-Reranker 系，经 OpenAI-compatible rerank 端点）。

    M1 提供适配器骨架：无 key/未配置时明确报错，不静默降级；调用失败由上层降级。
    """

    def __init__(self, settings: Settings) -> None:
        self._settings = settings
        base_url = settings.reranker_base_url
        if not base_url or not settings.reranker_api_key:
            raise ModelUnavailableError(
                "RERANKER_BASE_URL / RERANKER_API_KEY 未配置，远程重排不可用"
            )
        self._base_url = base_url

    async def rerank(
        self, query: str, candidates: list[SearchHit], top_n: int
    ) -> list[SearchHit]:
        try:
            async with httpx.AsyncClient(timeout=10) as client:
                resp = await client.post(
                    f"{self._base_url.rstrip('/')}/rerank",
                    headers={
                        "Authorization": f"Bearer {self._settings.reranker_api_key}"
                    },
                    json={
                        "model": self._settings.reranker_model,
                        "query": query,
                        "documents": [c.content for c in candidates],
                    },
                )
                resp.raise_for_status()
                scores = [item["relevance_score"] for item in resp.json()["results"]]
        except Exception as e:
            raise ModelUnavailableError(f"远程重排调用失败: {e}") from e
        ordered = sorted(zip(candidates, scores), key=lambda x: x[1], reverse=True)
        for hit, score in ordered:
            hit.score = float(score)
        return [hit for hit, _ in ordered[:top_n]]
