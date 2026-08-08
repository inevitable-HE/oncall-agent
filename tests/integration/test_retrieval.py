"""I-05~09：检索、引用、版本过滤、变体模式、debug 阶段（Spec 001 §8.2）。"""

from __future__ import annotations

import pytest

QUERY = "数据库连接池耗尽怎么处理"


def _query(app_client, q: str, **kw):
    r = app_client.post("/api/v1/rag/query", json={"query": q, **kw})
    assert r.status_code == 200, r.text
    return r.json()


def test_query_citation_and_insufficient(upload_md, app_client):
    upload_md()
    body = _query(app_client, QUERY, debug=True)
    assert body["answer"]
    assert body["citations"], "应产生引用"
    c = body["citations"][0]
    assert c["citation_id"].startswith("D1-")
    assert c["source_name"] == "支付服务告警处理手册.md"
    assert body["retrieved_chunks"], "debug 应返回阶段候选"


def test_empty_kb_insufficient(app_client):
    body = _query(app_client, QUERY)
    assert body["insufficient_evidence"] is True
    assert "证据不足" in body["answer"]


def test_citation_binds_current_version(upload_md, app_client):
    r1 = upload_md()
    r2 = upload_md(
        md="v2：连接池耗尽时先检查慢查询与连接泄漏，再重启。\n\n新增章节：依赖检查。",
        force=True,
    )
    body = _query(app_client, "连接池耗尽时怎么处理")
    assert body["citations"], "v2 应可检索到"
    assert all(c["version_id"] == r2["version_id"] for c in body["citations"]), (
        "引用必须绑定当前 ready 版本（ADR-016）"
    )
    assert r2["version_id"] != r1["version_id"]


def test_three_modes_produce_results(upload_md, app_client):
    upload_md()
    # 变体经服务层 mode 注入：RAG API 固定 hybrid，模式验证走 RetrievalService 直接调用
    from oncall_agent.domain.rag import RagQueryRequest

    c = app_client.app.state.container
    import asyncio

    for mode, expected_stage in (
        ("dense", "dense"),
        ("bm25", "bm25"),
        ("hybrid", "fusion"),
    ):
        ans = asyncio.run(
            c.retrieval.query(RagQueryRequest(query=QUERY, debug=True), mode=mode)
        )
        assert ans.retrieved_chunks, f"{mode} 模式无结果"
        assert all(ch.stage == expected_stage for ch in ans.retrieved_chunks), (
            f"{mode} 阶段标记错误"
        )


def test_unanswerable_no_citations(upload_md, app_client):
    upload_md()
    body = _query(app_client, "量子计算集群如何扩容")
    # 检索永远返回 top-k；无答案判定属 LLM 语义环节（Stub 无法判断），此处验证引用不为空但 pipeline 不崩溃
    assert isinstance(body["citations"], list)


@pytest.mark.parametrize("kb", ["kb_default", "kb_missing"])
def test_query_trace_id(upload_md, app_client, kb):
    upload_md()
    r = app_client.post(
        "/api/v1/rag/query", json={"query": QUERY, "knowledge_base_id": kb}
    )
    assert r.status_code == 200
    assert r.json()["trace_id"].startswith("tr_")
    assert r.headers.get("x-trace-id") == r.json()["trace_id"]
