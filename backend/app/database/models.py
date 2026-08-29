"""ORM models: repository metadata, ingestion jobs, and chunk bookkeeping."""

from __future__ import annotations

import enum
from datetime import UTC, datetime

from sqlalchemy import JSON, Float, ForeignKey, Index, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.connection import Base


def _utcnow() -> datetime:
    return datetime.now(UTC)


class IngestionStatus(enum.StrEnum):
    """Lifecycle of a repository. Stored as a plain string column."""

    PENDING = "pending"
    CLONING = "cloning"
    PARSING = "parsing"
    CHUNKING = "chunking"
    EMBEDDING = "embedding"
    INDEXING = "indexing"
    GRAPHING = "graphing"
    READY = "ready"
    FAILED = "failed"


class Repository(Base):
    """A repository under analysis.

    `id` is the `repository_id` that scopes every vector, lexical, and graph
    query in the system (CLAUDE.md rule 2).
    """

    __tablename__ = "repositories"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    name: Mapped[str] = mapped_column(String(255))
    url: Mapped[str] = mapped_column(String(1024))
    local_path: Mapped[str | None] = mapped_column(String(1024), default=None)

    default_branch: Mapped[str | None] = mapped_column(String(255), default=None)
    commit_hash: Mapped[str | None] = mapped_column(String(64), default=None)

    status: Mapped[str] = mapped_column(String(32), default=IngestionStatus.PENDING.value)
    error_message: Mapped[str | None] = mapped_column(Text, default=None)

    # Which embedding model produced this repo's vectors. Recorded so a model
    # change is detectable as a required re-embed rather than a silent mismatch.
    embedding_model: Mapped[str | None] = mapped_column(String(255), default=None)
    embedding_dimension: Mapped[int | None] = mapped_column(Integer, default=None)

    # Dashboard statistics (spec 25). {"Python": 72, "TypeScript": 28}
    languages: Mapped[dict | None] = mapped_column(JSON, default=None)
    file_count: Mapped[int] = mapped_column(Integer, default=0)
    chunk_count: Mapped[int] = mapped_column(Integer, default=0)
    function_count: Mapped[int] = mapped_column(Integer, default=0)
    class_count: Mapped[int] = mapped_column(Integer, default=0)
    test_count: Mapped[int] = mapped_column(Integer, default=0)

    created_at: Mapped[datetime] = mapped_column(default=_utcnow)
    updated_at: Mapped[datetime] = mapped_column(default=_utcnow, onupdate=_utcnow)

    jobs: Mapped[list[IngestionJob]] = relationship(
        back_populates="repository", cascade="all, delete-orphan"
    )
    chunks: Mapped[list[Chunk]] = relationship(
        back_populates="repository", cascade="all, delete-orphan"
    )


class IngestionJob(Base):
    """One ingestion run. Drives the progress bar in the UI."""

    __tablename__ = "ingestion_jobs"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    repository_id: Mapped[str] = mapped_column(
        ForeignKey("repositories.id", ondelete="CASCADE"), index=True
    )

    status: Mapped[str] = mapped_column(String(32), default=IngestionStatus.PENDING.value)
    progress: Mapped[int] = mapped_column(Integer, default=0)  # 0-100
    current_step: Mapped[str | None] = mapped_column(String(255), default=None)

    files_discovered: Mapped[int] = mapped_column(Integer, default=0)
    files_processed: Mapped[int] = mapped_column(Integer, default=0)
    files_failed: Mapped[int] = mapped_column(Integer, default=0)

    error_message: Mapped[str | None] = mapped_column(Text, default=None)
    started_at: Mapped[datetime] = mapped_column(default=_utcnow)
    finished_at: Mapped[datetime | None] = mapped_column(default=None)

    repository: Mapped[Repository] = relationship(back_populates="jobs")


