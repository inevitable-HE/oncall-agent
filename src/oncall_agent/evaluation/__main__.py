"""CLI 入口：uv run python -m oncall_agent.evaluation [--variants A,C,D] ..."""

from __future__ import annotations

import argparse
from pathlib import Path

from oncall_agent.evaluation.runner import EvalRunner


def main() -> None:
    parser = argparse.ArgumentParser(
        description="RAG 评测 runner（M1 pipeline 验证版，Supporting capability）"
    )
    parser.add_argument("--dataset", type=Path, default=Path("data/evals/rag/v1"))
    parser.add_argument(
        "--variants",
        default="A,B,C,D",
        help="逗号分隔: A(dense) B(bm25) C(fusion) D(fusion+rerank)",
    )
    parser.add_argument("--out", type=Path, default=Path("reports/evals"))
    parser.add_argument(
        "--limit", type=int, default=0, help="仅跑前 N 条问题（0=全部）"
    )
    args = parser.parse_args()

    variants = [v.strip() for v in args.variants.split(",") if v.strip()]
    runner = EvalRunner(args.dataset, variants, args.out, args.limit)
    reports = runner.run()
    paths = runner.write(reports)

    print("=" * 60)
    print("RAG Eval（M1 pipeline 验证）")
    print("=" * 60)
    for variant, vr in reports.items():
        agg = vr.aggregate()
        print(
            f"变体 {variant}: recall@{len(vr.results)}= {agg['recall_at_k']}, "
            f"MRR= {agg['mrr']}, cit-P= {agg['citation_precision']}, "
            f"cit-R= {agg['citation_recall']}, 拒答= {agg['refusal_accuracy']}, "
            f"latency= {agg['avg_latency_ms']}ms"
        )
    for p in paths:
        print(f"产出: {p}")


if __name__ == "__main__":
    main()
