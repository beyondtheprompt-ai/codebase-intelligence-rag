"""Roadmap 1.7 - repository registration, ingestion, and status endpoints."""

from __future__ import annotations

import logging
import subprocess
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query, Response, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.navigation import indexed_revision
from app.config import get_settings
from app.database.connection import get_session
from app.database.models import IngestionJob, IngestionStatus, Repository
from app.ingestion.pipeline import new_job_id, purge_repository, run_ingestion
from app.ingestion.repository_loader import (
    RepositoryLoadError,
    parse_repository_url,
    resolve_within,
)
from app.retrieval.hybrid_search import search as hybrid_search
from app.retrieval.qdrant_store import get_vector_store
from app.schemas import (
    IngestionJobOut,
    RepositoryCreate,
    RepositoryOut,
    SearchHit,
    SearchRequest,
    SearchResponse,
)

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/repositories", tags=["repositories"])

#: Statuses that mean a run has stopped. Anything else counts as in flight.
TERMINAL_STATUSES = frozenset({IngestionStatus.READY.value, IngestionStatus.FAILED.value})


def _get_or_404(session: Session, repository_id: str) -> Repository:
    repository = session.get(Repository, repository_id)
    if repository is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"No repository {repository_id!r}.")
    return repository


@router.post("", response_model=RepositoryOut)
def create_repository(
    payload: RepositoryCreate,
    response: Response,
    session: Session = Depends(get_session),
) -> Repository:
    """Register a repository. Does not start ingestion.

    Repository ids are derived from the URL, so posting the same URL twice
    returns the existing record (200) rather than creating a duplicate (201).
    """
    try:
        source = parse_repository_url(payload.url)
    except RepositoryLoadError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc

    existing = session.get(Repository, source.repository_id)
    if existing is not None:
        response.status_code = status.HTTP_200_OK
        return existing

    repository = Repository(
        id=source.repository_id,
        name=source.name,
        url=source.url,
        status=IngestionStatus.PENDING.value,
    )
    session.add(repository)
    session.commit()
    session.refresh(repository)
    response.status_code = status.HTTP_201_CREATED
    return repository


@router.get("", response_model=list[RepositoryOut])
def list_repositories(session: Session = Depends(get_session)) -> list[Repository]:
    return list(
        session.scalars(select(Repository).order_by(Repository.created_at.desc())).all()
    )


@router.get("/{repository_id}", response_model=RepositoryOut)
def get_repository(repository_id: str, session: Session = Depends(get_session)) -> Repository:
    return _get_or_404(session, repository_id)


@router.delete("/{repository_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_repository(repository_id: str, session: Session = Depends(get_session)) -> None:
    """Remove a repository everywhere: vectors, clone on disk, database rows."""
    repository = _get_or_404(session, repository_id)
    purge_repository(session, repository, get_vector_store())


@router.post(
    "/{repository_id}/ingest",
    response_model=IngestionJobOut,
    status_code=status.HTTP_202_ACCEPTED,
)
def start_ingestion(
    repository_id: str,
    background_tasks: BackgroundTasks,
    session: Session = Depends(get_session),
) -> IngestionJob:
    """Kick off ingestion in the background and return the job to poll."""
    repository = _get_or_404(session, repository_id)

    active = session.scalars(
        select(IngestionJob)
        .where(
            IngestionJob.repository_id == repository_id,
            IngestionJob.status.notin_(TERMINAL_STATUSES),
        )
        .order_by(IngestionJob.started_at.desc())
    ).first()
    if active is not None:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            f"Ingestion already running for {repository_id} (job {active.id}).",
        )

    job = IngestionJob(
        id=new_job_id(),
        repository_id=repository_id,
        status=IngestionStatus.PENDING.value,
        current_step="Queued",
    )
    session.add(job)
    repository.status = IngestionStatus.PENDING.value
    repository.error_message = None
    session.commit()
    session.refresh(job)

    background_tasks.add_task(run_ingestion, repository_id, job.id)
    return job


@router.get("/{repository_id}/ingestion-status", response_model=IngestionJobOut)
def ingestion_status(
    repository_id: str, session: Session = Depends(get_session)
) -> IngestionJob:
    """Latest ingestion job for this repository. Polled by the UI."""
    _get_or_404(session, repository_id)
    job = session.scalars(
        select(IngestionJob)
        .where(IngestionJob.repository_id == repository_id)
        .order_by(IngestionJob.started_at.desc())
    ).first()
    if job is None:
        raise HTTPException(
            status.HTTP_404_NOT_FOUND,
            f"No ingestion has been started for {repository_id}.",
        )
    return job


@router.post("/{repository_id}/search", response_model=SearchResponse)
def search_repository(
    repository_id: str,
    payload: SearchRequest,
    session: Session = Depends(get_session),
) -> SearchResponse:
    """Retrieval without generation.

    The only way to judge ranking quality without paying for an LLM call, which
    is why it shipped early in Phase 1. `strategy` overrides the configured
    fusion per request, so dense-only, RRF and weighted rankings can be compared
    against the same question - the raw material for the Phase 9 ablation.
    """
    repository = _get_or_404(session, repository_id)
    if repository.status != IngestionStatus.READY.value:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            f"Repository is {repository.status}, not ready to search.",
        )

    hits = hybrid_search(
        payload.query,
        repository_id=repository_id,
        limit=payload.limit,
        language=payload.language,
        strategy=payload.strategy,
    )
    return SearchResponse(
        query=payload.query,
        repository_id=repository_id,
        hits=[
            SearchHit(
                chunk_id=hit.chunk_id,
                score=hit.score,
                file=hit.file_path,
                start_line=hit.start_line,
                end_line=hit.end_line,
                symbol=hit.symbol,
                commit_hash=hit.commit_hash,
                language=hit.language,
                content=hit.content,
            )
            for hit in hits
        ],
    )


@router.get("/{repository_id}/navigation")
def navigate_repository(
    repository_id: str,
    symbol: str = Query(min_length=1, max_length=240),
    mode: Literal["trace", "impact"] = "trace",
    session: Session = Depends(get_session),
) -> dict:
    """Inspect Python call sites from the same commit used for answer citations."""
    repository = _get_or_404(session, repository_id)
    if not symbol.strip():
        raise HTTPException(422, "Enter a function or method name.")
    if repository.status != IngestionStatus.READY.value:
        raise HTTPException(409, "Index this repository before exploring call paths.")
    if not repository.local_path or not repository.commit_hash:
        raise HTTPException(409, "Re-index this repository to restore its source snapshot.")
    try:
        root = resolve_within(Path(repository.local_path), get_settings().repos_dir)
        if root == get_settings().repos_dir.resolve() or not (root / ".git").is_dir():
            raise ValueError("No indexed clone")
        index = indexed_revision(str(root), repository.commit_hash)
    except (OSError, ValueError, subprocess.SubprocessError, RepositoryLoadError) as exc:
        message = "Could not read the indexed Git revision. Re-index and retry."
        raise HTTPException(409, message) from exc
    return {"commit_hash": repository.commit_hash, "language": "Python", "mode": mode,
            **index.explore(symbol.strip(), mode)}
