"""Configuration resolves to sane paths and defaults."""

from app.config import PROJECT_ROOT, get_settings


def test_project_root_is_the_repository_root():
    assert (PROJECT_ROOT / "CLAUDE.md").exists()
    assert (PROJECT_ROOT / "backend").is_dir()


def test_runtime_paths_live_under_data_dir():
    settings = get_settings()
    assert settings.repos_dir.parent == settings.data_dir
    assert settings.qdrant_path.parent == settings.data_dir
    assert "app.db" in settings.database_url


def test_ensure_dirs_is_idempotent():
    settings = get_settings()
    settings.ensure_dirs()
    settings.ensure_dirs()
    assert settings.repos_dir.is_dir()
    assert settings.qdrant_path.is_dir()


def test_settings_are_cached():
    assert get_settings() is get_settings()


def test_retrieval_defaults_match_the_spec():
    """Spec 17/18: fetch 20-50 candidates, send 5-10 to the LLM."""
    settings = get_settings()
    assert 20 <= settings.candidate_k <= 50
    assert 5 <= settings.top_k <= 10
    assert settings.top_k < settings.candidate_k
