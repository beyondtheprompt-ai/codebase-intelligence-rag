import subprocess
from types import SimpleNamespace

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api import repositories
from app.api.navigation import build_index
from app.database.connection import get_session
from app.database.models import Repository

SOURCES = {
    "app/route.py": b"from .service import lookup as find\ndef route():\n    return find()\n",
    "app/service.py": b"def lookup():\n    return unknown()\n",
    "tests/test_route.py": b"from app.route import route\ndef test_route():\n    assert route()\n",
    "other.py": b"def lookup():\n    return 1\ndef call(lookup):\n    return lookup()\n",
}


def test_trace_and_impact_keep_observed_sites_separate_from_target_inference():
    index = build_index(SOURCES)
    trace = index.explore("app.route.route", "trace")
    assert trace["links"][0]["caller"]["name"] == "app.route.route"
    assert trace["links"][0]["line"] == 3
    assert trace["links"][0]["target"]["name"] == "app.service.lookup"
    assert trace["links"][0]["site"] == "observed"
    assert trace["links"][0]["resolution"] == "inferred"
    assert trace["gaps"][0]["expression"] == "unknown"
    assert trace["gaps"][0]["target"] is None
    impact = index.explore("app.service.lookup", "impact")
    assert [c["caller"]["name"] for c in impact["links"]] == [
        "app.route.route",
        "tests.test_route.test_route",
    ]
    assert impact["links"][1]["caller"]["is_test"]
    assert impact["gaps"][0]["caller"]["name"] == "other.call"


def test_ambiguous_names_and_depth_cap():
    index = build_index(SOURCES, omitted=2)
    assert index.explore("lookup", "trace")["symbol"] is None
    assert len(index.explore("lookup", "trace")["matches"]) == 2
    result = index.explore("app.service.lookup", "impact", max_depth=1)
    assert len(result["links"]) == 1 and result["limited"]
    assert result["files_scanned"] == 4 and result["files_omitted"] == 2


def test_api_uses_pinned_revision_not_workspace_and_rejects_other_paths(
    db_session, tmp_path, monkeypatch
):
    repo_root = tmp_path / "repos"
    root = repo_root / "demo"
    root.mkdir(parents=True)

    def git(*args):
        return subprocess.check_output(["git", "-C", str(root), *args], text=True).strip()

    git("init", "-q")
    for file, content in SOURCES.items():
        target = root / file
        target.parent.mkdir(exist_ok=True)
        target.write_bytes(content)
    git("add", ".")
    git("-c", "user.name=Fixture", "-c", "user.email=test@example.invalid", "commit", "-qm", "Seed")
    commit = git("rev-parse", "HEAD")
    (root / "app/route.py").write_text("def changed():\n    return 0\n")
    git("add", ".")
    git("-c", "user.name=Fixture", "-c", "user.email=test@example.invalid", "commit", "-qm", "New")
    db_session.add(
        Repository(
            id="demo",
            url="https://github.com/demo/demo",
            name="demo",
            status="ready",
            commit_hash=commit,
            local_path=str(root),
        )
    )
    db_session.add(
        Repository(
            id="other",
            url="https://github.com/demo/other",
            name="other",
            status="ready",
            commit_hash=commit,
            local_path=str(tmp_path),
        )
    )
    db_session.commit()
    app = FastAPI()
    app.include_router(repositories.router)
    app.dependency_overrides[get_session] = lambda: db_session
    monkeypatch.setattr(repositories, "get_settings", lambda: SimpleNamespace(repos_dir=repo_root))
    client = TestClient(app)
    r = client.get("/repositories/demo/navigation", params={"symbol": "route"})
    assert r.status_code == 200
    assert r.json()["commit_hash"] == commit
    assert r.json()["links"][0]["target"]["name"] == "app.service.lookup"
    assert (
        client.get("/repositories/other/navigation", params={"symbol": "route"}).status_code == 409
    )
    assert client.get("/repositories/demo/navigation", params={"symbol": " "}).status_code == 422
