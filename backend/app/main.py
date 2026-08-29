"""FastAPI application entrypoint.

Run from the backend/ directory:
    .venv\\Scripts\\uvicorn app.main:app --reload
"""

import logging
import threading
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api import repositories
from app.config import get_settings
from app.database.connection import init_db
from app.embeddings.sentence_transformer import get_embedding_provider

logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
logger = logging.getLogger(__name__)

settings = get_settings()


def _warm_embedder() -> None:
    """Load the embedding model off the startup path.

    It takes ~40s and would otherwise stall boot (painful under --reload). Doing
    it in a daemon thread means the server answers immediately while the model
    loads; the loader holds a lock, so a request arriving early simply waits
    rather than triggering a second load.
    """
    try:
        get_embedding_provider().warm()
        logger.info("Embedding model ready")
    except Exception:  # noqa: BLE001 - a failed warm must not kill the server
        logger.exception("Embedding model failed to warm; will retry on first use")


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings.ensure_dirs()
    init_db()
    threading.Thread(target=_warm_embedder, name="warm-embedder", daemon=True).start()
    yield


app = FastAPI(
    title="Codebase Intelligence RAG",
    description="Evidence-backed question answering over a source repository.",
    version="0.1.0",
    lifespan=lifespan,
)

# The Next.js dev server talks to this API from a different origin.
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:3000"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(repositories.router)


@app.get("/health", tags=["system"])
async def health() -> dict:
    """Liveness check. Deliberately dependency-free — it must answer even when
    Qdrant, Ollama, or the database are down, so it can distinguish 'API is dead'
    from 'a backing service is dead'."""
    return {
        "status": "ok",
        "version": app.version,
        "vector_store": "qdrant-embedded" if settings.qdrant_url is None else settings.qdrant_url,
        "embedding_model": settings.embedding_model,
        "llm_model": settings.llm_model,
    }
