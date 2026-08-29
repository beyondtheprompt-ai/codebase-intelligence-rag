---
description: End-to-end check that ingestion works and every citation resolves to real source
argument-hint: "[repo URL, defaults to psf/requests]"
---

Run the end-to-end citation audit against **$1** (defaults to `https://github.com/psf/requests`).

```bash
cd backend && .venv\Scripts\python.exe scripts\citation_audit.py $1
```

This is the check the unit suite cannot do. It ingests a real repository, asks a fixed question set,
and then goes back to the files on disk to verify that every citation's `file:line` range exists and
is sane — the off-by-one and invented-source failures CLAUDE.md calls the most likely silent bugs in
this system.

Prerequisites, which the script reports rather than assumes:

- Ollama running with the configured model pulled (the first call pays a ~37 s cold start)
- **The API server stopped** — the script opens the real `data/qdrant`, which locks to one process

Report the summary honestly: which checks passed, which failed, and the real output for any failure.
Note that the script distinguishes hard failures (a missing file, an impossible or past-EOF range)
from warnings (a symbol absent from its own span, which is legitimate for a sub-split oversized
symbol).

If a citation check fails, **report before fixing**. A citation failure usually means a chunk
boundary bug, which is worth investigating deliberately rather than patching in the same pass.
