"""评测 runner（Supporting capability，M1 为 pipeline 验证版）。

流程：独立临时环境（DB/Milvus/上传目录）→ 按 dataset.setup 顺序入库 →
四变体逐一跑黄金问题 → 指标 + 报告（JSONL + MD，含配置快照 NFR-07）。
"""

from __future__ import annotations

import asyncio
import json
import time
from pathlib import Path

from oncall_agent.application.ingestion_service import IngestionService
from oncall_agent.application.retrieval_service import RetrievalService
from oncall_agent.config import Settings
from oncall_agent.domain.rag import RagQueryRequest
from oncall_agent.evaluation.metrics import VariantReport, compute_question_metrics
from oncall_agent.evaluation.reports import snapshot, write_markdown, write_run_record
from oncall_agent.infrastructure.db.database import init_db, make_session_factory
from oncall_agent.infrastructure.db.repository import DocumentRepository
from oncall_agent.infrastructure.models.factory import ModelFactory
from oncall_agent.infrastructure.vectorstore.milvus_repo import (
    MODE_BM25,
    MODE_DENSE,
    MODE_HYBRID,
    MilvusRepository,
)

VARIANTS: dict[str, tuple[str, bool]] = {
    "A": (MODE_DENSE, False),
    "B": (MODE_BM25, False),
    "C": (MODE_HYBRID, False),
    "D": (MODE_HYBRID, True),
}


class EvalRunner:
    def __init__(
        self, dataset_dir: Path, variants: list[str], out_dir: Path, limit: int = 0
    ) -> None:
        self.dataset_dir = dataset_dir
        self.variants = variants
        self.out_dir = out_dir
        self.limit = limit
        self.dataset = json.loads(
            (dataset_dir / "dataset.json").read_text(encoding="utf-8")
        )
        self.questions = self._load_questions()

    def _load_questions(self) -> list[dict]:
        lines = [
            json.loads(line)
            for line in (self.dataset_dir / "questions.jsonl")
            .read_text(encoding="utf-8")
            .splitlines()
            if line.strip()
        ]
        return lines[: self.limit] if self.limit else lines

    async def _run(self) -> dict[str, VariantReport]:
        work = (self.out_dir / ".." / "eval_tmp").resolve() / time.strftime(
            "%Y%m%d_%H%M%S"
        )
        work.mkdir(parents=True, exist_ok=True)
        settings = Settings(
            database_url=f"sqlite+aiosqlite:///{work / 'eval.db'}",
            milvus_uri=str(work / "milvus.db"),  # Lite 本地 URI 必须以 .db 结尾
            upload_dir=str(work / "uploads"),
            split_strategy="structure",
        )
        await init_db(settings.database_url)
        sf = make_session_factory(settings.database_url)
        factory = ModelFactory(settings)
        repo = DocumentRepository()
        milvus = MilvusRepository(settings)
        milvus.ensure_collection(settings.embedding_dim)
        ingestion = IngestionService(settings, sf, repo, milvus, factory)
        retrieval = RetrievalService(settings, sf, repo, milvus, factory)

        # 按 setup 顺序入库（v1 → force v2，验证 ADR-016 路径）
        for item in self.dataset["setup"]:
            content = (
                self.dataset_dir.parents[2] / "knowledge" / item["file"]
            ).read_bytes()  # data/knowledge
            await ingestion.ingest(
                item["title"],
                content,
                self.dataset["kb"],
                force=item.get("force", False),
            )

        reports: dict[str, VariantReport] = {}
        for variant in self.variants:
            mode, rerank = VARIANTS[variant]
            vr = VariantReport(variant=variant)
            for q in self.questions:
                start = time.monotonic()
                ans = await retrieval.query(
                    RagQueryRequest(
                        query=q["question"],
                        knowledge_base_id=self.dataset["kb"],
                        debug=True,
                    ),
                    mode=mode,
                    rerank=rerank,
                )
                latency_ms = (time.monotonic() - start) * 1000
                # 检索阶段文档序（去重）与引用文档序
                seen: set[str] = set()
                retrieved_docs: list[str] = []
                for c in ans.retrieved_chunks:
                    if c.source_name not in seen:
                        seen.add(c.source_name)
                        retrieved_docs.append(c.source_name)
                cited_docs = list(dict.fromkeys(c.source_name for c in ans.citations))
                vr.results.append(
                    compute_question_metrics(
                        q["id"],
                        answerable=q["answerable"],
                        expected_docs=set(q["expected_document_ids"]),
                        retrieved_docs=retrieved_docs,
                        cited_docs=cited_docs,
                        insufficient=ans.insufficient_evidence,
                        latency_ms=latency_ms,
                    )
                )
            reports[variant] = vr
        return reports

    def run(self) -> dict[str, VariantReport]:
        return asyncio.run(self._run())

    def write(self, reports: dict[str, VariantReport]) -> list[Path]:
        snap = snapshot(Settings(), self.dataset["dataset_version"])
        paths: list[Path] = []
        for variant, vr in reports.items():
            paths.append(write_run_record(self.out_dir, variant, snap, vr))
            paths.append(write_markdown(self.out_dir, variant, snap, vr))
        return paths
