"""I-19：文档列表/详情/版本端点（Spec 001 §4.2/4.3 契约，M1 后置补齐）。"""

from __future__ import annotations

from tests.integration.conftest import FIXTURE_MD  # noqa: F401


def test_i19_list_detail_versions(app_client, upload_md):
    r1 = upload_md()
    r2 = upload_md(md="更新后的内容版本二", force=True)

    lst = app_client.get("/api/v1/documents")
    assert lst.status_code == 200
    items = lst.json()["items"]
    assert any(i["document_id"] == r1["document_id"] for i in items)

    det = app_client.get(f"/api/v1/documents/{r1['document_id']}")
    assert det.status_code == 200
    versions = det.json()["versions"]
    assert len(versions) == 2, "force 重建后应有 2 个版本"
    statuses = {v["version_id"]: v["status"] for v in versions}
    assert statuses[r1["version_id"]] == "superseded"
    assert statuses[r2["version_id"]] == "ready"

    vers = app_client.get(f"/api/v1/documents/{r1['document_id']}/versions")
    assert vers.status_code == 200
    assert len(vers.json()["items"]) == 2


def test_i19_not_found_404(app_client):
    r = app_client.get("/api/v1/documents/doc_none")
    assert r.status_code == 404
    assert r.json()["error"]["code"] == "DOCUMENT_NOT_FOUND"
