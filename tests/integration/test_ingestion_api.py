"""I-01~04 / I-10：上传、幂等、版本流转、错误 envelope（Spec 001 §8.2）。"""

from __future__ import annotations

from tests.helpers import make_minimal_pdf


def test_upload_md_ready_and_chunk_count(app_client):
    r = app_client.post(
        "/api/v1/documents/upload",
        files={
            "file": (
                "手册.md",
                "第一段内容。\n\n第二段内容。".encode(),
                "text/markdown",
            )
        },
    )
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "ready"
    assert body["chunk_count"] >= 1
    assert body["document_id"].startswith("doc_")
    assert body["version_id"].startswith("ver_")


def test_upload_pdf_docx_txt(app_client):
    import io

    from docx import Document

    pdf = app_client.post(
        "/api/v1/documents/upload",
        files={"file": ("doc.pdf", make_minimal_pdf("PDF content"), "application/pdf")},
    )
    docx_file = io.BytesIO()
    d = Document()
    d.add_paragraph("DOCX 内容")
    d.save(docx_file)
    docx = app_client.post(
        "/api/v1/documents/upload",
        files={
            "file": (
                "doc.docx",
                docx_file.getvalue(),
                "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            )
        },
    )
    txt = app_client.post(
        "/api/v1/documents/upload",
        files={"file": ("doc.txt", "文本内容".encode(), "text/plain")},
    )
    assert pdf.json()["status"] == "ready"
    assert docx.json()["status"] == "ready"
    assert txt.json()["status"] == "ready"


def test_duplicate_upload_skipped(upload_md):
    r1 = upload_md()
    r2 = upload_md()
    assert r2["skipped"] is True
    assert r2["document_id"] == r1["document_id"]
    assert r2["version_id"] == r1["version_id"]


def test_force_rebuild_supersedes_old(upload_md, app_client):
    r1 = upload_md()
    r2 = upload_md(md="变更后的内容，完全不同。", force=True)
    assert r2["skipped"] is False
    assert r2["version_id"] != r1["version_id"]
    assert r2["document_id"] == r1["document_id"], "ADR-016: document_id 必须稳定"
    # 详情接口未在 M1 实现，直接从 DB 校验版本状态
    from sqlalchemy import select

    from oncall_agent.infrastructure.db.models import DocumentVersionORM

    c = app_client.app.state.container
    import asyncio

    async def _statuses() -> dict:
        async with c.session_factory() as db:
            rows = (
                await db.execute(
                    select(DocumentVersionORM.version_id, DocumentVersionORM.status)
                )
            ).all()
            return dict(rows)

    statuses = asyncio.run(_statuses())
    assert statuses[r1["version_id"]] == "superseded"
    assert statuses[r2["version_id"]] == "ready"


def test_unsupported_type_415(app_client):
    r = app_client.post(
        "/api/v1/documents/upload",
        files={"file": ("x.exe", b"MZ", "application/octet-stream")},
    )
    assert r.status_code == 415
    assert r.json()["error"]["code"] == "DOCUMENT_UNSUPPORTED"
    assert r.json()["error"]["trace_id"].startswith("tr_")


def test_too_large_413(app_client):
    r = app_client.post(
        "/api/v1/documents/upload",
        files={"file": ("big.txt", b"x" * (21 * 1024 * 1024), "text/plain")},
    )
    assert r.status_code == 413
    assert r.json()["error"]["code"] == "DOCUMENT_TOO_LARGE"


def test_unknown_kb_422(app_client):
    r = app_client.post(
        "/api/v1/documents/upload",
        files={"file": ("a.md", "内容".encode(), "text/markdown")},
        data={"knowledge_base_id": "kb_other"},
    )
    assert r.status_code == 422
    assert r.json()["error"]["code"] == "DOCUMENT_PARSE_FAILED"  # G1：P0 仅 kb_default
