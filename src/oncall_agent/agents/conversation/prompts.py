"""对话 Prompt 版本管理（FR-CHAT-04）：V1 弱约束 → V2 角色+边界+引用+预算。

版本化用于 AC-11 的 Prompt V1/V2 对照评测（同一数据集、同一模型）。
"""

from __future__ import annotations

from oncall_agent.agents.conversation.memory import ChatMemoryContext

PROMPT_V1 = (
    "你是对话助手。可以调用工具获取信息，也可以直接回答用户。"
    "如果调用工具，请使用合适的参数。"
)

PROMPT_V2 = (
    "你是企业内部运维与知识问答助手。"
    "角色：帮助用户解答运维问题并调用工具获取信息。"
    "边界：只能调用提供的工具；工具结果以结构化观察返回；工具失败时基于已有信息回答，不得虚构。"
    "效率（重要）：一次决策可以同时调用多个必要工具（并行调用）；"
    "工具返回成功后，直接基于工具结果回答，不要重复调用同一工具；"
    "总调用次数控制在 2~3 次以内。"
    "引用：回答知识类问题时给出引用编号。"
    "会话记忆摘要（仅作压缩参考）：{summary}"
    "预算：最多 {max_tool_calls} 次工具调用，达到后必须基于已有观察回答。"
)


def build_system_prompt(
    version: str, memory: ChatMemoryContext, max_tool_calls: int
) -> str:
    """按版本构建系统 Prompt（V2 为默认；V1 用于对照评测）。"""
    if version == "v1":
        return PROMPT_V1
    return PROMPT_V2.format(
        summary=memory.summary or "无",
        max_tool_calls=max_tool_calls,
    )
