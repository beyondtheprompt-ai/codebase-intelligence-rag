"use client";

import { useCallback, useEffect, useRef, useState, type RefObject, type CSSProperties } from "react";

import { Answer } from "@/components/Answer";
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

const PROMPTS = ["How is this project organized?", "Where does the application start?", "What tests are included?"];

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
  { label: "File", title: "chat.py", detail: "See which file the answer came from.", caption: "backend/app/api/chat.py", lines: "L70–81", source: 0 },
  { label: "Lines", title: "resolve_citations()", detail: "Inspect the exact lines instead of searching the whole file.", caption: "prompt_builder.py", lines: "L79–92", source: 1 },
  { label: "Commit", title: SAMPLE_COMMIT.slice(0, 7), detail: "Open the version that was indexed, even after the branch changes.", caption: "Indexed revision", lines: "Git SHA", source: 1 },
] as const;

function EvidenceTrace({ journey }: { journey: RefObject<HTMLElement | null> }) {
  const [active, setActive] = useState(0);
  const viewport = useRef<HTMLDivElement>(null);
  const manualAt = useRef<number | null>(null);
  const layer = LAYERS[active];
  const href = sourceHref(SAMPLE_REPO, SAMPLE.citations[layer.source]);

  useEffect(() => {
    const scene = viewport.current;
    const section = journey.current;
    if (!scene || !section) return;
    const chapters = Array.from(section.querySelectorAll("[data-journey-step]"));
    if (chapters.length !== 3) return;
    // CSS receives a scalar, not a React render on every scroll event.
    const desktop = window.matchMedia("(min-width: 851px) and (min-height: 680px)");
    const reduced = window.matchMedia("(prefers-reduced-motion: reduce)");
    let frame = 0;
    const clamp = (x: number) => Math.max(0, Math.min(1, x));
    const render = () => {
      frame = 0;
      if (!desktop.matches || reduced.matches) {
        scene.style.removeProperty("--travel");
        section.removeAttribute("data-chapter");
        return;
      }
      const [top, next, final] = chapters.map(el => el.getBoundingClientRect().top);
      const line = Math.min(window.innerHeight * 0.54, 460);
      const start = top + Math.min(250, window.innerHeight * 0.3);
      const travel = line < next
        ? clamp((line - start) / Math.max(1, next - start)) * 0.5
        : 0.5 + clamp((line - next) / Math.max(1, final - next)) * 0.5;
      scene.style.setProperty("--travel", travel.toFixed(4));
      const chapter = travel >= 0.86 ? 2 : travel >= 0.45 ? 1 : 0;
      section.dataset.chapter = String(chapter);
      if (manualAt.current === null || Math.abs(window.scrollY - manualAt.current) > 32) {
        manualAt.current = null;
        setActive(chapter);
      }
    };
    const queue = () => { if (!frame) frame = window.requestAnimationFrame(render); };
    render();
    window.addEventListener("scroll", queue, { passive: true });
    window.addEventListener("resize", queue, { passive: true });
    reduced.addEventListener("change", queue);
    desktop.addEventListener("change", queue);
    return () => {
      window.removeEventListener("scroll", queue);
      window.removeEventListener("resize", queue);
      reduced.removeEventListener("change", queue);
      desktop.removeEventListener("change", queue);
      window.cancelAnimationFrame(frame);
    };
  }, [journey]);

  return <figure className="prism" aria-label="Interactive 3D source preview">
    <div className="prism-top"><span><i /> Evidence in motion</span><span>Example, not your repo</span></div>
    <div ref={viewport} className="prism-viewport" aria-hidden="true"
      onPointerMove={(e) => {
        if (e.pointerType === "touch" || window.matchMedia("(prefers-reduced-motion: reduce)").matches) return;
        const rect = e.currentTarget.getBoundingClientRect();
        e.currentTarget.style.setProperty("--yaw", `${((e.clientX - rect.left) / rect.width - .5) * 16}deg`);
        e.currentTarget.style.setProperty("--pitch", `${((e.clientY - rect.top) / rect.height - .5) * -12}deg`);
      }}
      onPointerLeave={(e) => {
        e.currentTarget.style.removeProperty("--yaw");
        e.currentTarget.style.removeProperty("--pitch");
      }}>
      <div className="prism-grid" />
      <div className="prism-crosshair crosshair-one">+</div>
      <div className="prism-crosshair crosshair-two">+</div>
      <div className="prism-stage">
        <div className="prism-base"><span /><i /><b /></div>
        {LAYERS.map((item, i) => <div key={item.label} className="prism-plane" data-active={i === active}
          style={{ "--slot": (i - active + LAYERS.length) % LAYERS.length } as CSSProperties}>
          <div className="prism-face">
            <div><span>0{i + 1} / {item.label}</span><span>{item.lines}</span></div>
            <strong>{item.title}</strong><small>{item.caption}</small>
            <span className="prism-traces"><i /><i /><i /><i /></span>
            <span className="prism-glyph"><i /><i /><i /></span>
          </div><div className="prism-edge" />
        </div>)}
      </div>
      <span className="prism-coordinate">SOURCE / REVISION</span>
    </div>
    <figcaption>
      <div className="prism-tabs" role="group" aria-label="Evidence layers">
        {LAYERS.map((item, i) => <button key={item.label} type="button" aria-pressed={active === i}
          onClick={() => { manualAt.current = window.scrollY; setActive(i); }}><span>0{i + 1}</span> {item.label}</button>)}
      </div>
      <div className="prism-note"><span>{layer.detail}</span>
        {href && <a href={href} target="_blank" rel="noopener noreferrer">Source <OutArrow /></a>}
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
      <h2 id="navigation-heading"><label htmlFor="question">Ask your codebase</label></h2>
      <div><input ref={inputRef} id="question" value={name} onChange={event => setName(event.target.value)} maxLength={240}
        aria-describedby="finder-hint" placeholder="Try a function name or “Where does the app start?”" />
        <button type="submit" disabled={busy || asking || intent.kind === "empty"} aria-busy={busy || asking}>
          {asking ? "Asking…" : busy ? "Finding…" : intent.kind === "question" ? "Ask" : "Find"}
        </button></div>
      <p id="finder-hint">Use a function name for Python definitions and call paths, or ask a question in plain English.</p>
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
    {data?.symbol && <div className="navigation-result" aria-live="polite">
      <h3>{data.symbol.name}</h3>
      <p>{cite(data.symbol.file, data.symbol.start_line, data.symbol.end_line)}</p>
      {mode !== "definition" && data.links[0]?.target && <div className="route-visual" aria-hidden="true">
        <div className="route-node"><span>Caller</span>{data.links[0].caller.name.split(".").at(-1)}</div>
        <div className="route-arrow">→</div>
        <div className="route-node"><span>Inferred target</span>{data.links[0].target.name.split(".").at(-1)}</div>
      </div>}
      {mode !== "definition" && (mode === "trace"
        ? <div><h4>Downstream calls</h4>{data.links.length ? rows(data.links) : <p>No downstream targets resolved.</p>}</div>
        : <><div><h4>Potential callers</h4>{callers.length ? rows(callers) : <p>No callers resolved within this scan.</p>}</div>
            <div><h4>Related tests</h4>{tests.length ? rows(tests) : <p>No linked test functions found. This is not a coverage result.</p>}</div></>)}
      {mode !== "definition" && data.gaps.length > 0 && <details className="route-gaps">
        <summary>{mode === "trace" ? "Unresolved calls" : "Unverified mentions"} ({data.gaps.length})</summary>
        {rows(data.gaps, true)}</details>}
    </div>}
    {data && <p className="navigation-coverage">{data.files_scanned} Python files scanned{data.files_omitted ? `; ${data.files_omitted} omitted` : ""}.{data.limited ? " Results reached a scan or depth limit." : ""} Other languages and runtime dispatch are not analyzed.</p>}
  </section>;
}

