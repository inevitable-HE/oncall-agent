"""U-07 / U-08：context builder 预算裁剪与 citation id 格式（Spec 001 §8.1）。"""

from __future__ import annotations

from oncall_agent.config import Settings
from oncall_agent.infrastructure.vectorstore.milvus_repo import SearchHit
from oncall_agent.rag.context import ContextBuilder


def _hit(
    chunk_id: str,
    idx: int,
    content: str,
    version: str = "ver_1",
    source: str = "runbook.md",
) -> SearchHit:
    return SearchHit(
        chunk_id=chunk_id,
        document_id="doc_1",
        version_id=version,
        source_name=source,
        chunk_index=idx,
        page_number=1,
        title_path=["手册", "章节"],
        content=content,
        score=1.0,
        stage="fusion",
    )


def test_citation_id_format() -> None:
    s = Settings(rag_max_context_tokens=100000)
    ctx, citations = ContextBuilder(s).build(
        "问题", [_hit("c1", 3, "内容A"), _hit("c2", 7, "内容B")]
    )
    assert [c.citation_id for c in citations] == ["D1-C3", "D2-C7"]
    assert citations[0].version_id == "ver_1"
    assert "【用户问题】" in ctx
    assert "<document>" in ctx


def test_budget_trims_candidates() -> None:
    s = Settings(rag_max_context_tokens=10)  # 40 字符预算
    big = "x" * 100
    _, citations = ContextBuilder(s).build(
        "问题", [_hit("c1", 1, big), _hit("c2", 2, big)]
    )
    assert len(citations) == 1, "预算应截断后续资料块"


def test_dedup_by_chunk_id() -> None:
    s = Settings(rag_max_context_tokens=100000)
    _, citations = ContextBuilder(s).build(
        "问题", [_hit("c1", 1, "A"), _hit("c1", 1, "A重复")]
    )
    assert len(citations) == 1
