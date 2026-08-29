"""Request and response models for the HTTP API.

Kept separate from the ORM models so the wire format can stay stable while the
database schema evolves underneath it.
"""

from __future__ import annotations

from datetime import datetime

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


class Citation(BaseModel):
    """A pointer back to exact source. Every claim in an answer needs one."""

    file: str
    start_line: int
    end_line: int
    symbol: str | None = None
    commit_hash: str | None = None


class SearchHit(Citation):
    chunk_id: str
    score: float
    language: str | None = None
    content: str


class SearchResponse(BaseModel):
    query: str
    repository_id: str
    hits: list[SearchHit]
