"""Exercise the real chunk/parser -> relationship -> SQLite boundary."""

from app.chunking.code_chunker import chunk_and_parse
from app.database.models import Repository
from app.graph.base import Direction, EdgeKind, NodeKind
from app.graph.relationship_extractor import extract_relationships
from app.graph.sqlite_store import SqliteGraphStore
from app.parsing.parser import ParseResult


def _parse(source, path="app.py", language="Python"):
    chunks, parsed = chunk_and_parse(source, repository_id="a", file_path=path, language=language)
    assert chunks and parsed is not None
    return parsed


def _edges(graph, kind):
    names = {node.id: node.name for node in graph.nodes}
    return {(names[e.source_id], names[e.target_id]) for e in graph.edges if e.kind == kind}


def test_nested_python_definitions_round_trip(db_session):
    parsed = _parse("class Worker:\n    def run(self):\n        return True\n")
    graph = extract_relationships(parsed, repository_id="a")
    assert _edges(graph, EdgeKind.DEFINES) == {("app.py", "Worker"), ("app.py", "Worker.run")}
    assert _edges(graph, EdgeKind.CONTAINS) == {("app.py", "Worker"), ("Worker", "Worker.run")}

    db_session.add(Repository(id="a", name="a", url="https://example.invalid/a"))
    db_session.flush()
    store = SqliteGraphStore(db_session, max_depth=3, max_nodes=10)
    store.replace_graph(repository_id="a", nodes=graph.nodes, edges=graph.edges)
    (root,) = store.find_nodes(repository_id="a", name="app.py")
    reached = store.traverse(
        repository_id="a",
        start_id=root.id,
        direction=Direction.OUTGOING,
        edge_kind=EdgeKind.CONTAINS,
    )
    assert [(n.name, n.kind, n.start_line) for n in reached] == [
        ("Worker", NodeKind.CLASS, 1),
        ("Worker.run", NodeKind.METHOD, 2),
    ]


def test_python_import_only_file_keeps_modules_separate_from_aliases():
    statement = "import json as j, pathlib as p"
    parsed = _parse(
        f"{statement}\nimport json\nfrom ..pkg import thing\n"
        "from . import sibling\nfrom __future__ import annotations\n"
    )
    assert [(r.module, r.start_line) for r in parsed.imports] == [
        ("json", 1),
        ("pathlib", 1),
        ("json", 2),
        ("..pkg", 3),
        (".", 4),
        ("__future__", 5),
    ]
    assert all(r.text == statement and r.end_line == 1 for r in parsed.imports[:2])
    graph = extract_relationships(parsed, repository_id="a")
    assert _edges(graph, EdgeKind.IMPORTS) == {
        ("app.py", name) for name in ("json", "pathlib", "..pkg", ".", "__future__")
    }
    assert all(e.resolution == "unresolved" and e.confidence == 1 for e in graph.edges)


def test_typescript_imports_and_interface_kinds():
    parsed = _parse(
        'import { work } from "./work";\nimport "./styles";\n'
        "export interface Worker {\n  run(): void;\n}\n",
        path="app.ts",
        language="TypeScript",
    )
    graph = extract_relationships(parsed, repository_id="a")
    assert _edges(graph, EdgeKind.IMPORTS) == {("app.ts", "./work"), ("app.ts", "./styles")}
    assert [(n.kind, n.start_line) for n in graph.nodes if n.name == "Worker"] == [
        (NodeKind.INTERFACE, 3)
    ]


def test_relative_import_nodes_and_ids_are_source_scoped():
    left = _parse("from . import helpers\n", path="left/mod.py")
    right = _parse("from . import helpers\n", path="right/mod.py")
    x = extract_relationships(left, repository_id="a")
    y = extract_relationships(right, repository_id="a")
    z = extract_relationships(left, repository_id="b")
    assert x == extract_relationships(left, repository_id="a")
    assert {n.id for n in x.nodes}.isdisjoint(n.id for n in (*y.nodes, *z.nodes))
    assert x.nodes[-1].kind == NodeKind.MODULE and x.nodes[-1].name == "."


def test_repeated_definitions_keep_two_citation_spans():
    graph = extract_relationships(
        _parse("def run():\n    return 1\n\ndef run():\n    return 2\n"),
        repository_id="a",
    )
    definitions = [n for n in graph.nodes if n.name == "run"]
    assert len({n.id for n in definitions}) == 2
    assert [n.start_line for n in definitions] == [1, 4]


def test_empty_parse_has_file_only():
    graph = extract_relationships(
        ParseResult("partial.py", "Python", had_errors=True), repository_id="a"
    )
    assert len(graph.nodes) == 1 and graph.nodes[0].kind == NodeKind.FILE
    assert not graph.edges
