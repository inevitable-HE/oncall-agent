"""文档路由（Spec 001 §4：上传 + 列表/详情/版本，契约冻结）。"""

from __future__ import annotations

from fastapi import APIRouter, File, Form, Request, UploadFile

from oncall_agent.shared.errors import DocumentNotFoundError

router = APIRouter(prefix="/api/v1/documents", tags=["documents"])


@router.post("/upload")
async def upload_document(
    request: Request,
    file: UploadFile = File(...),  # noqa: B008 — FastAPI 注入惯例
    knowledge_base_id: str = Form(default="kb_default"),
    force: bool = Form(default=False),
) -> dict:
    content = await file.read()
    result = await request.app.state.container.ingestion.ingest(
        file.filename or "unnamed", content, knowledge_base_id, force
    )
    return result.model_dump()


@router.get("")
async def list_documents(
    request: Request, knowledge_base_id: str = "kb_default"
) -> dict:
    """文档列表（Spec 001 §4.2）。"""

    c = request.app.state.container

    async def _list() -> list[dict]:
        async with c.session_factory() as db:
            docs = await c.repo.list_documents(db, knowledge_base_id)
            out = []
            for d in docs:
                versions = await c.repo.list_versions(db, d.document_id)
                out.append(
                    {
                        "document_id": d.document_id,
                        "title": d.title,
                        "current_version_id": d.current_version_id,
                        "version_count": len(versions),
                    }
                )
            return out

    return {"items": await _list()}


@router.delete("/{document_id}")
async def delete_document(request: Request, document_id: str) -> dict:
    """删除文档（U-3：级联删除业务库记录 + Milvus 分片；用于管理错误上传/污染数据）。"""

    c = request.app.state.container

    async def _delete() -> dict:
        async with c.session_factory() as db:
            doc = await c.repo.get_document(db, document_id)
            if doc is None:
                raise DocumentNotFoundError(f"文档不存在: {document_id}")
            versions = await c.repo.list_versions(db, document_id)
            # Milvus 删除该文档全部分片（filter by document_id）
            c.milvus.delete_by_document(document_id)
            # 业务库级联删除（版本→文档；引用由 ready 版本过滤自然失效，ADR-016）
            from sqlalchemy import delete as sa_delete

            from oncall_agent.infrastructure.db.models import (
                DocumentORM,
                DocumentVersionORM,
            )

            await db.execute(
                sa_delete(DocumentVersionORM).where(
                    DocumentVersionORM.document_id == document_id
                )
            )
            await db.execute(
                sa_delete(DocumentORM).where(DocumentORM.document_id == document_id)
            )
            await db.commit()
            return {
                "deleted": True,
                "document_id": document_id,
                "versions": len(versions),
            }

    return await _delete()


@router.get("/{document_id}")
async def get_document(request: Request, document_id: str) -> dict:
    """文档详情 + 版本列表（Spec 001 §4.3，ADR-016 演示）。"""

    c = request.app.state.container

    async def _detail() -> dict:
        async with c.session_factory() as db:
            doc = await c.repo.get_document(db, document_id)
            if doc is None:
                raise DocumentNotFoundError(f"文档不存在: {document_id}")
            versions = await c.repo.list_versions(db, document_id)
            return {
                "document_id": doc.document_id,
                "title": doc.title,
                "knowledge_base_id": doc.knowledge_base_id,
                "versions": [
                    {
                        "version_id": v.version_id,
                        "status": v.status,
                        "chunk_count": v.chunk_count,
                    }
                    for v in versions
                ],
            }

    return await _detail()


@router.get("/{document_id}/versions")
async def list_versions(request: Request, document_id: str) -> dict:
    """版本列表（Spec 001 §4.3）。"""

    c = request.app.state.container

    async def _versions() -> list[dict]:
        async with c.session_factory() as db:
            doc = await c.repo.get_document(db, document_id)
            if doc is None:
                raise DocumentNotFoundError(f"文档不存在: {document_id}")
            versions = await c.repo.list_versions(db, document_id)
            return [
                {
                    "version_id": v.version_id,
                    "status": v.status,
                    "chunk_count": v.chunk_count,
                    "created_at": v.created_at.isoformat(),
                }
                for v in versions
            ]

    return {"items": await _versions()}
