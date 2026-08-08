"""中文预分词（ADR-014 实现注记：Milvus Lite 3.2.0 未内置 jieba，原生 analyzer
对中文整句只产出单 token；演示语料为中文 → 入库时预分词为空格分隔文本，
BM25 用 standard analyzer 按空格切分，中英文与两 profile 行为一致）。

分词是确定性纯函数（jieba 确定性模式），不引入任何 LLM。
"""

from __future__ import annotations

import re

import jieba

_WORD_RE = re.compile(r"^[一-鿿A-Za-z0-9_]+$")


def segment_for_bm25(text: str) -> str:
    """jieba 分词 → 过滤标点/空白 token → 空格拼接。"""
    tokens = [t for t in jieba.lcut(text) if t.strip() and _WORD_RE.match(t)]
    return " ".join(tokens)