class Chunk(Base):
    """Bookkeeping row mirroring each vector stored in Qdrant.

    Content is duplicated here deliberately: it lets the vector index be rebuilt
    without re-parsing the repository, backs the lexical-search fallback if
    Qdrant sparse vectors prove unavailable in embedded mode (roadmap 3.1), and
    makes citation resolution a cheap primary-key lookup.
    """

    __tablename__ = "chunks"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    repository_id: Mapped[str] = mapped_column(
        ForeignKey("repositories.id", ondelete="CASCADE"), index=True
    )

    file_path: Mapped[str] = mapped_column(String(1024))
    language: Mapped[str | None] = mapped_column(String(64), default=None)
    chunk_type: Mapped[str] = mapped_column(String(32))
    symbol: Mapped[str | None] = mapped_column(String(512), default=None)
    parent_symbol: Mapped[str | None] = mapped_column(String(512), default=None)

    start_line: Mapped[int] = mapped_column(Integer)
    end_line: Mapped[int] = mapped_column(Integer)

    commit_hash: Mapped[str | None] = mapped_column(String(64), default=None)
    content: Mapped[str] = mapped_column(Text)
    token_count: Mapped[int | None] = mapped_column(Integer, default=None)

    created_at: Mapped[datetime] = mapped_column(default=_utcnow)

    repository: Mapped[Repository] = relationship(back_populates="chunks")

    __table_args__ = (
        Index("ix_chunks_repo_file", "repository_id", "file_path"),
        Index("ix_chunks_repo_symbol", "repository_id", "symbol"),
    )


class GraphNode(Base):
    """One addressable thing in a repository: a file, class, function or method.

    Roadmap 5.1. `id` is deterministic - repository, path and qualified symbol -
    so re-ingesting an unchanged repository rewrites the same rows instead of
    accumulating duplicates, the same property chunk ids have.
    """

    __tablename__ = "graph_nodes"

    id: Mapped[str] = mapped_column(String(128), primary_key=True)
    repository_id: Mapped[str] = mapped_column(
        ForeignKey("repositories.id", ondelete="CASCADE"), index=True
    )

    #: File, Class, Function, Method, Module, Test - see graph/base.py.
    node_type: Mapped[str] = mapped_column(String(32))
    #: Qualified where one exists (`UserRepository.get_user`), else the file path.
    name: Mapped[str] = mapped_column(String(512))
    file_path: Mapped[str] = mapped_column(String(1024))
    start_line: Mapped[int | None] = mapped_column(Integer, default=None)
    end_line: Mapped[int | None] = mapped_column(Integer, default=None)
    language: Mapped[str | None] = mapped_column(String(64), default=None)

    created_at: Mapped[datetime] = mapped_column(default=_utcnow)

    repository: Mapped[Repository] = relationship()

    __table_args__ = (
        # Symbol lookup is the hot path: "what calls X" starts by finding X.
        Index("ix_graph_nodes_repo_name", "repository_id", "name"),
        Index("ix_graph_nodes_repo_file", "repository_id", "file_path"),
    )


class GraphEdge(Base):
    """A directed relationship between two nodes.

    Roadmap 5.1. **`confidence` is not optional and never defaulted away.**
    Cross-file CALLS edges are import-aware heuristics, not compiler-resolved
    facts (CLAUDE.md review rule 1) - tree-sitter parses one file's syntax and
    cannot know which `save()` a call refers to. Storing the confidence with the
    edge is what lets the UI show direct and inferred relationships differently,
    and what stops a guess being presented as evidence.
    """

    __tablename__ = "graph_edges"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    repository_id: Mapped[str] = mapped_column(
        ForeignKey("repositories.id", ondelete="CASCADE"), index=True
    )

    source_id: Mapped[str] = mapped_column(
        ForeignKey("graph_nodes.id", ondelete="CASCADE"), index=True
    )
    target_id: Mapped[str] = mapped_column(
        ForeignKey("graph_nodes.id", ondelete="CASCADE"), index=True
    )
    #: CONTAINS, DEFINES, IMPORTS, CALLS, TESTS - see graph/base.py.
    edge_type: Mapped[str] = mapped_column(String(32))
    confidence: Mapped[float] = mapped_column(Float)
    #: How the edge was derived, so a low confidence can be explained.
    resolution: Mapped[str | None] = mapped_column(String(64), default=None)

    created_at: Mapped[datetime] = mapped_column(default=_utcnow)

    __table_args__ = (
        # Traversal goes both ways: callees from a node, and callers into it.
        Index("ix_graph_edges_out", "repository_id", "source_id", "edge_type"),
        Index("ix_graph_edges_in", "repository_id", "target_id", "edge_type"),
    )
