import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useRef, useState } from "react";
import { api, type DocumentDetail, type DocumentItem, type RagQueryResponse, type UploadResult } from "../../api/client";
import { Badge, statusTone } from "../../components/ui/badge";
import { Button } from "../../components/ui/button";
import { Card, CardTitle } from "../../components/ui/card";

export function KnowledgePage() {
  const qc = useQueryClient();
  const fileRef = useRef<HTMLInputElement>(null);
  const [selected, setSelected] = useState<string | null>(null);
  const [debugQuery, setDebugQuery] = useState("");
  const [debugResult, setDebugResult] = useState<RagQueryResponse | null>(null);

  const docs = useQuery({
    queryKey: ["documents"],
    queryFn: () => api<{ items: DocumentItem[] }>("/api/v1/documents"),
  });

  const remove = useMutation({
    mutationFn: (docId: string) => api(`/api/v1/documents/${docId}`, { method: "DELETE" }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["documents"] });
      setSelected(null);
    },
  });

  const detail = useQuery({
    queryKey: ["document", selected],
    queryFn: () => api<DocumentDetail>(`/api/v1/documents/${selected}`),
    enabled: !!selected,
  });

  const upload = useMutation({
    mutationFn: async (file: File) => {
      const form = new FormData();
      form.append("file", file);
      const resp = await fetch("/api/v1/documents/upload", { method: "POST", body: form });
      const body = await resp.json();
      if (!resp.ok) throw new Error(`${body?.error?.code}: ${body?.error?.message}`);
      return body as UploadResult;
    },
    onSuccess: () => qc.invalidateQueries({ queryKey: ["documents"] }),
  });

  const runDebug = async () => {
    if (!debugQuery.trim()) return;
    const r = await api<RagQueryResponse>("/api/v1/rag/query", {
      method: "POST",
      body: JSON.stringify({ query: debugQuery, debug: true }),
    });
    setDebugResult(r);
  };

  return (
    <div className="grid gap-4 lg:grid-cols-3">
      <div className="space-y-4">
        <Card>
          <CardTitle>文档上传（校验 + 分片 + 索引）</CardTitle>
          <input ref={fileRef} type="file" accept=".md,.txt,.pdf,.docx" className="mb-2 block w-full text-sm" />
          <Button
            onClick={() => fileRef.current?.files?.[0] && upload.mutate(fileRef.current.files[0])}
            disabled={upload.isPending}
          >
            {upload.isPending ? "上传中…" : "上传"}
          </Button>
          {upload.data && (
            <div className="mt-2 text-sm">
              状态 <Badge tone={statusTone(upload.data.status)}>{upload.data.status}</Badge>
              {upload.data.skipped && <Badge tone="amber">skipped（幂等）</Badge>}
              <span className="ml-2 text-slate-500">{upload.data.chunk_count} chunks</span>
            </div>
          )}
          {upload.error && <p className="mt-2 text-sm text-red-600">{(upload.error as Error).message}</p>}
        </Card>

        <Card>
          <CardTitle>文档列表（{docs.data?.items.length ?? 0}）</CardTitle>
          {docs.isLoading && <p className="text-sm text-slate-400">加载中…</p>}
          {!docs.isLoading && (docs.data?.items.length ?? 0) === 0 && (
            <p className="text-sm text-slate-400">暂无文档，上传后将在此显示（支持 .md/.txt/.pdf/.docx）</p>
          )}
          <ul className="space-y-1 text-sm">
            {(docs.data?.items ?? []).map((d) => (
              <li key={d.document_id} className="flex items-center gap-1">
                <button className="flex-1 truncate text-left hover:text-blue-600" onClick={() => setSelected(d.document_id)}>
                  {d.title}
                  <span className="ml-2 text-xs text-slate-400">{d.version_count} 版本</span>
                </button>
                <button
                  className="text-xs text-red-500 hover:underline"
                  title="删除文档（含全部分片）"
                  onClick={() => {
                    if (window.confirm(`确认删除「${d.title}」？该操作不可撤销。`)) {
                      remove.mutate(d.document_id);
                    }
                  }}
                >
                  删除
                </button>
              </li>
            ))}
          </ul>
        </Card>
      </div>

      <div className="space-y-4">
        <Card>
          <CardTitle>文档详情与版本（document_id 稳定，版本承载内容 — ADR-016）</CardTitle>
          {selected && detail.data ? (
            <>
              <p className="mb-2 text-sm">
                <span className="font-medium">{detail.data.title}</span>
                <span className="ml-2 text-xs text-slate-400">{detail.data.document_id}</span>
              </p>
              <ul className="space-y-1 text-sm">
                {detail.data.versions.map((v) => (
                  <li key={v.version_id} className="flex items-center gap-2">
                    <Badge tone={statusTone(v.status)}>{v.status}</Badge>
                    <span className="font-mono text-xs">{v.version_id}</span>
                    <span className="text-xs text-slate-500">{v.chunk_count} chunks</span>
                  </li>
                ))}
              </ul>
            </>
          ) : (
            <p className="text-sm text-slate-400">选择左侧文档查看版本</p>
          )}
        </Card>
      </div>

      <Card>
        <CardTitle>检索调试（混合检索阶段候选 — FR-RAG-04）</CardTitle>
        <div className="flex gap-2">
          <input
            className="flex-1 rounded border px-2 py-1 text-sm"
            value={debugQuery}
            onChange={(e) => setDebugQuery(e.target.value)}
            placeholder="如：数据库连接池耗尽怎么处理"
          />
          <Button onClick={runDebug}>检索</Button>
        </div>
        {debugResult?.retrieved_chunks && (
          <ul className="mt-3 space-y-1 text-xs">
            {debugResult.retrieved_chunks.map((c, i) => (
              <li key={i} className="flex justify-between rounded border px-2 py-1">
                <span className="truncate">{c.source_name} #{c.chunk_index}</span>
                <span>
                  <Badge tone="blue">{c.stage}</Badge>
                  <span className="ml-1 text-slate-400">{c.score.toFixed(3)}</span>
                </span>
              </li>
            ))}
          </ul>
        )}
        {debugResult && (
          <p className="mt-2 text-sm">
            引用 <Badge tone="green">{debugResult.citations.length}</Badge>
            {debugResult.insufficient_evidence && <Badge tone="amber">证据不足</Badge>}
            <span className="ml-2 text-xs text-slate-400">trace: {debugResult.trace_id}</span>
          </p>
        )}
      </Card>
    </div>
  );
}
