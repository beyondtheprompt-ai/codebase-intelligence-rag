"use client";

import type { IngestionJob, Repository } from "@/lib/types";

/** Status is stated as fact, never as reassurance. */
const STATUS_COPY: Record<string, string> = {
  pending: "Queued",
  cloning: "Cloning",
  parsing: "Reading files",
  chunking: "Chunking",
  embedding: "Embedding",
  indexing: "Indexing",
  graphing: "Building graph",
  ready: "Indexed",
  failed: "Failed",
};

function Stat({ label, value }: { label: string; value: string | number }) {
  return (
    <div>
      <dt className="label text-graphite/45">{label}</dt>
      <dd className="mt-0.5 font-code text-sm tabular-nums">{value}</dd>
    </div>
  );
}

export function RepositoryPanel({
  url,
  onUrlChange,
  onIndex,
  busy,
  repository,
  job,
  error,
}: {
  url: string;
  onUrlChange: (value: string) => void;
  onIndex: () => void;
  busy: boolean;
  repository: Repository | null;
  job: IngestionJob | null;
  error: string | null;
}) {
  const status = job?.status ?? repository?.status;
  const running = Boolean(status && status !== "ready" && status !== "failed");
  const progress = job?.progress ?? (repository?.status === "ready" ? 100 : 0);
  const languages = Object.entries(repository?.languages ?? {});

  return (
    <aside className="flex flex-col gap-6 border-hairline lg:h-[calc(100vh-5.5rem)] lg:overflow-y-auto lg:border-r lg:pr-8">
      <form
        onSubmit={(event) => {
          event.preventDefault();
          onIndex();
        }}
      >
        <label htmlFor="repo-url" className="label text-graphite/45">
          Repository
        </label>
        <input
          id="repo-url"
          type="text"
          value={url}
          onChange={(event) => onUrlChange(event.target.value)}
          placeholder="https://github.com/psf/requests"
          spellCheck={false}
          autoComplete="off"
          className="mt-2 w-full border border-hairline bg-white/70 px-3 py-2.5 font-code text-sm outline-none placeholder:text-graphite/30 focus:border-graphite/50"
        />
        <button
          type="submit"
          disabled={busy || !url.trim()}
          className="mt-2.5 w-full border border-graphite bg-graphite px-3 py-2.5 font-display text-[0.6875rem] font-bold tracking-[0.14em] text-porcelain uppercase transition-opacity hover:opacity-85 disabled:cursor-not-allowed disabled:opacity-35"
        >
          {repository?.status === "ready" ? "Re-index repository" : "Index repository"}
        </button>
      </form>

      {error ? (
        <p className="border-l-2 border-graphite/40 pl-3 font-code text-xs leading-relaxed text-graphite/75">
          {error}
        </p>
      ) : null}

      {repository ? (
        <section>
          <div className="flex items-baseline justify-between gap-3">
            <h2 className="wordmark truncate text-base">{repository.name}</h2>
            <span
              className="font-code text-[0.6875rem] whitespace-nowrap"
              style={{ color: status === "failed" ? undefined : "var(--color-verdigris)" }}
            >
              {STATUS_COPY[status ?? "pending"] ?? status}
            </span>
          </div>

          {running ? (
            <div className="mt-3">
              <div
                className="h-1 w-full overflow-hidden bg-hairline"
                role="progressbar"
                aria-valuenow={progress}
                aria-valuemin={0}
                aria-valuemax={100}
              >
                <div
                  className="progress-active h-full transition-[width] duration-500"
                  style={{ width: `${Math.max(progress, 3)}%` }}
                />
              </div>
              <p className="mt-1.5 font-code text-[0.6875rem] text-graphite/55">
                {job?.current_step ?? "Working"} · {progress}%
              </p>
            </div>
          ) : null}

          {status === "failed" && (job?.error_message ?? repository.error_message) ? (
            <p className="mt-3 border-l-2 border-graphite/40 pl-3 font-code text-xs leading-relaxed text-graphite/75">
              {job?.error_message ?? repository.error_message}
            </p>
          ) : null}

          {status === "ready" ? (
            <>
              <dl className="mt-5 grid grid-cols-2 gap-x-4 gap-y-4">
                <Stat label="Files" value={repository.file_count.toLocaleString()} />
                <Stat label="Chunks" value={repository.chunk_count.toLocaleString()} />
                <Stat label="Branch" value={repository.default_branch ?? "—"} />
                <Stat
                  label="Commit"
                  value={repository.commit_hash?.slice(0, 8) ?? "—"}
                />
              </dl>

              {languages.length > 0 ? (
                <div className="mt-5">
                  <h3 className="label text-graphite/45">Languages</h3>
                  <ul className="mt-2 grid gap-1">
                    {languages.map(([language, share]) => (
                      <li key={language} className="flex items-center gap-2">
                        <span className="w-24 shrink-0 font-code text-xs">{language}</span>
                        <span className="h-1.5 flex-1 bg-hairline">
                          <span
                            className="block h-full bg-graphite/45"
                            style={{ width: `${share}%` }}
                          />
                        </span>
                        <span className="w-9 text-right font-code text-[0.6875rem] tabular-nums text-graphite/55">
                          {share}%
                        </span>
                      </li>
                    ))}
                  </ul>
                </div>
              ) : null}
            </>
          ) : null}
        </section>
      ) : null}
    </aside>
  );
}
