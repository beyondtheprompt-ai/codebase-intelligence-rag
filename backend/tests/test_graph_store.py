"""The SQLite graph adapter enforces repository boundaries and traversal budgets."""

import pytest

from app.database.models import GraphEdge, Repository
from app.graph.base import Direction, Edge, EdgeKind, Node, NodeKind
from app.graph.sqlite_store import SqliteGraphStore


def _node(repo: str, name: str) -> Node:
    path = f"{name}.py"
    return Node(
        Node.stable_id(repository_id=repo, file_path=path, symbol=name),
        NodeKind.FUNCTION,
        name,
        path,
        2,
        8,
        "python",
    )


@pytest.fixture
def graph(db_session):
    db_session.add_all(
        [Repository(id=r, name=r, url=f"https://example.invalid/{r}") for r in ("a", "b")]
    )
    db_session.commit()
    return SqliteGraphStore(db_session, max_depth=2, max_nodes=3)


def test_confidence_and_repository_scope(graph, db_session):
    root, local, other = _node("a", "entry"), _node("a", "save"), _node("b", "save")
    edge = Edge(root.id, local.id, EdgeKind.CALLS, 0.75, "explicit-import")
    graph.replace_graph(repository_id="a", nodes=[root, local], edges=[edge])
    graph.replace_graph(repository_id="b", nodes=[other], edges=[])
    # Even if another writer inserted an invalid cross-repository edge, reads
    # verify the ownership of the endpoints as well as the edge row.
    db_session.add(
        GraphEdge(
            repository_id="a",
            source_id=root.id,
            target_id=other.id,
            edge_type="CALLS",
            confidence=1,
        )
    )
    db_session.flush()
    assert graph.find_nodes(repository_id="a", name="save") == [local]
    assert graph.find_nodes(repository_id="b", name="save") == [other]
    assert graph.edges_for(repository_id="a", node_id=root.id, direction=Direction.OUTGOING) == [
        edge
    ]
    assert graph.traverse(repository_id="a", start_id=root.id, direction=Direction.OUTGOING) == [
        local
    ]
    assert graph.traverse(repository_id="b", start_id=root.id, direction=Direction.OUTGOING) == []


def test_depth_limit_cycle_and_incoming(graph):
    a, b, c, d, e = [_node("a", name) for name in ("a", "b", "c", "d", "e")]
    pairs = [(a, c), (a, b), (b, a), (b, d), (c, d), (d, e)]
    graph.replace_graph(
        repository_id="a",
        nodes=[a, b, c, d, e],
        edges=[Edge(x.id, y.id, EdgeKind.CALLS, 1) for x, y in pairs],
    )
    assert graph.traverse(
        repository_id="a", start_id=a.id, direction=Direction.OUTGOING, max_depth=99, max_nodes=99
    ) == [b, c, d]
    assert graph.traverse(
        repository_id="a", start_id=a.id, direction=Direction.OUTGOING, max_nodes=1
    ) == [b]
    assert graph.traverse(
        repository_id="a",
        start_id=d.id,
        direction=Direction.INCOMING,
        edge_kind=EdgeKind.CALLS,
        max_depth=1,
    ) == [b, c]
    assert (
        graph.traverse(
            repository_id="a", start_id=d.id, direction=Direction.INCOMING, edge_kind=EdgeKind.TESTS
        )
        == []
    )


def test_snapshot_replacement_and_validation(graph, db_session):
    a, b, foreign = _node("a", "a"), _node("a", "b"), _node("b", "a")
    graph.replace_graph(repository_id="b", nodes=[foreign], edges=[])
    graph.replace_graph(
        repository_id="a", nodes=[a, b], edges=[Edge(a.id, b.id, EdgeKind.IMPORTS, 1)]
    )
    db_session.commit()
    with pytest.raises(ValueError, match="both edge endpoints"):
        graph.replace_graph(
            repository_id="a", nodes=[a], edges=[Edge(a.id, foreign.id, EdgeKind.IMPORTS, 1)]
        )
    assert graph.find_nodes(repository_id="a", name="b") == [b]
    graph.replace_graph(repository_id="a", nodes=[a], edges=[])
    assert graph.find_nodes(repository_id="a", name="b") == []
    assert graph.edges_for(repository_id="a", node_id=a.id, direction=Direction.OUTGOING) == []
    assert graph.find_nodes(repository_id="b", name="a") == [foreign]
    db_session.rollback()
    assert graph.find_nodes(repository_id="a", name="b") == [b]


def test_edge_confidence_rejects_invalid_values():
    for value in (-0.1, 1.01, float("nan")):
        with pytest.raises(ValueError, match="confidence"):
            Edge("a", "b", EdgeKind.CALLS, value)
