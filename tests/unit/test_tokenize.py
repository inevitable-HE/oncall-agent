"""分词工具：确定性、过滤标点（ADR-014 注记的预分词方案）。"""

from __future__ import annotations

from oncall_agent.rag.tokenize import segment_for_bm25


def test_chinese_segmented_with_spaces() -> None:
    seg = segment_for_bm25("数据库连接池耗尽时重启数据库进程")
    assert "连接池" in seg.split()
    assert "耗尽" in seg.split()
    assert " " in seg


def test_punctuation_filtered() -> None:
    seg = segment_for_bm25("先查日志，再检查连接池。")
    assert "，" not in seg and "。" not in seg


def test_english_also_segmented() -> None:
    seg = segment_for_bm25("connection pool exhausted")
    assert "connection" in seg.split()
