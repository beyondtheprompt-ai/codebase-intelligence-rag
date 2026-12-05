"use client";

import { useCallback, useEffect, useRef, useState, type RefObject } from "react";

import { Answer } from "@/components/Answer";
import { RepositoryPanel } from "@/components/RepositoryPanel";
import { ApiError, api } from "@/lib/api";
import type { ChatResponse, Citation, Exchange, IngestionJob, Repository } from "@/lib/types";
import { TERMINAL_STATUSES } from "@/lib/types";
import { interpretQuery, targetForMode, type FunctionMode } from "./function-query";

const POLL_INTERVAL_MS = 1200;

function describe(error: unknown): string {
  if (error instanceof ApiError) return error.message;
  return error instanceof Error ? error.message : String(error);
}

const SAMPLE_COMMIT = "043b72f1d4eedc723e6012fa0f4dca2c1f225451";
const SAMPLE_REPO = "https://github.com/chaitanya24111-alt/codebase-intelligence-rag";
const SAMPLE_QUESTION = "How does Concordance link an answer back to the code?";
const SAMPLE: ChatResponse = {
  answer: "The chat endpoint builds a structured set of code evidence before it asks the model to answer. That evidence keeps source IDs attached to the retrieved chunks. [Source 1]\n\nAfter generation, it looks up the source IDs mentioned in the answer and drops IDs that do not exist. The returned citations carry the **file path, line range, and commit** so you can inspect the exact revision. [Source 2]",
  citations: [
    { file: "backend/app/api/chat.py", start_line: 70, end_line: 81, symbol: null, commit_hash: SAMPLE_COMMIT },
    { file: "backend/app/generation/prompt_builder.py", start_line: 79, end_line: 92, symbol: "resolve_citations", commit_hash: SAMPLE_COMMIT },
  ],
  repository_id: "example",
  model: "",
  sources_considered: 0,
  context_truncated: false,
};

const PROMPTS = ["Where do answers get their citations?", "How is a repository indexed?", "What happens when there isn’t enough evidence?"];

function sourceHref(repo: string, source: Citation): string | null {
  const match = /^https:\/\/github\.com\/([\w.-]+)\/([\w.-]+?)(?:\.git)?\/?$/i.exec(repo);
  const parts = source.file.split("/");
  if (!match || [match[1], match[2], ...parts].some((part) => !part || part === "." || part === "..") ||
      !source.commit_hash || !/^[a-f0-9]{40}$/i.test(source.commit_hash) ||
      !Number.isSafeInteger(source.start_line) || !Number.isSafeInteger(source.end_line) ||
      source.start_line < 1 || source.end_line < source.start_line) return null;
  const path = parts.map(encodeURIComponent).join("/");
  return `https://github.com/${match[1]}/${match[2]}/blob/${source.commit_hash}/${path}#L${source.start_line}-L${source.end_line}`;
}

function Mark() {
  return <svg viewBox="0 0 24 24" width="23" height="23" fill="none" aria-hidden="true"><path d="m7 5-5 7 5 7m10-14 5 7-5 7M14 4l-4 16" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" strokeLinejoin="round"/></svg>;
}

function OutArrow() {
  return <svg width="13" height="13" viewBox="0 0 16 16" fill="none" aria-hidden="true"><path d="M4 12l8-8m-6 0h6v6" stroke="currentColor" strokeWidth="1.4" strokeLinecap="round" strokeLinejoin="round"/></svg>;
}

const LAYERS = [
  { label: "File", title: "chat.py", detail: "Find the code that builds the answer.", caption: "backend/app/api/chat.py", lines: "70–81", source: 0 },
  { label: "Line range", title: "Lines 79–92", detail: "See how source IDs resolve to file and line references.", caption: "resolve_citations", lines: "79–92", source: 1 },
  { label: "Commit", title: SAMPLE_COMMIT.slice(0, 7), detail: "Open the source at a fixed revision, not whatever is on main today.", caption: "Indexed revision", lines: "commit", source: 1 },
] as const;

