"""ORM models persist, relate, and cascade correctly."""

from app.database.models import Chunk, IngestionJob, IngestionStatus, Repository


def _repo(**overrides) -> Repository:
    defaults = dict(
        id="repo_test",
        name="tiny_repo",
        url="https://github.com/example/tiny_repo",
        commit_hash="abc123",
        status=IngestionStatus.READY.value,
    )
    return Repository(**{**defaults, **overrides})


def test_repository_roundtrip(db_session):
    db_session.add(_repo(languages={"Python": 100}, file_count=9))
    db_session.commit()

    stored = db_session.get(Repository, "repo_test")
    assert stored.name == "tiny_repo"
    assert stored.languages == {"Python": 100}
    assert stored.status == "ready"
    assert stored.created_at is not None


def test_status_defaults_to_pending(db_session):
    db_session.add(Repository(id="r1", name="n", url="u"))
    db_session.commit()
    assert db_session.get(Repository, "r1").status == IngestionStatus.PENDING.value


def test_chunk_carries_full_citation_metadata(db_session):
    """Spec 22: a citation needs repo, path, lines, symbol, and commit."""
    db_session.add(_repo())
    db_session.add(
        Chunk(
            id="chunk_001",
            repository_id="repo_test",
            file_path="auth/service.py",
            language="python",
            chunk_type="function",
            symbol="authenticate_user",
            parent_symbol=None,
            start_line=7,
            end_line=14,
            commit_hash="abc123",
            content="def authenticate_user(...): ...",
        )
    )
    db_session.commit()

    chunk = db_session.get(Chunk, "chunk_001")
    assert (chunk.file_path, chunk.start_line, chunk.end_line) == ("auth/service.py", 7, 14)
    assert chunk.symbol == "authenticate_user"
    assert chunk.commit_hash == "abc123"
    assert chunk.repository.name == "tiny_repo"


def test_deleting_a_repository_cascades_to_chunks_and_jobs(db_session):
    """A repository delete must not leave orphaned rows behind (CLAUDE.md
    review-hardened rule 5: DELETE cascades everywhere)."""
    repo = _repo()
    repo.chunks.append(
        Chunk(
            id="c1",
            repository_id="repo_test",
            file_path="a.py",
            chunk_type="function",
            start_line=1,
            end_line=2,
            content="x",
        )
    )
    repo.jobs.append(IngestionJob(id="j1", repository_id="repo_test"))
    db_session.add(repo)
    db_session.commit()

    db_session.delete(repo)
    db_session.commit()

    assert db_session.query(Chunk).count() == 0
    assert db_session.query(IngestionJob).count() == 0


def test_ingestion_job_tracks_progress(db_session):
    db_session.add(_repo())
    db_session.add(
        IngestionJob(
            id="job_1",
            repository_id="repo_test",
            status=IngestionStatus.EMBEDDING.value,
            progress=42,
            current_step="Embedding chunks",
            files_discovered=9,
            files_processed=4,
            files_failed=1,
        )
    )
    db_session.commit()

    job = db_session.get(IngestionJob, "job_1")
    assert job.progress == 42
    assert job.files_failed == 1
    assert job.finished_at is None
