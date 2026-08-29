"""Database engine and session management.

SQLite for Phases 0-9; Phase 10 swaps to PostgreSQL by changing
`Settings.database_url` alone — nothing else here needs to change.
"""

from collections.abc import Generator

from sqlalchemy import create_engine
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from app.config import get_settings

settings = get_settings()


class Base(DeclarativeBase):
    """Declarative base for all ORM models."""


# check_same_thread=False: ingestion runs in FastAPI's threadpool via
# BackgroundTasks, so sessions cross threads. Harmless for SQLite here because
# each request/job uses its own session.
engine = create_engine(
    settings.database_url,
    connect_args={"check_same_thread": False} if settings.database_url.startswith("sqlite") else {},
    echo=False,
)

SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


def get_session() -> Generator[Session, None, None]:
    """FastAPI dependency yielding a request-scoped session."""
    session = SessionLocal()
    try:
        yield session
    finally:
        session.close()


def init_db() -> None:
    """Create the data directory and all tables. Idempotent."""
    settings.ensure_dirs()
    from app.database import models  # noqa: F401  (registers models on Base)

    Base.metadata.create_all(engine)
