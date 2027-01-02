/** Mirrors backend/app/schemas.py. Keep the two in step. */

export type IngestionStatus =
  | "pending"
  | "cloning"
  | "parsing"
  | "chunking"
  | "embedding"
  | "indexing"
  | "graphing"
  | "ready"
  | "failed";

export interface Repository {
  id: string;
  name: string;
  url: string;
  default_branch: string | null;
  commit_hash: string | null;
  status: IngestionStatus;
  error_message: string | null;
  languages: Record<string, number> | null;
  file_count: number;
  chunk_count: number;
  embedding_model: string | null;
  created_at: string;
  updated_at: string;
}

export interface IngestionJob {
  id: string;
  repository_id: string;
  status: IngestionStatus;
  progress: number;
  current_step: string | null;
  files_discovered: number;
  files_processed: number;
  files_failed: number;
  error_message: string | null;
  started_at: string;
  finished_at: string | null;
}

/** A pointer back to exact source. Rendered identically everywhere. */
export interface Citation {
  file: string;
  start_line: number;
  end_line: number;
  symbol: string | null;
  commit_hash: string | null;
  /** Older chat responses may omit this field. */
  provenance?: "cited" | "retrieved_context";
}

export interface ChatResponse {
  answer: string;
  citations: Citation[];
  repository_id: string;
  model: string;
  sources_considered: number;
  context_truncated: boolean;
}

/** One turn in the transcript. v1 chat is single-turn server-side; this is display state. */
export interface Exchange {
  id: string;
  question: string;
  response: ChatResponse | null;
  error: string | null;
}

/** The canonical citation format - `path:start–end`, en dash, used everywhere. */
export function formatCitation(citation: Citation): string {
  return `${citation.file}:${citation.start_line}–${citation.end_line}`;
}

export const TERMINAL_STATUSES: IngestionStatus[] = ["ready", "failed"];
