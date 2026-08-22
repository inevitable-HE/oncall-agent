import { useEffect, useRef, useState } from "react";
import { Badge, statusTone } from "../../components/ui/badge";
import { Button } from "../../components/ui/button";
import { Card } from "../../components/ui/card";
import { useChatStream } from "./useChatStream";

interface Props {
  sessionId: string;
  setSessionId: (v: string) => void;
  memoryMode: string;
  setMemoryMode: (v: string) => void;
}

interface HistoryMessage {
  role: string;
  content: string;
}

export function ChatPage({ sessionId, setSessionId, memoryMode, setMemoryMode }: Props) {
  const { state, send } = useChatStream();
  const [input, setInput] = useState("");
  const [messages, setMessages] = useState<HistoryMessage[]>([]);
  const [historyLoading, setHistoryLoading] = useState(false);
  const lastAnswerRef = useRef("");
  const bottomRef = useRef<HTMLDivElement>(null);

  // U-2：切换会话/刷新时从后端加载历史（业务库 chat_messages 为权威来源）
  useEffect(() => {
    let cancelled = false;
    setHistoryLoading(true);
    setMessages([]);
    lastAnswerRef.current = "";
    fetch(`/api/v1/chat/${encodeURIComponent(sessionId)}/messages`)
      .then((r) => r.json())
      .then((d) => {
        if (!cancelled) setMessages(d.messages ?? []);
      })
      .finally(() => !cancelled && setHistoryLoading(false));
    return () => {
      cancelled = true;
    };
  }, [sessionId]);

  // 流结束后把最终回答落为消息气泡（避免过时闭包）
  useEffect(() => {
    if (state.status === "done" && state.answer && state.answer !== lastAnswerRef.current) {
      lastAnswerRef.current = state.answer;
      setMessages((m) => [...m, { role: "assistant", content: state.answer }]);
    }
  }, [state.status, state.answer]);

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [messages, state.answer]);

  const submit = async () => {
    const msg = input.trim();
    if (!msg || state.status === "streaming") return;
    setMessages((m) => [...m, { role: "user", content: msg }]);
    setInput("");
    await send(sessionId, msg, memoryMode);
  };

  return (
    <div className="mx-auto flex h-[calc(100vh-7rem)] max-w-3xl flex-col gap-3">
      {/* 会话配置条 */}
      <div className="flex flex-wrap items-center gap-3 rounded-lg border bg-white p-2 text-sm">
        <label className="flex items-center gap-1.5">
          <span className="text-slate-500">会话</span>
          <input
            className="w-40 rounded border px-2 py-1 text-sm"
            value={sessionId}
            onChange={(e) => setSessionId(e.target.value)}
            placeholder="输入会话名"
          />
        </label>
        <label className="flex items-center gap-1.5">
          <span className="text-slate-500">记忆</span>
          <select className="rounded border px-2 py-1 text-sm" value={memoryMode} onChange={(e) => setMemoryMode(e.target.value)}>
            <option value="window">window（近期对话）</option>
            <option value="summary">summary（摘要+近期）</option>
          </select>
        </label>
        {state.trace && <span className="ml-auto text-xs text-slate-400">trace: {state.trace.trace_id}</span>}
      </div>

      {/* 消息区（ChatGPT 风格） */}
      <Card className="flex-1 overflow-y-auto">
        {historyLoading ? (
          <p className="p-4 text-sm text-slate-400">加载会话历史…</p>
        ) : messages.length === 0 && state.status === "idle" ? (
          <div className="flex h-full flex-col items-center justify-center gap-2 text-slate-400">
            <div className="text-4xl">💬</div>
            <p className="text-sm">我是 OnCall Agent，可以回答知识库问题、查询服务状态、处理运维告警。</p>
            <p className="text-xs">试试："支付服务的处理手册" / "订单服务当前状态" / "帮我计算 2 加 3"</p>
          </div>
        ) : (
          <div className="space-y-4 p-4">
            {messages.map((m, i) => (
              <div key={i} className={m.role === "user" ? "flex justify-end" : "flex justify-start"}>
                <div
                  className={cn_bubble(m.role)}
                  style={{ whiteSpace: "pre-wrap" }}
                >
                  {m.content}
                </div>
              </div>
            ))}
            {state.status === "streaming" && (
              <div className="flex justify-start">
                <div className="max-w-[85%] rounded-2xl bg-slate-100 px-4 py-2 text-sm" style={{ whiteSpace: "pre-wrap" }}>
                  {state.answer}
                  <span className="animate-pulse">▌</span>
                </div>
              </div>
            )}
            {state.error && (
              <div className="rounded-lg border border-red-200 bg-red-50 p-3 text-sm text-red-700">
                {state.error}
                <Button variant="outline" className="ml-2" onClick={() => submit()}>重试</Button>
              </div>
            )}
            <div ref={bottomRef} />
          </div>
        )}
      </Card>

      {/* 工具与引用面板（流式过程可见） */}
      {(state.toolCalls.length > 0 || state.citations.length > 0) && (
        <div className="grid gap-2 text-sm lg:grid-cols-2">
          {state.toolCalls.length > 0 && (
            <div className="rounded-lg border bg-white p-2">
              <div className="mb-1 text-xs font-medium text-slate-500">工具调用</div>
              <ul className="space-y-1">
                {state.toolCalls.map((t) => (
                  <li key={t.call_id} className="flex items-center justify-between rounded px-1 py-0.5">
                    <span className="text-xs">{t.tool_name}</span>
                    <Badge tone={statusTone(t.status)}>{t.status}</Badge>
                  </li>
                ))}
              </ul>
            </div>
          )}
          {state.citations.length > 0 && (
            <div className="rounded-lg border bg-white p-2">
              <div className="mb-1 text-xs font-medium text-slate-500">引用 {state.citations.length}</div>
              <ul className="space-y-0.5 text-xs">
                {state.citations.slice(0, 5).map((c) => (
                  <li key={c.citation_id} className="truncate">
                    <Badge tone="blue">{c.citation_id}</Badge> {c.source_name}
                    {c.page_number != null && ` 第${c.page_number}页`}
                  </li>
                ))}
                {state.citations.length > 5 && <li className="text-slate-400">…共 {state.citations.length} 条</li>}
              </ul>
            </div>
          )}
        </div>
      )}

      {/* 输入区 */}
      <div className="flex gap-2">
        <input
          className="flex-1 rounded-lg border px-4 py-2.5 text-sm outline-none focus:border-blue-400"
          placeholder="输入消息…（Enter 发送）"
          value={input}
          onChange={(e) => setInput(e.target.value)}
          onKeyDown={(e) => e.key === "Enter" && submit()}
          disabled={state.status === "streaming"}
        />
        <Button onClick={submit} disabled={state.status === "streaming" || !input.trim()} className="px-6">
          {state.status === "streaming" ? "回答中…" : "发送"}
        </Button>
      </div>
    </div>
  );
}

function cn_bubble(role: string): string {
  return role === "user"
    ? "max-w-[85%] rounded-2xl bg-blue-600 px-4 py-2 text-sm text-white"
    : "max-w-[85%] rounded-2xl bg-slate-100 px-4 py-2 text-sm";
}
