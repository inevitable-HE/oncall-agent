"""文档路由（Spec 001 §4.1：上传；列表/详情按执行约束后置，契约保留）。"""

from __future__ import annotations

from fastapi import APIRouter, File, Form, Request, UploadFile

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
