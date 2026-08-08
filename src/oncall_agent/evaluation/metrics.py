"""评测指标（Spec 001 §8.3）：Recall@K / MRR / citation P/R / 拒答正确率。"""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class QuestionResult:
    question_id: str
    answerable: bool
    retrieved_docs: list[str]  # 检索阶段 top-k 去重文档名（fusion 序）
    cited_docs: list[str]  # 引用文档名（去重，保持顺序）
    insufficient: bool
    latency_ms: float
    recall_at_k: float = 0.0
    mrr: float = 0.0
    citation_precision: float = 0.0
    citation_recall: float = 0.0
    refusal_correct: bool = False


@dataclass
class VariantReport:
    variant: str
    results: list[QuestionResult] = field(default_factory=list)

    def aggregate(self) -> dict:
        n = len(self.results)
        if n == 0:
            return {}
        answerable = [r for r in self.results if r.answerable]
        unanswerable = [r for r in self.results if not r.answerable]
        return {
            "questions": n,
            "recall_at_k": round(
                sum(r.recall_at_k for r in answerable) / len(answerable), 4
            )
            if answerable
            else None,
            "mrr": round(sum(r.mrr for r in answerable) / len(answerable), 4)
            if answerable
            else None,
            "citation_precision": round(
                sum(r.citation_precision for r in answerable) / len(answerable), 4
            )
            if answerable
            else None,
            "citation_recall": round(
                sum(r.citation_recall for r in answerable) / len(answerable), 4
            )
            if answerable
            else None,
            "refusal_accuracy": round(
                sum(1 for r in unanswerable if r.refusal_correct) / len(unanswerable), 4
            )
            if unanswerable
            else None,
            "avg_latency_ms": round(sum(r.latency_ms for r in self.results) / n, 1),
        }


def compute_question_metrics(
    question_id: str,
    *,
    answerable: bool,
    expected_docs: set[str],
    retrieved_docs: list[str],
    cited_docs: list[str],
    insufficient: bool,
    latency_ms: float,
) -> QuestionResult:
    r = QuestionResult(
        question_id=question_id,
        answerable=answerable,
        retrieved_docs=retrieved_docs,
        cited_docs=cited_docs,
        insufficient=insufficient,
        latency_ms=latency_ms,
    )
    if answerable and expected_docs:
        hits = [i for i, d in enumerate(retrieved_docs) if d in expected_docs]
        r.recall_at_k = len({retrieved_docs[i] for i in hits} & expected_docs) / len(
            expected_docs
        )
        r.mrr = 1.0 / (hits[0] + 1) if hits else 0.0
        cited_set = set(cited_docs)
        if cited_set:
            r.citation_precision = len(cited_set & expected_docs) / len(cited_set)
        r.citation_recall = len(cited_set & expected_docs) / len(expected_docs)
    else:
        # 无答案问题：正确拒答 = insufficient 为真
        r.refusal_correct = insufficient
    return r