function EvidenceTrace() {
  const [active, setActive] = useState(0);
  const stage = useRef<HTMLDivElement>(null);
  const layer = LAYERS[active];
  const href = sourceHref(SAMPLE_REPO, SAMPLE.citations[layer.source]);

  return <figure className="evidence-exhibit" aria-label="Interactive 3D evidence example">
    <div className="exhibit-top"><span>Evidence stack</span><span>Interactive example</span></div>
    <div ref={stage} className="exhibit-stage" data-layer={active}
      onPointerMove={(e) => {
        if (e.pointerType === "touch" || window.matchMedia("(prefers-reduced-motion: reduce)").matches) return;
        const box = e.currentTarget.getBoundingClientRect();
        stage.current?.style.setProperty("--orbit-y", `${((e.clientX - box.left) / box.width - .5) * 16}deg`);
        stage.current?.style.setProperty("--orbit-x", `${((e.clientY - box.top) / box.height - .5) * -12}deg`);
      }}
      onPointerLeave={() => {
        stage.current?.style.removeProperty("--orbit-x");
        stage.current?.style.removeProperty("--orbit-y");
      }}>
      <div className="exhibit-orbit" aria-hidden="true">
        {LAYERS.map((item, index) => <div key={item.label} className={`exhibit-plate plate-${index} ${index === active ? "plate-current" : ""}`}>
          <div className="plate-top"><span>0{index + 1} / {item.label}</span><span>{item.lines}</span></div>
          <strong>{item.title}</strong><small>{item.caption}</small>
          <div className="plate-marks"><i /><i /><i /><i /></div>
          <div className="plate-edge" />
        </div>)}
      </div>
    </div>
    <figcaption className="exhibit-caption">
      <div className="exhibit-controls" role="group" aria-label="Choose an evidence layer">
        {LAYERS.map((item, index) => <button key={item.label} type="button" aria-pressed={active === index} onClick={() => setActive(index)}>{item.label}</button>)}
      </div>
      <div className="exhibit-description">
        <span aria-live="polite">{layer.detail}</span>
        {href && <a href={href} target="_blank" rel="noopener noreferrer">View source <OutArrow /></a>}
      </div>
    </figcaption>
  </figure>;
}

function Result({ question, response, repo, sample = false }: {
  question: string; response: ChatResponse; repo: string; sample?: boolean;
}) {
  return <article className="result-dossier">
    <header className="result-heading">
      <span className={sample ? "workspace-tag" : "workspace-tag workspace-tag-live"}>{sample ? "Worked example" : "Repository answer"}</span>
      <h2>{question}</h2>
    </header>
    <div className="result-columns">
      <div className="result-prose">
        <Answer answer={response.answer} citationCount={response.citations.length} />
        {response.context_truncated && <p className="result-notice">Some lower-ranked context was omitted before the answer was generated.</p>}
        <p className="result-foot">{sample ? "Illustrative answer, with real source links at a fixed revision." : <>{response.sources_considered} chunks reviewed <span aria-hidden> / </span> {response.model}</>}</p>
      </div>
      <aside className="source-rail" aria-label={sample ? "Example source evidence" : "Answer source evidence"}>
        <div className="source-title"><h3>Source evidence</h3><span>{response.citations.length} {response.citations.length === 1 ? "reference" : "references"}</span></div>
        {response.citations.length ? <ol className="source-list">
          {response.citations.map((source, index) => {
            const href = sourceHref(repo, source);
            const card = <>
              <span className="source-number">{String(index + 1).padStart(2, "0")}</span>
              <span className="source-file">
                <strong>{source.file.split("/").at(-1)}</strong>
                <span>{source.file}</span>
                <small>Lines {source.start_line}–{source.end_line}{source.commit_hash ? ` · ${source.commit_hash.slice(0, 7)}` : ""}</small>
              </span>
              {href && <span className="source-arrow"><OutArrow /></span>}
            </>;
            return <li key={`${index}-${source.file}-${source.start_line}`}>{href ?
              <a className="source-entry" href={href} target="_blank" rel="noopener noreferrer">{card}</a> :
              <div className="source-entry">{card}</div>}</li>;
          })}
        </ol> : <p className="source-empty">No source references were returned.</p>}
        <p className="source-caption">Links open the cited line range on GitHub when the exact commit is known.</p>
      </aside>
    </div>
  </article>;
}

