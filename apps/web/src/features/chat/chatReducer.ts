/**
 * 聊天 SSE reducer（M4 实现约束 1）：
 * - 事件状态基于稳定字段（SSE event id）合并，不依赖网络接收顺序
 * - 派生字段（answer/citations/toolCalls）从"按 id 排序的事件数组"推导
 * - 重复 id（重连/重试）自动去重
 */
import type { Citation } from "../../types/api";

export interface StreamEvent {
  id: number;
  event: string;
  data: Record<string, unknown>;
}

export interface ToolCallView {
  call_id: string;
  tool_name: string;
  arguments_summary: string | null;
  status: string;
  summary: string | null;
  duration_ms: number | null;
}

export interface ChatStreamState {
  status: "idle" | "streaming" | "done" | "error";
  events: StreamEvent[];
  answer: string;
  citations: Citation[];
  toolCalls: ToolCallView[];
  error: string | null;
  trace: { trace_id: string; model: string; started_at: string } | null;
  duration_ms: number | null;
}

export type ChatAction = { type: "append"; event: StreamEvent } | { type: "reset" };

const initial: ChatStreamState = {
  status: "idle",
  events: [],
  answer: "",
  citations: [],
  toolCalls: [],
  error: null,
  trace: null,
  duration_ms: null,
};

export function chatReducer(state: ChatStreamState, action: ChatAction): ChatStreamState {
  if (action.type === "reset") return initial;

  const ev = action.event;
  // 稳定字段合并：按 id 插入有序位置；重复 id 去重（重连/重试场景）
  if (state.events.some((e) => e.id === ev.id)) return state;
  const events = [...state.events, ev].sort((a, b) => a.id - b.id);

  return { ...derive(events), events };
}

function derive(events: StreamEvent[]): ChatStreamState {
  const out: ChatStreamState = { ...initial };
  const tokens: Array<{ id: number; text: string }> = [];
  const toolMap = new Map<string, ToolCallView>();
  const citationOrder: Citation[] = [];
  let doneSeen = false;
  let errorSeen: string | null = null;

  for (const e of events) {
    const d = e.data as Record<string, any>;
    switch (e.event) {
      case "metadata":
        out.trace = { trace_id: String(d.trace_id), model: String(d.model), started_at: String(d.started_at) };
        break;
      case "token":
        tokens.push({ id: e.id, text: String(d.text ?? "") });
        break;
      case "tool_start":
        toolMap.set(String(d.call_id), {
          call_id: String(d.call_id),
          tool_name: String(d.tool_name),
          arguments_summary: d.arguments_summary ? String(d.arguments_summary) : null,
          status: "running",
          summary: null,
          duration_ms: null,
        });
        break;
      case "tool_result": {
        const prev = toolMap.get(String(d.call_id));
        toolMap.set(String(d.call_id), {
          call_id: String(d.call_id),
          tool_name: prev?.tool_name ?? String(d.tool_name ?? ""),
          arguments_summary: prev?.arguments_summary ?? null,
          status: String(d.status),
          summary: d.summary ? String(d.summary) : null,
          duration_ms: d.duration_ms != null ? Number(d.duration_ms) : null,
        });
        break;
      }
      case "citation":
        citationOrder.push(d as unknown as Citation);
        break;
      case "done":
        doneSeen = true;
        out.duration_ms = d.duration_ms != null ? Number(d.duration_ms) : null;
        break;
      case "error":
        errorSeen = `${String(d.code)}: ${String(d.message)}`;
        break;
    }
  }

  out.events = events;
  out.answer = tokens.sort((a, b) => a.id - b.id).map((t) => t.text).join("");
  out.citations = citationOrder;
  out.toolCalls = [...toolMap.values()];
  if (errorSeen) {
    out.status = "error";
    out.error = errorSeen;
  } else if (doneSeen) {
    out.status = "done";
  } else if (events.length > 0) {
    out.status = "streaming";
  }
  return out;
}
