"use client";

import { useCallback, useEffect, useRef, useState } from "react";

import { Answer } from "@/components/Answer";
import { CitationList } from "@/components/Citation";
import { RepositoryPanel } from "@/components/RepositoryPanel";
import { ApiError, api } from "@/lib/api";
import type { Exchange, IngestionJob, Repository } from "@/lib/types";
import { TERMINAL_STATUSES } from "@/lib/types";

const POLL_INTERVAL_MS = 1200;

function describe(error: unknown): string {
  if (error instanceof ApiError) return error.message;
  return error instanceof Error ? error.message : String(error);
}

export default function Page() {
  const [url, setUrl] = useState("");
  const [repository, setRepository] = useState<Repository | null>(null);
  const [job, setJob] = useState<IngestionJob | null>(null);
  const [panelError, setPanelError] = useState<string | null>(null);
  const [indexing, setIndexing] = useState(false);

  const [question, setQuestion] = useState("");
  const [exchanges, setExchanges] = useState<Exchange[]>([]);
  const [asking, setAsking] = useState(false);

  const transcriptEnd = useRef<HTMLDivElement>(null);

  // Pick up a repository indexed in an earlier session so a reload does not
  // look like a fresh install.
  useEffect(() => {
    api
      .listRepositories()
      .then((repositories) => {
        const existing = repositories[0];
        if (existing) {
          setRepository(existing);
          setUrl(existing.url);
        }
      })
      .catch((error) => setPanelError(describe(error)));
  }, []);

  // Poll while ingestion is in flight. Chained timeouts rather than an
  // interval, so a slow response cannot stack requests.
  useEffect(() => {
    const active = job && !TERMINAL_STATUSES.includes(job.status);
    if (!repository || !active) return;

    let cancelled = false;
    const timer = setTimeout(async () => {
      try {
        const latest = await api.ingestionStatus(repository.id);
        if (cancelled) return;
        setJob(latest);
        if (TERMINAL_STATUSES.includes(latest.status)) {
          setRepository(await api.getRepository(repository.id));
          setIndexing(false);
        }
      } catch (error) {
        if (!cancelled) {
          setPanelError(describe(error));
          setIndexing(false);
        }
      }
    }, POLL_INTERVAL_MS);

    return () => {
      cancelled = true;
      clearTimeout(timer);
    };
  }, [job, repository]);

  useEffect(() => {
    transcriptEnd.current?.scrollIntoView({ behavior: "smooth", block: "end" });
  }, [exchanges]);

  const startIndexing = useCallback(async () => {
    setPanelError(null);
    setIndexing(true);
    try {
      const registered = await api.registerRepository(url.trim());
      setRepository(registered);
      setJob(await api.startIngestion(registered.id));
    } catch (error) {
      setPanelError(describe(error));
      setIndexing(false);
    }
  }, [url]);

  const ask = useCallback(async () => {
    const text = question.trim();
    if (!text || !repository) return;

    const id = `${Date.now()}`;
    setExchanges((current) => [...current, { id, question: text, response: null, error: null }]);
    setQuestion("");
    setAsking(true);

    try {
      const response = await api.ask(repository.id, text);
      setExchanges((current) =>
        current.map((item) => (item.id === id ? { ...item, response } : item)),
      );
    } catch (error) {
      const message = describe(error);
      setExchanges((current) =>
        current.map((item) => (item.id === id ? { ...item, error: message } : item)),
      );
    } finally {
      setAsking(false);
    }
  }, [question, repository]);

  const ready = repository?.status === "ready";

  return (
    <div className="mx-auto max-w-6xl px-6 pb-16">
      <header className="flex items-baseline justify-between gap-4 border-b border-hairline py-5">
        <h1 className="wordmark text-lg">Concordance</h1>
        <p className="font-code text-[0.6875rem] text-graphite/45">
          Evidence-backed answers about a codebase
        </p>
      </header>

      <div className="grid gap-10 pt-8 lg:grid-cols-[19rem_minmax(0,1fr)] lg:gap-12">
        <RepositoryPanel
          url={url}
          onUrlChange={setUrl}
          onIndex={startIndexing}
          busy={indexing}
          repository={repository}
          job={job}
          error={panelError}
        />

        <main className="min-w-0">
          {exchanges.length === 0 ? (
            <div className="border border-hairline bg-white/40 px-5 py-6">
              <h2 className="label text-graphite/45">Getting started</h2>
              <p className="prose-answer mt-2 text-graphite/70">
                {ready
                  ? "Ask anything about this repository. Every claim in an answer is linked to the exact file and lines it came from."
                  : "Paste a public GitHub URL and index it. Once indexing finishes you can ask questions, and every answer will cite the source it came from."}
              </p>
            </div>
          ) : (
            <div className="grid gap-9">
              {exchanges.map((exchange) => (
                <article key={exchange.id}>
                  <h2 className="border-l-2 border-graphite/25 pl-3 font-code text-sm text-graphite/70">
                    {exchange.question}
                  </h2>

                  <div className="mt-4">
                    {exchange.error ? (
                      <p className="border-l-2 border-graphite/40 pl-3 font-code text-xs leading-relaxed text-graphite/75">
                        {exchange.error}
                      </p>
                    ) : exchange.response ? (
                      <>
                        <Answer
                          answer={exchange.response.answer}
                          citationCount={exchange.response.citations.length}
                        />
                        <CitationList citations={exchange.response.citations} />
                        <p className="mt-3 font-code text-[0.625rem] text-graphite/35">
                          {exchange.response.sources_considered} sources considered ·{" "}
                          {exchange.response.model}
                          {exchange.response.context_truncated
                            ? " · context truncated, some lower-ranked sources were omitted"
                            : ""}
                        </p>
                      </>
                    ) : (
                      <p className="font-code text-xs text-graphite/45">
                        Retrieving evidence and composing an answer…
                      </p>
                    )}
                  </div>
                </article>
              ))}
              <div ref={transcriptEnd} />
            </div>
          )}

          <form
            className="mt-8 flex gap-2"
            onSubmit={(event) => {
              event.preventDefault();
              void ask();
            }}
          >
            <input
              type="text"
              value={question}
              onChange={(event) => setQuestion(event.target.value)}
              disabled={!ready || asking}
              placeholder={
                ready ? "How does authentication work?" : "Index a repository first"
              }
              className="min-w-0 flex-1 border border-hairline bg-white/70 px-3 py-2.5 font-code text-sm outline-none placeholder:text-graphite/30 focus:border-graphite/50 disabled:cursor-not-allowed disabled:bg-transparent"
            />
            <button
              type="submit"
              disabled={!ready || asking || !question.trim()}
              className="border border-graphite bg-graphite px-6 py-2.5 font-display text-[0.6875rem] font-bold tracking-[0.14em] text-porcelain uppercase transition-opacity hover:opacity-85 disabled:cursor-not-allowed disabled:opacity-35"
            >
              {asking ? "Asking" : "Ask"}
            </button>
          </form>
        </main>
      </div>
    </div>
  );
}