type NavSymbol = {
  id: string; name: string; file: string; start_line: number; end_line: number; is_test: boolean;
};
type NavCall = {
  caller: NavSymbol; target: NavSymbol | null; expression: string;
  line: number; depth: number; reason: string;
};
type Navigation = {
  commit_hash: string; matches: NavSymbol[]; symbol: NavSymbol | null;
  links: NavCall[]; gaps: NavCall[]; files_scanned: number; files_omitted: number; limited: boolean;
};
function NavigationPanel({ repository, name, setName, inputRef, onQuestion, asking }: {
  repository: Repository; name: string; setName: (name: string) => void;
  inputRef: RefObject<HTMLInputElement | null>; onQuestion: () => Promise<void>; asking: boolean;
}) {
  const [mode, setMode] = useState<FunctionMode>("definition");
  const [last, setLast] = useState<{ input: string; id: string } | null>(null);
  const [shownInput, setShownInput] = useState("");
  const [data, setData] = useState<Navigation | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const pending = useRef<AbortController | null>(null);
  useEffect(() => () => pending.current?.abort(), []);
  const run = async (selected: string, nextMode: FunctionMode, submitted = name.trim()) => {
    const query = selected.trim();
    if (!query) return;
    pending.current?.abort();
    const controller = new AbortController();
    pending.current = controller;
    setBusy(true); setError(""); setData(null); setShownInput(submitted); setMode(nextMode);
    try {
      const args = new URLSearchParams({ mode: nextMode === "impact" ? "impact" : "trace", symbol: query });
      const base = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";
      const response = await fetch(`${base}/repositories/${encodeURIComponent(repository.id)}/navigation?${args}`,
        { signal: controller.signal });
      if (!response.ok) {
        const reason = await response.json().catch(() => null);
        throw new Error(typeof reason?.detail === "string" ? reason.detail : "Could not explore this symbol.");
      }
      const result: Navigation = await response.json();
      if (!controller.signal.aborted) {
        setData(result);
        setLast(result.symbol ? { input: submitted, id: result.symbol.id } : null);
      }
    } catch (cause) {
      if (!controller.signal.aborted) setError(describe(cause));
    } finally {
      if (!controller.signal.aborted) setBusy(false);
    }
  };
  const intent = interpretQuery(name);
  const submit = () => {
    if (intent.kind === "function") {
      void run(intent.symbol, intent.mode);
    } else if (intent.kind === "question") {
      pending.current?.abort();
      setBusy(false); setData(null); setError(""); setLast(null); setShownInput("");
      void onQuestion();
    }
  };
  const switchMode = (next: FunctionMode) => {
    const selected = targetForMode(name, last);
    if (selected && (next !== mode || shownInput !== name.trim())) void run(selected, next);
  };
  const cite = (file: string, start: number, end: number) => {
    const href = data && sourceHref(repository.url, { file, start_line: start, end_line: end, symbol: null, commit_hash: data.commit_hash });
    const label = `${file}:${start}${start === end ? "" : `–${end}`}`;
    return href ? <a href={href} target="_blank" rel="noopener noreferrer">{label}</a> : <span>{label}</span>;
  };
  const rows = (items: NavCall[], unresolved = false) =>
    <ul className="nav-rows">{items.map((call, index) =>
      <li key={`${call.caller.id}-${call.line}-${index}`}>
        <div><strong>{call.caller.name}</strong> <span aria-hidden>→</span> <strong>{call.target?.name ?? call.expression}</strong></div>
        <div>{cite(call.caller.file, call.line, call.line)} <small>{unresolved ? "Observed call; target unresolved" : `Inferred target · step ${call.depth}`}</small></div>
      </li>)}</ul>;
  const callers = data?.links.filter((link) => !link.caller.is_test) ?? [];
  const tests = data?.links.filter((link) => link.caller.is_test) ?? [];
  return <section className="navigation-panel" aria-labelledby="navigation-heading">
    <form className="function-finder" onSubmit={(event) => { event.preventDefault(); submit(); }}>
      <h2 id="navigation-heading"><label htmlFor="question">Find or ask about a function</label></h2>
      <div><input ref={inputRef} id="question" value={name} onChange={event => setName(event.target.value)} maxLength={240}
        aria-describedby="finder-hint" placeholder="e.g. read_scalar or What calls read_scalar?" />
        <button type="submit" disabled={busy || asking || intent.kind === "empty"}>
          {asking ? "Asking…" : busy ? "Finding…" : intent.kind === "question" ? "Ask" : "Find"}
        </button></div>
      <p id="finder-hint">Find Python definitions and call paths, or ask a question about the whole repository.</p>
    </form>
    {(intent.kind === "function" || data) && <div className="navigation-heading">
      <div className="navigation-modes" role="group" aria-label="Function result view">
        <button type="button" aria-pressed={mode === "definition"} disabled={busy || asking || intent.kind !== "function"} onClick={() => switchMode("definition")}>Definition</button>
        <button type="button" aria-pressed={mode === "trace"} disabled={busy || asking || intent.kind !== "function"} onClick={() => switchMode("trace")}>Trace code path</button>
        <button type="button" aria-pressed={mode === "impact"} disabled={busy || asking || intent.kind !== "function"} onClick={() => switchMode("impact")}>Change impact</button>
      </div>
      {shownInput && data && <p>Results for <strong>{shownInput}</strong></p>}
    </div>}
    {busy && <p role="status">Reading the indexed source…</p>}
    {error && <p role="alert">{error}</p>}
    {data && !data.symbol && (data.matches.length ? <div><h3>Choose a definition</h3><ul className="nav-choices">{data.matches.map((item) =>
      <li key={item.id}><button type="button" onClick={() => void run(item.id, mode, shownInput)}>{item.name}<small>{item.file}:{item.start_line}</small></button></li>)}</ul></div>
      : <p>No matching Python definition was found in the scanned files.</p>)}
    {data?.symbol && <>
      <h3>{data.symbol.name}</h3>
      <p>{cite(data.symbol.file, data.symbol.start_line, data.symbol.end_line)}</p>
      {mode !== "definition" && (mode === "trace"
        ? <div><h4>Downstream calls</h4>{data.links.length ? rows(data.links) : <p>No downstream targets resolved.</p>}</div>
        : <><div><h4>Potential callers</h4>{callers.length ? rows(callers) : <p>No callers resolved within this scan.</p>}</div>
            <div><h4>Related tests</h4>{tests.length ? rows(tests) : <p>No linked test functions found. This is not a coverage result.</p>}</div></>)}
      {mode !== "definition" && <div><h4>{mode === "trace" ? "Unresolved calls" : "Unverified mentions"}</h4>
        {data.gaps.length ? rows(data.gaps, true) : <p>No unresolved sites reported in these results.</p>}</div>}
    </>}
    {data && <p className="navigation-coverage">{data.files_scanned} Python files scanned{data.files_omitted ? `; ${data.files_omitted} omitted` : ""}.{data.limited ? " Results reached a scan or depth limit." : ""} Other languages and runtime dispatch are not analyzed.</p>}
  </section>;
}

