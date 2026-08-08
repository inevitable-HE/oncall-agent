"""U-03 / U-04 / U-10：splitter 边界、overlap、title_path、token 近似（Spec 001 §8.1）。"""

from __future__ import annotations

from oncall_agent.domain.rag import DocumentPage
from oncall_agent.rag.splitters import TokenCounter, split_pages

# 4 字符 ≈ 1 token（G8 声明值）
counter = TokenCounter(chars_per_token=4)


def test_chars_per_token_approx() -> None:
    assert counter.count("abcd") == 1
    assert counter.count("abcdefgh") == 2
    assert counter.count("") == 1  # 至少 1 token


def test_recursive_split_boundary() -> None:
    # 30 行，每行 4 字符 = 4 token/行；chunk 10 token → 每片约 2~3 行
    text = "\n".join(f"line{i:03d}" for i in range(30))
    chunks = split_pages(
        [DocumentPage(text=text)],
        strategy="recursive",
        counter=counter,
        chunk_tokens=10,
        overlap_tokens=2,
    )
    assert len(chunks) >= 3, "应产生多片"
    assert all(c.text for c in chunks)


def test_recursive_overlap_kept() -> None:
    # 长文本切成 2 片，overlap 使第二片开头与第一片尾部重复
    text = "\n".join(f"word{i:04d}" for i in range(100))
    chunks = split_pages(
        [DocumentPage(text=text)],
        strategy="recursive",
        counter=counter,
        chunk_tokens=60,
        overlap_tokens=8,
    )
    assert len(chunks) >= 2
    prev_tail = chunks[0].text[-8 * 4 :]
    assert prev_tail in chunks[1].text, "overlap 尾部应出现在下一片开头"


def test_structure_title_path() -> None:
    md = "# 一级标题\n\n## 二级标题A\nA 内容。\n\n## 二级标题B\nB 内容。\n"
    units = split_pages(
        [DocumentPage(text=md)],
        strategy="structure",
        counter=counter,
        chunk_tokens=200,
        overlap_tokens=0,
    )
    paths = [
        u.title_path for u in units if u.text.strip() and not u.text.startswith("#")
    ]
    assert ["一级标题", "二级标题A"] in paths
    assert ["一级标题", "二级标题B"] in paths


def test_structure_long_section_recursed() -> None:
    md = "# 标题\n\n## 长章节\n" + "\n".join(f"内容行{i:04d}" for i in range(50))
    units = split_pages(
        [DocumentPage(text=md)],
        strategy="structure",
        counter=counter,
        chunk_tokens=30,
        overlap_tokens=4,
    )
    assert len(units) >= 2, "过长章节应被递归切分"
    assert all(u.title_path == ["标题", "长章节"] for u in units)


def test_page_number_preserved() -> None:
    pages = [
        DocumentPage(text="第一页", page_number=1),
        DocumentPage(text="第二页", page_number=2),
    ]
    units = split_pages(
        pages, strategy="recursive", counter=counter, chunk_tokens=100, overlap_tokens=0
    )
    assert [u.page_number for u in units] == [1, 2]
