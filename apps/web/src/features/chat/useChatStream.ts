/**
 * POST + Fetch 流式消费 /chat/stream（M0-V6 约束：EventSource 只支持 GET，聊天必须 Fetch）。
 * 逐行解析 SSE（event:/data:/id:），按稳定 id 分发给 reducer。
 */
import { useReducer, useRef } from "react";
import { chatReducer, type ChatStreamState } from "./chatReducer";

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

export function useChatStream() {
  const [state, dispatch] = useReducer(chatReducer, initial);
  const abortRef = useRef<AbortController | null>(null);

  async function send(sessionId: string, message: string, memoryMode: string) {
    abortRef.current?.abort();
    const controller = new AbortController();
    abortRef.current = controller;
    dispatch({ type: "reset" });
    try {
      const resp = await fetch("/api/v1/chat/stream", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ session_id: sessionId, message, memory_mode: memoryMode, knowledge_base_id: "kb_default" }),
        signal: controller.signal,
      });
      if (!resp.ok || !resp.body) {
        const body = await resp.json().catch(() => null);
        dispatch({
          type: "append",
          event: { id: 1, event: "error", data: { code: "HTTP_ERROR", message: body?.error?.message ?? `HTTP ${resp.status}` } },
        });
        return;
      }
      const reader = resp.body.getReader();
      const decoder = new TextDecoder();
      let buffer = "";
      let block: { id?: string; event?: string; data?: string } = {};

      const flush = () => {
        if (block.event && block.data) {
          dispatch({
            type: "append",
            event: {
              id: block.id ? Number(block.id) : Date.now(),
              event: block.event,
              data: JSON.parse(block.data),
            },
          });
        }
        block = {};
      };

      for (;;) {
        const { done, value } = await reader.read();
        if (done) break;
        buffer += decoder.decode(value, { stream: true });
        const lines = buffer.split("\n");
        buffer = lines.pop() ?? "";
        for (const raw of lines) {
          const line = raw.replace(/\r$/, ""); // sse-starlette 行尾 \r\n
          if (line.startsWith("event:")) block.event = line.slice(6).trim();
          else if (line.startsWith("id:")) block.id = line.slice(3).trim();
          else if (line.startsWith("data:")) block.data = line.slice(5).trim();
          else if (line === "") flush();
        }
      }
      if (buffer.trim()) flush();
    } catch (e) {
      if ((e as Error).name !== "AbortError") {
        dispatch({
          type: "append",
          event: { id: Date.now(), event: "error", data: { code: "NETWORK_ERROR", message: String((e as Error).message) } },
        });
      }
    }
  }

  return { state, send };
}