export default function Page() {
  const [url, setUrl] = useState("");
  const [repository, setRepository] = useState<Repository | null>(null);
  const [job, setJob] = useState<IngestionJob | null>(null);
  const [panelError, setPanelError] = useState<string | null>(null);
  const [indexing, setIndexing] = useState(false);

  const [question, setQuestion] = useState("");
  const [exchanges, setExchanges] = useState<(Exchange & { repoUrl: string })[]>([]);
  const [asking, setAsking] = useState(false);

  const transcriptEnd = useRef<HTMLDivElement>(null);
  const promptInput = useRef<HTMLInputElement>(null);
  const hasExchanges = exchanges.length > 0;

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
    if (!hasExchanges) return;
    transcriptEnd.current?.scrollIntoView({ behavior: "instant", block: "nearest" });
  }, [exchanges, hasExchanges]);

  const startIndexing = useCallback(async () => {
    setPanelError(null);
    setIndexing(true);
    try {
      const registered = await api.registerRepository(url.trim());
      setRepository(registered);
      setExchanges([]);
      setJob(await api.startIngestion(registered.id));
    } catch (error) {
      setPanelError(describe(error));
      setIndexing(false);
    }
  }, [url]);

  const ask = useCallback(async () => {
    const text = question.trim();
    if (!text || repository?.status !== "ready" || asking || indexing) return;

    const id = `${Date.now()}`;
    setExchanges((current) => [...current, { id, question: text, response: null, error: null, repoUrl: repository.url }]);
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
  }, [question, repository, asking, indexing]);

  const ready = repository?.status === "ready";

  return (
    <div className="concordance-shell">
      <header className="workspace-header">
        <div className="workspace-brand"><div className="workspace-mark"><Mark /></div><span>Concordance<small>Codebase intelligence</small></span></div>
        <span className={ready ? "connection-pill connection-ready" : "connection-pill"}><span aria-hidden />{ready ? "Repository indexed" : indexing ? "Indexing repository" : "No index selected"}</span>
      </header>
      <main>
        <section className="workspace-hero" aria-labelledby="workspace-title">
          <div>
            <h1 id="workspace-title">Answers you<br className="hero-break" /> can trace.</h1>
            <p>Ask your codebase a question. Go straight from the answer to the file, lines, and commit behind it.</p>
            <a className="workspace-entry" href="#results-workspace">Open the workspace <OutArrow /></a>
          </div>
          <EvidenceTrace />
        </section>

        <div className="workspace-layout" id="results-workspace">
          <div className="workspace-controls">
            <RepositoryPanel url={url} onUrlChange={setUrl} onIndex={startIndexing} busy={indexing || asking} repository={repository} job={job} error={panelError} />
            <section className="workspace-prompts" aria-label="Suggested questions">
              <h2>Try asking</h2>
              {PROMPTS.map((prompt) => <button key={prompt} type="button" disabled={!ready || asking || indexing} onClick={() => { setQuestion(prompt); promptInput.current?.focus(); }}><span>{prompt}</span><OutArrow /></button>)}
              {!ready && <p>Index a public GitHub repository to try these.</p>}
            </section>
          </div>

          <div className="workspace-results">
            {ready && repository && !indexing
              ? <NavigationPanel key={`${repository.id}:${repository.commit_hash}`} repository={repository}
                  name={question} setName={setQuestion} inputRef={promptInput} onQuestion={ask} asking={asking} />
              : <div className="workspace-composer"><p>Index a GitHub repository to find functions and ask questions.</p></div>}
            <div className="workspace-stack">
              {!ready && !hasExchanges && <Result question={SAMPLE_QUESTION} response={SAMPLE} repo={SAMPLE_REPO} sample />}
              {exchanges.map((exchange) => exchange.response
                ? <Result key={exchange.id} question={exchange.question} response={exchange.response} repo={exchange.repoUrl} />
                : <article key={exchange.id} className="result-dossier result-pending">
                    <h2>{exchange.question}</h2>
                    {exchange.error
                      ? <p role="alert">{exchange.error}</p>
                      : <p role="status">Retrieving evidence and composing an answer…</p>}
                  </article>)}
              <div ref={transcriptEnd} />
            </div>
          </div>
        </div>
      </main>
    </div>
  );
}
