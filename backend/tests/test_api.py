"""HTTP surface: registration, ingestion lifecycle, search, and chat.

The real embedder and LLM are replaced with fakes, so these tests exercise the
endpoint wiring in under a second rather than spending ~50s loading models.

TestClient is deliberately NOT used as a context manager: that would run the
lifespan, which touches the real data directory and starts loading the real
models in a background thread.
"""

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.chunking.naive_chunker import chunk_text
from app.database import models  # noqa: F401
from app.database.connection import Base, get_session
from app.database.models import IngestionJob, IngestionStatus, Repository
from app.generation.base import LLMError
from app.main import app

REPO_URL = "https://github.com/psf/requests"
AUTH_CODE = "def authenticate_user(name, password):\n    return verify_password(password)"


@pytest.fixture
def api(monkeypatch, tmp_path, fake_embedder, fake_llm):
    """A client wired to an in-memory database and fake providers."""
    from app.api import chat as chat_module
    from app.api import repositories as repositories_module
    from app.retrieval import hybrid_search as search_module
    from app.retrieval.qdrant_store import QdrantVectorStore

    # StaticPool matters: "sqlite:///:memory:" otherwise gives each
    # connection its own empty database, and FastAPI runs endpoints in a
    # threadpool worker - so the request would not see these tables.
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    session = factory()

    store = QdrantVectorStore(path=tmp_path / "qdrant", collection_name="api_test")
    store.ensure_collection(
        dimension=fake_embedder.dimension, embedding_model=fake_embedder.model_name
    )

    # search_module is where retrieval actually reaches for its providers now;
    # the api modules still hold get_vector_store for the DELETE cascade.
    for module in (chat_module, repositories_module, search_module):
        monkeypatch.setattr(module, "get_vector_store", lambda: store, raising=False)
        monkeypatch.setattr(module, "get_embedding_provider", lambda: fake_embedder,
                            raising=False)
    monkeypatch.setattr(chat_module, "get_llm_provider", lambda: fake_llm)
    # Never let a test reach the network.
    monkeypatch.setattr(repositories_module, "run_ingestion",
                        lambda *a, **k: None, raising=False)

    app.dependency_overrides[get_session] = lambda: session
    client = TestClient(app)
    client.session = session
    client.store = store
    try:
        yield client
    finally:
        app.dependency_overrides.clear()
        session.close()
        store.close()
        engine.dispose()


def seed_ready_repository(client, fake_embedder, repository_id="repo_demo"):
    """A repository already ingested and searchable."""
    client.session.add(
        Repository(id=repository_id, name="demo", url=REPO_URL,
                   status=IngestionStatus.READY.value, chunk_count=1)
    )
    client.session.commit()
    chunks = chunk_text(AUTH_CODE, repository_id=repository_id,
                        file_path="auth/service.py", language="Python", commit_hash="abc123")
    client.store.upsert_chunks(
        chunks, fake_embedder.embed_documents([c.content for c in chunks])
    )
    return repository_id


# ---- registration --------------------------------------------------------
def test_register_returns_created(api):
    response = api.post("/repositories", json={"url": REPO_URL})
    assert response.status_code == 201
    assert response.json()["status"] == "pending"


def test_registering_the_same_url_twice_is_idempotent(api):
    first = api.post("/repositories", json={"url": REPO_URL})
    second = api.post("/repositories", json={"url": REPO_URL + ".git"})

    assert (first.status_code, second.status_code) == (201, 200)
    assert first.json()["id"] == second.json()["id"]
    assert len(api.get("/repositories").json()) == 1


@pytest.mark.parametrize("url", ["git://github.com/a/b", "https://gitlab.com/a/b", "nonsense"])
def test_invalid_urls_are_rejected(api, url):
    assert api.post("/repositories", json={"url": url}).status_code == 422


@pytest.mark.parametrize(
    "url",
    [
        "https://[github.com/a/b",
        "https://github.com：443/a/b",
        "https://github.com:abc/a/b",
        "https://github.com:65536/a/b",
        "https://github.com:8443/a/b",
    ],
)
def test_invalid_authorities_return_422_without_registering_repository(api, url):
    """A bad pasted URL must not produce an internal error or register a different target."""
    response = api.post("/repositories", json={"url": url})
    assert response.status_code == 422
    assert api.get("/repositories").json() == []


