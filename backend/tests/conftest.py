"""Shared pytest fixtures."""

from pathlib import Path

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.database import models  # noqa: F401  (registers models on Base)
from app.database.connection import Base

#: The deterministic fixture repository. Tests assert against its exact contents,
#: so it must never be reformatted casually.
TINY_REPO = Path(__file__).parent / "fixtures" / "tiny_repo"


@pytest.fixture
def db_session():
    """An isolated in-memory database per test."""
    engine = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False})
    Base.metadata.create_all(engine)
    session_factory = sessionmaker(bind=engine, expire_on_commit=False)
    session = session_factory()
    try:
        yield session
    finally:
        session.close()
        engine.dispose()
