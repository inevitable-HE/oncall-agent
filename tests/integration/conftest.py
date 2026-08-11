"""集成测试环境：独立 tmp DB + Milvus + Fake 模型，经 create_app 注入（Spec 001 §8.2）。"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from apps.api.main import create_app
from oncall_agent.config import Settings
from oncall_agent.infrastructure.db.database import init_db

FIXTURE_MD = """# 支付服务告警处理手册

## 错误率升高
支付服务错误率升高时，先查询日志确认错误码分布，再检查数据库连接池使用率。

## 数据库连接池
连接池耗尽时重启数据库进程，然后验证连接数回落。超时后自动重试三次。
"""


@pytest.fixture()
def app_client(tmp_path):
    settings = Settings(
        database_url=f"sqlite+aiosqlite:///{tmp_path / 'test.db'}",
        milvus_uri=str(tmp_path / "milvus.db"),
        upload_dir=str(tmp_path / "uploads"),
        split_strategy="structure",
        split_chunk_tokens=60,
        split_overlap_tokens=10,
        llm_provider="fake",  # 测试密封：不读取 .env 真实 key
        embedding_provider="fake",
        reranker_enabled=False,
    )
    import asyncio

    asyncio.run(init_db(settings.database_url))
    app = create_app(settings)
    with TestClient(app) as client:
        yield client
    # 关闭 Milvus client（Windows 文件锁）
    try:
        app.state.container.milvus._client.close()
    except Exception:  # noqa: BLE001, S110 — 关闭失败不影响测试结果
        pass


@pytest.fixture()
def upload_md(app_client):
    """上传预置 MD，返回 (document_id, version_id)。"""

    def _upload(
        md: str = FIXTURE_MD,
        title: str = "支付服务告警处理手册.md",
        force: bool = False,
    ) -> dict:
        r = app_client.post(
            "/api/v1/documents/upload",
            files={"file": (title, md.encode(), "text/markdown")},
            data={"force": "true"} if force else None,
        )
        assert r.status_code == 200, r.text
        return r.json()

    return _upload
