"""Splitter（FR-RAG-02）：recursive 与 structure 两种策略，确定性实现。

G8：token 计数优先 embedding tokenizer；M1 默认按字符近似（SPLIT_CHARS_PER_TOKEN=4，
在配置中声明），tokenizer 接入点保留（TokenCounter 协议）。
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass

from oncall_agent.domain.rag import DocumentPage

HEADING_RE = re.compile(r"^(#{1,6})\s+(.+?)\s*$")


@dataclass
class SplitUnit:
    """分片单元：文本 + 来源信息（页码、标题路径）。"""

    text: str
    page_number: int | None = None
    title_path: list[str] | None = None


class TokenCounter:
    """G8 字符近似计数：chars_per_token 在配置中声明。"""

    def __init__(self, chars_per_token: int = 4) -> None:
        self.chars_per_token = max(1, chars_per_token)

    def count(self, text: str) -> int:
        return max(1, math.ceil(len(text) / self.chars_per_token))

    def chars_for(self, tokens: int) -> int:
        return tokens * self.chars_per_token


def split_pages(
    pages: list[DocumentPage],
    *,
    strategy: str,
    counter: TokenCounter,
    chunk_tokens: int,
    overlap_tokens: int,
) -> list[SplitUnit]:
    """对整篇文档分片：recursive（页内按行聚合）或 structure（标题边界优先）。"""
    units: list[SplitUnit] = []
    if strategy == "structure":
        for page in pages:
            units.extend(_split_structure(page, counter, chunk_tokens, overlap_tokens))
    else:
        for page in pages:
            for text in _split_recursive(
                page.text, counter, chunk_tokens, overlap_tokens
            ):
                units.append(SplitUnit(text=text, page_number=page.page_number))
    return units


def _split_recursive(
    text: str, counter: TokenCounter, chunk_tokens: int, overlap_tokens: int
) -> list[str]:
    """按行聚合到预算，相邻片保留 overlap 尾部（按字符近似折算）。"""
    max_chars = counter.chars_for(chunk_tokens)
    overlap_chars = counter.chars_for(overlap_tokens)
    lines = [ln for ln in text.split("\n") if ln.strip()]
    if not lines:
        return []

    chunks: list[str] = []
    buffer = ""
    for line in lines:
        candidate = line if not buffer else buffer + "\n" + line
        if counter.count(candidate) > chunk_tokens and buffer:
            chunks.append(buffer)
            # overlap：上一片尾部字符作为下一片开头
            buffer = buffer[-overlap_chars:] if overlap_chars else ""
        buffer = line if not buffer else buffer + "\n" + line
    if buffer.strip():
        chunks.append(buffer)

    # 超长单片（单行超预算）再按字符硬切
    final: list[str] = []
    for c in chunks:
        if len(c) > max_chars:
            final.extend(
                c[i : i + max_chars]
                for i in range(0, len(c), max_chars - overlap_chars)
            )
        else:
            final.append(c)
    return [c.strip() for c in final if c.strip()]


def _split_structure(
    page: DocumentPage, counter: TokenCounter, chunk_tokens: int, overlap_tokens: int
) -> list[SplitUnit]:
    """Markdown 标题边界优先；过长章节在段内递归切分；title_path 随章节累积。"""
    max_chars = counter.chars_for(chunk_tokens)
    lines = page.text.split("\n")
    sections: list[tuple[list[str], list[str]]] = []  # (text_lines, title_path)
    current_title: list[str] = []
    current_lines: list[str] = []

    def flush() -> None:
        if current_lines:
            sections.append((current_lines, list(current_title)))

    for line in lines:
        m = HEADING_RE.match(line)
        if m:
            flush()
            level = len(m.group(1))
            current_title = current_title[: level - 1] + [m.group(2).strip()]
            current_lines = []
            continue
        current_lines.append(line)
    flush()

    units: list[SplitUnit] = []
    for sec_lines, title_path in sections:
        sec_text = "\n".join(sec_lines).strip()
        if not sec_text:
            continue
        if len(sec_text) <= max_chars:
            units.append(
                SplitUnit(
                    text=sec_text, page_number=page.page_number, title_path=title_path
                )
            )
        else:
            for piece in _split_recursive(
                sec_text, counter, chunk_tokens, overlap_tokens
            ):
                units.append(
                    SplitUnit(
                        text=piece, page_number=page.page_number, title_path=title_path
                    )
                )
    return units
