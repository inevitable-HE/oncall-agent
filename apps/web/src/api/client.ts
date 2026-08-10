/** 规范 API 客户端（/api/v1，与后端冻结契约一致）。 */
import type { Citation, RetrievedChunkSummary } from "../types/api";

export async function api<T>(path: string, init?: RequestInit): Promise<T> {
  const resp = await fetch(path, {
    headers: { "Content-Type": "application/json", ...(init?.headers ?? {}) },
    ...init,
  });
  const body = await resp.json().catch(() => null);
  if (!resp.ok) {
    const err = body?.error ?? { code: "HTTP_ERROR", message: `HTTP ${resp.status}` };
    throw new Error(`${err.code}: ${err.message}`);
  }
  return body as T;
}

export interface RagQueryResponse {
  answer: string;
  citations: Citation[];
  insufficient_evidence: boolean;
  retrieved_chunks: RetrievedChunkSummary[] | null;
  trace_id: string;
  latency_ms: number;
}

export interface UploadResult {
  document_id: string;
  version_id: string;
  status: string;
  chunk_count: number;
  skipped: boolean;
}

export interface DocumentItem {
  document_id: string;
  title: string;
  current_version_id: string | null;
  version_count: number;
}

export interface DocumentDetail {
  document_id: string;
  title: string;
  knowledge_base_id: string;
  versions: Array<{ version_id: string; status: string; chunk_count: number }>;
}

export interface OpsTaskDetail {
  task_id: string;
  service: string;
  alert_type: string;
  severity: string;
  status: string;
  dry_run: boolean;
  plan: { objective: string; steps: unknown[] } | null;
  report: OpsReport | null;
  trace_id: string | null;
}

export interface OpsReport {
  summary: string;
  root_cause: string | null;
  confidence: string;
  evidence_ids: string[];
  executed_steps: Array<{ plan_step_id: string; tool_name: string; status: string; evidence_id?: string }>;
  recommendations: string[];
  assumptions: string[];
}
