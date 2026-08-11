"""配置检查（M5-3）：Settings 字段与 .env.example 一致性、密钥缺失告警（degraded 不崩溃）、
非法值、MILVUS_URI 环境冲突提醒。纳入 CI。"""

from __future__ import annotations

import os
import re
import sys
from pathlib import Path

from oncall_agent.config import Settings

ROOT = Path(__file__).resolve().parent.parent

# Windows GBK 控制台兼容：统一 UTF-8 输出
import sys as _sys

if hasattr(_sys.stdout, "reconfigure"):
    try:
        _sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except (OSError, ValueError):
        pass


def main() -> int:
    issues: list[str] = []
    s = Settings()
    print(
        f"[config] APP_ENV={s.app_env} LLM_PROVIDER={s.llm_provider} EMBEDDING_PROVIDER={s.embedding_provider}"
    )

    # 1. .env.example 与 Settings 字段一致性
    env_example = (ROOT / ".env.example").read_text(encoding="utf-8")
    example_vars = set(re.findall(r"^([A-Z_]+)=", env_example, re.MULTILINE))
    settings_vars = set()
    for name, field in Settings.model_fields.items():
        alias = field.validation_alias
        if alias is not None and isinstance(alias, str):
            settings_vars.add(alias)
        else:
            settings_vars.add(name.upper())
    missing_in_example = sorted(v for v in settings_vars if v not in example_vars)
    stale_in_example = sorted(v for v in example_vars if v not in settings_vars)
    if missing_in_example:
        issues.append(f".env.example 缺少字段: {missing_in_example}")
    if stale_in_example:
        issues.append(f".env.example 存在已废弃字段: {stale_in_example}")

    # 2. 密钥缺失 → 告警（degraded 而非崩溃，V1 结论）
    if s.llm_provider != "fake" and not s.llm_api_key:
        issues.append(
            f"LLM_API_KEY 未配置（provider={s.llm_provider}）→ 运行将标记 degraded"
        )
    if s.embedding_provider != "fake" and not s.embedding_api_key:
        issues.append("EMBEDDING_API_KEY 未配置 → 运行将标记 degraded")

    # 3. MILVUS_URI 环境冲突提醒（M1 记录：pymilvus 自身 Config 读取同名 env）
    if "MILVUS_URI" in os.environ and not os.environ["MILVUS_URI"].startswith(
        ("http://", "https://")
    ):
        issues.append(
            "检测到环境变量 MILVUS_URI（非 http）——与 pymilvus 自身 Config 冲突，请改用 ONCALL_MILVUS_URI"
        )

    # 4. 非法值检查（确定性规则）
    if s.agent_max_tool_calls < 1:
        issues.append(f"AGENT_MAX_TOOL_CALLS 非法: {s.agent_max_tool_calls}")
    if s.ops_max_steps < 1 or s.ops_max_replans < 1:
        issues.append(
            f"OPS 上限非法: steps={s.ops_max_steps} replans={s.ops_max_replans}"
        )

    for msg in issues:
        print(f"[config] ⚠ {msg}")
    if not issues:
        print("[config] ✓ 全部通过")
        return 0
    # 密钥缺失等为告警不阻塞（degraded 语义）；字段缺失/非法值才视为错误
    fatal = [i for i in issues if "缺少字段" in i or "非法" in i or "废弃字段" in i]
    return 1 if fatal else 0


if __name__ == "__main__":
    sys.exit(main())
