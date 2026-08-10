/**
 * 运维事件流（GET + 原生 EventSource，M0-V6 形态）。
 * M4 实现约束 1：reducer 按稳定字段 event_id 合并——断线重连（浏览器原生
 * Last-Event-ID 续传）后到达的重复事件自动去重，不依赖接收顺序。
 */
import { useEffect, useReducer } from "react";

export interface OpsEvent {
  id: number;
  event: string;
  data: Record<string, unknown>;
}

export interface OpsEventsState {
  status: "idle" | "open" | "error";
  events: OpsEvent[];
  error: string | null;
}

type Action = { type: "append"; event: OpsEvent } | { type: "status"; status: OpsEventsState["status"]; error?: string };

const initial: OpsEventsState = { status: "idle", events: [], error: null };

export function opsEventsReducer(state: OpsEventsState, action: Action): OpsEventsState {
  if (action.type === "status") return { ...state, status: action.status, error: action.error ?? null };
  const ev = action.event;
  // 稳定字段合并：重复 id（重连重放）去重，插入有序
  if (state.events.some((e) => e.id === ev.id)) return state;
  const events = [...state.events, ev].sort((a, b) => a.id - b.id);
  return { ...state, events, status: "open" };
}

export function useOpsEvents(taskId: string | null) {
  const [state, dispatch] = useReducer(opsEventsReducer, initial);

  useEffect(() => {
    if (!taskId) return;
    dispatch({ type: "status", status: "open" });
    const es = new EventSource(`/api/v1/ops/tasks/${taskId}/events`);
    // 后端发送命名事件（event: plan_created 等）——onmessage 只接收匿名事件，须按名注册
    const TYPES = ["task_status", "plan_created", "step_started", "step_completed", "replan", "approval_required", "report", "done", "error"];
    const handle = (msg: MessageEvent) => {
      try {
        dispatch({
          type: "append",
          event: { id: Number(msg.lastEventId) || Date.now(), event: (msg as unknown as { type?: string }).type ?? "message", data: JSON.parse(String(msg.data)) },
        });
      } catch {
        /* heartbeat/非 JSON 忽略 */
      }
    };
    for (const t of TYPES) es.addEventListener(t, handle);
    es.onmessage = (msg) => {
      try {
        dispatch({ type: "append", event: { id: Number(msg.lastEventId) || Date.now(), event: "message", data: JSON.parse(String(msg.data)) } });
      } catch {
        /* 忽略 */
      }
    };
    es.onopen = () => dispatch({ type: "status", status: "open" });
    es.onerror = () => dispatch({ type: "status", status: "error", error: "连接中断，浏览器将自动按 Last-Event-ID 重连" });
    return () => es.close();
  }, [taskId]);

  return state;
}
