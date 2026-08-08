"""领域模型：RAG（分片/引用/回答，Spec 001 §2.1）。"""

from __future__ import annotations

from pydantic import BaseModel, Field


class DocumentPage(BaseModel):
    """Loader 统一输出（设计 §8.1.1）。"""

    text: str
    page_number: int | None = None
    title_path: list[str] = Field(default_factory=list)
    metadata: dict = Field(default_factory=dict)


class Chunk(BaseModel):
    """入库与检索单元（Spec 001 §2.1）。"""

    chunk_id: str
    knowledge_base_id: str
    document_id: str
    version_id: str
    content: str
    content_hash: str
    source_name: str
    page_number: int | None = None
    title_path: list[str] = Field(default_factory=list)
    chunk_index: int = 0
    embedding: list[float] | None = None


class Citation(BaseModel):
    """答案引用（ADR-016：绑定 version_id）。"""

    citation_id: str
    source_name: str
    page_number: int | None = None
    title_path: list[str] = Field(default_factory=list)
    version_id: str


class RetrievedChunkSummary(BaseModel):
    """检索阶段候选（debug 用，FR-RAG-04）。"""

    chunk_id: str
    source_name: str
    chunk_index: int
    stage: str  # dense | bm25 | fusion | rerank
    score: float


class RagAnswer(BaseModel):
    """RAG 输出（设计 §8.4）。"""

    answer: str
    citations: list[Citation] = Field(default_factory=list)
    insufficient_evidence: bool = False
    retrieved_chunks: list[RetrievedChunkSummary] = Field(default_factory=list)


class RagQueryRequest(BaseModel):
    query: str = Field(min_length=1, max_length=2000)
    knowledge_base_id: str = "kb_default"
    top_k: int = Field(default=6, ge=1, le=20)
    debug: bool = False


class UploadResult(BaseModel):
    document_id: str
    version_id: str
    status: str
    chunk_count: int = 0
    skipped: bool = False
    error: str | None = None
