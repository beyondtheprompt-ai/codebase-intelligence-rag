"""Roadmap 1.7 - the ingestion orchestrator.

Runs clone -> filter -> chunk -> embed -> index as a background job, writing
progress into IngestionJob so the UI can poll it.

Two rules shape this module:

* Resilience (CLAUDE.md rule 5). One unreadable or undecodable file must never
  abort a run. Per-file failures are counted in `files_failed` and reported, not
  raised.
* Idempotence. Repository ids are deterministic, so re-ingesting the same URL
  must replace the previous index rather than duplicate it. Old vectors and chunk
  rows are cleared before new ones are written.
"""

from __future__ import annotations

import logging
import uuid
from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy import delete
from sqlalchemy.orm import Session

from app.chunking.code_chunker import chunk_file
from app.chunking.naive_chunker import CodeChunk
from app.config import get_settings
from app.database.connection import SessionLocal
from app.database.models import Chunk, IngestionJob, IngestionStatus, Repository
from app.embeddings.base import EmbeddingProvider
from app.embeddings.sentence_transformer import get_embedding_provider
from app.ingestion.file_filter import discover_files
from app.ingestion.language_detector import language_statistics
from app.ingestion.repository_loader import (
    RepositoryLoadError,
    clone_repository,
    parse_repository_url,
    remove_repository,
)
from app.retrieval.base import VectorStore
from app.retrieval.qdrant_store import get_vector_store
from app.retrieval.sparse_encoder import encode_document

logger = logging.getLogger(__name__)
settings = get_settings()

#: Progress checkpoints. Embedding owns the widest band because it dominates
#: wall-clock time and is the phase a user actually watches.
_P_CLONED = 15
_P_DISCOVERED = 25
_P_CHUNKED = 40
_P_EMBEDDED = 80
_P_INDEXED = 95

_EMBED_BATCH = 64


def new_job_id() -> str:
    return f"job_{uuid.uuid4().hex[:16]}"


def embedding_text(chunk: CodeChunk) -> str:
    """Text actually handed to the embedding model.

    The file path is prepended because it carries real signal - `auth/login.py`
    tells the model something the function body alone may not. The stored
    `content` stays pure source so citations quote exactly what is on disk.
    """
    return f"{chunk.file_path}\n\n{chunk.content}"


def _touch(
    session: Session,
    job: IngestionJob,
    repository: Repository,
    *,
    status: IngestionStatus | None = None,
    progress: int | None = None,
    step: str | None = None,
) -> None:
    """Persist progress immediately - the UI polls this row while we work."""
    if status is not None:
        job.status = status.value
        repository.status = status.value
    if progress is not None:
        job.progress = progress
    if step is not None:
        job.current_step = step
    session.commit()


def _clear_previous_index(
    session: Session, store: VectorStore, repository_id: str
) -> None:
    """Drop prior vectors and chunk rows so re-ingestion replaces, not duplicates."""
    store.delete_repository(repository_id)
    session.execute(delete(Chunk).where(Chunk.repository_id == repository_id))
    session.commit()


