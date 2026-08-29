"""Roadmap 1.6 - Qdrant vector store.

The only module in the codebase allowed to import qdrant_client.

Runs embedded (in-process, no server) while `qdrant_url` is unset, which is what
keeps Phases 0-4 Docker-free. Pointing that setting at a real server in Phase 5
changes nothing else here: same collection layout, same queries.

The collection holds both vectors for every chunk: `dense` from the embedding
model and `sparse` from BM25. Keeping them in one collection is deliberate - a
separate lexical index would be a second lifecycle to keep in step, and the two
could drift apart on re-ingest (CLAUDE.md review rule 2).

IDF for the sparse side is computed by Qdrant itself, via the collection's
`Modifier.IDF`. Note that those statistics span the whole collection rather than
one repository, so a term that is common in repository A very slightly damps its
weight in repository B. That affects ranking nuance only - never which
repository's chunks can be returned, which the mandatory `repository_id` filter
governs.
"""

from __future__ import annotations

import logging
from collections.abc import Sequence
from functools import lru_cache
from pathlib import Path
from typing import Any

from qdrant_client import QdrantClient, models

from app.chunking.naive_chunker import CodeChunk
from app.config import get_settings
from app.retrieval.base import SearchResult, VectorStore
from app.retrieval.sparse_encoder import SparseVector

logger = logging.getLogger(__name__)
settings = get_settings()

DENSE_VECTOR = "dense"
SPARSE_VECTOR = "sparse"

#: A single reserved point carries the collection's provenance. Qdrant has no
#: free-form collection metadata, and this must live with the collection rather
#: than beside it - otherwise the two can drift apart.
_META_POINT_ID = "00000000-0000-4000-8000-000000000001"
#: Reserved repository_id, so the meta point can never match a real query.
_META_REPOSITORY_ID = "__collection_meta__"

_UPSERT_BATCH = 128


def _sparse_params() -> models.SparseVectorParams:
    """Sparse slot with server-side IDF, so nothing here has to track corpus stats."""
    return models.SparseVectorParams(modifier=models.Modifier.IDF)


def _to_qdrant_sparse(vector: SparseVector) -> models.SparseVector:
    return models.SparseVector(indices=list(vector.indices), values=list(vector.values))


def _named_vectors(dense: list[float], sparse: SparseVector | None) -> dict[str, Any]:
    named: dict[str, Any] = {DENSE_VECTOR: dense}
    # An empty sparse vector is dropped rather than written: Qdrant rejects a
    # zero-length sparse vector, and a chunk with no indexable terms (a block of
    # punctuation, say) legitimately has none.
    if sparse:
        named[SPARSE_VECTOR] = _to_qdrant_sparse(sparse)
    return named


class CollectionMismatchError(RuntimeError):
    """The existing collection was built with a different model or dimension.

    Recovering means re-embedding, so this is raised rather than papered over:
    silently querying a bge-base collection with vectors from another model
    returns plausible nonsense.
    """