export default function Page() {
  const [url, setUrl] = useState("");
  const [repository, setRepository] = useState<Repository | null>(null);
  const [job, setJob] = useState<IngestionJob | null>(null);
  const [panelError, setPanelError] = useState<string | null>(null);
  const [indexing, setIndexing] = useState(false);
  const [manage, setManage] = useState(false);
  const [example, setExample] = useState(false);
  const focusQuery = useRef(false);
  const journey = useRef<HTMLElement>(null);
  const hasStarted = useRef(false);

  const [question, setQuestion] = useState("");
  const [exchanges, setExchanges] = useState<(Exchange & { repoUrl: string })[]>([]);
  const [asking, setAsking] = useState(false);

  const promptInput = useRef<HTMLInputElement>(null);
  const hasExchanges = exchanges.length > 0;

  // Pick up a repository indexed in an earlier session so a reload does not
  // look like a fresh install.
  useEffect(() => {
    api
      .listRepositories()
      .then((repositories) => {
        const existing = repositories.find((item) => item.status === "ready") ?? repositories[0];
        if (existing && !hasStarted.current) {
          setRepository(existing);
          setUrl(existing.url);
        }
      })
      .catch((error) => { if (!hasStarted.current) setPanelError(describe(error)); });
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
        if (TERMINAL_STATUSES.includes(latest.status)) {
          const updated = await api.getRepository(repository.id);
          if (cancelled) return;
          if (updated.status === "ready") {
            focusQuery.current = true;
            setManage(false);
          }
          setRepository(updated);
          setJob(latest);
          setIndexing(false);
        } else {
          setJob(latest);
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

  const startIndexing = useCallback(async () => {
    hasStarted.current = true;
    setPanelError(null);
    setJob(null);
    setIndexing(true);
    try {
      const registered = await api.registerRepository(url.trim());
      setRepository(registered);
      setExchanges([]);
      setQuestion("");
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

  const ready = repository?.status === "ready" && !indexing;

  useEffect(() => {
    if (!ready || !focusQuery.current) return;
    focusQuery.current = false;
    promptInput.current?.focus();
  }, [ready]);

  const repoForm = <form className="repo-connect" onSubmit={(event) => { event.preventDefault(); void startIndexing(); }}>
    <label htmlFor="repo-url">Public GitHub repository</label>
    <div className="input-row">
      <input id="repo-url" type="text" value={url} onChange={(event) => setUrl(event.target.value)}
        placeholder="github.com/owner/repo" autoComplete="off" spellCheck={false}
        autoCapitalize="none" inputMode="url" aria-describedby="repo-help" disabled={indexing} />
      <button className="primary" type="submit" disabled={!url.trim() || indexing || asking}>
        {indexing ? "Indexing…" : ready && url.trim() === repository?.url ? "Re-index" : "Index repo"} <OutArrow />
      </button>
    </div>
    <p id="repo-help">Use the repository homepage. Concordance indexes its default branch.</p>
    {indexing && <div className="repo-progress">
      <p role="status">{job?.status === "ready" ? "Opening workspace" : job?.current_step ?? "Starting repository index"}{job && ` · ${job.progress}%`}</p>
      <progress aria-label="Repository indexing progress" max="100" value={job?.progress} />
    </div>}
    {(panelError || !indexing && (job?.status === "failed" || repository?.status === "failed")) &&
      <p className="inline-error" role="alert">{panelError || job?.error_message || repository?.error_message || "Indexing failed. Check the link and try again."}</p>}
  </form>;

  return <div className="concordance-shell">
    <a href="#main-content" className="skip-link">Skip to workspace</a>
    <header className="workspace-header">
      <div className="workspace-brand"><span className="workspace-mark"><Mark /></span><span>Concordance<small>Codebase intelligence</small></span></div>
      <span className="connection-pill"><i data-ready={ready} />{ready ? "Repo indexed" : indexing ? "Indexing…" : "Ready to connect"}</span>
    </header>
    <main id="main-content">
      {!ready && <>
        <section ref={journey} className="workspace-hero evidence-journey" aria-labelledby="workspace-title">
          <div className="hero-copy journey-intro" data-journey-step>
            <span className="eyeline">Repository workspace</span>
            <h1 id="workspace-title">Ask the repo.<br /><span>See the code.</span></h1>
            <p>Find your way through an unfamiliar codebase. Ask in plain English and jump straight to the lines behind the answer.</p>
            {repoForm}
            <a className="journey-guide" href="#evidence-lines">Scroll to explore the evidence <span aria-hidden>↓</span></a>
          </div>
          <div className="journey-scene"><EvidenceTrace journey={journey} /></div>
          <section id="evidence-lines" className="journey-chapter" data-journey-step aria-labelledby="lines-title">
            <div>
              <span className="chapter-index" aria-hidden>02</span>
              <span className="eyeline">Exact lines</span>
              <h2 id="lines-title">Skip the file hunt.</h2>
              <p>Open the exact range the answer cites. See the code in context instead of taking a summary on trust.</p>
              <code>prompt_builder.py<span>:79–92</span></code>
            </div>
          </section>
          <section className="journey-chapter journey-final" data-journey-step aria-labelledby="commit-title">
            <div>
              <span className="chapter-index" aria-hidden>03</span>
              <span className="eyeline">Pinned revision</span>
              <h2 id="commit-title">See what the tool saw.</h2>
              <p>A source link can point to the indexed commit, so a change to the branch won’t move the evidence.</p>
              <a className="text-button" href="#repo-url">Back to the repository box <span aria-hidden>↑</span></a>
            </div>
          </section>
        </section>
        <div className="getting-started" aria-label="How it works">
          <div><span>01</span><strong>Connect</strong><p>Paste a public GitHub repo.</p></div>
          <div><span>02</span><strong>Ask</strong><p>Enter a question or function name.</p></div>
          <div><span>03</span><strong>Verify</strong><p>Open the exact lines on GitHub.</p></div>
        </div>
        <div className="example-wrap">
          <button type="button" className="text-button" aria-expanded={example} aria-controls="worked-example" onClick={() => setExample((show) => !show)}>{example ? "Hide" : "View"} an example answer <span aria-hidden>{example ? "−" : "+"}</span></button>
          <div id="worked-example" hidden={!example}><Result question={SAMPLE_QUESTION} response={SAMPLE} repo={SAMPLE_REPO} sample /></div>
        </div>
      </>}
      {ready && repository && <div className="active-workspace">
        <section className="repo-bar" aria-label="Indexed repository">
          <div className="repo-identity"><span className="repo-branch" aria-hidden>⑂</span><div><h1>{repository.name}</h1>
            <p>{repository.default_branch ?? "Default branch"}{repository.commit_hash && ` · ${repository.commit_hash.slice(0, 7)}`} · {repository.file_count.toLocaleString()} files</p></div></div>
          <button type="button" className="text-button repo-change" aria-expanded={manage} aria-controls="repo-settings"
            onClick={() => setManage((show) => !show)}>{manage ? "Close" : "Change repo"}</button>
        </section>
        <div id="repo-settings" hidden={!manage && !panelError}>{repoForm}</div>
        <NavigationPanel key={`${repository.id}:${repository.commit_hash}`} repository={repository}
          name={question} setName={setQuestion} inputRef={promptInput} onQuestion={ask} asking={asking} />
        {!hasExchanges && <section className="workspace-prompts" aria-label="Suggested questions">
          <span>Try asking</span>
          {PROMPTS.map((prompt) => <button key={prompt} type="button" disabled={asking}
            onClick={() => { setQuestion(prompt); promptInput.current?.focus(); }}>{prompt}</button>)}
        </section>}
        <div className="workspace-stack">
          {[...exchanges].reverse().map((exchange) => exchange.response
            ? <Result key={exchange.id} question={exchange.question} response={exchange.response} repo={exchange.repoUrl} />
            : <article key={exchange.id} className="result-dossier result-pending">
                <h2>{exchange.question}</h2>
                {exchange.error ? <p role="alert">{exchange.error}</p>
                  : <p role="status">Looking up source evidence…</p>}
              </article>)}
        </div>
      </div>}
    </main>
    <footer className="workspace-footer"><span>Concordance</span><span>Read the answer. Check the source.</span></footer>
  </div>;
}
