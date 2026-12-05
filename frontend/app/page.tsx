"use client";

import { useCallback, useEffect, useId, useRef, useState, type CSSProperties, type RefObject } from "react";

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
const SAMPLE_SOURCES: Citation[] = [
  { file: "backend/app/api/chat.py", start_line: 70, end_line: 81, symbol: null, commit_hash: SAMPLE_COMMIT },
  { file: "backend/app/generation/prompt_builder.py", start_line: 79, end_line: 92, symbol: "resolve_citations", commit_hash: SAMPLE_COMMIT },
];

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

const EXCERPTS = [
  {
    "start": 70,
    "highlight": [
      71,
      81
    ],
    "lines": [
      "    # 2. Build structured evidence, preserving source ids for citation mapping.",
      "    context = build_context(payload.question, repository.name, results)",
      "",
      "    # 3. Generate.",
      "    try:",
      "        answer = llm.generate(build_prompt(context), system=SYSTEM_PROMPT)",
      "    except LLMError as exc:",
      "        logger.error(\"Generation failed for %s: %s\", repository_id, exc)",
      "        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, str(exc)) from exc",
      "",
      "    # 4. Resolve citations, discarding any source id the model invented.",
      "    citations = resolve_citations(answer, context)"
    ]
  },
  {
    "start": 79,
    "highlight": [
      80,
      82,
      86,
      90
    ],
    "lines": [
      "    for index in extract_cited_indices(answer):",
      "        source = context.source_by_index(index)",
      "        if source is None:",
      "            continue  # hallucinated source id - discard silently",
      "        result = source.result",
      "        citations.append(",
      "            {",
      "                \"file\": result.file_path,",
      "                \"start_line\": result.start_line,",
      "                \"end_line\": result.end_line,",
      "                \"symbol\": result.symbol,",
      "                \"commit_hash\": result.commit_hash,",
      "            }",
      "        )"
    ]
  }
] as const;


function Branch() {
  return <svg viewBox="0 0 20 20" width="19" height="19" fill="none" aria-hidden="true">
    <path d="M6 7v6m8-6v1a3 3 0 0 1-3 3H6" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round"/>
    <circle cx="6" cy="5" r="2" stroke="currentColor" strokeWidth="1.5"/><circle cx="6" cy="15" r="2" stroke="currentColor" strokeWidth="1.5"/><circle cx="14" cy="5" r="2" stroke="currentColor" strokeWidth="1.5"/>
  </svg>;
}

type EvidencePhase = "file" | "lines" | "revision";
const PHASES = [
  { id: "file", label: "File", description: "The citation names the file the answer references." },
  { id: "lines", label: "Lines", description: "Lift the cited range out of the file so you can check it yourself." },
  { id: "revision", label: "Commit", description: "The link stays pinned to this revision, even if the branch moves." },
] as const;
type Specimen = { phase: EvidencePhase; file: string; range: string; revision: string; rowWidths: number[] };

function EvidenceObject({ specimen }: { specimen: Specimen }) {
  return <>
    <div className="specimen-base">
      <div className="specimen-bolts"><i /><i /><i /><i /></div>
      <svg className="specimen-engraving" viewBox="0 0 210 80" fill="none">
        <path d="M15 46h182M60 46l23-24h48l22 24" stroke="currentColor" strokeWidth="2" />
        <circle cx="25" cy="46" r="5" /><circle cx="60" cy="46" r="5" /><circle cx="83" cy="22" r="5" />
        <circle cx="153" cy="46" r="8" className="engraving-pin" /><circle cx="187" cy="46" r="5" />
      </svg>
      <div className="specimen-serial"><span>Indexed commit</span><strong>{specimen.revision}</strong></div>
    </div>
    <div className="specimen-page">
      <div className="specimen-file"><span>Source file</span><strong>{specimen.file}</strong></div>
      <div className="specimen-lines">{specimen.rowWidths.map((width, index) =>
        <i key={index} style={{ width: `${width}%` }} />)}</div>
      <div className="specimen-slot" />
    </div>
    <div className="specimen-extract"><span>Cited range</span><strong>L{specimen.range}</strong><div className="specimen-etch"><i /><i /><i /></div></div>
  </>;
}

type SpatialNode = { label: string; value: string; detail: string; tone: "mint" | "amber" | "paper" };
const CAMERA = { yaw: -23, pitch: 18 };

