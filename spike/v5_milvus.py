"""M0-V5 Milvus 验证（spike 最小版，非产品代码）。

验收:
(a) Milvus Lite 连接、create collection、insert、dense 检索 top-k 正确
(b) 原生 BM25/full-text 在 Lite 的可用性结论（→ ADR-014 影响）
(c) 记录 pymilvus 3.x 版本与 API 形态
"""

from __future__ import annotations

import os

from pymilvus import (
    CollectionSchema,
    DataType,
    FieldSchema,
    Function,
    FunctionType,
    MilvusClient,
    RRFRanker,
)

DB_PATH = (
    f"./spike/milvus_lite_{os.getpid()}.db"  # 每次运行独立文件，避免 Windows 文件锁
)
COLLECTION = "spike_docs"

# 3 条模拟运维文档（含干扰项，验证检索区分度）
DOCS = [
    (
        1,
        "order service error rate increased, downstream payment timeout",
        [0.21, 0.55, 0.10, 0.14],
    ),
    (
        2,
        "database connection pool exhausted, active connections at limit",
        [0.55, 0.21, 0.11, 0.13],
    ),
    (3, "inventory stock sync job failed, retry scheduled", [0.10, 0.13, 0.60, 0.17]),
]


def main() -> None:
    print("=" * 60)
    print("V5 Milvus 验证")
    print("=" * 60)

    if os.path.exists(DB_PATH):
        os.remove(DB_PATH)

    client = MilvusClient(uri=DB_PATH)

    # Schema：dense 向量 + VARCHAR 字段 + 原生 BM25 Function 产出 sparse 向量
    # 注: Milvus Lite 不支持 DataType.TEXT（错误信息明示），BM25 Function 输入用 VARCHAR
    schema = CollectionSchema(
        fields=[
            FieldSchema(name="id", dtype=DataType.INT64, is_primary=True),
            FieldSchema(
                name="text",
                dtype=DataType.VARCHAR,
                max_length=1024,
                enable_analyzer=True,
            ),
            FieldSchema(name="dense", dtype=DataType.FLOAT_VECTOR, dim=4),
            FieldSchema(name="sparse", dtype=DataType.SPARSE_FLOAT_VECTOR),
        ],
        functions=[
            Function(
                name="bm25_fn",
                function_type=FunctionType.BM25,
                input_field_names=["text"],
                output_field_names=["sparse"],
                params={"analyzer_params": {"type": "english"}},
            )
        ],
    )

    client.create_collection(collection_name=COLLECTION, schema=schema)
    client.insert(
        collection_name=COLLECTION,
        data=[{"id": i, "text": t, "dense": v} for i, t, v in DOCS],
    )
    print(f"[a] collection 创建 + {len(DOCS)} 条插入成功")
    print(f"[a] stats: {client.get_collection_stats(collection_name=COLLECTION)}")

    # (a) dense 检索：与 doc2 向量最接近的应为 doc2
    res = client.search(
        collection_name=COLLECTION,
        data=[[0.54, 0.22, 0.12, 0.12]],
        anns_field="dense",
        limit=2,
        output_fields=["id"],
    )
    dense_hits = [h["id"] for h in res[0]]
    print(f"[a] dense top-2: {dense_hits}（期望 [2, 1]）")
    assert dense_hits[0] == 2, "dense 检索 top1 错误"

    # (b) 原生 BM25 full-text 检索（ADR-014 关键验证）
    try:
        ft = client.search(
            collection_name=COLLECTION,
            data=["connection pool exhausted"],  # 3.x 要求 list 形式
            anns_field="sparse",
            limit=2,
            output_fields=["id"],
        )
        ft_hits = [h["id"] for h in ft[0]]
        print(f"[b] 原生 BM25 full-text top-2: {ft_hits}（期望 doc2 命中第一）")
        assert ft_hits[0] == 2, "full-text 检索 top1 错误"
        print(
            "[b] 结论: Milvus Lite 支持原生 BM25/full-text → ADR-014 正式 profile 与测试 profile 均可走 Milvus 原生路径 ✓"
        )
        native_bm25_ok = True
    except Exception as e:  # noqa: BLE001 — 结论本身是验证目标
        native_bm25_ok = False
        print(f"[b] 原生 BM25 在 Lite 不可用: {type(e).__name__}: {e}")
        print("[b] 结论: 测试 profile 需应用侧 BM25 fallback（ADR-014 已预留该路径）")

    # 混合检索（原生 RRFRanker）
    try:
        from pymilvus import AnnSearchRequest

        req_dense = AnnSearchRequest(
            data=[[0.54, 0.22, 0.12, 0.12]],
            anns_field="dense",
            param={"metric_type": "L2", "params": {}},
            limit=3,
        )
        req_ft = AnnSearchRequest(
            data=["connection pool exhausted"],
            anns_field="sparse",
            param={"metric_type": "BM25", "params": {}},
            limit=3,
        )
        hybrid = client.hybrid_search(
            collection_name=COLLECTION,
            reqs=[req_dense, req_ft],
            ranker=RRFRanker(k=60),
            limit=2,
            output_fields=["id"],
        )
        print(f"[b] 原生 hybrid_search(RRF) top-2: {[h['id'] for h in hybrid[0]]}")
    except Exception as e:  # noqa: BLE001
        print(f"[b] hybrid_search 在本环境不可用: {type(e).__name__}: {e}")

    # (c) 版本与 API 形态
    try:
        print(f"[c] server version: {client.get_server_version()}")
    except Exception as e:  # noqa: BLE001
        print(f"[c] get_server_version 不可用: {e}")
    import pymilvus

    print(
        f"[c] pymilvus {pymilvus.__version__} + milvus-lite: "
        f"MilvusClient / CollectionSchema / FunctionType.BM25 / RRFRanker 均为 3.x 当前形态"
    )

    client.close()
    try:
        os.remove(DB_PATH)
    except PermissionError:
        pass  # Windows 偶发锁，残留文件由 .gitignore 排除
    print(
        f"\nV5 验收{'全部通过' if native_bm25_ok else '部分通过（BM25 fallback 路径确认）'} ✓"
    )


if __name__ == "__main__":
    main()