def run_ingestion(
    repository_id: str,
    job_id: str,
    *,
    embedder: EmbeddingProvider | None = None,
    store: VectorStore | None = None,
) -> None:
    """Execute one ingestion run. Safe to call from a background thread.

    Owns its own database session: BackgroundTasks runs this outside the request
    lifecycle, so the request-scoped session is already gone.
    """
    embedder = embedder or get_embedding_provider()
    store = store or get_vector_store()
    session = SessionLocal()

    try:
        repository = session.get(Repository, repository_id)
        job = session.get(IngestionJob, job_id)
        if repository is None or job is None:
            logger.error("Ingestion %s: repository or job row missing", job_id)
            return

        try:
            # Establish the collection first. It fails fast on a model or
            # dimension mismatch, before spending a minute on a clone that would
            # only be thrown away - and _clear_previous_index below needs it to
            # exist before it can delete from it.
            store.ensure_collection(
                dimension=embedder.dimension, embedding_model=embedder.model_name
            )

            # -- clone ----------------------------------------------------
            _touch(session, job, repository, status=IngestionStatus.CLONING,
                   progress=2, step="Cloning repository")
            source = parse_repository_url(repository.url)
            cloned = clone_repository(source)
            repository.local_path = str(cloned.local_path)
            repository.commit_hash = cloned.commit_hash
            repository.default_branch = cloned.default_branch
            _touch(session, job, repository, progress=_P_CLONED, step="Clone complete")

            # -- discover -------------------------------------------------
            _touch(session, job, repository, status=IngestionStatus.PARSING,
                   progress=_P_CLONED, step="Discovering files")
            discovery = discover_files(cloned.local_path)
            if discovery.truncated:
                logger.warning(
                    "Repository %s hit the %d-file cap; index is partial",
                    repository_id, settings.max_files,
                )
            repository.languages = language_statistics(discovery.sized_files())
            repository.file_count = discovery.file_count
            job.files_discovered = discovery.file_count
            _touch(session, job, repository, progress=_P_DISCOVERED,
                   step=f"{discovery.file_count} files to index")

            if not discovery.files:
                raise RepositoryLoadError(
                    "No supported source files found after filtering."
                )

            # -- chunk ----------------------------------------------------
            _touch(session, job, repository, status=IngestionStatus.CHUNKING,
                   progress=_P_DISCOVERED, step="Chunking source")
            _clear_previous_index(session, store, repository_id)

            chunks: list[CodeChunk] = []
            for discovered in discovery.files:
                try:
                    chunks.extend(
                        chunk_file(
                            cloned.local_path / discovered.path,
                            discovered.path,
                            repository_id=repository_id,
                            language=discovered.language,
                            commit_hash=cloned.commit_hash,
                        )
                    )
                    job.files_processed += 1
                except Exception:  # noqa: BLE001 - one bad file must not stop the run
                    job.files_failed += 1
                    logger.exception("Chunking failed for %s", discovered.path)
            _touch(session, job, repository, progress=_P_CHUNKED,
                   step=f"{len(chunks)} chunks created")

            if not chunks:
                raise RepositoryLoadError("Filtering and chunking produced no content.")

            # -- embed + index --------------------------------------------
            _touch(session, job, repository, status=IngestionStatus.EMBEDDING,
                   progress=_P_CHUNKED, step="Embedding chunks")

            span = _P_EMBEDDED - _P_CHUNKED
            for start in range(0, len(chunks), _EMBED_BATCH):
                batch = chunks[start : start + _EMBED_BATCH]
                texts = [embedding_text(c) for c in batch]
                vectors = embedder.embed_documents(texts)
                # Lexical vectors are derived from the same text the embedder saw,
                # so a match on either side points at identical evidence.
                sparse = [
                    encode_document(text, symbol=chunk.symbol)
                    for chunk, text in zip(batch, texts, strict=True)
                ]
                store.upsert_chunks(batch, vectors, sparse)
                done = min(start + len(batch), len(chunks))
                _touch(
                    session, job, repository,
                    progress=_P_CHUNKED + int(span * done / len(chunks)),
                    step=f"Embedded {done}/{len(chunks)} chunks",
                )

            # -- persist bookkeeping rows ---------------------------------
            _touch(session, job, repository, status=IngestionStatus.INDEXING,
                   progress=_P_EMBEDDED, step="Writing chunk records")
            session.add_all(
                [
                    Chunk(
                        id=c.chunk_id,
                        repository_id=repository_id,
                        file_path=c.file_path,
                        language=c.language,
                        chunk_type=c.chunk_type,
                        symbol=c.symbol,
                        parent_symbol=c.parent_symbol,
                        start_line=c.start_line,
                        end_line=c.end_line,
                        commit_hash=c.commit_hash,
                        content=c.content,
                    )
                    for c in chunks
                ]
            )
            repository.chunk_count = len(chunks)
            repository.embedding_model = embedder.model_name
            repository.embedding_dimension = embedder.dimension
            _touch(session, job, repository, progress=_P_INDEXED, step="Finalising")

            # -- done ------------------------------------------------------
            repository.error_message = None
            job.finished_at = datetime.now(UTC)
            _touch(session, job, repository, status=IngestionStatus.READY,
                   progress=100, step="Ready")
            logger.info(
                "Ingested %s: %d files, %d chunks", repository_id,
                discovery.file_count, len(chunks),
            )

        except Exception as exc:  # noqa: BLE001 - surface any failure on the job row
            logger.exception("Ingestion failed for %s", repository_id)
            session.rollback()
            message = f"{type(exc).__name__}: {exc}"
            repository.status = IngestionStatus.FAILED.value
            repository.error_message = message
            job.status = IngestionStatus.FAILED.value
            job.error_message = message
            job.finished_at = datetime.now(UTC)
            session.commit()
    finally:
        session.close()


def purge_repository(session: Session, repository: Repository, store: VectorStore) -> None:
    """Full DELETE cascade: vectors, clone on disk, and database rows.

    Missing any one of these is a bug (CLAUDE.md review-hardened rule 5).
    """
    store.delete_repository(repository.id)
    if repository.local_path:
        remove_repository(Path(repository.local_path))
    session.delete(repository)  # cascades to jobs and chunks
    session.commit()
