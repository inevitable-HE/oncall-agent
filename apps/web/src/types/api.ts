/** 与后端冻结契约一致的响应类型。 */

export interface Citation {
  citation_id: string;
  source_name: string;
  page_number: number | null;
  title_path: string[];
  version_id: string;
}

export interface RetrievedChunkSummary {
  chunk_id: string;
  source_name: string;
  chunk_index: number;
  stage: string;
  score: number;
}

export interface ChatResponse {
  answer: string;
  citations: Citation[];
  tool_calls: Array<{ name: string; status: string }>;
  trace_id: string;
  usage: unknown;
  latency_ms: number;
}
