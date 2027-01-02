"""Request and response models for the HTTP API.

Kept separate from the ORM models so the wire format can stay stable while the
database schema evolves underneath it.
"""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class RepositoryCreate(BaseModel):
    """Register a repository. Validation of the URL happens in the loader."""

    url: str = Field(
        ...,
        description="Public GitHub HTTPS URL, e.g. https://github.com/psf/requests",
        examples=["https://github.com/psf/requests"],
    )


class RepositoryOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    name: str
    url: str
    default_branch: str | None = None
    commit_hash: str | None = None
    status: str
    error_message: str | None = None
    languages: dict | None = None
    file_count: int
    chunk_count: int
    embedding_model: str | None = None
    created_at: datetime
    updated_at: datetime


class IngestionJobOut(BaseModel):
    """Drives the progress bar. Polled by the frontend during ingestion."""

    model_config = ConfigDict(from_attributes=True)

    id: str
    repository_id: str
    status: str
    progress: int = Field(..., ge=0, le=100)
    current_step: str | None = None
    files_discovered: int
    files_processed: int
    files_failed: int
    error_message: str | None = None
    started_at: datetime
    finished_at: datetime | None = None


class SearchRequest(BaseModel):
    """Retrieval without generation - used to inspect ranking directly."""

    query: str
    limit: int | None = Field(default=None, ge=1, le=100)
    language: str | None = None
    #: Override the configured fusion for one request: "rrf" or "weighted".
    #: Exists so two rankings can be compared on the same question.
    strategy: Literal["rrf", "weighted"] | None = None


class Citation(BaseModel):
    """A pointer back to exact source. Every claim in an answer needs one."""

    file: str
    start_line: int
    end_line: int
    symbol: str | None = None
    commit_hash: str | None = None


class ChatCitation(Citation):
    """A source cited by the model, or provided as uncited context."""

    provenance: Literal["cited", "retrieved_context"]


class SearchHit(Citation):
    chunk_id: str
    score: float
    language: str | None = None
    content: str


class SearchResponse(BaseModel):
    query: str
    repository_id: str
    hits: list[SearchHit]


class ChatRequest(BaseModel):
    """Question about one repository.

    `history` is accepted and ignored in v1. It exists now so multi-turn chat can
    be added later without a breaking schema change (CLAUDE.md rule 6).
    """

    question: str = Field(..., min_length=1, examples=["How does authentication work?"])
    history: list[dict] = Field(default_factory=list)
    top_k: int | None = Field(default=None, ge=1, le=20)


class ChatResponse(BaseModel):
    answer: str
    citations: list[ChatCitation]
    repository_id: str
    model: str
    #: How many retrieved chunks were put in front of the model.
    sources_considered: int
    #: True when lower-ranked evidence was dropped to fit the context window.
    context_truncated: bool = False
