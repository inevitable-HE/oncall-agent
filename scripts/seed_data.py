"""数据修复/种子脚本（U-3）：UTF-8 安全上传预置文档 + 清理乱码文档。

用法：uv run python scripts/seed_data.py [--reset]
- 默认：删除 title 为乱码/异常的全部文档，再按正确 title 上传预置 5 份
- --reset：清空 data/ 重建（更彻底，需后端停止时使用）
"""

# -*- coding: utf-8 -*-
from __future__ import annotations

import argparse
import json
import sys
import urllib.request
from pathlib import Path

BASE = "http://localhost:8000/api/v1/documents"
KNOWLEDGE = Path(__file__).resolve().parent.parent / "data" / "knowledge"


def api(
    path: str, method: str = "GET", data: dict | None = None, files: dict | None = None
):
    if files:
        boundary = "----oncallseed"
        body = b""
        for name, (filename, content, mime) in files.items():
            body += f"--{boundary}\r\n".encode()
            body += f'Content-Disposition: form-data; name="{name}"; filename="{filename}"\r\n'.encode()
            body += f"Content-Type: {mime}\r\n\r\n".encode()
            body += content + b"\r\n"
        body += f"--{boundary}--\r\n".encode()
        req = urllib.request.Request(
            path,
            data=body,
            headers={"Content-Type": f"multipart/form-data; boundary={boundary}"},
            method=method,
        )
    else:
        payload = json.dumps(data).encode() if data is not None else None
        req = urllib.request.Request(
            path,
            data=payload,
            headers={"Content-Type": "application/json"},
            method=method,
        )
    try:
        with urllib.request.urlopen(req, timeout=120) as resp:
            return json.loads(resp.read().decode())
    except urllib.error.HTTPError as e:
        return {"error": e.code, "body": e.read().decode()[:200]}


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--reset", action="store_true", help="清空 data/ 重建（后端需停止）"
    )
    args = parser.parse_args()

    if args.reset:
        import shutil

        for name in ("oncall.db", "milvus_lite.db", "checkpoint.db"):
            p = Path(__file__).resolve().parent.parent / "data" / name
            if p.exists():
                if p.is_dir():
                    shutil.rmtree(p)
                else:
                    p.unlink()
        print(
            "[seed] 已清空运行时数据，请运行 alembic upgrade head 后重启后端再执行本脚本（不带 --reset）"
        )
        return 0

    # 1. 清理异常 title 文档（乱码等：非预期文件名）
    items = api(BASE).get("items", [])
    expected = {
        "支付服务告警处理手册.md",
        "订单服务接入手册.md",
        "库存服务操作手册.md",
        "数据库连接池配置指南.md",
    }
    for item in items:
        if item["title"] not in expected:
            r = api(f"{BASE}/{item['document_id']}", method="DELETE")
            print(f"[seed] 删除异常文档: {item['title']!r} → {r}")

    # 2. 按正确 title 上传（UTF-8 安全，规避 curl/GBK 问题）
    uploads = [
        ("payment-service-runbook-v1.md", "支付服务告警处理手册.md", False),
        ("payment-service-runbook-v2.md", "支付服务告警处理手册.md", True),
        ("order-service-handbook.md", "订单服务接入手册.md", False),
        ("inventory-service-handbook.md", "库存服务操作手册.md", False),
        ("database-pool-guide.md", "数据库连接池配置指南.md", False),
    ]
    for fname, title, force in uploads:
        content = (KNOWLEDGE / fname).read_bytes()
        url = BASE + "/upload" + ("?force=true" if False else "")
        data = {"knowledge_base_id": "kb_default"}
        # multipart 手动构造（filename 用 UTF-8 字节）
        boundary = "----oncallseed"
        body = b""
        for name, value in data.items():
            body += f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"\r\n\r\n{value}\r\n'.encode()
        body += f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="{title}"\r\nContent-Type: text/markdown\r\n\r\n'.encode()
        body += content + b"\r\n--" + boundary.encode() + b"--\r\n"
        req = urllib.request.Request(
            url,
            data=body,
            headers={"Content-Type": f"multipart/form-data; boundary={boundary}"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=180) as resp:
                d = json.loads(resp.read().decode())
            print(
                f"[seed] {title} → {d.get('status')} {d.get('chunk_count')} chunks (force={force}, skipped={d.get('skipped')})"
            )
        except urllib.error.HTTPError as e:
            print(f"[seed] {title} 失败: HTTP {e.code} {e.read().decode()[:120]}")
            return 1

    # 3. 最终列表
    items = api(BASE).get("items", [])
    print("[seed] 最终文档列表:")
    for i in items:
        print(f"  - {i['title']}（{i['version_count']} 版本）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
