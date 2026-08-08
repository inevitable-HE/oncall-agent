"""文档 Loader（FR-RAG-01）：统一 DocumentPage 输出；空/加密/损坏明确报错。"""

from __future__ import annotations

from pathlib import Path

from pypdf import PdfReader

from oncall_agent.domain.rag import DocumentPage
from oncall_agent.shared.errors import (
    DocumentParseError,
    DocumentTooLargeError,
    DocumentUnsupportedError,
)

SUPPORTED_EXTS = {".pdf", ".docx", ".txt", ".md"}
MAX_TEXT_PAGES = 500


def validate_file(filename: str, content: bytes, max_size_mb: int) -> str:
    """扩展名 + 魔数 + 大小校验（NFR-05）。返回小写扩展名。"""
    ext = Path(filename).suffix.lower()
    if ext not in SUPPORTED_EXTS:
        raise DocumentUnsupportedError(f"不支持的文件类型: {ext or '(无扩展名)'}")
    if len(content) > max_size_mb * 1024 * 1024:
        raise DocumentTooLargeError(f"文件超过 {max_size_mb}MB 限制")
    if ext == ".pdf" and not content.startswith(b"%PDF"):
        raise DocumentUnsupportedError("PDF 魔数校验失败")
    if ext == ".docx" and not content.startswith(b"PK\x03\x04"):
        raise DocumentUnsupportedError("DOCX 魔数校验失败")
    return ext


def load_document(path: str, ext: str) -> list[DocumentPage]:
    """按类型加载为统一 DocumentPage 列表。"""
    if ext == ".pdf":
        return _load_pdf(path)
    if ext == ".docx":
        return _load_docx(path)
    return _load_text(path)


def _load_pdf(path: str) -> list[DocumentPage]:
    try:
        reader = PdfReader(path)
        if reader.is_encrypted:
            raise DocumentParseError("PDF 已加密，无法解析")
        if len(reader.pages) > MAX_TEXT_PAGES:
            raise DocumentParseError(f"PDF 页数超过 {MAX_TEXT_PAGES} 限制")
        pages: list[DocumentPage] = []
        for i, page in enumerate(reader.pages, start=1):
            text = page.extract_text() or ""
            if text.strip():
                pages.append(
                    DocumentPage(text=text.strip(), page_number=i, title_path=[])
                )
    except DocumentParseError:
        raise
    except Exception as e:
        raise DocumentParseError(f"PDF 解析失败: {e}") from e
    _ensure_non_empty(pages, "PDF")
    return pages


def _load_docx(path: str) -> list[DocumentPage]:
    try:
        from docx import Document

        doc = Document(path)
        text = "\n".join(p.text for p in doc.paragraphs if p.text.strip())
        if not text.strip():
            raise DocumentParseError("DOCX 无文本内容")
        return [DocumentPage(text=text.strip(), page_number=None, title_path=[])]
    except DocumentParseError:
        raise
    except Exception as e:
        raise DocumentParseError(f"DOCX 解析失败: {e}") from e


def _load_text(path: str) -> list[DocumentPage]:
    try:
        text = Path(path).read_text(encoding="utf-8", errors="replace")
    except Exception as e:
        raise DocumentParseError(f"文本读取失败: {e}") from e
    if not text.strip():
        raise DocumentParseError("文本文件为空")
    return [DocumentPage(text=text.strip(), page_number=None, title_path=[])]


def _ensure_non_empty(pages: list[DocumentPage], kind: str) -> None:
    if not pages:
        raise DocumentParseError(f"{kind} 无可用文本内容")