class QdrantVectorStore(VectorStore):
    def __init__(
        self,
        *,
        path: Path | None = None,
        url: str | None = None,
        collection_name: str | None = None,
    ) -> None:
        self._collection = collection_name or settings.qdrant_collection
        resolved_url = url if url is not None else settings.qdrant_url
        self._embedded = not resolved_url
        if resolved_url:
            self._client = QdrantClient(url=resolved_url)
            self._location = resolved_url
        else:
            storage = path or settings.qdrant_path
            storage.mkdir(parents=True, exist_ok=True)
            # Embedded mode: single process holds a lock on this directory.
            self._client = QdrantClient(path=str(storage))
            self._location = str(storage)

    @property
    def collection_name(self) -> str:
        return self._collection

    @property
    def location(self) -> str:
        return self._location

    # -- collection lifecycle ---------------------------------------------
    def ensure_collection(self, *, dimension: int, embedding_model: str) -> None:
        if not self._client.collection_exists(self._collection):
            self._client.create_collection(
                collection_name=self._collection,
                vectors_config={
                    DENSE_VECTOR: models.VectorParams(
                        size=dimension,
                        # Vectors are normalized by the embedder, so cosine here
                        # is effectively a dot product.
                        distance=models.Distance.COSINE,
                    )
                },
                sparse_vectors_config={SPARSE_VECTOR: _sparse_params()},
            )
            self._write_meta(dimension=dimension, embedding_model=embedding_model)
            # repository_id is on the critical path of every query, so index it
            # to keep filtering cheap as the collection grows. Embedded Qdrant
            # ignores payload indexes (and warns), so only ask for one when
            # talking to a real server - filtering still works either way.
            if not self._embedded:
                self._client.create_payload_index(
                    collection_name=self._collection,
                    field_name="repository_id",
                    field_schema=models.PayloadSchemaType.KEYWORD,
                )
            logger.info(
                "Created collection %s (dim=%d, model=%s)",
                self._collection,
                dimension,
                embedding_model,
            )
            return

        self._verify_meta(dimension=dimension, embedding_model=embedding_model)
        self._ensure_idf_modifier()

    def _ensure_idf_modifier(self) -> None:
        """Upgrade a collection created before sparse retrieval existed.

        Phase 1 and 2 collections declared a sparse slot with no IDF modifier.
        Without it every term would score alike and lexical search would rank by
        raw term frequency, which is worse than no lexical search at all. The
        modifier can be set in place, so this is an upgrade rather than a forced
        re-index - though points written earlier still carry no sparse vector and
        stay invisible to lexical queries until they are re-ingested.
        """
        try:
            existing = self._client.get_collection(self._collection)
            sparse = (existing.config.params.sparse_vectors or {}).get(SPARSE_VECTOR)
        except Exception:  # noqa: BLE001 - a probe, never a reason to fail a run
            logger.debug("Could not read sparse config for %s", self._collection)
            return

        if sparse is not None and sparse.modifier == models.Modifier.IDF:
            return

        self._client.update_collection(
            collection_name=self._collection,
            sparse_vectors_config={SPARSE_VECTOR: _sparse_params()},
        )
        logger.info(
            "Enabled IDF on %s.%s; re-ingest to give existing points sparse vectors",
            self._collection,
            SPARSE_VECTOR,
        )

    def _write_meta(self, *, dimension: int, embedding_model: str) -> None:
        # A unit vector rather than zeros: cosine distance is undefined for a
        # zero vector.
        placeholder = [1.0] + [0.0] * (dimension - 1)
        self._client.upsert(
            collection_name=self._collection,
            points=[
                models.PointStruct(
                    id=_META_POINT_ID,
                    vector={DENSE_VECTOR: placeholder},
                    payload={
                        "repository_id": _META_REPOSITORY_ID,
                        "embedding_model": embedding_model,
                        "dimension": dimension,
                    },
                )
            ],
        )

    def _verify_meta(self, *, dimension: int, embedding_model: str) -> None:
        info = self._client.get_collection(self._collection)
        vectors = info.config.params.vectors or {}
        existing = vectors.get(DENSE_VECTOR) if isinstance(vectors, dict) else None
        if existing is not None and existing.size != dimension:
            raise CollectionMismatchError(
                f"Collection {self._collection} stores {existing.size}-dim vectors, "
                f"config asks for {dimension}. Re-embed into a new collection."
            )

        records = self._client.retrieve(
            collection_name=self._collection, ids=[_META_POINT_ID], with_payload=True
        )
        if not records:
            # Pre-existing collection from before provenance was tracked.
            self._write_meta(dimension=dimension, embedding_model=embedding_model)
            return

        stored_model = (records[0].payload or {}).get("embedding_model")
        if stored_model and stored_model != embedding_model:
            raise CollectionMismatchError(
                f"Collection {self._collection} was built with {stored_model!r} but "
                f"config now says {embedding_model!r}. Changing the embedding model "
                "is a re-embed migration, not a config flip."
            )

    # -- writes ------------------------------------------------------------
    def upsert_chunks(
        self,
        chunks: Sequence[CodeChunk],
        vectors: Sequence[list[float]],
        sparse_vectors: Sequence[SparseVector] | None = None,
    ) -> int:
        if len(chunks) != len(vectors):
            raise ValueError(
                f"{len(chunks)} chunks but {len(vectors)} vectors - these must correspond."
            )
        if sparse_vectors is not None and len(sparse_vectors) != len(chunks):
            raise ValueError(
                f"{len(chunks)} chunks but {len(sparse_vectors)} sparse vectors "
                "- these must correspond."
            )
        if not chunks:
            return 0

        written = 0
        for start in range(0, len(chunks), _UPSERT_BATCH):
            stop = start + _UPSERT_BATCH
            batch_chunks = chunks[start:stop]
            batch_vectors = vectors[start:stop]
            batch_sparse = (
                sparse_vectors[start:stop]
                if sparse_vectors is not None
                else [None] * len(batch_chunks)
            )
            self._client.upsert(
                collection_name=self._collection,
                points=[
                    models.PointStruct(
                        id=chunk.chunk_id,  # already a uuid5, which Qdrant accepts
                        vector=_named_vectors(vector, sparse),
                        payload=chunk.to_payload(),
                    )
                    for chunk, vector, sparse in zip(
                        batch_chunks, batch_vectors, batch_sparse, strict=True
                    )
                ],
            )
            written += len(batch_chunks)
        return written

    # -- reads -------------------------------------------------------------
    def _build_filter(
        self,
        repository_id: str,
        language: str | None = None,
        chunk_type: str | None = None,
    ) -> models.Filter:
        conditions: list[Any] = [
            models.FieldCondition(
                key="repository_id", match=models.MatchValue(value=repository_id)
            )
        ]
        if language:
            conditions.append(
                models.FieldCondition(key="language", match=models.MatchValue(value=language))
            )
        if chunk_type:
            conditions.append(
                models.FieldCondition(key="chunk_type", match=models.MatchValue(value=chunk_type))
            )
        return models.Filter(must=conditions)

    def search(
        self,
        query_vector: list[float],
        *,
        repository_id: str,
        limit: int | None = None,
        language: str | None = None,
        chunk_type: str | None = None,
    ) -> list[SearchResult]:
        if not self._client.collection_exists(self._collection):
            return []
        response = self._client.query_points(
            collection_name=self._collection,
            query=query_vector,
            using=DENSE_VECTOR,
            limit=limit or settings.candidate_k,
            query_filter=self._build_filter(repository_id, language, chunk_type),
            with_payload=True,
        )
        return [
            SearchResult(chunk_id=str(point.id), score=point.score, payload=point.payload or {})
            for point in response.points
        ]

    def hybrid_search(
        self,
        *,
        repository_id: str,
        query_vector: list[float] | None = None,
        sparse_vector: SparseVector | None = None,
        limit: int | None = None,
        language: str | None = None,
        chunk_type: str | None = None,
    ) -> list[SearchResult]:
        if query_vector is None and not sparse_vector:
            raise ValueError("hybrid_search needs a dense vector, a sparse one, or both.")
        if not self._client.collection_exists(self._collection):
            return []

        wanted = limit or settings.candidate_k
        query_filter = self._build_filter(repository_id, language, chunk_type)

        prefetch: list[models.Prefetch] = []
        if query_vector is not None:
            prefetch.append(
                models.Prefetch(
                    query=query_vector, using=DENSE_VECTOR, limit=wanted, filter=query_filter
                )
            )
        if sparse_vector:
            prefetch.append(
                models.Prefetch(
                    query=_to_qdrant_sparse(sparse_vector),
                    using=SPARSE_VECTOR,
                    limit=wanted,
                    filter=query_filter,
                )
            )

        if len(prefetch) == 1:
            # Only one branch has anything to contribute; fusing a single list
            # would only replace real scores with reciprocal ranks.
            single = prefetch[0]
            response = self._client.query_points(
                collection_name=self._collection,
                query=single.query,
                using=single.using,
                limit=wanted,
                query_filter=query_filter,
                with_payload=True,
            )
        else:
            response = self._client.query_points(
                collection_name=self._collection,
                prefetch=prefetch,
                query=models.FusionQuery(fusion=models.Fusion.RRF),
                limit=wanted,
                query_filter=query_filter,
                with_payload=True,
            )

        return [
            SearchResult(chunk_id=str(point.id), score=point.score, payload=point.payload or {})
            for point in response.points
        ]

    def delete_repository(self, repository_id: str) -> None:
        if repository_id == _META_REPOSITORY_ID:
            raise ValueError("Refusing to delete the collection metadata point.")
        # Deleting from a collection that was never created is a no-op, not an
        # error: "remove everything for this repository" is already satisfied.
        if not self._client.collection_exists(self._collection):
            return
        self._client.delete(
            collection_name=self._collection,
            points_selector=models.FilterSelector(
                filter=self._build_filter(repository_id)
            ),
        )

    def count(self, repository_id: str | None = None) -> int:
        if not self._client.collection_exists(self._collection):
            return 0
        if repository_id is not None:
            count_filter = self._build_filter(repository_id)
        else:
            # Whole-collection count still excludes the reserved meta point.
            count_filter = models.Filter(
                must_not=[
                    models.FieldCondition(
                        key="repository_id",
                        match=models.MatchValue(value=_META_REPOSITORY_ID),
                    )
                ]
            )
        return self._client.count(
            collection_name=self._collection, count_filter=count_filter, exact=True
        ).count

    def close(self) -> None:
        """Release the embedded storage lock."""
        self._client.close()


@lru_cache
def get_vector_store() -> VectorStore:
    """Shared store instance. Embedded mode locks its directory to one process."""
    return QdrantVectorStore()