function SpatialEvidence({ nodes, label, specimen }: { nodes: readonly SpatialNode[]; label: string; specimen?: Specimen }) {
  const [camera, setCamera] = useState(CAMERA);
  const [dragging, setDragging] = useState(false);
  const drag = useRef<{ id: number; x: number; y: number; yaw: number; pitch: number } | null>(null);
  const limit = (value: number, low: number, high: number) => Math.min(high, Math.max(low, value));
  const turn = (direction: number) => setCamera(view => ({ ...view, yaw: limit(view.yaw + direction * 12, -45, 38) }));

  return <figure className={specimen ? "spatial-evidence specimen" : "spatial-evidence"} data-phase={specimen?.phase} aria-label={label}>
    <div className="spatial-index"><span>{label}</span><span>{nodes.length} layers</span></div>
    <div className="spatial-viewport" data-dragging={dragging} aria-hidden="true"
      onPointerDown={(event) => {
        if (!event.isPrimary || event.button !== 0) return;
        drag.current = { id: event.pointerId, x: event.clientX, y: event.clientY, ...camera };
        event.currentTarget.setPointerCapture(event.pointerId);
        setDragging(true);
      }}
      onPointerMove={(event) => {
        const start = drag.current;
        if (!start || start.id !== event.pointerId) return;
        setCamera({ yaw: limit(start.yaw + (event.clientX - start.x) * 0.22, -45, 38),
          pitch: limit(start.pitch - (event.clientY - start.y) * 0.15, 4, 36) });
      }}
      onLostPointerCapture={() => { drag.current = null; setDragging(false); }}>
      <svg className="spatial-reticle" viewBox="0 0 32 32" width="32" height="32" fill="none">
        <path d="M1 11V1h10M21 1h10v10m0 10v10H21M11 31H1V21M16 12v8m-4-4h8" stroke="currentColor" />
      </svg>
      <div className="spatial-world" style={{ "--yaw": `${camera.yaw}deg`, "--pitch": `${camera.pitch}deg` } as CSSProperties}>
        {specimen ? <EvidenceObject specimen={specimen} /> : <>
        <div className="spatial-bed"><div /><span /><i /></div>
        {nodes.map((node, i) => <div className="spatial-part" key={node.label} data-tone={node.tone}
          style={{ "--node": i } as CSSProperties}>
          <div className="spatial-thickness" />
          <div className="spatial-surface">
            <span className="spatial-tag">{node.label}</span>
            <strong title={node.value}>{node.value}</strong>
            <span className="spatial-detail" title={node.detail}>{node.detail}</span>
          </div>
        </div>)}</>}
      </div>
    </div>
    <ol className="sr-only">{nodes.map(node => <li key={node.label}>{node.label}: {node.value}. {node.detail}.</li>)}</ol>
    <figcaption className="spatial-controls">
      <span>Drag to rotate</span><div role="group" aria-label="3D rotation">
        <button type="button" onClick={() => turn(-1)} disabled={camera.yaw <= -45} aria-label="Rotate left">
          <svg viewBox="0 0 18 18" width="17" height="17" fill="none" aria-hidden="true"><path d="m7 3-3 3 3 3M4 6h6a4 4 0 0 1 0 8H7" stroke="currentColor" strokeWidth="1.4" strokeLinecap="round" strokeLinejoin="round"/></svg>
        </button>
        <button type="button" onClick={() => turn(1)} disabled={camera.yaw >= 38} aria-label="Rotate right">
          <svg viewBox="0 0 18 18" width="17" height="17" fill="none" aria-hidden="true"><path d="m11 3 3 3-3 3m3-3H8a4 4 0 0 0 0 8h3" stroke="currentColor" strokeWidth="1.4" strokeLinecap="round" strokeLinejoin="round"/></svg>
        </button>
        <button type="button" onClick={() => setCamera(CAMERA)}>Reset</button>
      </div>
    </figcaption>
  </figure>;
}