def test_missing_repository_returns_404(api):
    assert api.get("/repositories/nope").status_code == 404


def test_listing_is_empty_before_anything_is_registered(api):
    assert api.get("/repositories").json() == []


# ---- ingestion lifecycle -------------------------------------------------
def test_ingest_accepts_and_returns_a_job(api):
    repository_id = api.post("/repositories", json={"url": REPO_URL}).json()["id"]
    response = api.post(f"/repositories/{repository_id}/ingest")

    assert response.status_code == 202
    body = response.json()
    assert body["repository_id"] == repository_id
    assert body["progress"] == 0


def test_second_concurrent_ingestion_is_refused(api):
    repository_id = api.post("/repositories", json={"url": REPO_URL}).json()["id"]
    api.post(f"/repositories/{repository_id}/ingest")

    assert api.post(f"/repositories/{repository_id}/ingest").status_code == 409


def test_reingestion_is_allowed_once_the_previous_run_finished(api):
    repository_id = api.post("/repositories", json={"url": REPO_URL}).json()["id"]
    api.post(f"/repositories/{repository_id}/ingest")

    job = api.session.query(IngestionJob).one()
    job.status = IngestionStatus.READY.value
    api.session.commit()

    assert api.post(f"/repositories/{repository_id}/ingest").status_code == 202


def test_status_is_404_before_any_ingestion(api):
    repository_id = api.post("/repositories", json={"url": REPO_URL}).json()["id"]
    assert api.get(f"/repositories/{repository_id}/ingestion-status").status_code == 404


def test_status_reports_progress_fields(api):
    repository_id = api.post("/repositories", json={"url": REPO_URL}).json()["id"]
    api.post(f"/repositories/{repository_id}/ingest")

    body = api.get(f"/repositories/{repository_id}/ingestion-status").json()
    assert set(body) >= {"status", "progress", "current_step", "files_discovered"}


def test_ingesting_an_unknown_repository_is_404(api):
    assert api.post("/repositories/nope/ingest").status_code == 404


# ---- search --------------------------------------------------------------
def test_search_returns_hits_with_citation_fields(api, fake_embedder):
    repository_id = seed_ready_repository(api, fake_embedder)
    body = api.post(f"/repositories/{repository_id}/search",
                    json={"query": "authenticate user"}).json()

    assert body["hits"]
    hit = body["hits"][0]
    assert hit["file"] == "auth/service.py"
    assert hit["start_line"] == 1
    assert hit["commit_hash"] == "abc123"


def test_search_is_refused_until_the_repository_is_ready(api):
    repository_id = api.post("/repositories", json={"url": REPO_URL}).json()["id"]
    response = api.post(f"/repositories/{repository_id}/search", json={"query": "x"})
    assert response.status_code == 409


# ---- chat ----------------------------------------------------------------
def test_chat_answers_with_resolved_citations(api, fake_embedder, fake_llm):
    repository_id = seed_ready_repository(api, fake_embedder)
    body = api.post(f"/repositories/{repository_id}/chat",
                    json={"question": "How does authentication work?"}).json()

    assert body["answer"] == fake_llm.answer
    assert body["model"] == "fake/test-llm"
    assert body["sources_considered"] >= 1
    assert body["citations"][0]["file"] == "auth/service.py"


def test_chat_sends_the_system_prompt_and_the_evidence(api, fake_embedder, fake_llm):
    repository_id = seed_ready_repository(api, fake_embedder)
    api.post(f"/repositories/{repository_id}/chat", json={"question": "auth?"})

    assert "never invent" in fake_llm.systems[0].lower()
    assert "[Source 1]" in fake_llm.prompts[0]
    assert "authenticate_user" in fake_llm.prompts[0], "evidence must reach the model"


@pytest.mark.parametrize(
    ("answer", "expected"),
    [
        ("Unverified [Source 42]. Verified [Source 1].", "Unverified. Verified [Source 1]."),
        ("Combined [Source 42 AND 1] works.", "Combined [Source 1] works."),
        ("Unverified [Source 42].", "Unverified."),
        ("Only [Source 1].", "Only [Source 1]."),
        ("Multi-line [Source\n 1] works.", "Multi-line [Source 1] works."),
    ],
)
def test_chat_omits_invented_markers_without_shifting_valid_citations(
    api, fake_embedder, fake_llm, answer, expected
):
    """A bogus marker must not inherit a valid source chip or the fallback source."""
    fake_llm.answer = answer
    repository_id = seed_ready_repository(api, fake_embedder)
    body = api.post(f"/repositories/{repository_id}/chat", json={"question": "auth?"}).json()

    assert body["answer"] == expected
    assert len(body["citations"]) == 1
    assert body["citations"][0]["file"] == "auth/service.py"


