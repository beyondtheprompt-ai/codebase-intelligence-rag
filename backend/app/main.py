"""FastAPI application entrypoint.

Run from the backend/ directory:
    .venv\\Scripts\\uvicorn app.main:app --reload
"""

from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.config import get_settings

settings = get_settings()


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings.ensure_dirs()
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
