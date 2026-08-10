/**
 * chatReducer 单测（M4 实现约束 1）：基于稳定 event id 合并，与接收顺序无关。
 */
import { describe, expect, it } from "vitest";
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

const ev = (id: number, event: string, data: Record<string, unknown>) => ({ id, event, data });

describe("chatReducer 稳定字段合并", () => {
  it("乱序 token 按 id 组装答案（不依赖接收顺序）", () => {
    let s = chatReducer(initial, { type: "append", event: ev(5, "token", { text: "世界" }) });
    s = chatReducer(s, { type: "append", event: ev(2, "token", { text: "你好" }) });
    s = chatReducer(s, { type: "append", event: ev(3, "token", { text: "，" }) });
    expect(s.answer).toBe("你好，世界");
  });

  it("重复 id 去重（重连/重试场景）", () => {
    let s = chatReducer(initial, { type: "append", event: ev(2, "token", { text: "A" }) });
    s = chatReducer(s, { type: "append", event: ev(2, "token", { text: "B" }) });
    expect(s.answer).toBe("A");
    expect(s.events).toHaveLength(1);
  });

  it("tool_start/tool_result 按 call_id 合并", () => {
    let s = chatReducer(initial, { type: "append", event: ev(1, "metadata", { trace_id: "tr_1", model: "fake", started_at: "t" }) });
    s = chatReducer(s, { type: "append", event: ev(2, "tool_start", { tool_name: "query_knowledge_base", call_id: "c1", arguments_summary: "{...}" }) });
    s = chatReducer(s, { type: "append", event: ev(3, "tool_result", { tool_name: "query_knowledge_base", call_id: "c1", status: "success", summary: "ok", duration_ms: 12 }) });
    expect(s.toolCalls).toHaveLength(1);
    expect(s.toolCalls[0]).toMatchObject({ status: "success", duration_ms: 12 });
    expect(s.trace?.trace_id).toBe("tr_1");
  });

  it("done 与 error 终态", () => {
    let s = chatReducer(initial, { type: "append", event: ev(1, "done", { resource_url: "/x", usage: null, duration_ms: 300 }) });
    expect(s.status).toBe("done");
    expect(s.duration_ms).toBe(300);

    let e = chatReducer(initial, { type: "append", event: ev(1, "error", { code: "MCP_UNAVAILABLE", message: "连接失败", trace_id: "tr" }) });
    expect(e.status).toBe("error");
    expect(e.error).toContain("MCP_UNAVAILABLE");
  });

  it("citation 按 id 顺序收集", () => {
    let s = chatReducer(initial, { type: "append", event: ev(2, "citation", { citation_id: "D2-C1", source_name: "b.md", page_number: 2, title_path: [], version_id: "v" }) });
    s = chatReducer(s, { type: "append", event: ev(1, "citation", { citation_id: "D1-C0", source_name: "a.md", page_number: 1, title_path: [], version_id: "v" }) });
    expect(s.citations.map((c) => c.citation_id)).toEqual(["D1-C0", "D2-C1"]);
  });
});