function SampleDesk() {
  const [choice, setChoice] = useState(0);
  const [view, setView] = useState<"3d" | "code">("3d");
  const [phase, setPhase] = useState<EvidencePhase>("file");
  const [opened, setOpened] = useState(false);
  const source = SAMPLE_SOURCES[choice];
  const excerpt = EXCERPTS[choice];
  const href = sourceHref(SAMPLE_REPO, source);
  return <section className="sample-desk" aria-labelledby="sample-title">
    <div className="sample-head">
      <div><h2 id="sample-title">Anatomy of a citation</h2><p>Worked example from Concordance’s own source.</p></div>
    </div>
    <div className="sample-answer">
      <h3>{SAMPLE_QUESTION}</h3>
      <p>It gathers code before generating an answer, then maps valid references back to where they were found.</p>
    </div>
    <div className="sample-files" role="group" aria-label="Example citations">
      {SAMPLE_SOURCES.map((item, i) => <button type="button" key={item.file} aria-pressed={choice === i}
        onClick={() => {setOpened(true); setChoice(i); setPhase("file");}}><span className="source-number">{i+1}</span><code>{item.file.split("/").at(-1)}</code></button>)}
    </div>
    <div className="source-view-switch" role="group" aria-label="Example display">
      <button type="button" aria-pressed={view === "3d"} onClick={() => setView("3d")}>3D view</button>
      <button type="button" aria-pressed={view === "code"} onClick={() => {setOpened(true); setView("code");}}>Source code</button>
    </div>
    {view === "3d" ? <>
      <SpatialEvidence key={source.file} label="Cited source in 3D" specimen={{
        phase, file: source.file.split("/").at(-1) ?? source.file, range: `${source.start_line}–${source.end_line}`,
        revision: SAMPLE_COMMIT.slice(0, 7), rowWidths: excerpt.lines.filter(line => line.trim()).slice(0, 6)
          .map(line => Math.round(Math.min(95, 22 + line.trim().length * 0.85))),
      }} nodes={[
        { label: "File", value: source.file.split("/").at(-1) ?? source.file, detail: source.file, tone: "paper" },
        { label: "Cited lines", value: `${source.start_line}–${source.end_line}`, detail: "Exact source range", tone: "amber" },
        { label: "Commit", value: SAMPLE_COMMIT.slice(0, 7), detail: "Indexed revision", tone: "mint" },
      ]} />
      <div className="phase-controls" role="group" aria-label="Citation layers">
        {PHASES.map((step, i) => <button type="button" key={step.id} aria-pressed={phase === step.id}
          onClick={() => setPhase(step.id)}><span aria-hidden>{String(i + 1).padStart(2, "0")}</span> {step.label}</button>)}
      </div>
      <p className="phase-description" aria-live="polite">{PHASES.find(step => step.id === phase)?.description}</p>
    </> : <div className="inspector-frame">
      <article key={source.file} className={opened ? "code-inspector leaf-open" : "code-inspector"} aria-label={`Excerpt from ${source.file}`}>
        <div className="code-bar"><code title={source.file}>{source.file}</code><span>L{source.start_line}–{source.end_line}</span></div>
        <pre aria-label="Cited code excerpt" tabIndex={0}><code>
          {excerpt.lines.map((line, i) => {
            const n = excerpt.start+i;
            const highlighted = (excerpt.highlight as readonly number[]).includes(n);
            return <span className={highlighted ? "code-line code-highlight" : "code-line"} key={n}>
              <span aria-hidden="true">{n}</span><span>{line || " "}</span>
            </span>;
          })}
        </code></pre>
      </article>
    </div>}
    <div className="sample-footer"><span>{view === "3d" ? "Example from a fixed Git revision." : "Highlighted lines are from the cited revision."}</span>{href && <a href={href} target="_blank" rel="noopener noreferrer">Open on GitHub <OutArrow /></a>}</div>
  </section>;
}

