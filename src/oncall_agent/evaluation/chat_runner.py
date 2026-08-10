"""对话工具选择评测（AC-11 Agent 指标 + Prompt V1/V2 对照）。

- 数据集 data/evals/chat/v1：每例 expected_tools
- 指标：工具选择准确率（expected==called 全中率）、多余调用率、格式正确率
- Prompt V1/V2 双版本对照：Stub 决策下两版本行为一致（如实标注），真实模型对照需 key（R-2）
"""

from __future__ import annotations

import json
import time
from pathlib import Path

from oncall_agent.application.chat_service import ChatService
from oncall_agent.config import Settings
from oncall_agent.domain.chat import MemoryMode
from oncall_agent.infrastructure.db.database import init_db, make_session_factory
from oncall_agent.infrastructure.models.factory import ModelFactory

PROMPT_VERSIONS = ("v1", "v2")


async def run_chat_eval(dataset_dir: Path, out_dir: Path) -> list[dict]:
    import tempfile

    work = Path(tempfile.mkdtemp(prefix="chat_eval_"))
    questions = [
        json.loads(line)
        for line in (dataset_dir / "questions.jsonl")
        .read_text(encoding="utf-8")
        .splitlines()
        if line.strip()
    ]
    rows: list[dict] = []
    for version in PROMPT_VERSIONS:
        settings = Settings(
            database_url=f"sqlite+aiosqlite:///{work / f'{version}.db'}",
            checkpoint_path=str(work / f"ck_{version}.db"),
            chat_prompt_version=version,
        )
        await init_db(settings.database_url)
        svc = ChatService(
            settings,
            make_session_factory(settings.database_url),
            ModelFactory(settings),
        )
        for q in questions:
            start = time.monotonic()
            r = await svc.chat(
                f"eval-{version}-{q['id']}",
                q["message"],
                MemoryMode.WINDOW,
                "kb_default",
            )
            latency_ms = (time.monotonic() - start) * 1000
            called = sorted(t["name"] for t in r["tool_calls"])
            expected = sorted(q["expected_tools"])
            rows.append(
                {
                    "id": q["id"],
                    "prompt_version": version,
                    "expected_tools": expected,
                    "called_tools": called,
                    "exact_match": called == expected,
                    "extra_tools": [t for t in called if t not in expected],
                    "format_ok": all(
                        t["status"] in ("success", "error", "validation_error")
                        for t in r["tool_calls"]
                    ),
                    "latency_ms": round(latency_ms, 1),
                }
            )
    return rows


def aggregate(rows: list[dict]) -> dict:
    per_version: dict[str, list[dict]] = {}
    for r in rows:
        per_version.setdefault(r["prompt_version"], []).append(r)
    out: dict = {}
    for v, rs in per_version.items():
        n = len(rs)
        exact = sum(1 for r in rs if r["exact_match"]) / n
        extra = sum(len(r["extra_tools"]) for r in rs) / n
        fmt = sum(1 for r in rs if r["format_ok"]) / n
        out[v] = {
            "tool_selection_accuracy": round(exact, 4),
            "avg_extra_tools": round(extra, 4),
            "format_rate": round(fmt, 4),
            "avg_latency_ms": round(sum(r["latency_ms"] for r in rs) / n, 1),
        }
    return out
