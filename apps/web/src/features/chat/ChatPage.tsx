import { useEffect, useRef, useState } from "react";
import { Badge, statusTone } from "../../components/ui/badge";
import { Button } from "../../components/ui/button";
import { Card, CardTitle } from "../../components/ui/card";
import { useChatStream } from "./useChatStream";

export function ChatPage() {
  const { state, send } = useChatStream();
  const [sessionId, setSessionId] = useState("demo-session");
  const [memoryMode, setMemoryMode] = useState("window");
  const [input, setInput] = useState("");
  const [messages, setMessages] = useState<Array<{ role: string; content: string }>>([]);
  const lastAnswerRef = useRef("");

  // 流结束后将最终回答落为消息气泡（state 由 reducer 更新，避免过时闭包）
  useEffect(() => {
    if (state.status === "done" && state.answer && state.answer !== lastAnswerRef.current) {
      lastAnswerRef.current = state.answer;
      setMessages((m) => [...m, { role: "assistant", content: state.answer }]);
    }
  }, [state.status, state.answer]);

  const submit = async () => {
    const msg = input.trim();
    if (!msg || state.status === "streaming") return;
    setMessages((m) => [...m, { role: "user", content: msg }]);
    setInput("");
    await send(sessionId, msg, memoryMode);
  };

  return (
    <div className="grid gap-4 lg:grid-cols-3">
      <div className="lg:col-span-2 space-y-4">
        <Card>
          <CardTitle>智能对话（ReAct 工具循环 + 引用）</CardTitle>
          <div className="mb-3 flex flex-wrap items-center gap-2 text-sm">
            <label className="flex items-center gap-1">
              session
              <input
                className="rounded border px-2 py-1 text-sm"
                value={sessionId}
                onChange={(e) => setSessionId(e.target.value)}
              />
            </label>
            <label className="flex items-center gap-1">
              memory
              <select className="rounded border px-2 py-1 text-sm" value={memoryMode} onChange={(e) => setMemoryMode(e.target.value)}>
                <option value="window">window</option>
                <option value="summary">summary</option>
              </select>
            </label>
            {state.trace && <span className="text-xs text-slate-500">trace: {state.trace.trace_id}</span>}
          </div>

          {/* 消息区 */}
          <div className="mb-3 max-h-96 space-y-2 overflow-y-auto rounded border p-3">
            {messages.map((m, i) => (
              <div key={i} className={m.role === "user" ? "text-right" : ""}>
                <span className={`inline-block max-w-[85%] rounded-lg px-3 py-2 text-sm ${m.role === "user" ? "bg-blue-600 text-white" : "bg-slate-100"}`}>
                  {m.content}
                </span>
              </div>
            ))}
            {state.status === "streaming" && (
              <div className="bg-slate-100 rounded-lg px-3 py-2 text-sm">{state.answer}<span className="animate-pulse">▌</span></div>
            )}
            {state.error && (
              <div className="rounded border border-red-200 bg-red-50 p-2 text-sm text-red-700">
                {state.error}
                <Button variant="outline" className="ml-2" onClick={() => send(sessionId, input, memoryMode)}>重试</Button>
              </div>
            )}
          </div>

          <div className="flex gap-2">
            <input
              className="flex-1 rounded border px-3 py-2 text-sm"
              placeholder="输入消息，例如：订单服务当前状态以及相关处理手册"
              value={input}
              onChange={(e) => setInput(e.target.value)}
              onKeyDown={(e) => e.key === "Enter" && submit()}
            />
            <Button onClick={submit} disabled={state.status === "streaming"}>
              {state.status === "streaming" ? "思考中…" : "发送"}
            </Button>
          </div>
        </Card>

        {state.citations.length > 0 && (
          <Card>
            <CardTitle>引用（Citations）</CardTitle>
            <ul className="space-y-1 text-sm">
              {state.citations.map((c) => (
                <li key={c.citation_id} className="flex gap-2">
                  <Badge tone="blue">{c.citation_id}</Badge>
                  <span>{c.source_name}</span>
                  {c.page_number != null && <span className="text-slate-500">第{c.page_number}页</span>}
                  {c.title_path.length > 0 && <span className="text-slate-500">{c.title_path.join(" / ")}</span>}
                  <span className="text-xs text-slate-400">v{c.version_id.slice(-6)}</span>
                </li>
              ))}
            </ul>
          </Card>
        )}
      </div>

      {/* 工具调用时间线 */}
      <Card>
        <CardTitle>工具调用（Tool Calling）</CardTitle>
        {state.toolCalls.length === 0 ? (
          <p className="text-sm text-slate-400">暂无工具调用</p>
        ) : (
          <ul className="space-y-2 text-sm">
            {state.toolCalls.map((t) => (
              <li key={t.call_id} className="rounded border p-2">
                <div className="flex items-center justify-between">
                  <span className="font-medium">{t.tool_name}</span>
                  <Badge tone={statusTone(t.status)}>{t.status}</Badge>
                </div>
                {t.arguments_summary && <div className="mt-1 break-all text-xs text-slate-500">args: {t.arguments_summary}</div>}
                {t.summary && <div className="mt-1 break-all text-xs text-slate-600">{t.summary}</div>}
                {t.duration_ms != null && <div className="text-xs text-slate-400">{t.duration_ms}ms</div>}
              </li>
            ))}
          </ul>
        )}
      </Card>
    </div>
  );
}
