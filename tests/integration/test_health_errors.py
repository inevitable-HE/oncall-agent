"""I-11 / 健康检查：Milvus 不可用 → degraded + 503（Spec 001 §8.2）。"""

from __future__ import annotations


def test_health_ready(app_client):
    r = app_client.get("/health")
    assert r.status_code == 200
    assert r.json()["status"] == "ready"
    r2 = app_client.get("/health/live")
    assert r2.json() == {"status": "alive"}


def test_milvus_unavailable_degraded_and_503(tmp_path, monkeypatch):
    import asyncio

    from fastapi.testclient import TestClient

    from apps.api.main import create_app
    from oncall_agent.config import Settings
    from oncall_agent.infrastructure.db.database import init_db

    settings = Settings(
        database_url=f"sqlite+aiosqlite:///{tmp_path / 't2.db'}",
        milvus_uri="http://127.0.0.1:1",  # 必然不可达
        upload_dir=str(tmp_path / "up"),
    )
    asyncio.run(init_db(settings.database_url))
    app = create_app(settings)
    # 直接种一条 ready 版本（绕过上传，Milvus 不可用时上传无法完成），使查询真正触达 Milvus
    from oncall_agent.domain.documents import (
        DocumentEntity,
        DocumentVersionEntity,
        DocumentVersionStatus,
    )

    async def _seed() -> None:
        async with app.state.container.session_factory() as db:
            repo = app.state.container.repo
            await repo.create_document(
                db,
                DocumentEntity(
                    document_id="doc_1", knowledge_base_id="kb_default", title="seed.md"
                ),
            )
            await repo.create_version(
                db,
                DocumentVersionEntity(
                    version_id="ver_1",
                    document_id="doc_1",
                    content_hash="h" * 64,
                    status=DocumentVersionStatus.READY,
                    file_path="x",
                    mime_type="text/markdown",
                    size_bytes=1,
                ),
            )
            await db.commit()

    asyncio.run(_seed())
    with TestClient(app) as client:
        h = client.get("/health")
        assert h.json()["status"] == "degraded"
        r = client.post("/api/v1/rag/query", json={"query": "任意问题"})
        assert r.status_code == 503
        assert r.json()["error"]["code"] == "VECTORSTORE_UNAVAILABLE"
