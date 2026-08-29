# Concordance — frontend

Thin Next.js client for the Codebase Intelligence RAG backend (roadmap step 1.10).
Progressively upgraded through Phase 8, which adds the file tree, the dark code
viewer, clickable citations, and the architecture graph.

## Running

The backend must be running first — this app is a pure client.

```bash
# terminal 1, from backend/
.venv\Scripts\python.exe -m uvicorn app.main:app --reload

# terminal 2, from frontend/
npm install     # first time only
npm run dev     # http://localhost:3000
```

Point it at a different backend with `NEXT_PUBLIC_API_URL` in `.env.local`
(see `.env.local.example`). It defaults to `http://localhost:8000`.

## What it does

1. Register a public GitHub URL and index it.
2. Watch ingestion progress, polled from `GET /repositories/{id}/ingestion-status`.
3. Ask questions once the repository is `ready`.
4. Read the answer with amber citation markers, each matching a source chip
   showing `path:start–end · symbol`.

## Design

The visual identity is pinned — palette, type, and the citation-thread
signature — and is documented in the project's design notes rather than
reinvented here. Two rules that must not drift:

- **Amber marks evidence only.** Citation markers and source chips. Never a
  button, never decoration. If it is amber, a retrieved source backs it.
- **Chamber (the near-black) is the code surface only.** Nothing else in the
  product is dark. Arrives with the code viewer in Phase 8.

Answer prose is the only serif text in the product; everything else — labels,
paths, counts, code — is mono, because it is all data.

## Layout

```text
app/
  layout.tsx      fonts + document shell
  page.tsx        state, polling, and the ask loop
  globals.css     design tokens (Tailwind 4 @theme) and the citation-thread styles
components/
  RepositoryPanel.tsx   URL input, ingestion progress, repository stats
  Answer.tsx            prose + [Source N] to amber marker conversion
  Citation.tsx          source chips
lib/
  api.ts          the only module that talks to the backend
  types.ts        mirrors backend/app/schemas.py — keep the two in step
```
