"""评测报告输出（JSONL + Markdown，含配置快照 NFR-07）。"""

from __future__ import annotations

import json
import subprocess
import time
from pathlib import Path

from oncall_agent.config import Settings
from oncall_agent.evaluation.metrics import VariantReport


def git_commit() -> str:
    try:
        out = subprocess.run(  # noqa: PLW1510 — git 缺失时返回 unknown 而非抛错
            ["git", "rev-parse", "--short", "HEAD"],
            capture_output=True,
            text=True,
            timeout=5,
        )
        return out.stdout.strip() or "unknown"
    except Exception:  # noqa: BLE001
        return "unknown"


def snapshot(settings: Settings, dataset_version: str) -> dict:
    return {
        "commit": git_commit(),
        "dataset_version": dataset_version,
        "llm_provider": settings.llm_provider,
        "embedding_provider": settings.embedding_provider,
        "embedding_dim": settings.embedding_dim,
        "reranker_enabled": settings.reranker_enabled,
        "reranker_provider": settings.reranker_provider,
        "rag_dense_top_k": settings.rag_dense_top_k,
        "rag_sparse_top_k": settings.rag_sparse_top_k,
        "rag_rerank_top_n": settings.rag_rerank_top_n,
        "split_strategy": settings.split_strategy,
        "split_chunk_tokens": settings.split_chunk_tokens,
        "split_overlap_tokens": settings.split_overlap_tokens,
        "split_chars_per_token": settings.split_chars_per_token,
        "run_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
    }


def write_run_record(
    out_dir: Path, variant: str, snap: dict, report: VariantReport
) -> Path:
    """EvalRun 记录：JSONL（每问题一行）。"""
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / f"run_{variant}_{time.strftime('%Y%m%d_%H%M%S')}.jsonl"
    with path.open("w", encoding="utf-8") as f:
        for r in report.results:
            f.write(json.dumps({"run": snap, **vars(r)}, ensure_ascii=False) + "\n")
    return path


def write_markdown(
    out_dir: Path, variant: str, snap: dict, report: VariantReport
) -> Path:
    agg = report.aggregate()
    path = out_dir / f"rag_v1_{variant}_{time.strftime('%Y%m%d_%H%M%S')}.md"
    lines = [
        f"# RAG Eval Report — Variant {variant}",
        "",
        f"- commit: `{snap['commit']}`",
        f"- dataset: {snap['dataset_version']}",
        f"- model: llm={snap['llm_provider']}, embedding={snap['embedding_provider']}(dim {snap['embedding_dim']})",
        f"- reranker: enabled={snap['reranker_enabled']} provider={snap['reranker_provider']}",
        f"- retrieval: dense_top_k={snap['rag_dense_top_k']}, sparse_top_k={snap['rag_sparse_top_k']}, rerank_top_n={snap['rag_rerank_top_n']}",
        "",
        "## 聚合指标",
        "",
        "| 指标 | 值 |",
        "|---|---|",
    ]
    for k, v in agg.items():
        lines.append(f"| {k} | {v if v is not None else 'N/A（无此类问题）'} |")
    lines += [
        "",
        "## 逐问题",
        "",
        "| id | answerable | recall@k | mrr | cit-p | cit-r | 拒答正确 |",
    ]
    lines.append("|---|---|---|---|---|---|---|")
    for r in report.results:
        lines.append(
            f"| {r.question_id} | {r.answerable} | {r.recall_at_k} | {r.mrr} | "
            f"{r.citation_precision} | {r.citation_recall} | {r.refusal_correct} |"
        )
    lines += [
        "",
        "> 注：M1 使用 Stub 生成器（无 key 环境），key-point 命中率需真实模型（M5）；",
        "> 变体 D 的重排为 FakeReranker（保持融合序），真实 cross-encoder 需配置 key。",
        "",
    ]
    path.write_text("\n".join(lines), encoding="utf-8")
    return path
