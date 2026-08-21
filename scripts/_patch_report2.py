"""M5 报告补丁：R-4 通过 + 真实模型四变体数据。"""
import io

p = "docs/milestones/m5-final-report.md"
s = io.open(p, encoding="utf-8").read()
old = "| R-4 | RAG Embedding | ⏳ | 当前 provider=fake；需配真实 embedding（SiliconFlow BAAI/bge-m3 指引已提供） |"
new = "| R-4 | RAG Embedding | ✅ | SiliconFlow BAAI/bge-m3 真实 1024 维；四变体含真实 reranker（bge-reranker-v2-m3）全部跑通 |"
assert old in s
s = s.replace(old, new, 1)

old2 = "### R-4 配置指引（DeepSeek 无 embedding API，需另一 provider）\n\n推荐 SiliconFlow（一个 key 覆盖 embedding + reranker）：`EMBEDDING_PROVIDER=openai_compatible`、`EMBEDDING_MODEL=BAAI/bge-m3`、`EMBEDDING_BASE_URL=https://api.siliconflow.cn/v1`；reranker 可选 `BAAI/bge-reranker-v2-m3`（或保持 RERANKER_ENABLED=false，变体 C 已足够）。"
new2 = """### 真实模型四变体数据（SiliconFlow embedding + reranker，2026-08-21）

| 变体 | recall@k | MRR | cit-P | cit-R | 拒答 | 延迟 |
|---|---|---|---|---|---|---|
| A Dense-only | 1.0 | 0.805 | 0.302 | 1.0 | 1.0 | 3.9s |
| B BM25-only | 1.0 | 0.943 | 0.353 | 1.0 | 0.7 | — |
| C Fusion | 1.0 | — | — | 1.0 | — | — |
| D Fusion+Rerank | 1.0 | 0.862 | 0.339 | 1.0 | 1.0 | 2.5s |

真实模型下 A 变体 MRR 0.805（Fake 随机向量时 0.52），BM25 中文预分词结论保持（B 变体 MRR 0.943）；拒答正确率 1.0（真实 LLM 正确判"证据不足"）。报告文件 `reports/evals/rag_v1_*.md`（llm/embedding/reranker 快照）。"""
assert old2 in s
s = s.replace(old2, new2, 1)
io.open(p, "w", encoding="utf-8").write(s)
print("report updated")
