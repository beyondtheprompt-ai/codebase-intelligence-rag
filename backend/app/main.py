"""FastAPI application entrypoint.

Run from the backend/ directory:
    .venv\\Scripts\\uvicorn app.main:app --reload
"""

import logging
import threading
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api import chat, repositories
from app.config import get_settings
from app.database.connection import init_db
from app.embeddings.sentence_transformer import get_embedding_provider
from app.generation.ollama_provider import get_llm_provider
from app.retrieval.reranker import get_reranker

logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
logger = logging.getLogger(__name__)

settings = get_settings()


def _warm_models() -> None:
    """Load the embedding model and the LLM off the startup path.

    Between them they take the better part of a minute and would otherwise stall
    boot (painful under --reload). A daemon thread lets the server answer
    immediately while they load; both loaders are guarded, so a request arriving
    early waits rather than triggering a second load.

    Sequential, not parallel: loading a 4.7 GB LLM and an embedding model at the
    same moment competes for memory for no benefit. The embedder goes first
    because ingestion needs it before any question can be asked, and the reranker
    last because it is only needed once a question is actually asked.
    """
    try:
        get_embedding_provider().warm()
        logger.info("Embedding model ready")
    except Exception:  # noqa: BLE001 - a failed warm must not kill the server
        logger.exception("Embedding model failed to warm; will retry on first use")

    try:
        get_llm_provider().warm()
        logger.info("LLM ready")
    except Exception:  # noqa: BLE001
        logger.exception("LLM failed to warm; will retry on first use")

    try:
        # A no-op when reranking is off: get_reranker() hands back the
        # passthrough, whose warm() does nothing and loads no model.
        get_reranker().warm()
        logger.info("Reranker ready")
    except Exception:  # noqa: BLE001
        logger.exception("Reranker failed to warm; will retry on first use")


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings.ensure_dirs()
    init_db()
    threading.Thread(target=_warm_models, name="warm-models", daemon=True).start()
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
app.include_router(chat.router)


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