def test_chat_history_is_accepted_and_ignored(api, fake_embedder):
    """v1 is single-turn; the field exists so multi-turn is not a breaking change."""
    repository_id = seed_ready_repository(api, fake_embedder)
    response = api.post(
        f"/repositories/{repository_id}/chat",
        json={"question": "auth?", "history": [{"role": "user", "content": "earlier"}]},
    )
    assert response.status_code == 200


def test_chat_on_an_empty_index_says_it_has_no_evidence(api, fake_embedder, fake_llm):
    """No retrieval hits do not establish that the entire repository lacks relevant code."""
    client_repo = seed_ready_repository(api, fake_embedder, repository_id="repo_empty")
    api.store.delete_repository(client_repo)

    body = api.post(f"/repositories/{client_repo}/chat", json={"question": "anything"}).json()
    assert body["citations"] == []
    assert body["sources_considered"] == 0
    assert "could not find" in body["answer"].lower()
    assert "indexed code" in body["answer"].lower()
    assert "This does not establish that the repository lacks such code." in body["answer"]
    assert fake_llm.prompts == []


def test_chat_reports_provider_failure_as_service_unavailable(
    api, fake_embedder, fake_llm, monkeypatch
):
    """A failed generator with retrieved evidence must not masquerade as no evidence."""
    repository_id = seed_ready_repository(api, fake_embedder)
    generate = fake_llm.generate

    def fail_generation(prompt, *, system=None, temperature=None, max_tokens=None):
        generate(prompt, system=system, temperature=temperature, max_tokens=max_tokens)
        raise LLMError("test provider unavailable")

    monkeypatch.setattr(fake_llm, "generate", fail_generation)
    response = api.post(
        f"/repositories/{repository_id}/chat",
        json={"question": "How does authentication work?"},
    )

    assert len(fake_llm.prompts) == 1
    assert "[Source 1]" in fake_llm.prompts[0]
    assert "authenticate_user" in fake_llm.prompts[0]
    assert response.status_code == 503
    assert response.json() == {"detail": "test provider unavailable"}


def test_chat_is_refused_until_the_repository_is_ready(api):
    repository_id = api.post("/repositories", json={"url": REPO_URL}).json()["id"]
    assert api.post(f"/repositories/{repository_id}/chat",
                    json={"question": "x"}).status_code == 409


def test_chat_on_an_unknown_repository_is_404(api):
    assert api.post("/repositories/nope/chat", json={"question": "x"}).status_code == 404


def test_empty_question_is_rejected(api, fake_embedder):
    repository_id = seed_ready_repository(api, fake_embedder)
    assert api.post(f"/repositories/{repository_id}/chat",
                    json={"question": ""}).status_code == 422


def test_chat_never_sees_another_repositorys_code(api, fake_embedder, fake_llm):
    """Isolation, enforced end to end through the HTTP layer."""
    seed_ready_repository(api, fake_embedder, repository_id="repo_a")
    other = chunk_text("def render_invoice(order):\n    return order",
                       repository_id="repo_b", file_path="billing/invoice.py",
                       language="Python")
    api.store.upsert_chunks(
        other, fake_embedder.embed_documents([c.content for c in other])
    )

    api.post("/repositories/repo_a/chat", json={"question": "invoice rendering"})
    assert "render_invoice" not in fake_llm.prompts[0]


# ---- deletion ------------------------------------------------------------
def test_delete_removes_the_repository_and_its_vectors(api, fake_embedder):
    repository_id = seed_ready_repository(api, fake_embedder)
    assert api.store.count(repository_id) == 1

    assert api.delete(f"/repositories/{repository_id}").status_code == 204
    assert api.get(f"/repositories/{repository_id}").status_code == 404
    assert api.store.count(repository_id) == 0


def test_deleting_an_unknown_repository_is_404(api):
    assert api.delete("/repositories/nope").status_code == 404
