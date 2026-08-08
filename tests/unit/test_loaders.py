"""U-01 / U-02：loader 四类型 + 错误路径（Spec 001 §8.1）。"""

from __future__ import annotations

from pathlib import Path

import pytest

from oncall_agent.rag.loaders import load_document, validate_file
from oncall_agent.shared.errors import (
    DocumentParseError,
    DocumentTooLargeError,
    DocumentUnsupportedError,
)
from tests.helpers import make_encrypted_pdf, make_minimal_pdf


def test_md_loader(tmp_path: Path) -> None:
    p = tmp_path / "doc.md"
    p.write_text("# 标题\n正文内容", encoding="utf-8")
    pages = load_document(str(p), ".md")
    assert len(pages) == 1
    assert pages[0].text.startswith("# 标题")
    assert pages[0].page_number is None


def test_txt_loader(tmp_path: Path) -> None:
    p = tmp_path / "doc.txt"
    p.write_text("纯文本", encoding="utf-8")
    pages = load_document(str(p), ".txt")
    assert pages[0].text == "纯文本"


def test_pdf_loader_pages(tmp_path: Path) -> None:
    p = tmp_path / "doc.pdf"
    p.write_bytes(make_minimal_pdf("Hello PDF text"))
    pages = load_document(str(p), ".pdf")
    assert len(pages) == 1
    assert "Hello PDF text" in pages[0].text
    assert pages[0].page_number == 1


def test_docx_loader(tmp_path: Path) -> None:
    from docx import Document

    p = tmp_path / "doc.docx"
    doc = Document()
    doc.add_paragraph("段落一")
    doc.add_paragraph("段落二")
    doc.save(p)
    pages = load_document(str(p), ".docx")
    assert "段落一" in pages[0].text and "段落二" in pages[0].text


def test_empty_text_raises(tmp_path: Path) -> None:
    p = tmp_path / "empty.txt"
    p.write_text("   ", encoding="utf-8")
    with pytest.raises(DocumentParseError):
        load_document(str(p), ".txt")


def test_encrypted_pdf_raises(tmp_path: Path) -> None:
    p = tmp_path / "enc.pdf"
    p.write_bytes(make_encrypted_pdf())
    with pytest.raises(DocumentParseError):
        load_document(str(p), ".pdf")


def test_damaged_pdf_raises(tmp_path: Path) -> None:
    p = tmp_path / "broken.pdf"
    p.write_bytes(b"%PDF-1.4 broken garbage not a real pdf")
    with pytest.raises(DocumentParseError):
        load_document(str(p), ".pdf")


def test_validate_unsupported_ext() -> None:
    with pytest.raises(DocumentUnsupportedError):
        validate_file("x.exe", b"MZ", 20)


def test_validate_magic_fail() -> None:
    with pytest.raises(DocumentUnsupportedError):
        validate_file("fake.pdf", b"not pdf content", 20)


def test_validate_too_large() -> None:
    with pytest.raises(DocumentTooLargeError):
        validate_file("big.md", b"x" * (21 * 1024 * 1024), 20)
