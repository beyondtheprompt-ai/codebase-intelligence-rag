/** Thin client over the FastAPI backend. All network access goes through here. */

import type { ChatResponse, IngestionJob, Repository } from "./types";

const BASE = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";

export class ApiError extends Error {
  constructor(
    message: string,
    readonly status: number,
  ) {
    super(message);
    this.name = "ApiError";
  }
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  let response: Response;
  try {
    response = await fetch(`${BASE}${path}`, {
      ...init,
      headers: { "Content-Type": "application/json", ...init?.headers },
    });
  } catch {
    // A dead backend is the most common failure in development, so say so
    // plainly rather than surfacing "Failed to fetch".
    throw new ApiError(`Cannot reach the API at ${BASE}. Is the backend running?`, 0);
  }

  if (!response.ok) {
    // FastAPI puts the message in `detail`; fall back to the status text.
    let detail = response.statusText;
    try {
      const body = await response.json();
      if (typeof body?.detail === "string") detail = body.detail;
      else if (Array.isArray(body?.detail)) detail = body.detail[0]?.msg ?? detail;
    } catch {
      /* non-JSON error body */
    }
    throw new ApiError(detail, response.status);
  }

  return response.status === 204 ? (undefined as T) : ((await response.json()) as T);
}

export const api = {
  listRepositories: () => request<Repository[]>("/repositories"),

  getRepository: (id: string) => request<Repository>(`/repositories/${id}`),

  registerRepository: (url: string) =>
    request<Repository>("/repositories", {
      method: "POST",
      body: JSON.stringify({ url }),
    }),

  startIngestion: (id: string) =>
    request<IngestionJob>(`/repositories/${id}/ingest`, { method: "POST" }),

  ingestionStatus: (id: string) =>
    request<IngestionJob>(`/repositories/${id}/ingestion-status`),

  deleteRepository: (id: string) =>
    request<void>(`/repositories/${id}`, { method: "DELETE" }),

  ask: (id: string, question: string) =>
    request<ChatResponse>(`/repositories/${id}/chat`, {
      method: "POST",
      body: JSON.stringify({ question, history: [] }),
    }),
};