function Result({ question, response, repo }: {
  question: string; response: ChatResponse; repo: string;
}) {
  return <article className="result-dossier">
    <header className="result-heading">
      <span className="workspace-tag">Repository answer</span>
      <h2>{question}</h2>
    </header>
    <div className="result-columns">
      <div className="result-prose">
        <Answer answer={response.answer} citationCount={response.citations.length} />
        {response.context_truncated && <p className="result-notice">Some lower-ranked context was omitted before the answer was generated.</p>}
        <p className="result-foot">{response.sources_considered} chunks reviewed <span aria-hidden> / </span> {response.model}</p>
      </div>
      <aside className="source-rail" aria-label="Answer source evidence">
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
function CallPreview({ call }: { call: NavCall }) {
  const [open, setOpen] = useState(false);
  const id = useId();
  if (!call.target) return null;
  return <div className="call-preview">
    <div className="route-visual">
      <div className="route-node"><span>Caller</span>{call.caller.name.split(".").at(-1)}</div>
      <div className="route-arrow" aria-hidden="true">→</div>
      <div className="route-node"><span>Inferred target</span>{call.target.name.split(".").at(-1)}</div>
    </div>
    <button type="button" className="call-depth-button" aria-expanded={open} aria-controls={id}
      onClick={() => setOpen(prev => !prev)}>{open ? "Hide 3D call path" : "View 3D call path"}</button>
    <div id={id} hidden={!open}>{open && <SpatialEvidence label="Call path in 3D" nodes={[
      { label: "Caller", value: call.caller.name.split(".").at(-1) ?? call.caller.name, detail: call.caller.file, tone: "paper" },
      { label: "Observed site", value: `Line ${call.line}`, detail: call.expression, tone: "amber" },
      { label: "Inferred target", value: call.target.name.split(".").at(-1) ?? call.target.name, detail: call.target.file, tone: "mint" },
    ]} />}</div>
  </div>;
}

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
      <div><input ref={inputRef} id="question" aria-keyshortcuts="/" value={name} onChange={event => setName(event.target.value)} maxLength={240}
        aria-describedby="finder-hint" placeholder="Ask a question or enter a Python function" />
        <button type="submit" disabled={busy || asking || intent.kind === "empty"} aria-busy={busy || asking}>
          {asking ? "Asking…" : busy ? "Finding…" : intent.kind === "question" ? "Ask" : intent.kind === "function" ? "Find" : "Search"}
        </button></div>
      <p id="finder-hint">Try <code>What calls function_name?</code> to find callers, or ask how the repository works.</p>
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
      {mode !== "definition" && data.links[0]?.target && <CallPreview
        key={`${data.links[0].caller.id}:${data.links[0].line}:${data.links[0].target.id}`} call={data.links[0]} />}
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
  const focusQuery = useRef(false);
  const hasStarted = useRef(false);

  const [question, setQuestion] = useState("");
  const [exchanges, setExchanges] = useState<(Exchange & { repoUrl: string })[]>([]);
  const [asking, setAsking] = useState(false);

  const promptInput = useRef<HTMLInputElement>(null);
  const repoInput = useRef<HTMLInputElement>(null);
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

  useEffect(() => {
    const run = (event: KeyboardEvent) => {
      if (event.key !== "/" || event.defaultPrevented || event.repeat || event.ctrlKey || event.altKey || event.metaKey || event.isComposing) return;
      if (event.target instanceof HTMLElement && (event.target.isContentEditable || event.target.closest("input, textarea, select, [role=textbox]"))) return;
      const field = ready ? promptInput.current : repoInput.current;
      if (!field || field.disabled) return;
      event.preventDefault();
      field.focus();
    };
    window.addEventListener("keydown", run);
    return () => window.removeEventListener("keydown", run);
  }, [ready]);

  const repoForm = <form className="repo-connect" onSubmit={(event) => { event.preventDefault(); void startIndexing(); }}>
    <label htmlFor="repo-url">Public GitHub repository</label>
    <div className="input-row">
      <input ref={repoInput} id="repo-url" aria-keyshortcuts={!ready ? "/" : undefined} type="text" value={url} onChange={(event) => setUrl(event.target.value)}
        placeholder="github.com/owner/repo" autoComplete="off" spellCheck={false}
        autoCapitalize="none" inputMode="url" aria-describedby="repo-help" disabled={indexing} />
      <button className="primary" type="submit" disabled={!url.trim() || indexing || asking}>
        {indexing ? "Indexing…" : ready && url.trim() === repository?.url ? "Re-index" : "Index repository"} <OutArrow />
      </button>
    </div>
    <p id="repo-help">Use the GitHub repository homepage. The default branch is indexed.</p>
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
      <div className="workspace-brand"><span className="workspace-mark"><Mark /></span><span>Concordance</span></div>
      <div className="header-context"><span>Repository workspace</span>
        <span className="connection-pill"><i data-ready={ready} />{ready ? "Indexed" : indexing ? "Indexing…" : "No repository"}</span></div>
    </header>
    <main id="main-content">
      {!ready && <div className="front-desk">
        <section className="onboarding" aria-labelledby="workspace-title">
          <h1 id="workspace-title">Find your way through a codebase.</h1>
          <p className="intro">Ask a question, trace a function, or open the exact lines behind an answer.</p>
          <div className="entry-station">
            <h2>Open a repository</h2>
            {repoForm}
          </div>

        </section>
        <SampleDesk />
          <div className="quick-start">
            <h2>What you can do</h2>
            <dl>
              <div><dt>Find a definition</dt><dd>Enter a Python function name.</dd></div>
              <div><dt>Trace a call</dt><dd>Ask what the function calls or who calls it.</dd></div>
              <div><dt>Check the source</dt><dd>Open the file at the indexed commit.</dd></div>
            </dl>
          </div>
      </div>}
      {ready && repository && <div className="active-workspace">
        <section className="repo-bar" aria-label="Indexed repository">
          <div className="repo-identity"><span className="repo-branch"><Branch /></span><div><h1>{repository.name}</h1>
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
    <footer className="workspace-footer"><span>Concordance</span><span><kbd>/</kbd> Focus the input</span></footer>
  </div>;
}
