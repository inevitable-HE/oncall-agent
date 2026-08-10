"""统一评测入口（AC-11）：uv run python -m oncall_agent.evaluation [rag|chat|memory|ops|all]

- rag: RAG 四变体（A/B/C/D）指标
- chat: 对话工具选择 + Prompt V1/V2 对照
- memory: Window vs Summary 对照
- ops: ReAct vs Plan-Execute-Replan 对照（6 场景）
- all: 全部套件 + 汇总 Markdown（含配置快照 NFR-07）
"""

from __future__ import annotations

import argparse
import asyncio
import json
import time
from pathlib import Path

from oncall_agent.evaluation.chat_runner import aggregate as chat_aggregate
from oncall_agent.evaluation.chat_runner import run_chat_eval
from oncall_agent.evaluation.memory_runner import run_memory_eval
from oncall_agent.evaluation.ops_runner import run_ops_eval
from oncall_agent.evaluation.runner import EvalRunner


async def _run_all(out_dir: Path, variants: list[str]) -> dict:
    results: dict = {}
    # rag
    runner = EvalRunner(Path("data/evals/rag/v2"), variants, out_dir)
    rag_reports = runner.run()
    results["rag"] = {v: r.aggregate() for v, r in rag_reports.items()}
    runner.write(rag_reports)
    # chat
    chat_rows = await run_chat_eval(Path("data/evals/chat/v1"), out_dir)
    results["chat"] = chat_aggregate(chat_rows)
    _write_jsonl(out_dir, "chat", chat_rows)
    # memory
    mem_rows = await run_memory_eval(out_dir)
    results["memory"] = {r["mode"]: r for r in mem_rows}
    _write_jsonl(out_dir, "memory", mem_rows)
    # ops
    ops_rows = await run_ops_eval(
        Path("data/incidents"), out_dir, ["react", "plan_execute_replan"]
    )
    results["ops"] = ops_rows
    from oncall_agent.evaluation.ops_runner import write_ops_report

    await write_ops_report(ops_rows, out_dir)
    return results


def _write_jsonl(out_dir: Path, name: str, rows: list[dict]) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / f"{name}_{time.strftime('%Y%m%d_%H%M%S')}.jsonl"
    with path.open("w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")


def _write_summary(out_dir: Path, results: dict) -> Path:
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / f"summary_{time.strftime('%Y%m%d_%H%M%S')}.md"
    lines = [
        "# OnCall Agent 评测汇总（AC-11）",
        "",
        f"- 时间: {time.strftime('%Y-%m-%d %H:%M:%S')}（Stub 模式，真实模型待 key 验证）",
        "",
    ]
    if "rag" in results:
        lines += [
            "## RAG 四变体（33 条黄金集 v2）",
            "",
            "| 变体 | recall@k | MRR | cit-P | cit-R | 拒答 |",
            "|---|---|---|---|---|---|",
        ]
        for v, agg in results["rag"].items():
            lines.append(
                f"| {v} | {agg.get('recall_at_k')} | {agg.get('mrr')} | {agg.get('citation_precision')} | {agg.get('citation_recall')} | {agg.get('refusal_accuracy')} |"
            )
        lines.append("")
    if "chat" in results:
        lines += [
            "## 对话工具选择 + Prompt V1/V2",
            "",
            "| Prompt | 工具选择准确率 | 多余调用/例 | 格式率 | 延迟 |",
            "|---|---|---|---|---|",
        ]
        for v, agg in results["chat"].items():
            lines.append(
                f"| {v} | {agg['tool_selection_accuracy']} | {agg['avg_extra_tools']} | {agg['format_rate']} | {agg['avg_latency_ms']}ms |"
            )
        lines += [
            "",
            "> Stub 决策下 V1/V2 行为一致；真实模型对照需 key（R-2 验证脚本）。",
            "",
        ]
    if "memory" in results:
        lines += [
            "## 记忆对照（Window vs Summary）",
            "",
            "| 模式 | 事实保持率 | 压缩率 |",
            "|---|---|---|",
        ]
        for r in results["memory"]:
            lines.append(
                f"| {r['mode']} | {r['fact_retention_rate']} | {r['compression_ratio'] if r['compression_ratio'] is not None else 'N/A'} |"
            )
        lines.append("")
    if "ops" in results:
        lines += [
            "## 运维双变体（6 场景）",
            "",
            "| 场景 | 变体 | 步骤 | Replan | 证据 |",
            "|---|---|---|---|---|",
        ]
        for r in results["ops"]:
            lines.append(
                f"| {r['scenario']} | {r['variant']} | {r['step_count']} | {r['replan_count']} | {r['evidence_count']} |"
            )
        lines.append("")
    path.write_text("\n".join(lines), encoding="utf-8")
    return path


def main() -> None:
    parser = argparse.ArgumentParser(description="OnCall Agent 评测（AC-11）")
    parser.add_argument(
        "suite",
        nargs="?",
        default="all",
        choices=["rag", "chat", "memory", "ops", "all"],
    )
    parser.add_argument("--variants", default="A,B,C,D")
    parser.add_argument("--out", type=Path, default=Path("reports/evals"))
    parser.add_argument("--limit", type=int, default=0)
    args = parser.parse_args()

    out_dir = args.out
    results: dict = {}
    if args.suite in ("rag", "all"):
        runner = EvalRunner(
            Path("data/evals/rag/v2"),
            [v.strip() for v in args.variants.split(",")],
            out_dir,
            args.limit,
        )
        reports = runner.run()
        results["rag"] = {v: r.aggregate() for v, r in reports.items()}
        runner.write(reports)
    if args.suite in ("chat", "all"):
        rows = asyncio.run(run_chat_eval(Path("data/evals/chat/v1"), out_dir))
        results["chat"] = chat_aggregate(rows)
        _write_jsonl(out_dir, "chat", rows)
    if args.suite in ("memory", "all"):
        rows = asyncio.run(run_memory_eval(out_dir))
        results["memory"] = [r for r in rows]
        _write_jsonl(out_dir, "memory", rows)
    if args.suite in ("ops", "all"):
        rows = asyncio.run(
            run_ops_eval(
                Path("data/incidents"), out_dir, ["react", "plan_execute_replan"]
            )
        )
        results["ops"] = rows
        asyncio.run(
            __import__(
                "oncall_agent.evaluation.ops_runner", fromlist=["write_ops_report"]
            ).write_ops_report(rows, out_dir)
        )

    print("=" * 60)
    print("评测汇总（Stub 模式）")
    print("=" * 60)
    for k, v in results.items():
        print(f"[{k}] {json.dumps(v, ensure_ascii=False)[:300]}")
    if args.suite == "all":
        p = _write_summary(out_dir, results)
        print(f"汇总报告: {p}")


if __name__ == "__main__":
    main()
