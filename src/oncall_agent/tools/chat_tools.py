"""对话 Agent 工具集（全部只读，Spec 002 §2；M3 由 Simulator 替换 get_service_status 实现，契约不变）。"""
from __future__ import annotations

import json
import time
from pathlib import Path

from pydantic import BaseModel, Field

from oncall_agent.application.retrieval_service import RetrievalService
from oncall_agent.domain.rag import RagQueryRequest
from oncall_agent.tools.schemas import ToolResult


class KnowledgeBaseInput(BaseModel):
    query: str = Field(min_length=1, max_length=500)
    top_k: int = Field(default=3, ge=1, le=6)


class CalculateInput(BaseModel):
    expression: str = Field(description="只允许数字、+ - * / ( ) . 的表达式")
    scale: int = Field(default=2, ge=0, le=6)


class ServiceStatusInput(BaseModel):
    service: str = Field(min_length=1, max_length=64)


class KnowledgeTool:
    """query_knowledge_base：复用 M1 RetrievalService（同一服务实例）。"""

    args_schema = KnowledgeBaseInput

    def __init__(self, retrieval: RetrievalService) -> None:
        self._retrieval = retrieval

    async def __call__(self, args: BaseModel) -> ToolResult:
        req = RagQueryRequest(query=args.query, top_k=args.top_k, debug=False)
        answer = await self._retrieval.query(req)
        return ToolResult(
            tool_name="query_knowledge_base",
            status="success",
            data={"answer": answer.answer, "insufficient_evidence": answer.insufficient_evidence},
            citations=answer.citations,
        )


class CalculateTool:
    """安全计算器（V4 白名单校验，确定性）。"""

    args_schema = CalculateInput

    async def __call__(self, args: BaseModel) -> ToolResult:
        safe = args.expression.replace(" ", "")
        if not all(c in "0123456789+-*/()." for c in safe):
            return ToolResult(
                tool_name="calculate", status="error", error=f"非法表达式字符: {args.expression}"
            )
        try:
            value = eval(safe, {"__builtins__": {}}, {})  # noqa: S307 — 已白名单校验
        except Exception as e:  # noqa: BLE001
            return ToolResult(tool_name="calculate", status="error", error=f"表达式求值失败: {e}")
        return ToolResult(
            tool_name="calculate",
            status="success",
            data={"result": f"{value:.{args.scale}f}"},
        )


class ServiceStatusTool:
    """get_service_status（冻结要求 4）：M2 为确定性 fixture 只读工具；
    M3 由 Incident Simulator 替换实现，Tool contract 不变。"""

    args_schema = ServiceStatusInput

    def __init__(self, fixtures_dir: Path | None = None) -> None:
        self._fixtures = Path(fixtures_dir) if fixtures_dir else Path("data/fixtures/services.json")

    async def __call__(self, args: BaseModel) -> ToolResult:
        try:
            data = json.loads(self._fixtures.read_text(encoding="utf-8"))
        except Exception as e:  # noqa: BLE001
            return ToolResult(
                tool_name="get_service_status", status="error", error=f"服务状态数据不可用: {e}"
            )
        status = data.get(args.service)
        if status is None:
            return ToolResult(
                tool_name="get_service_status",
                status="error",
                error=f"未知服务: {args.service}",
            )
        return ToolResult(
            tool_name="get_service_status",
            status="success",
            data={"service": args.service, "status": status["status"], "updated_at": status["updated_at"]},
        )
